"""A Task that changed code is reported done only after a verify Task passed for it.

Covers the changes_code and verified_by fields that settle.sh writes, the block in
orch_state.py request-close, verify-waive, and the lines of the report and of request-stats.
Orca is replaced by the fake CLI of the gate tests.

Run:  python3 -m unittest discover -s tests -p test_verify_required.py
"""
import json
import os
import unittest

from test_checklist_gate import PY, SCRIPTS, rd, rj, sh, wj, wr
from test_dispatch_context_guards import OLD
from test_prose_checks import ProseBase

ST = os.path.join(SCRIPTS, "orch_state.py")


class VerifyBase(ProseBase):
    def setUp(self):
        super().setUp()
        st = rj(self.state)
        st["roster"][1]["role"] = "evaluator"  # claude-2 checks and never writes
        wj(self.state, st)

    def orch(self, *args):
        return sh([PY, ST, *args], self.repo, self.env)

    def entry(self, task):
        return next(d for d in self.entries() if d["task_id"] == task)

    def build(self, path="src/app.py", text="a = 9\n", *extra):
        """Dispatch one Task, commit one changed file, settle it. Returns (task id, settle result)."""
        task = self.ok(self.to("term_w1", "--ownership", path, *extra))["taskId"]
        self.set_fields(task, started=OLD)
        os.makedirs(os.path.dirname(os.path.join(self.repo, path)), exist_ok=True)
        wr(os.path.join(self.repo, path), text)
        self.git("add", path)
        self.git("commit", "-qm", "work")
        self.mark_all(task)
        return task, self.settle_task(task)

    def verify(self, task):
        req = ("--request", "r1") if rj(self.state).get("requests") else ()
        v = self.ok(self.to("term_w2", "--title", "verify-fix-app", "--deps", json.dumps([task]), *req))["taskId"]
        self.set_fields(v, started=OLD)
        self.mark_all(v)
        return v, self.settle_task(v)

    def request_for(self, *tasks):
        st = rj(self.state)
        st["requests"] = [{"id": "r1", "text": "fix the app", "restated": "fix it", "status": "open",
                           "tasks": list(tasks), "at": OLD}]
        st.setdefault("questions", [])
        wj(self.state, st)
        return "r1"

    def close(self, rid="r1"):
        return self.orch("request-close", self.state, rid, "--done", "the app shows 9")


