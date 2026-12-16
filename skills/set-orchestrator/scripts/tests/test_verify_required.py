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
from test_dispatch_context_guards import OLD, seed_entry
from test_prose_checks import ProseBase, orch_state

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


def next_lines(result, script="settle.sh"):
    return [l for l in result.stderr.splitlines() if l.startswith(script + ": NEXT ")]


class TestSettlePrintsTheNextStep(VerifyBase):
    def fail_gate(self, *extra):
        """Dispatch one Task and settle it with no checklist item marked. Returns (task id, settle result)."""
        task = self.ok(self.to("term_w1", *extra))["taskId"]
        self.set_fields(task, started=OLD)
        return task, self.settle_task(task)

    def test_a_failed_gate_prints_the_one_retry_and_the_printed_flags_dispatch(self):
        task, s = self.fail_gate()
        self.assertEqual(s.returncode, 2, s.stdout + s.stderr)
        (line,) = next_lines(s)
        for want in ("--attempt 2 --retry-of " + task, '--title "fix app (retry)"', '--ownership "src/app.py"',
                     "Previous attempt failed", "not the worker's"):
            self.assertIn(want, line)
        retry = self.to("term_w1", "--title", "fix app (retry)", "--attempt", "2", "--retry-of", task)
        self.assertEqual(retry.returncode, 0, retry.stderr)

    def test_a_failed_retry_says_that_the_task_stops(self):
        task, _ = self.fail_gate()
        retry = self.ok(self.to("term_w1", "--title", "fix app (retry)", "--attempt", "2", "--retry-of", task))["taskId"]
        self.set_fields(retry, started=OLD)
        (line,) = next_lines(self.settle_task(retry))
        self.assertIn("second failure of " + task, line)
        self.assertIn("the Task stops", line)
        self.assertNotIn("--attempt 2", line)

    def test_open_items_print_the_rerun_and_no_retry(self):
        task = self.ok(self.to("term_w1"))["taskId"]
        self.set_fields(task, started=OLD)
        self.mark_all(task)
        wj(self.entry(task)["report"], {"summary": "Done.", "steps": [], "notDone": ["the export"], "questions": []})
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 2, s.stdout + s.stderr)
        (line,) = next_lines(s)
        for want in ("--accept-partial", "--follow-up", "--task " + task, "tell the user"):
            self.assertIn(want, line)
        self.assertNotIn("--retry-of", line)

    def test_the_last_settle_of_a_request_prints_its_close_command(self):
        task, s = self.build()
        self.request_for(task)
        self.assertNotIn("request-close", s.stderr)
        _, s = self.verify(task)
        line = next(l for l in next_lines(s) if "request-close" in l)
        self.assertIn("request-close %s r1 --done" % self.state, line)
        self.assertEqual(self.close().returncode, 0)

    def test_a_settled_plan_task_does_not_print_the_close_command(self):
        self.request_for()
        task = self.ok(self.to("term_w4", "--title", "plan-the-app", "--ownership", "plans/app/",
                               "--request", "r1"))["taskId"]
        self.set_fields(task, started=OLD)
        self.mark_all(task)
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertNotIn("request-close", s.stderr)

    def test_a_finding_of_a_verify_task_prints_the_retry_of_the_checked_task(self):
        task, _ = self.build()
        v = self.ok(self.to("term_w2", "--title", "verify-fix-app", "--deps", json.dumps([task])))["taskId"]
        self.set_fields(v, started=OLD)
        self.mark_all(v)
        wj(self.entry(v)["report"], {"summary": "Checked.", "steps": [], "notDone": ["the button saves nothing"],
                                     "questions": []})
        s = self.settle_task(v)
        self.assertEqual(s.returncode, 2, s.stdout + s.stderr)
        (line,) = next_lines(s)
        for want in ("--attempt 2 --retry-of " + task, '--ownership "src/app.py"', "Previous attempt missed",
                     "Do not settle a finding with --accept-partial"):
            self.assertIn(want, line)
        self.assertNotIn("--follow-up", line)
        self.assertNotIn("verified_by", self.entry(task))

    def test_a_finding_against_a_retry_says_that_the_task_stops(self):
        first = {"task_id": "t1", "status": "verify_failed", "task_title": "fix app", "ownership": "src/app.py"}
        retry = dict(first, task_id="t2", status="settled", changes_code=True, retry_of="t1")
        check = {"task_id": "t3", "status": "verify_failed", "task_title": "verify-fix-app", "deps": ["t2"]}
        (line,) = orch_state.settle_next_lines({"dispatches": [first, retry, check]}, "s.json", "t3", open_only=True)
        self.assertIn("t2 is already a retry, so it stops", line)
        self.assertNotIn("--attempt 2", line)

    def test_a_request_with_a_task_that_still_needs_a_verify_gets_no_close_command(self):
        task, _ = self.build()
        self.request_for(task)
        s = self.settle_task(task)
        self.assertTrue(next_lines(s))  # the verify Task is the next step
        self.assertNotIn("request-close", s.stderr)

    def test_no_open_task_after_a_code_change_prints_the_regression_task(self):
        task, s = self.build()
        self.assertNotIn("verify-regression", s.stderr)  # its verify Task comes first
        _, s = self.verify(task)
        line = next(l for l in next_lines(s) if "verify-regression-" in l)
        self.assertIn("claude-2", line)
        self.assertIn("--no-request", line)

    def test_the_regression_task_is_not_asked_for_twice_or_for_a_plan(self):
        _, s = self.build("plans/note.md", "a plan\n")
        self.assertEqual(next_lines(s), [])
        code = {"task_id": "t1", "status": "settled", "changes_code": True, "verified_by": {"task": "t2"},
                "task_title": "fix app"}
        check = {"task_id": "t2", "status": "settled", "task_title": "verify-fix-app", "deps": ["t1"]}
        regress = {"task_id": "t3", "status": "settled", "task_title": "verify-regression-run-1"}
        lines = orch_state.settle_next_lines({"dispatches": [code, check]}, "s.json", "t2")
        self.assertTrue([l for l in lines if "verify-regression-" in l], lines)
        for last in ("t2", "t3"):
            self.assertEqual(orch_state.settle_next_lines({"dispatches": [code, check, regress]}, "s.json", last), [])
        running = dict(code, task_id="t4", status="active")
        self.assertEqual(orch_state.settle_next_lines({"dispatches": [code, check, running]}, "s.json", "t2"), [])

    def test_a_claude_worker_at_the_context_cap_prints_fresh_worker(self):
        with open(os.path.join(SCRIPTS, "dispatch.sh"), encoding="utf-8") as f:
            self.assertIn("\nHARD_CTX=%d " % orch_state.CONTEXT_TASK_CAP, f.read())  # one number in both scripts
        self.seed(*[seed_entry("old_%d" % i, "term_w1", "settled") for i in range(orch_state.CONTEXT_TASK_CAP - 2)])
        _, s = self.build("plans/a.md", "a\n")
        self.assertNotIn("fresh-worker.sh", s.stderr)
        _, s = self.build("plans/b.md", "b\n")
        (line,) = next_lines(s)
        self.assertIn("fresh-worker.sh --terminal term_w1 --state " + self.state, line)
        self.assertIn("claude-1", line)

    def test_a_codex_worker_has_no_context_cap(self):
        st = {"roster": [{"handle": "term_w4", "agent": "codex"}],
              "dispatches": [seed_entry("t%d" % i, "term_w4", "settled") for i in range(9)]}
        self.assertEqual(orch_state.settle_next_lines(st, "s.json", "t8"), [])


