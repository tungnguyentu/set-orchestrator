"""One repository runs one acceptance at a time, and every acceptance command is timed.

Covers verify-checklist.py --rerun-acceptance (the per-repository lock and durationSec), settle.sh
(the slow-acceptance warning), orch_state.py slow-acceptance and the prompt hook that prints it.

Run:  python3 -m unittest discover -s tests -p test_acceptance_lock.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS)
from checklist_spec import spec_hash  # noqa: E402

PY = sys.executable
VERIFY = os.path.join(SCRIPTS, "verify-checklist.py")

RECORDER = """import sys, time
path, tag = sys.argv[1], sys.argv[2]
hold = float(sys.argv[3]) if len(sys.argv) > 3 else 0.6
with open(path, "a") as f:
    f.write("%s start %.4f\\n" % (tag, time.time()))
time.sleep(hold)
with open(path, "a") as f:
    f.write("%s end %.4f\\n" % (tag, time.time()))
"""

# appends a line every fifth of a second: a file that stops growing is a process that stopped
TICKER = """import sys, time
for _ in range(200):
    with open(sys.argv[1], "a") as f:
        f.write("tick\\n")
    time.sleep(0.2)
"""

# runs the ticker as a child of its own, so only a whole process group stops the pair
NESTED_RUNNER = """import subprocess, sys
subprocess.run([sys.executable, sys.argv[1], sys.argv[2]])
"""

# writes its own marker, then waits for the other run's marker: it can only succeed while both run
RENDEZVOUS = """import os, sys, time
mine, other = sys.argv[1], sys.argv[2]
open(mine, "w").close()
deadline = time.time() + 20
while not os.path.exists(other) and time.time() < deadline:
    time.sleep(0.05)
sys.exit(0 if os.path.exists(other) else 1)
"""


def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout.strip()


class LockBase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="orca-lock-"))
        self.locks = os.path.join(self.tmp, "locks")
        self.env = dict(os.environ, ORCH_LOCK_DIR=self.locks)
        self.env.pop("ORCA_TERMINAL_HANDLE", None)
        self.env.pop("ORCA_AGENT_SESSION_ID", None)

    def tearDown(self):
        for root, dirs, _ in os.walk(self.tmp):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o755)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def repo(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        git(path, "init", "-q", "-b", "main")
        git(path, "config", "user.email", "t@example.com")
        git(path, "config", "user.name", "t")
        git(path, "config", "commit.gpgsign", "false")
        with open(os.path.join(path, "a.txt"), "w") as f:
            f.write("one")
        git(path, "add", "a.txt")
        git(path, "commit", "-qm", "init")
        return path

    def helper(self, name, body):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as f:
            f.write(body)
        return path

    def checklist(self, repo, commands, name="checklist.json"):
        head = git(repo, "rev-parse", "HEAD")
        data = {"taskId": "task_t1", "baseRef": head, "protectedPaths": [],
                "acceptanceCommands": list(commands),
                "items": [{"id": "1", "step": "do it", "passes": True, "evidence": "commit " + head}]}
        data["specHash"] = spec_hash(data)
        path = os.path.join(repo, name)
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def verify(self, checklist, cwd, *extra):
        return subprocess.Popen([PY, VERIFY, "--checklist", checklist, "--cwd", cwd, "--rerun-acceptance", *extra],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)

    def result(self, proc):
        out, err = proc.communicate(timeout=180)
        return proc.returncode, json.loads(out.strip().splitlines()[-1]), err

    def wait_for(self, path, text, timeout=60):
        """Block until the file holds the text. A busy machine must not decide a test."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with open(path, encoding="utf-8") as f:
                    if text in f.read():
                        return
            except OSError:
                pass
            time.sleep(0.05)
        self.fail(f"{text!r} never appeared in {path}")