class TestSettleRecordsCodeChanges(VerifyBase):
    def test_a_task_that_changed_a_product_file_is_marked_and_the_next_step_is_printed(self):
        task, s = self.build()
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertIs(self.entry(task).get("changes_code"), True)
        self.assertIn("verify-", s.stderr)
        self.assertIn(task, s.stderr)
        self.assertIn("claude-2", s.stderr)  # the evaluator of the roster

    def test_a_task_that_changed_only_a_plan_file_is_not_marked(self):
        task, s = self.build("plans/note.md", "a plan\n")
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertIs(self.entry(task).get("changes_code"), False)
        self.assertNotIn("verify-", s.stderr)

    def test_a_passed_verify_task_records_who_verified_its_deps(self):
        task, _ = self.build()
        v, s = self.verify(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        by = self.entry(task).get("verified_by")
        self.assertEqual((by["task"], by["worker"], by["agent"], by["model"]), (v, "claude-2", "claude", "sonnet"))
        self.assertTrue(by["at"])

    def test_a_failed_verify_task_records_nothing(self):
        task, _ = self.build()
        v = self.ok(self.to("term_w2", "--title", "verify-fix-app", "--deps", json.dumps([task])))["taskId"]
        self.set_fields(v, started=OLD)
        s = self.settle_task(v)  # no checklist item is marked
        self.assertEqual(s.returncode, 2, s.stdout + s.stderr)
        self.assertNotIn("verified_by", self.entry(task))


class TestCodeChangesThatAreHardToSee(VerifyBase):
    def test_work_left_uncommitted_in_the_tasks_own_files_counts_as_a_code_change(self):
        task = self.ok(self.to("term_w1"))["taskId"]  # not --no-commit: the worker was told to commit
        self.set_fields(task, started=OLD)
        wr(os.path.join(self.repo, "src", "app.py"), "a = 9\n")  # and did not
        self.mark_all(task)
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertIs(self.entry(task).get("changes_code"), True)

    def test_an_uncommitted_file_of_another_task_does_not_count(self):
        task, _ = self.build("plans/note.md", "a plan\n")
        wr(os.path.join(self.repo, "src", "elsewhere.py"), "x = 1\n")  # not in this Task's Ownership
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertIs(self.entry(task).get("changes_code"), False)

    def test_a_task_whose_files_cannot_be_listed_counts_as_a_code_change(self):
        task = self.ok(self.to("term_w1"))["taskId"]
        self.set_fields(task, started=OLD)
        self.mark_all(task)
        os.remove(os.path.join(os.path.dirname(self.state), "briefs", task + ".txt"))  # scope-check has no data
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertIn("scope not checked", s.stderr)
        self.assertIs(self.entry(task).get("changes_code"), True)
        self.assertIn("verify-", s.stderr)

    def test_a_plan_task_whose_files_cannot_be_listed_does_not(self):
        task = self.ok(self.to("term_w4", "--title", "plan-the-app", "--ownership", "plans/app/"))["taskId"]
        self.set_fields(task, started=OLD)
        self.mark_all(task)
        os.remove(os.path.join(os.path.dirname(self.state), "briefs", task + ".txt"))
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertIsNot(self.entry(task).get("changes_code"), True)


class TestVerifyBrief(VerifyBase):
    def test_the_brief_of_a_verify_task_says_to_compare_the_application_with_the_request(self):
        task, _ = self.build()
        v = self.ok(self.to("term_w2", "--title", "verify-fix-app", "--deps", json.dumps([task])))
        brief = rd(v["brief"])
        self.assertIn("Verify the request, not only the checklist", brief)
        self.assertIn("--not-done", brief)

    def test_the_brief_of_a_build_task_does_not(self):
        v = self.ok(self.to("term_w1"))
        self.assertNotIn("Verify the request", rd(v["brief"]))


class TestCloseNeedsAVerify(VerifyBase):
    def test_done_is_refused_until_a_verify_task_passed(self):
        task, _ = self.build()
        self.request_for(task)
        r = self.close()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(task, r.stderr)
        self.assertIn("verify-", r.stderr)
        self.verify(task)
        r = self.close()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_plan_only_task_needs_no_verify(self):
        task, _ = self.build("plans/note.md", "a plan\n")
        self.request_for(task)
        self.assertEqual(self.close().returncode, 0)

    def test_a_task_settled_before_the_field_existed_does_not_block(self):
        task, _ = self.build()
        st = rj(self.state)
        for d in st["dispatches"]:
            d.pop("changes_code", None)
        wj(self.state, st)
        self.request_for(task)
        self.assertEqual(self.close().returncode, 0)

    def test_only_the_users_words_waive_the_verify(self):
        task, _ = self.build()
        self.request_for(task)
        r = self.orch("verify-waive", self.state, task, "--user-said", "  ")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.close().returncode, 2)
        r = self.orch("verify-waive", self.state, task, "--user-said", "không cần kiểm việc này")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry(task)["verify_waived"]["user_said"], "không cần kiểm việc này")
        self.assertEqual(self.close().returncode, 0)

    def test_waive_refuses_an_unknown_task(self):
        r = self.orch("verify-waive", self.state, "task_none", "--user-said", "skip it")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class TestReportAndStats(VerifyBase):
    def test_the_report_says_who_verified_each_task_that_changed_code(self):
        a, _ = self.build()
        self.verify(a)
        b, _ = self.build("src/other.py", "b = 1\n")
        c, _ = self.build("src/third.py", "c = 1\n")
        self.orch("verify-waive", self.state, c, "--user-said", "bỏ kiểm việc này")
        out = self.orch("report", self.state).stdout
        self.assertIn("Verified (3 Task(s) changed code)", out)
        self.assertRegex(out, r"- %s .*verified by claude-2 \(claude, sonnet\)" % a)
        self.assertRegex(out, r"- %s .*NOT verified" % b)
        self.assertRegex(out, r"- %s .*not verified, the user said: \"bỏ kiểm việc này\"" % c)

    def test_request_stats_counts_the_verify_work(self):
        a, _ = self.build()
        self.verify(a)
        self.build("src/other.py", "b = 1\n")
        v = json.loads(self.orch("request-stats", self.state).stdout)["verify"]
        self.assertEqual((v["changedCode"], v["verified"], v["waived"], v["notVerified"]), (2, 1, 0, 1))
        self.assertEqual(v["verifiedByAgent"], {"claude": 1})
        self.assertEqual((v["verifyTasks"], v["verifyTasksFailed"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
