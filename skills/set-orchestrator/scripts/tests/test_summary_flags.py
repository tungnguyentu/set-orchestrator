"""A gap the worker wrote only in prose is a warning, and a slow acceptance is warned about.

Covers report_flags.py, settle.sh (summary_flags and the slow-acceptance warning) and the
orca-done.sh --summary that now reaches the report.

Run:  python3 -m unittest discover -s tests -p test_summary_flags.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

import test_checklist_gate as base
from test_checklist_gate import PY, SCRIPTS, rj, sh, wj

sys.path.insert(0, SCRIPTS)
import report_flags  # noqa: E402

WRITE_REPORT = os.path.join(SCRIPTS, "write-report.py")


class TestPhrases(unittest.TestCase):
    def hit(self, text):
        return [p for p, _ in report_flags.hits(text)]

    def test_english_and_vietnamese_gaps_are_found(self):
        for text in ("The second tab is not done.", "I did not wire the export.", "TODO: the recovery codes",
                     "Unable to run the e2e suite.", "Phần export chưa làm.", "Tôi không làm được phần này.",
                     "Bỏ qua bước 3.", "chưa hỗ trợ dark mode"):
            with self.subTest(text=text):
                self.assertTrue(self.hit(text), text)

    def test_a_negation_in_front_of_the_phrase_does_not_hit(self):
        for text in ("Nothing was skipped.", "No TODO left in the file.",
                     "none of the steps were skipped", "Tất cả xong, không bỏ qua phần nào."):
            with self.subTest(text=text):
                self.assertEqual(self.hit(text), [], text)

    def test_a_test_count_is_not_a_gap(self):
        for text in ("41 passed, 2 skipped", "skipped: 0", "tests: 120 passed 3 skipped",
                     "pytest: 0 tests skipped, 41 passed.", "41 passed, 1 test skipped (2)"):
            with self.subTest(text=text):
                self.assertEqual(self.hit(text), [], text)

    def test_a_number_that_names_an_item_of_the_work_is_not_a_count(self):
        for text in ("Step 3 skipped.", "Tab 2 not done.", "Item 3 not implemented, items 1 and 2 are in.",
                     "Phần 2 chưa làm.", "Bước 3 bỏ qua.", "Skipped 2 tests that fail on main.",
                     "Bỏ qua 2 bước cuối.", "TODO: 2 screens are still to wire."):
            with self.subTest(text=text):
                self.assertTrue(self.hit(text), text)

    def test_a_negation_that_is_not_in_front_of_the_phrase_still_hits(self):
        for text in ("Tôi không có thời gian nên chưa làm export.", "No time left, export skipped.",
                     "I had no access so I could not run the tests.", "Không, phần export chưa làm.",
                     "No, the second tab is not done."):
            with self.subTest(text=text):
                self.assertTrue(self.hit(text), text)

    def test_one_enormous_line_is_scanned_quickly_and_a_late_gap_still_hits(self):
        started = time.time()
        # a cut falls between two pieces, so the first phrase of a piece may lose the count in front
        # of it and hit. One line of judgement is the price of a scan that ends.
        self.assertLessEqual(len(self.hit("2 skipped, " * 8000)), 50)
        self.assertLess(time.time() - started, 3.0, "an 85 KB one-line summary took too long")
        self.assertTrue(self.hit("filler word " * 500 + "the export is not done."))

    def test_steps_keyed_by_id_are_scanned_like_a_list(self):
        flags = report_flags.scan_report({"summary": "ok", "steps": {"2": {"notes": "Phần export chưa làm."}}})
        self.assertEqual([f["where"] for f in flags], ["step 2 notes"])

    def test_the_done_summary_is_scanned_too(self):
        flags = report_flags.scan_report({"summary": "ok", "doneSummary": "The second tab is not done.",
                                          "steps": []})
        self.assertEqual([f["where"] for f in flags], ["done summary"])

    def test_where_the_heuristic_stops(self):
        # a negation that does not sit in front of the phrase still hits: a false positive the
        # coordinator judges in one line, which is cheaper than a gap that reaches the user
        self.assertTrue(self.hit("The export was not skipped."))
        self.assertTrue(self.hit("I did not skip anything."))
        # a gap described without any of the phrases is not found at all
        self.assertEqual(self.hit("The second tab stayed as it was."), [])
        # more than four words between the negation and the phrase and it hits again
        self.assertTrue(self.hit("No part of the long export flow was skipped."))

    def test_one_hit_per_sentence_and_the_sentence_is_kept(self):
        flags = report_flags.scan_report({"summary": "All good. The second tab is not done, I skipped it.",
                                          "steps": [{"id": "2", "notes": "chưa xong"}]})
        self.assertEqual([f["where"] for f in flags], ["summary", "step 2 notes"])
        self.assertIn("second tab is not done", flags[0]["sentence"])


class FlagBase(base.DispatchBase):
    """One dispatched Task whose checklist is honestly finished, so only the report decides."""

    def setUp(self):
        super().setUp()
        self.write_spec(3)

    def start(self, *extra):
        r = self.dispatch(*extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        for i in ("1", "2", "3"):
            m = sh([PY, os.path.join(SCRIPTS, "mark-item.py"), "--checklist", e["checklist"],
                    "--id", i, "--evidence", "src/app.py:1"], self.repo)
            self.assertEqual(m.returncode, 0, m.stderr)
        return e

    def report(self, summary=None, notes=None):
        args = [PY, WRITE_REPORT, "--task", "task_fake01", "--report", self.entry()["report"]]
        if summary is not None:
            args += ["--summary", summary]
        if notes is not None:
            args += ["--step", "2", "--command", "npm test", "--exit-code", "0", "--notes", notes]
        r = sh(args, self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)

    def settle(self, *extra, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        return sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", "task_fake01",
                   "--orca", self.orca, "--no-report", *extra], self.repo, env)

    def verify_block(self):
        return rj(self.state)["dispatches"][0]["verify"]


class TestSummaryFlagsWarn(FlagBase):
    def test_a_clean_report_settles(self):
        self.start()
        self.report(summary="Both tabs work. Nothing was skipped.")
        r = self.settle()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["status"], "settled")
        self.assertEqual(self.verify_block()["summary_flags"], [])

    def test_a_gap_in_the_summary_is_a_warning_with_the_sentence(self):
        self.start()
        self.report(summary="The first tab is wired. The second tab is not done.")
        r = self.settle()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.entry()["status"], "settled")
        flags = self.verify_block()["summary_flags"]
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["where"], "summary")
        self.assertIn("second tab is not done", flags[0]["sentence"])
        v = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertIs(v["ok"], True)
        self.assertFalse(v.get("errors"), v)
        warned = [w for w in v["warnings"] if "left out" in w and "second tab is not done" in w]
        self.assertEqual(len(warned), 1, v["warnings"])
        self.assertEqual([w for w in self.verify_block()["warnings"] if "left out" in w], warned)
        self.assertIn("settle.sh: WARNING the report says 1 part(s) were left out", r.stderr)

    def test_a_gap_in_a_step_note_is_recorded_and_warned_about(self):
        self.start()
        self.report(summary="Done.", notes="Phần export chưa làm.")
        r = self.settle()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verify_block()["summary_flags"][0]["where"], "step 2 notes")
        self.assertTrue([w for w in self.verify_block()["warnings"] if "step 2 notes" in w])

    def test_a_not_done_item_next_to_a_prose_gap_still_fails_the_task(self):
        self.start()
        self.report(summary="The second tab is not done.")
        e = self.entry()
        body = rj(e["report"])
        body["notDone"] = ["the second tab"]
        self.raw_report(e, body)
        r = self.settle()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(self.entry()["status"], "verify_failed")
        self.assertIn("--accept-partial", r.stdout)
        self.assertEqual(len(self.verify_block()["summary_flags"]), 1)

    def test_an_accepted_partial_is_still_recorded_next_to_a_prose_gap(self):
        self.start()
        self.report(summary="The second tab is not done.")
        r = self.settle("--accept-partial", "told the user, it ships next Task")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.verify_block()["partial_accepted"], "told the user, it ships next Task")

    def test_a_follow_up_task_is_still_recorded_next_to_a_prose_gap(self):
        self.start()
        self.report(summary="I skipped the CSV export.")
        later = dict(self.entry())
        later.update({"task_id": "task_later", "status": "dispatched", "started": "2099-01-01T00:00:00+0700"})
        st = rj(self.state)
        st["dispatches"].append(later)
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump(st, f)
        r = self.settle("--follow-up", "task_later")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.verify_block()["follow_up"], "task_later")

    def test_a_test_count_in_a_note_does_not_fail_the_task(self):
        self.start()
        self.report(summary="All done.", notes="41 passed, 2 skipped")
        r = self.settle()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.verify_block()["summary_flags"], [])

    def done(self, entry, *extra):
        return sh(["bash", os.path.join(SCRIPTS, "orca-done.sh"), "--from", "term_w1", "--task", "task_fake01",
                   "--dispatch", entry["dispatch_id"], "--checklist", entry["checklist"],
                   "--report", entry["report"], "--cwd", self.repo, "--expect-spec-hash", entry["spec_hash"],
                   "--orca", self.orca, "--dry-run", *extra], self.repo, self.env)

    def fresh(self):
        """A new Task in a new temporary repo, with the previous one cleaned up."""
        self.tearDown()
        self.setUp()

    def raw_report(self, entry, body):
        os.makedirs(os.path.dirname(entry["report"]), exist_ok=True)
        with open(entry["report"], "w", encoding="utf-8") as f:
            f.write(body if isinstance(body, str) else json.dumps(body))

    def test_the_summary_of_orca_done_reaches_the_report(self):
        e = self.start()
        r = self.done(e, "--summary", "The second tab is not done.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("second tab is not done", rj(e["report"])["doneSummary"])
        self.assertEqual(self.settle().returncode, 0)
        self.assertEqual(self.verify_block()["summary_flags"][0]["where"], "done summary")

    def test_a_second_orca_done_clears_the_gap_its_first_summary_named(self):
        e = self.start()
        self.assertEqual(self.done(e, "--summary", "Tab one is wired. The second tab is not done.").returncode, 0)
        self.assertEqual(self.settle().returncode, 0)
        self.assertEqual(len(self.verify_block()["summary_flags"]), 1)
        self.assertEqual(self.done(e, "--summary", "Both tabs are wired and tested.").returncode, 0)
        self.assertEqual(rj(e["report"])["doneSummary"], "Both tabs are wired and tested.")
        r = self.settle()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.verify_block()["summary_flags"], [])

    def test_a_gap_written_with_write_report_summary_stays(self):
        e = self.start()
        self.report(summary="The second tab is not done.")
        self.assertEqual(self.done(e, "--summary", "All tabs are wired.").returncode, 0)
        self.assertEqual(rj(e["report"])["summary"], "The second tab is not done.")
        self.assertEqual(self.settle().returncode, 0)
        self.assertEqual([f["where"] for f in self.verify_block()["summary_flags"]], ["summary"])

    def test_a_summary_that_starts_with_a_dash_is_not_read_as_a_flag(self):
        e = self.start()
        for text in ("-refactored", "--wip-removed", "-"):
            with self.subTest(summary=text):
                r = self.done(e, "--summary", text)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(rj(e["report"])["doneSummary"], text)

    def test_a_lone_surrogate_in_the_report_does_not_hide_its_open_items(self):
        self.start()
        self.raw_report(self.entry(),
                        '{"summary": "The second tab \\ud83d is not done.", "steps": [],'
                        ' "notDone": ["the export"], "questions": []}')
        r = self.settle()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(self.entry()["status"], "verify_failed")
        self.assertEqual(self.verify_block()["not_done"], ["the export"])

    def test_a_report_that_is_not_an_object_warns_that_the_prose_was_not_scanned(self):
        for label, body in (("a JSON list", [{"summary": "The second tab is not done."}]),
                            ("invalid JSON", '{"summary": "The second tab is not done.",}')):
            with self.subTest(report=label):
                self.fresh()
                self.start()
                self.raw_report(self.entry(), body)
                r = self.settle()
                self.assertTrue(any("NOT scanned" in w for w in self.verify_block()["warnings"] or []),
                                self.verify_block())
                self.assertIn("NOT scanned", r.stdout)

    def test_an_odd_field_shape_does_not_stop_the_prose_scan(self):
        gap = "The second tab is not done."
        for label, body in (('"questions": 1', {"summary": gap, "steps": [], "questions": 1}),
                            ('"notDone": true', {"summary": gap, "steps": [], "notDone": True}),
                            ('"steps": 5', {"summary": gap, "steps": 5}),
                            ("steps keyed by id", {"summary": "ok", "steps": {"2": {"notes": gap}}})):
            with self.subTest(report=label):
                self.fresh()
                self.start()
                self.raw_report(self.entry(), body)
                r = self.settle()
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertEqual(len(self.verify_block()["summary_flags"]), 1, self.verify_block())
                self.assertTrue([w for w in self.verify_block()["warnings"] if "left out" in w])

    def test_a_read_step_that_produces_nothing_fails_the_task(self):
        self.start()
        self.report(summary="All good.")
        shim = os.path.join(self.tmp, "bin")
        os.makedirs(shim, exist_ok=True)
        with open(os.path.join(shim, "python3"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n"                       # only the step that reads the report dies
                    'if [ "$1" = "-" ] && [ $# -eq 2 ]; then\n'
                    '  case "$2" in *report.json) exit 9 ;; esac\n'
                    "fi\n"
                    'exec %s "$@"\n' % PY)
        os.chmod(os.path.join(shim, "python3"), 0o755)
        r = self.settle(env={"PATH": shim + os.pathsep + os.environ["PATH"]})
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("could not be read", r.stderr)


SLEEP = "%s -c \"import time; time.sleep(1.2)\"" % PY


class TestSlowAcceptanceWarning(base.DispatchBase):
    def setUp(self):
        super().setUp()
        self.write_spec(3)

    def run_task(self, title, env):
        r = sh(["bash", os.path.join(SCRIPTS, "dispatch.sh"), "--from", "term_self", "--orca", self.orca,
                "--to", "term_w1", "--title", title, "--spec-file", self.spec, "--goal", "fix it",
                "--change", "edit a", "--ownership", "src/app.py", "--acceptance", SLEEP,
                "--protected", "tests/"], self.repo, self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        for i in ("1", "2", "3"):
            sh([PY, os.path.join(SCRIPTS, "mark-item.py"), "--checklist", e["checklist"],
                "--id", i, "--evidence", "src/app.py:1"], self.repo)
        s = sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", "task_fake01",
                "--orca", self.orca, "--no-report"], self.repo, dict(self.env, **env))
        self.assertEqual(s.returncode, 0, s.stderr)
        return s, rj(self.state)["dispatches"][0]["verify"]

    def test_a_slow_implement_task_is_a_warning_and_never_a_failure(self):
        s, v = self.run_task("fix app", {"ORCH_SLOW_ACCEPTANCE_SEC": "1"})
        self.assertGreaterEqual(v["acceptance"][0]["durationSec"], 1.0)
        self.assertTrue(any("over the 1s limit" in w for w in v["warnings"]), v["warnings"])
        self.assertIn("WARNING acceptance took", s.stderr)
        self.assertEqual(v["acceptanceLockWaitSec"], 0.0)

    def test_a_verify_task_may_run_a_long_acceptance(self):
        _, v = self.run_task("verify-regression-run1", {"ORCH_SLOW_ACCEPTANCE_SEC": "1"})
        self.assertFalse([w for w in v["warnings"] if "limit" in w], v["warnings"])

    def test_the_default_limit_lets_a_short_command_through(self):
        _, v = self.run_task("fix app", {})
        self.assertFalse([w for w in v["warnings"] if "limit" in w], v["warnings"])

    def test_a_verify_task_whose_title_carries_a_tab_name_is_still_a_verify_task(self):
        for title in ("Verify-regression-run1", "verify-ui · second tab"):
            with self.subTest(title=title):
                self.tearDown()
                self.setUp()
                self.write_spec(3)
                _, v = self.run_task(title, {"ORCH_SLOW_ACCEPTANCE_SEC": "1"})
                self.assertFalse([w for w in v["warnings"] if "limit" in w], v["warnings"])

    def test_a_limit_that_is_not_a_number_falls_back_and_keeps_the_verify_output(self):
        s, v = self.run_task("fix app", {"ORCH_SLOW_ACCEPTANCE_SEC": "1m"})
        self.assertEqual(json.loads(s.stdout.strip().splitlines()[-1])["ok"], True, s.stdout)
        self.assertEqual(v["acceptance"][0]["exitCode"], 0, v)
        self.assertFalse([w for w in v["warnings"] if "limit" in w], v["warnings"])


class TestOnlyNamedItemsBlockTheRequest(unittest.TestCase):
    """A not-done item or a worker question keeps its request open; a gap written only in prose does not."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-prose-req-")
        self.state = os.path.join(self.tmp, "term_self.json")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def close(self, verify, follow=None):
        task = {"task_id": "task_1", "status": "settled", "started": "2026-12-10T10:00:00+0700",
                "settled": "2026-12-10T10:30:00+0700", "verify": dict(verify)}
        if follow:
            task["verify"]["follow_up"] = "task_2"
        entries = [task]
        if follow:
            entries.append({"task_id": "task_2", "status": follow, "started": "2026-12-10T10:40:00+0700"})
        wj(self.state, {"run_id": "run_1", "dispatches": entries, "questions": [],
                        "requests": [{"id": "r1", "status": "open", "text": "wire both tabs",
                                      "restated": "wire both tabs", "tasks": ["task_1"]}]})
        return sh([PY, os.path.join(SCRIPTS, "orch_state.py"), "request-close", self.state, "r1",
                   "--done", "both tabs ship"], self.tmp)

    def test_a_clean_task_closes_its_request(self):
        r = self.close({"not_done": [], "worker_questions": [], "summary_flags": []})
        self.assertEqual(r.returncode, 0, r.stderr)

    FLAGS = [{"where": "summary", "phrase": "not done", "sentence": "The second tab is not done."}]

    def test_a_prose_gap_alone_does_not_refuse_done(self):
        r = self.close({"not_done": [], "worker_questions": [], "summary_flags": self.FLAGS})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_not_done_item_with_a_running_follow_up_refuses_done(self):
        r = self.close({"not_done": ["the second tab"], "worker_questions": [], "summary_flags": self.FLAGS},
                       follow="active")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("not settled", r.stderr)

    def test_a_not_done_item_or_a_question_that_nothing_resolved_refuses_done(self):
        for verify in ({"not_done": ["the second tab"], "worker_questions": []},
                       {"not_done": [], "worker_questions": ["which tab first?"]}):
            with self.subTest(verify=verify):
                r = self.close(dict(verify, summary_flags=[]))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn("1 item(s) the worker left", r.stderr)


if __name__ == "__main__":
    unittest.main()