class TestAcceptanceLock(LockBase):
    def test_two_gate_runs_of_one_repository_do_not_overlap(self):
        repo = self.repo("repo")
        wt = os.path.join(self.tmp, "wt")
        git(repo, "worktree", "add", "-q", "-b", "task/one", wt)
        log = os.path.join(self.tmp, "log.txt")
        rec = self.helper("rec.py", RECORDER)
        # one command per worktree, each writing its own start and end time into one shared file
        a = self.checklist(repo, ["%s %s %s A 3" % (PY, rec, log)])
        b = self.checklist(wt, ["%s %s %s B" % (PY, rec, log)])
        p1 = self.verify(a, repo)
        # the second run starts only once the first holds the lock, so a busy machine cannot make
        # them miss each other and pass without the lock ever being contested
        self.wait_for(log, "A start")
        p2 = self.verify(b, wt)
        rc1, out1, _ = self.result(p1)
        rc2, out2, err2 = self.result(p2)
        self.assertEqual((rc1, rc2), (0, 0), out1.get("errors", []) + out2.get("errors", []))

        spans = {}
        with open(log) as f:
            for line in f:
                tag, kind, when = line.split()
                spans.setdefault(tag, {})[kind] = float(when)
        self.assertEqual(sorted(spans), ["A", "B"], "both acceptance commands must have run")
        first, second = sorted(spans.values(), key=lambda s: s["start"])
        self.assertGreaterEqual(second["start"], first["end"],
                                "the second gate run started its acceptance before the first finished")
        waits = [out1["acceptanceLockWaitSec"], out2["acceptanceLockWaitSec"]]
        self.assertEqual(waits[0], 0.0, waits)      # the first run found the lock free
        self.assertGreater(waits[1], 0.0, waits)    # the second waited for it
        self.assertIn("acceptance lock", err2)      # and said so once, on stderr

    def test_two_repositories_do_not_block_each_other(self):
        one, two = self.repo("one"), self.repo("two")
        meet = self.helper("meet.py", RENDEZVOUS)
        m1, m2 = os.path.join(self.tmp, "m1"), os.path.join(self.tmp, "m2")
        a = self.checklist(one, ["%s %s %s %s" % (PY, meet, m1, m2)])
        b = self.checklist(two, ["%s %s %s %s" % (PY, meet, m2, m1)])
        p1, p2 = self.verify(a, one), self.verify(b, two)
        rc1, out1, _ = self.result(p1)
        rc2, out2, _ = self.result(p2)
        self.assertEqual((rc1, rc2), (0, 0), out1.get("errors", []) + out2.get("errors", []))
        self.assertEqual([out1["acceptanceLockWaitSec"], out2["acceptanceLockWaitSec"]], [0.0, 0.0])

    def test_lock_timeout_zero_runs_anyway_with_a_warning(self):
        repo = self.repo("repo")
        rec = self.helper("rec.py", RECORDER)
        log = os.path.join(self.tmp, "log.txt")
        slow = self.checklist(repo, ["%s %s %s A 10" % (PY, rec, log)], "slow.json")
        fast = self.checklist(repo, ["true"], "fast.json")
        holder = self.verify(slow, repo)
        try:
            self.wait_for(log, "A start")  # only now is the lock certainly taken
            rc, out, _ = self.result(self.verify(fast, repo, "--lock-timeout", "0"))
        finally:
            holder.terminate()          # the lock goes with the process, so nothing waits 10s here
            holder.wait(timeout=30)
            for pipe in (holder.stdout, holder.stderr):
                pipe.close()
        self.assertEqual(rc, 0, out.get("errors"))
        self.assertTrue(any("acceptance lock not taken" in w for w in out["warnings"]), out["warnings"])

    def test_a_nested_run_does_not_wait_for_the_lock_its_parent_holds(self):
        repo = self.repo("repo")
        inner = self.checklist(repo, ["true"], "inner.json")
        outer = self.checklist(repo, ["%s %s --checklist %s --cwd %s --rerun-acceptance"
                                      % (PY, VERIFY, inner, repo)], "outer.json")
        rc, out, _ = self.result(self.verify(outer, repo, "--lock-timeout", "5"))
        self.assertEqual(rc, 0, out.get("errors"))
        self.assertEqual(out["acceptanceLockWaitSec"], 0.0)

    def test_a_nested_run_knows_every_lock_its_ancestors_hold(self):
        """A -> B -> A: the grandchild must not wait for the lock its grandparent holds."""
        one, two = self.repo("one"), self.repo("two")
        nest = "%s %s --checklist %%s --cwd %%s --rerun-acceptance %%s" % (PY, VERIFY)
        leaf = self.checklist(one, ["true"], "leaf.json")
        mid = self.checklist(two, [nest % (leaf, one, "--lock-timeout 20")], "mid.json")
        top = self.checklist(one, [nest % (mid, two, "")], "top.json")
        started = time.time()
        rc, out, err = self.result(self.verify(top, one, "--timeout", "60"))
        self.assertEqual(rc, 0, out.get("errors", []) + [err])
        self.assertLess(time.time() - started, 15.0, "the grandchild waited for its grandparent's lock")

    def test_waiting_for_the_lock_costs_almost_no_processor_time(self):
        repo = self.repo("repo")
        rec = self.helper("rec.py", RECORDER)
        log = os.path.join(self.tmp, "log.txt")
        slow = self.checklist(repo, ["%s %s %s A 5" % (PY, rec, log)], "slow.json")
        fast = self.checklist(repo, ["true"], "fast.json")
        holder = self.verify(slow, repo)
        try:
            self.wait_for(log, "A start")
            started = time.time()
            waiter = subprocess.Popen([PY, VERIFY, "--checklist", fast, "--cwd", repo, "--rerun-acceptance"],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
            out = waiter.stdout.read()
            waiter.stderr.read()
            _, _, usage = os.wait4(waiter.pid, 0)
            wall = time.time() - started
            waiter.returncode = 0  # os.wait4 already reaped it, so Popen must not wait again
            for pipe in (waiter.stdout, waiter.stderr):
                pipe.close()
        finally:
            holder.terminate()
            holder.wait(timeout=30)
            for pipe in (holder.stdout, holder.stderr):
                pipe.close()
        waited = json.loads(out.decode().strip().splitlines()[-1])["acceptanceLockWaitSec"]
        self.assertGreater(waited, 1.0, "the waiter never really waited, so this proves nothing")
        cpu = usage.ru_utime + usage.ru_stime
        self.assertLess(cpu, 0.5 * wall, "waiting for the lock burnt %.2fs of processor in %.2fs" % (cpu, wall))


class TestAcceptanceChildren(LockBase):
    """No acceptance command outlives the gate run that started it, so the lock still means something.

    The command's own child writes a line every fifth of a second. A file that stops growing is a
    process that stopped, which an empty `lsof` or `pgrep` under a sandbox could never prove."""

    def ticker(self):
        """(output path, acceptance command whose grandchild ticks for 40 seconds)."""
        tick = self.helper("tick.py", TICKER)
        runner = self.helper("runner.py", NESTED_RUNNER)
        out = os.path.join(self.tmp, "ticks.txt")
        return out, "%s %s %s %s" % (PY, runner, tick, out)

    def still_ticking(self, path):
        """True when the file is still growing a second and a half after it was last looked at."""
        time.sleep(0.5)
        before = os.path.getsize(path)
        time.sleep(1.5)
        return os.path.getsize(path) > before

    def test_a_command_that_times_out_takes_its_children_with_it(self):
        repo = self.repo("repo")
        path, cmd = self.ticker()
        cl = self.checklist(repo, [cmd])
        rc, out, _ = self.result(self.verify(cl, repo, "--timeout", "2"))
        self.assertEqual(rc, 2, out)
        self.assertEqual(out["acceptance"][0]["exitCode"], 124)
        self.assertFalse(self.still_ticking(path), "the timed-out command left a child running")

    def test_a_gate_run_that_is_killed_takes_its_children_with_it(self):
        repo = self.repo("repo")
        path, cmd = self.ticker()
        cl = self.checklist(repo, [cmd])
        proc = self.verify(cl, repo)
        try:
            self.wait_for(path, "tick")
            proc.terminate()
            proc.wait(timeout=30)
        finally:
            for pipe in (proc.stdout, proc.stderr):
                pipe.close()
        self.assertFalse(self.still_ticking(path), "the killed gate run left its command running")


class TestLockDirectory(LockBase):
    def test_a_relative_lock_directory_still_joins_the_worktrees_of_one_repository(self):
        repo = self.repo("repo")
        wt = os.path.join(self.tmp, "wt")
        git(repo, "worktree", "add", "-q", "-b", "task/one", wt)
        rec = self.helper("rec.py", RECORDER)
        log = os.path.join(self.tmp, "log.txt")
        a = self.checklist(repo, ["%s %s %s A 3" % (PY, rec, log)])
        b = self.checklist(wt, ["%s %s %s B" % (PY, rec, log)])
        # HOME is the temporary directory, so a relative name lands there and nowhere near the real one
        env = dict(self.env, HOME=self.tmp, ORCH_LOCK_DIR="relative-locks")
        p1 = subprocess.Popen([PY, VERIFY, "--checklist", a, "--cwd", repo, "--rerun-acceptance"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.wait_for(log, "A start")
        p2 = subprocess.Popen([PY, VERIFY, "--checklist", b, "--cwd", wt, "--rerun-acceptance"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        rc1, out1, _ = self.result(p1)
        rc2, out2, _ = self.result(p2)
        self.assertEqual((rc1, rc2), (0, 0), out1.get("errors", []) + out2.get("errors", []))
        self.assertEqual(os.listdir(os.path.join(self.tmp, "relative-locks")).__len__(), 1)
        self.assertEqual(out1["acceptanceLockWaitSec"], 0.0)
        self.assertGreater(out2["acceptanceLockWaitSec"], 0.0, "the worktree took a lock of its own")

    def test_a_negative_lock_timeout_is_no_wait(self):
        repo = self.repo("repo")
        rec = self.helper("rec.py", RECORDER)
        log = os.path.join(self.tmp, "log.txt")
        slow = self.checklist(repo, ["%s %s %s A 10" % (PY, rec, log)], "slow.json")
        fast = self.checklist(repo, ["true"], "fast.json")
        holder = self.verify(slow, repo)
        try:
            self.wait_for(log, "A start")
            rc, out, err = self.result(self.verify(fast, repo, "--lock-timeout", "-5"))
        finally:
            holder.terminate()
            holder.wait(timeout=30)
            for pipe in (holder.stdout, holder.stderr):
                pipe.close()
        self.assertEqual(rc, 0, out.get("errors"))
        self.assertLess(out["acceptanceLockWaitSec"], 1.0, out)
        self.assertIn("waiting up to 0s", err)


class TestAcceptanceDuration(LockBase):
    def test_every_command_carries_its_duration(self):
        repo = self.repo("repo")
        cl = self.checklist(repo, ["true", "%s -c \"import time; time.sleep(1.1)\"" % PY])
        rc, out, _ = self.result(self.verify(cl, repo))
        self.assertEqual(rc, 0, out.get("errors"))
        self.assertEqual([a["command"] for a in out["acceptance"]][0], "true")
        self.assertLess(out["acceptance"][0]["durationSec"], 1.0)
        self.assertGreaterEqual(out["acceptance"][1]["durationSec"], 1.0)


def state_with(path, entries):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"run_id": "run_1", "self_handle": "term_self", "pane_path": os.path.dirname(path),
                   "dispatches": entries, "requests": [], "questions": []}, f)
    return path


def settled(task, title, command, secs, when):
    return {"task_id": task, "task_title": title, "status": "settled", "settled": when,
            "verify": {"acceptance": [{"command": command, "exitCode": 0, "durationSec": secs}]}}


class TestSlowAcceptanceLine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-slowacc-")
        self.state = os.path.join(self.tmp, "term_self.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def line(self, *entries, **env):
        state_with(self.state, list(entries))
        e = dict(os.environ, **env)
        r = subprocess.run([PY, os.path.join(SCRIPTS, "orch_state.py"), "slow-acceptance", self.state],
                           capture_output=True, text=True, env=e)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_nothing_when_every_acceptance_was_fast(self):
        self.assertEqual(self.line(settled("task_1", "fix list", "npm test -- list", 12.0,
                                           "2026-12-10T10:01:00+0700")), "")

    def test_a_slow_implement_task_names_the_task_the_command_and_the_time(self):
        out = self.line(settled("task_9", "fix list", "vitest --changed main", 372.0,
                                "2026-12-10T10:01:00+0700"))
        self.assertIn("task_9", out)
        self.assertIn("vitest --changed main", out)
        self.assertIn("372s", out)
        self.assertIn("verify-regression", out)
        self.assertEqual(len(out.splitlines()), 1)

    def test_a_verify_task_may_run_the_whole_suite(self):
        self.assertEqual(self.line(settled("task_9", "verify-regression-run1", "npm test", 600.0,
                                           "2026-12-10T10:01:00+0700")), "")

    def test_only_the_last_five_settled_tasks_count(self):
        old = settled("task_old", "fix a", "slow-suite", 400.0, "2026-12-10T09:00:00+0700")
        recent = [settled("task_%d" % i, "fix %d" % i, "fast", 1.0, "2026-12-10T10:0%d:00+0700" % i)
                  for i in range(1, 6)]
        self.assertEqual(self.line(old, *recent), "")
        self.assertIn("task_old", self.line(old, *recent[:4]))

    def test_the_limit_is_configurable(self):
        entry = settled("task_2", "fix list", "npm test", 5.0, "2026-12-10T10:01:00+0700")
        self.assertEqual(self.line(entry), "")
        self.assertIn("task_2", self.line(entry, ORCH_SLOW_ACCEPTANCE_SEC="2"))

    def test_the_prompt_hook_prints_it(self):
        cfg = os.path.join(self.tmp, "cfg")
        os.makedirs(os.path.join(cfg, "orchestrator"))
        state = os.path.join(cfg, "orchestrator", "term_self.json")
        state_with(state, [settled("task_9", "fix list", "vitest --changed main", 372.0,
                                   "2026-12-10T10:01:00+0700")])
        env = dict(os.environ, CLAUDE_CONFIG_DIR=cfg, ORCA_TERMINAL_HANDLE="term_self")
        env.pop("ORCA_AGENT_SESSION_ID", None)
        r = subprocess.run(["bash", os.path.join(SCRIPTS, "orchestrator-ask-hook.sh")],
                           input=json.dumps({"hook_event_name": "UserPromptSubmit",
                                             "prompt": "please make the header blue"}),
                           capture_output=True, text=True, env=env, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Slow acceptance", r.stdout)
        self.assertIn("task_9", r.stdout)


if __name__ == "__main__":
    unittest.main()
