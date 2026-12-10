"""tests/run-parallel.sh: the parallel test runner itself.

Every case builds a small scripts/tests tree of its own under tempfile.mkdtemp and copies the
runner into it, so the real suite is never started from here."""
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "run-parallel.sh")

PASSING = """import unittest


class T(unittest.TestCase):
    def test_one(self):
        self.assertTrue(True)

    def test_two(self):
        self.assertTrue(True)
"""

FAILING = """import unittest


class T(unittest.TestCase):
    def test_broken(self):
        self.assertEqual(1, 2, "BOOM-MARKER")
"""

SLOW = """import time
import unittest


class T(unittest.TestCase):
    def test_slow(self):
        time.sleep(1.5)
"""

# a module that appends a line every fifth of a second: a file that stops growing is a test that
# stopped, which an empty process listing under a sandbox could never prove
TICKING = """import time
import unittest


class T(unittest.TestCase):
    def test_tick(self):
        for _ in range(300):
            with open(%r, "a") as f:
                f.write("tick\\n")
            time.sleep(0.2)
"""


class RunParallelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-runparallel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tests = os.path.join(self.tmp, "scripts", "tests")
        os.makedirs(self.tests)
        shutil.copy(RUNNER, os.path.join(self.tests, "run-parallel.sh"))

    def module(self, name, body):
        with open(os.path.join(self.tests, name), "w", encoding="utf-8") as f:
            f.write(body)

    def run_it(self, *args):
        started = time.time()
        r = subprocess.run(["bash", os.path.join(self.tests, "run-parallel.sh")] + list(args),
                           capture_output=True, text=True, timeout=180)
        return r, time.time() - started

    def test_every_module_passes(self):
        self.module("test_a_pass.py", PASSING)
        self.module("test_b_pass.py", PASSING)
        r, _ = self.run_it("2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("run-parallel: 2 modules, 2 at a time", r.stdout)
        self.assertIn("ok    test_a_pass.py", r.stdout)
        self.assertIn("ok    test_b_pass.py", r.stdout)
        self.assertRegex(r.stdout, r"OK: 4 tests in [0-9.]+s wall")

    def test_one_failing_module_fails_the_run_and_prints_its_whole_output(self):
        self.module("test_a_pass.py", PASSING)
        self.module("test_c_fail.py", FAILING)
        r, _ = self.run_it("2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("ok    test_a_pass.py", r.stdout)
        self.assertIn("FAIL  test_c_fail.py", r.stdout)
        self.assertIn("=== test_c_fail.py ===", r.stdout)
        self.assertIn("BOOM-MARKER", r.stdout)          # the failure's own text, not a summary
        self.assertIn("test_broken", r.stdout)
        self.assertIn("FAILED: 3 tests in", r.stdout)
        self.assertIn("test_c_fail.py", r.stdout.rsplit("FAILED:", 1)[1])

    def test_the_modules_run_at_the_same_time(self):
        for name in ("test_s1.py", "test_s2.py", "test_s3.py"):
            self.module(name, SLOW)
        r, wall = self.run_it("3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(wall, 4.0, f"3 modules of 1.5s took {wall:.1f}s: they did not overlap")

    def test_one_at_a_time_is_still_correct(self):
        self.module("test_a_pass.py", PASSING)
        self.module("test_c_fail.py", FAILING)
        r, _ = self.run_it("1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("run-parallel: 2 modules, 1 at a time", r.stdout)
        self.assertIn("BOOM-MARKER", r.stdout)

    def test_a_count_that_is_not_a_positive_number_is_refused(self):
        self.module("test_a_pass.py", PASSING)
        for bad in ("0", "abc", "-2", "2.5"):
            r, _ = self.run_it(bad)
            self.assertEqual(r.returncode, 2, f"{bad}: {r.stdout}{r.stderr}")
            self.assertIn("N must be a positive number", r.stderr)

    def test_a_directory_without_test_modules_is_refused(self):
        r, _ = self.run_it("2")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no test_*.py", r.stderr)

    def test_a_signal_stops_every_module_and_exits_non_zero(self):
        for signame in ("SIGTERM", "SIGINT", "SIGHUP"):
            with self.subTest(signal=signame):
                self.setUp()
                marker = os.path.join(self.tmp, "ticks-%s.txt" % signame)
                self.module("test_slow.py", TICKING % marker)
                self.module("test_slow2.py", TICKING % (marker + "2"))
                proc = subprocess.Popen(["bash", os.path.join(self.tests, "run-parallel.sh"), "2"],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                        start_new_session=True)
                try:
                    self.wait_for(marker, 60)
                    proc.send_signal(getattr(signal, signame))
                    proc.communicate(timeout=60)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
                self.assertNotEqual(proc.returncode, 0, "an interrupted run must not report success")
                time.sleep(0.5)
                before = os.path.getsize(marker)
                time.sleep(1.5)
                self.assertEqual(os.path.getsize(marker), before,
                                 "a test module was still running after the signal")

    def wait_for(self, path, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(path) and os.path.getsize(path):
                return
            time.sleep(0.05)
        self.fail("%s never appeared" % path)

    def test_without_a_count_it_picks_one_itself_and_still_passes(self):
        self.module("test_a_pass.py", PASSING)
        r, _ = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"run-parallel: 1 modules, [1-8] at a time")
        self.assertRegex(r.stdout, r"OK: 2 tests in [0-9.]+s wall")


if __name__ == "__main__":
    unittest.main()