class TestDispatchPrintsTheNextStep(VerifyBase):
    def test_a_sent_task_prints_the_background_wait_and_its_settle_line(self):
        r = self.to("term_w1")
        out = self.ok(r)  # stdout still ends with the one JSON object
        (line,) = next_lines(r, "dispatch.sh")
        for want in ("orchestration check --wait", "run_in_background", "--terminal term_self",
                     "settle.sh --from term_self --task " + out["taskId"], out["dispatchId"]):
            self.assertIn(want, line)

    def test_a_dry_run_and_a_refused_task_print_no_wait(self):
        self.assertEqual(next_lines(self.to("term_w1", "--dry-run"), "dispatch.sh"), [])
        self.assertEqual(next_lines(self.to("term_w2"), "dispatch.sh"), [])  # the evaluator takes no build Task

    def test_a_full_context_prints_fresh_worker_as_the_next_step(self):
        self.seed(*[seed_entry("old_%d" % i, "term_w1", "settled") for i in range(orch_state.CONTEXT_TASK_CAP)])
        r = self.to("term_w1")
        self.assertEqual(r.returncode, 8, r.stderr)
        (line,) = next_lines(r, "dispatch.sh")
        self.assertIn("fresh-worker.sh --terminal term_w1 --state " + self.state, line)


if __name__ == "__main__":
    unittest.main()
