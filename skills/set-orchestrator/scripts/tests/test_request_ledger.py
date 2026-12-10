"""Tests for the request and question ledger: what the user asked for must survive to the report.

Covers orch_state.py requests[]/questions[], the --request guard and brief lines of dispatch.sh,
--not-done / --question of write-report.py and orca-done.sh, the worker's open items in settle.sh,
and both hooks. Orca is replaced by the fake CLI of the gate tests.

Run:  python3 -m unittest discover -s scripts/tests
"""
import json
import os
import shutil
import tempfile
import unittest

import test_checklist_gate as base
from test_checklist_gate import PY, SCRIPTS, rd, rj, sh, wj

ST = os.path.join(SCRIPTS, "orch_state.py")
ASK = os.path.join(SCRIPTS, "orchestrator-ask-hook.sh")
RESUME = os.path.join(SCRIPTS, "orchestrator-resume-hook.sh")


class LedgerBase(base.DispatchBase):
    """A state file that already has the ledger keys, plus request helpers."""

    def setUp(self):
        super().setUp()
        self.write_spec(3)
        st = rj(self.state)
        st["requests"] = []
        st["questions"] = []
        wj(self.state, st)

    def orch(self, *args):
        return sh([PY, ST, *args], self.repo, self.env)

    def add(self, text="change the save button", image=False):
        r = self.orch("request-add", self.state, "--text", text, *(("--image",) if image else ()))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["id"]

    def restate(self, rid, text="Billing tab, Save button, saves the form", screen=None, no_screen=None):
        args = ["request-restate", self.state, rid, "--text", text]
        if screen:
            args += ["--screen", screen]
        if no_screen:
            args += ["--no-screen", no_screen]
        return self.orch(*args)

    def requests(self):
        return rj(self.state)["requests"]

    def task_entry(self, task):
        for d in rj(self.state)["dispatches"]:
            if d.get("task_id") == task:
                return d
        return None

    def set_fields(self, task, **fields):
        st = rj(self.state)
        for d in st["dispatches"]:
            if d.get("task_id") == task:
                d.update(fields)
        wj(self.state, st)

    def done_t(self, task, *extra):
        e = self.task_entry(task)
        return sh(["bash", os.path.join(SCRIPTS, "orca-done.sh"), "--from", "term_w1", "--task", task,
                   "--dispatch", e["dispatch_id"], "--checklist", e["checklist"], "--report", e["report"],
                   "--cwd", self.repo, "--dry-run", "--orca", self.orca, *extra], self.repo, self.env)

    def settle_t(self, task, *extra):
        return sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", task,
                   "--orca", self.orca, "--no-report", *extra], self.repo, self.env)

    def mark_all_items(self, entry):
        for i in ("1", "2", "3"):
            r = sh([PY, os.path.join(SCRIPTS, "mark-item.py"), "--checklist", entry["checklist"], "--id", i,
                    "--evidence", "src/app.py:1"], self.repo)
            self.assertEqual(r.returncode, 0, r.stderr)


class TestLedgerCommands(LedgerBase):
    def test_add_restate_and_list(self):
        rid = self.add("please fix the save button")
        self.assertEqual(rid, "r1")
        r = self.requests()[0]
        self.assertEqual((r["status"], r["image"], r["restated"], r["tasks"]), ("open", False, None, []))
        self.assertEqual(self.restate(rid).returncode, 0)
        self.assertEqual(self.requests()[0]["restated"], "Billing tab, Save button, saves the form")
        out = self.orch("request-list", self.state, "--open").stdout
        self.assertIn("r1\topen", out)
        self.assertIn("Billing tab, Save button", out)

    def test_restate_of_an_image_request_needs_a_screen(self):
        rid = self.add("make this button bigger [Image #1]", image=True)
        r = self.restate(rid)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("--screen", r.stderr)
        self.assertIsNone(self.requests()[0]["restated"])
        self.assertEqual(self.restate(rid, screen="Billing / Save").returncode, 0)
        self.assertEqual(self.requests()[0]["screen"], "Billing / Save")

    def test_no_screen_is_the_other_way_out(self):
        rid = self.add("look at this log [Image #2]", image=True)
        self.assertEqual(self.restate(rid, no_screen="the image is a stack trace, not a screen").returncode, 0)
        self.assertEqual(self.requests()[0]["no_screen"], "the image is a stack trace, not a screen")

    def test_restate_of_an_unknown_request_is_refused(self):
        r = self.restate("r9")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no request r9", r.stderr)

    def test_close_done_needs_every_task_settled(self):
        rid = self.add()
        self.assertEqual(self.restate(rid).returncode, 0)
        self.assertEqual(self.dispatch("--request", rid).returncode, 0)
        self.assertEqual(self.requests()[0]["tasks"], ["task_fake01"])
        r = self.orch("request-close", self.state, rid, "--done", "it works")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("not settled", r.stderr)
        self.assertEqual(self.requests()[0]["status"], "open")
        self.mark_all_items(self.entry())
        self.assertEqual(self.settle().returncode, 0)
        r = self.orch("request-close", self.state, rid, "--done", "commit abc, screen checked")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.requests()[0]["status"], self.requests()[0]["note"]),
                         ("done", "commit abc, screen checked"))

    def test_close_done_is_refused_while_not_done_items_are_unresolved(self):
        rid = self.add()
        self.assertEqual(self.restate(rid).returncode, 0)
        self.assertEqual(self.dispatch("--request", rid).returncode, 0)
        st = rj(self.state)
        st["dispatches"][0].update({"status": "settled", "verify": {"ok": True, "not_done": ["the second tab"]}})
        wj(self.state, st)
        r = self.orch("request-close", self.state, rid, "--done", "done")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("not done or open", r.stderr)
        # an accepted partial resolves it
        st["dispatches"][0]["verify"]["partial_accepted"] = "the user knows the second tab follows"
        wj(self.state, st)
        self.assertEqual(self.orch("request-close", self.state, rid, "--done", "d").returncode, 0)

    def test_a_follow_up_resolves_the_items_only_once_it_is_settled(self):
        rid = self.add()
        self.assertEqual(self.restate(rid).returncode, 0)
        self.assertEqual(self.dispatch("--request", rid).returncode, 0)
        st = rj(self.state)
        st["dispatches"][0].update({"status": "settled",
                                    "verify": {"ok": True, "not_done": ["the second tab"], "follow_up": "task_f2"}})
        st["dispatches"].append({"task_id": "task_f2", "status": "active"})
        wj(self.state, st)
        r = self.orch("request-close", self.state, rid, "--done", "d")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("task_f2", r.stderr)
        st["dispatches"][1]["status"] = "settled"
        wj(self.state, st)
        self.assertEqual(self.orch("request-close", self.state, rid, "--done", "d").returncode, 0)

    def test_a_task_without_an_entry_blocks_instead_of_crashing(self):
        rid = self.add()
        self.orch("request-link", self.state, "task_ghost", rid)
        r = self.orch("request-close", self.state, rid, "--done", "it works")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("no entry in dispatches[]", r.stderr)

    def test_an_unsettled_retry_still_blocks_the_request(self):
        rid = self.add()
        self.assertEqual(self.restate(rid).returncode, 0)
        self.assertEqual(self.dispatch("--request", rid).returncode, 0)
        st = rj(self.state)
        st["dispatches"][0]["status"] = "verify_failed"
        st["dispatches"].append({"task_id": "task_r2", "status": "active", "retry_of": "task_fake01"})
        wj(self.state, st)  # the retry is not linked to the request
        r = self.orch("request-close", self.state, rid, "--done", "d")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("task_r2 is active", r.stderr)

    def test_a_retried_task_does_not_block_the_request(self):
        rid = self.add()
        self.assertEqual(self.restate(rid).returncode, 0)
        self.assertEqual(self.dispatch("--request", rid).returncode, 0)
        st = rj(self.state)
        st["dispatches"][0]["status"] = "verify_failed"
        st["dispatches"].append({"task_id": "task_r2", "status": "settled", "retry_of": "task_fake01"})
        st["requests"][0]["tasks"].append("task_r2")
        wj(self.state, st)
        self.assertEqual(self.orch("request-close", self.state, rid, "--done", "the retry passed").returncode, 0)

    def test_partial_and_no_work_need_a_text_and_close_without_a_task(self):
        rid = self.add()
        r = self.orch("request-close", self.state, rid, "--partial", "")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.orch("request-close", self.state, rid, "--partial",
                                   "only the first tab, I told the user").returncode, 0)
        self.assertEqual(self.requests()[0]["status"], "partial")
        rid2 = self.add("and what about the logo")
        self.assertEqual(self.orch("request-close", self.state, rid2, "--no-work", "it is a question, answered"
                                   ).returncode, 0)
        self.assertEqual(self.requests()[1]["status"], "no_work")

    def test_questions_are_added_once_closed_and_listed(self):
        self.assertEqual(self.orch("question-add", self.state, "--text", "Which tab did you mean?").returncode, 0)
        self.assertEqual(self.orch("question-add", self.state, "--text", "Which tab did you mean?").returncode, 0)
        self.assertEqual(len(rj(self.state)["questions"]), 1)
        self.assertIn("q1\topen", self.orch("question-list", self.state).stdout)
        r = self.orch("question-close", self.state, "q1", "--answer", "the Billing tab")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rj(self.state)["questions"][0]["status"], "answered")
        self.assertEqual(self.orch("question-close", self.state, "q9", "--answer", "x").returncode, 2)

    def test_ledger_prints_open_items_and_the_closing_commands(self):
        rid = self.add("fix the save button on billing")
        self.orch("question-add", self.state, "--text", "Which tab?")
        out = self.orch("ledger", self.state).stdout
        self.assertIn("NOT RESTATED", out)
        self.assertIn("request-close", out)
        self.assertIn("question-close", out)
        self.assertIn("--withdrawn", out)
        self.assertIn("Tasks: none", out)
        self.orch("request-close", self.state, rid, "--no-work", "nothing to do")
        self.assertNotIn("request-close", self.orch("ledger", self.state).stdout)


class TestDispatchRequestGuard(LedgerBase):
    def brief(self):
        d = os.path.join(os.path.dirname(self.state), "briefs")
        return rd(os.path.join(d, sorted(os.listdir(d))[0]))

    def test_the_flag_is_required_while_the_key_exists(self):
        r = self.dispatch()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("--request", r.stderr)
        self.assertIn("request-add", r.stderr)  # no ask hook, no requests: add it by hand
        self.assertFalse(os.path.exists(self.log))

    def test_no_request_with_a_reason_goes_through(self):
        r = self.dispatch("--no-request", "my own regression Task")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["no_request"], "my own regression Task")
        self.assertNotIn("Request r", self.brief())
        self.assertEqual(self.dispatch("--no-request", "", "--task", "task_x").returncode, 2)

    def test_old_runs_without_the_key_need_no_flag(self):
        st = rj(self.state)
        del st["requests"]
        wj(self.state, st)
        self.assertEqual(self.dispatch().returncode, 0)

    def test_unknown_and_closed_ids_are_refused(self):
        r = self.dispatch("--request", "r9")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("no request r9", r.stderr)
        rid = self.add()
        self.orch("request-close", self.state, rid, "--no-work", "nothing to do")
        r = self.dispatch("--request", rid)
        self.assertEqual(r.returncode, 2)
        self.assertIn("is closed", r.stderr)
        self.assertFalse(os.path.exists(self.log))

    def test_a_request_without_a_restatement_is_refused(self):
        rid = self.add("fix the button [Image #1]", image=True)
        r = self.dispatch("--request", rid)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("request-restate", r.stderr)
        self.assertIn("--screen", r.stderr)
        self.assertIn("same turn", r.stderr)
        self.assertFalse(os.path.exists(self.log))

    def test_brief_and_entry_carry_the_request_and_the_screen(self):
        rid = self.add("make the save button save [Image #1]", image=True)
        self.assertEqual(self.restate(rid, screen="Billing / Save").returncode, 0)
        r = self.dispatch("--request", rid)
        self.assertEqual(r.returncode, 0, r.stderr)
        b = self.brief()
        self.assertIn("Request r1: Billing tab, Save button, saves the form", b)
        self.assertIn("Screen: Billing / Save - the user's screenshot shows this screen.", b)
        self.assertNotIn("On that screen:", b)
        e = self.entry()
        self.assertEqual((e["request"], e["screen"]), (["r1"], "Billing / Save"))
        self.assertEqual(self.requests()[0]["tasks"], ["task_fake01"])

    def test_two_requests_give_two_lines_and_one_link_each(self):
        a, b = self.add("first thing"), self.add("second thing")
        self.assertEqual(self.restate(a, text="first sentence").returncode, 0)
        self.assertEqual(self.restate(b, text="second sentence").returncode, 0)
        self.assertEqual(self.dispatch("--request", f"{a}, {b}").returncode, 0)
        brief = self.brief()
        self.assertIn("Request r1: first sentence", brief)
        self.assertIn("Request r2: second sentence", brief)
        self.assertEqual(self.entry()["request"], ["r1", "r2"])
        for r in self.requests():
            self.assertEqual(r["tasks"], ["task_fake01"])

    def test_a_verify_task_is_told_to_open_the_screen(self):
        rid = self.add("fix it [Image #1]", image=True)
        self.assertEqual(self.restate(rid, screen="Billing / Save").returncode, 0)
        r = self.dispatch("--request", rid, "--title", "verify-save button")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("On that screen: open it in the running application", self.brief())

    def test_d4_a_resend_reuses_the_request_of_the_entry(self):
        rid = self.add("make the save button save [Image #1]", image=True)
        self.assertEqual(self.restate(rid, screen="Billing / Save").returncode, 0)
        self.assertEqual(self.dispatch("--request", rid).returncode, 0)
        r = self.dispatch("--task", "task_fake01", "--resend")  # no flag: the entry's request is reused
        self.assertEqual(r.returncode, 0, r.stderr)
        b = self.brief()
        self.assertIn("Request r1: Billing tab, Save button, saves the form", b)
        self.assertIn("Screen: Billing / Save", b)
        self.assertEqual(self.entry()["request"], ["r1"])
        self.assertEqual(self.requests()[0]["tasks"], ["task_fake01"])
        r = self.dispatch("--task", "task_fake01", "--resend", "--no-request", "same Task again")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("r1", r.stderr)
        self.assertEqual(self.dispatch("--task", "task_fake01", "--resend", "--request", rid).returncode, 0)

    def test_d5_a_flag_like_or_empty_request_id_is_refused(self):
        self.add("fix the save button")
        r = self.dispatch("--request", "--x")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("--x", r.stderr)
        self.assertFalse(os.path.exists(self.log))
        r = self.dispatch("--request", "  ")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertFalse(os.path.exists(self.log))

    def test_d5_ids_split_on_commas_and_any_whitespace(self):
        a, b = self.add("first thing here"), self.add("second thing here")
        self.assertEqual(self.restate(a, text="first sentence").returncode, 0)
        self.assertEqual(self.restate(b, text="second sentence").returncode, 0)
        r = self.dispatch("--request", f"{a}\n{b} ,")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["request"], ["r1", "r2"])
        self.assertIn("Request r2: second sentence", self.brief())


class TestWorkerOpenItems(LedgerBase):
    def report(self):
        return rj(self.entry()["report"])

    def done(self, *extra):
        e = self.entry()
        return sh(["bash", os.path.join(SCRIPTS, "orca-done.sh"), "--from", "term_w1", "--task", "task_fake01",
                   "--dispatch", "ctx_fake01", "--checklist", e["checklist"], "--report", e["report"],
                   "--cwd", self.repo, "--dry-run", "--orca", self.orca, *extra], self.repo, self.env)

    def settle(self, *extra):
        return sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", "task_fake01",
                   "--orca", self.orca, "--no-report", "--rename-back", *extra], self.repo, self.env)

    def start(self):
        self.assertEqual(self.dispatch("--no-request", "test Task").returncode, 0)
        self.mark_all_items(self.entry())
        r = sh([PY, os.path.join(SCRIPTS, "write-report.py"), "--task", "task_fake01", "--report",
                self.entry()["report"], "--summary", "did the work"], self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_write_report_merges_without_duplicates(self):
        path = os.path.join(self.repo, "report.json")
        wr = [PY, os.path.join(SCRIPTS, "write-report.py"), "--task", "t1", "--report", path]
        self.assertEqual(sh(wr + ["--not-done", "the second tab", "--question", "which column?"],
                            self.repo).returncode, 0)
        self.assertEqual(sh(wr + ["--not-done", "the second tab", "--not-done", "the export"], self.repo).returncode, 0)
        d = rj(path)
        self.assertEqual(d["notDone"], ["the second tab", "the export"])
        self.assertEqual(d["questions"], ["which column?"])

    def test_orca_done_records_them_and_still_passes_its_gate(self):
        self.start()
        r = self.done("--not-done", "the second tab is untouched", "--question", "which column counts?")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.report()["notDone"], ["the second tab is untouched"])
        self.assertEqual(self.report()["questions"], ["which column counts?"])

    def test_settle_fails_on_open_items_and_records_them(self):
        self.start()
        self.assertEqual(self.done("--not-done", "the second tab is untouched").returncode, 0)
        s = self.settle()
        self.assertEqual(s.returncode, 2, s.stdout)
        self.assertIn("not done or open", s.stdout)
        e = self.entry()
        self.assertEqual(e["status"], "verify_failed")
        self.assertEqual(e["verify"]["not_done"], ["the second tab is untouched"])

    def test_accept_partial_settles_it_and_is_recorded(self):
        self.start()
        self.assertEqual(self.done("--question", "which column counts?").returncode, 0)
        s = self.settle("--accept-partial", "I told the user the column stays open")
        self.assertEqual(s.returncode, 0, s.stdout)
        e = self.entry()
        self.assertEqual(e["status"], "settled")
        self.assertEqual(e["verify"]["worker_questions"], ["which column counts?"])
        self.assertEqual(e["verify"]["partial_accepted"], "I told the user the column stays open")

    def test_follow_up_must_be_another_dispatch_of_this_state(self):
        self.start()
        self.assertEqual(self.done("--not-done", "the export").returncode, 0)
        s = self.settle("--follow-up", "task_nope")
        self.assertEqual(s.returncode, 2, s.stdout)
        self.assertIn("no Task task_nope", s.stderr)
        self.assertEqual(self.settle("--follow-up", "task_fake01").returncode, 2)
        st = rj(self.state)
        st["dispatches"].append({"task_id": "task_f2", "status": "dispatched", "started": "2099-01-01T00:00:00+0700"})
        wj(self.state, st)
        s = self.settle("--follow-up", "task_f2")
        self.assertEqual(s.returncode, 0, s.stdout)
        self.assertEqual(self.entry()["verify"]["follow_up"], "task_f2")

    def test_a_clean_report_settles_as_before(self):
        self.start()
        self.assertEqual(self.done().returncode, 0)
        self.assertEqual(self.settle().returncode, 0)
        e = self.entry()
        self.assertEqual((e["status"], e["verify"]["not_done"]), ("settled", []))


class TestFollowUpAndOpenItems(LedgerBase):
    """The follow-up gate (defect 1) and the worker's last word (defect 2)."""

    def start(self, task="task_fake01", *extra):
        self.assertEqual(self.dispatch("--no-request", "test Task", *extra).returncode, 0)
        self.mark_all_items(self.task_entry(task))

    def test_d1_follow_up_must_be_a_later_live_task_of_this_run(self):
        self.start()
        self.assertEqual(self.done_t("task_fake01", "--not-done", "the export").returncode, 0)
        self.assertEqual(self.settle_t("task_fake01").returncode, 2)
        st = rj(self.state)
        st["dispatches"] += [{"task_id": "task_old", "status": "settled", "started": "2020-01-01T00:00:00+0700"},
                             {"task_id": "task_bad", "status": "verify_failed", "started": "2099-01-01T00:00:00+0700"},
                             {"task_id": "task_gone", "status": "abandoned", "started": "2099-01-01T00:00:00+0700"},
                             {"task_id": "task_ok", "status": "dispatched", "started": "2099-01-01T00:00:00+0700"}]
        wj(self.state, st)
        r = self.settle_t("task_fake01", "--follow-up", "task_old")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("before this Task", r.stderr)
        for task, word in (("task_bad", "verify_failed"), ("task_gone", "abandoned")):
            r = self.settle_t("task_fake01", "--follow-up", task)
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertIn(word, r.stderr)
            self.assertIn("--accept-partial", r.stderr)
        r = self.settle_t("task_fake01", "--follow-up", "task_ok")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.task_entry("task_fake01")["verify"]["follow_up"], "task_ok")

    def test_d2_the_last_orca_done_call_is_the_whole_statement(self):
        self.start()
        self.assertEqual(self.done_t("task_fake01", "--not-done", "the second tab",
                                     "--question", "which column?").returncode, 0)
        rep = rj(self.task_entry("task_fake01")["report"])
        self.assertEqual((rep["notDone"], rep["questions"]), (["the second tab"], ["which column?"]))
        self.assertEqual(self.done_t("task_fake01").returncode, 0)  # the part is done now, nothing is open
        rep = rj(self.task_entry("task_fake01")["report"])
        self.assertEqual((rep["notDone"], rep["questions"]), ([], []))
        self.assertEqual(self.settle_t("task_fake01").returncode, 0)
        self.assertEqual(self.task_entry("task_fake01")["status"], "settled")

    def test_d2_write_report_still_appends_on_its_own(self):
        path = os.path.join(self.repo, "report.json")
        wr = [PY, os.path.join(SCRIPTS, "write-report.py"), "--task", "t1", "--report", path]
        self.assertEqual(sh(wr + ["--not-done", "the second tab"], self.repo).returncode, 0)
        self.assertEqual(sh(wr + ["--not-done", "the export"], self.repo).returncode, 0)
        self.assertEqual(rj(path)["notDone"], ["the second tab", "the export"])


class TestRequestCloseRules(LedgerBase):
    """request-close: what blocks it, what does not, and closing a closed request (defects 3, 8 to 11)."""

    def state_with(self, dispatches, tasks=("task_a",), text="fix the save button"):
        rid = self.add(text)
        st = rj(self.state)
        st["dispatches"] = list(dispatches)
        st["requests"][0]["tasks"] = list(tasks)
        wj(self.state, st)
        return rid

    def close(self, rid, *args):
        return self.orch("request-close", self.state, rid, *args)

    def test_d3_a_retried_task_that_is_still_active_blocks_done(self):
        rid = self.state_with([{"task_id": "task_a", "status": "active"},
                               {"task_id": "task_b", "status": "settled", "retry_of": "task_a"}])
        r = self.close(rid, "--done", "the retry passed")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("task_a is active", r.stderr)
        self.assertEqual(self.requests()[0]["status"], "open")

    def test_d8_request_close_writes_all_ids_or_none(self):
        a = self.state_with([{"task_id": "task_a", "status": "settled"},
                             {"task_id": "task_b", "status": "active"}], tasks=["task_a"])
        b = self.add("rename the export menu")
        self.orch("request-link", self.state, "task_b", b)
        r = self.close(a, b, "--done", "both shipped in abc123")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual([x["status"] for x in self.requests()], ["open", "open"])
        r = self.orch("request-close", self.state, a, "r9", "--no-work", "duplicate")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(self.requests()[0]["status"], "open")

    def test_d8_question_close_writes_all_ids_or_none(self):
        self.orch("question-add", self.state, "--text", "Which tab did you mean?")
        r = self.orch("question-close", self.state, "q1", "q9", "--answer", "the Billing tab")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(rj(self.state)["questions"][0]["status"], "open")

    def test_d9_a_failed_follow_up_whose_retry_settled_is_resolved(self):
        rid = self.state_with([
            {"task_id": "task_a", "status": "settled",
             "verify": {"ok": True, "not_done": ["the XLSX export"], "follow_up": "task_f"}},
            {"task_id": "task_f", "status": "verify_failed"},
            {"task_id": "task_f2", "status": "settled", "retry_of": "task_f"}])
        r = self.close(rid, "--done", "the retry of the follow-up shipped it")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.requests()[0]["status"], "done")

    def test_d10_abandoned_tasks_do_not_block_a_request_with_settled_work(self):
        rid = self.state_with([{"task_id": "task_a", "status": "abandoned"},
                               {"task_id": "task_c", "status": "dispatch_failed"},
                               {"task_id": "task_b", "status": "settled"}],
                              tasks=["task_a", "task_c", "task_b"])
        r = self.close(rid, "--done", "b shipped in abc123")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_d10_done_without_a_settled_task_needs_evidence(self):
        rid = self.state_with([{"task_id": "task_a", "status": "abandoned"}])
        r = self.close(rid, "--done", "fixed by hand")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("--partial", r.stderr)
        self.assertIn("--no-work", r.stderr)
        r = self.close(rid, "--done", "fixed by hand", "--evidence", "commit abc123, screen checked")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.requests()[0]["evidence"], "commit abc123, screen checked")

    def test_d10_partial_and_no_work_are_refused_while_a_task_runs(self):
        rid = self.state_with([{"task_id": "task_a", "status": "active"}])
        for mode in ("--partial", "--no-work"):
            r = self.close(rid, mode, "told the user")
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertIn("task_a is active", r.stderr)
        self.assertEqual(self.requests()[0]["status"], "open")

    def test_d11_a_closed_request_is_reopened_before_it_is_closed_again(self):
        rid = self.add("fix the save button")
        self.assertEqual(self.close(rid, "--no-work", "it is a question, answered").returncode, 0)
        r = self.close(rid, "--partial", "oops")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("request-reopen", r.stderr)
        self.assertEqual(self.requests()[0]["note"], "it is a question, answered")
        r = self.orch("request-reopen", self.state, rid, "--reason", "the user asked again")
        self.assertEqual(r.returncode, 0, r.stderr)
        req = self.requests()[0]
        self.assertEqual((req["status"], req["note"]), ("open", None))
        self.assertEqual(req["history"][0]["note"], "it is a question, answered")
        self.assertEqual(req["history"][0]["reason"], "the user asked again")
        self.assertEqual(self.close(rid, "--partial", "half of it, told the user").returncode, 0)


class TestLedgerCliArguments(LedgerBase):
    """Texts that start with -- and blank screens (defects 6 and 7)."""

    def test_d6_a_text_that_starts_with_two_dashes_is_stored(self):
        r = self.orch("request-add", self.state, "--text", "--force must go from the deploy script")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.requests()[0]["text"], "--force must go from the deploy script")
        r = self.orch("request-restate", self.state, "r1", "--text", "--force flag: remove it from deploy.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.requests()[0]["restated"], "--force flag: remove it from deploy.sh")
        r = self.orch("request-close", self.state, "r1", "--no-work", "--force was already gone")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.requests()[0]["note"], "--force was already gone")

    def test_d7_a_blank_screen_does_not_satisfy_an_image_request(self):
        rid = self.add("make this bigger [Image #1]", image=True)
        r = self.restate(rid, screen=" ")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("--screen", r.stderr)
        self.assertIsNone(self.requests()[0]["restated"])
        r = self.restate(rid, no_screen="  ")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIsNone(self.requests()[0]["screen"])
        self.assertEqual(self.restate(rid, screen="Billing / Save").returncode, 0)


class TestHooks(unittest.TestCase):
    """The hooks must write only under CLAUDE_CONFIG_DIR, and stay silent without a state file."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-ledger-hook-")
        self.cfg = os.path.join(self.tmp, "cfg")
        os.makedirs(os.path.join(self.cfg, "orchestrator"))
        self.state = os.path.join(self.cfg, "orchestrator", "term_self.json")
        self.env = {"CLAUDE_CONFIG_DIR": self.cfg, "ORCA_TERMINAL_HANDLE": "term_self",
                    "ORCA_AGENT_SESSION_ID": ""}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_state(self, **kw):
        data = {"run_id": "run_42", "self_handle": "term_self", "pane_path": "/work/pane", "dispatches": [],
                "requests": [], "questions": []}
        data.update(kw)
        wj(self.state, data)

    def prompt(self, text):
        r = sh(["bash", ASK], self.tmp, self.env,
               inp=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": text}))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def stop(self, message):
        r = sh(["bash", ASK], self.tmp, self.env,
               inp=json.dumps({"hook_event_name": "Stop", "last_assistant_message": message}))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_a_prompt_becomes_an_open_request(self):
        self.write_state()
        self.prompt("please fix the save button on the billing tab")
        reqs = rj(self.state)["requests"]
        self.assertEqual(len(reqs), 1)
        self.assertEqual((reqs[0]["id"], reqs[0]["status"], reqs[0]["image"]), ("r1", "open", False))
        self.assertIn("save button", reqs[0]["text"])

    def test_the_request_holds_the_users_own_words_without_their_quotes(self):
        self.write_state()
        self.prompt("> an old line about kubernetes\nfix the save button on the billing tab")
        text = rj(self.state)["requests"][0]["text"]
        self.assertIn("save button", text)
        self.assertNotIn("kubernetes", text)

    def test_short_prompts_and_slash_commands_add_nothing(self):
        self.write_state()
        for text in ("/set-orchestrator status", "<system>", "ok", "1"):
            self.prompt(text)
        self.assertEqual(rj(self.state)["requests"], [])

    def test_an_image_marker_sets_image(self):
        self.write_state()
        self.prompt("make this button bigger please [Image #1]")
        self.assertTrue(rj(self.state)["requests"][0]["image"])
        self.prompt("compare it with /tmp/shot.png and fix the header")
        self.assertTrue(rj(self.state)["requests"][1]["image"])
        self.prompt("and rename the second column too")
        self.assertFalse(rj(self.state)["requests"][2]["image"])

    def test_the_hook_prints_the_open_requests_and_questions(self):
        self.write_state(questions=[{"id": "q1", "at": "", "text": "Which tab?", "status": "open", "note": None}])
        out = self.prompt("please fix the save button on the billing tab")
        self.assertIn("r1 [open]", out)
        self.assertIn("NOT RESTATED", out)
        self.assertIn("request-close", out)
        self.assertIn('q1 "Which tab?"', out)
        self.assertIn("question-close", out)

    def test_many_open_requests_are_capped_with_a_count(self):
        self.write_state(requests=[{"id": f"r{i}", "at": "", "text": f"thing {i}", "image": False, "restated": None,
                                    "screen": None, "no_screen": None, "status": "open", "note": None, "tasks": []}
                                   for i in range(1, 8)])
        out = self.prompt("and one more change to the header")
        self.assertIn("- and 3 more", out)
        self.assertIn("still open (8)", out)

    def test_a_stop_question_is_recorded_once(self):
        self.write_state()
        self.stop("I checked the code.\n\nWhich tab did you mean, Billing or Orders?")
        qs = rj(self.state)["questions"]
        self.assertEqual(len(qs), 1)
        self.assertEqual((qs[0]["id"], qs[0]["status"]), ("q1", "open"))
        self.assertIn("Which tab did you mean", qs[0]["text"])
        self.stop("I checked the code.\n\nWhich tab did you mean, Billing or Orders?")
        self.assertEqual(len(rj(self.state)["questions"]), 1)

    def test_the_same_question_asked_again_with_its_id_adds_nothing(self):
        self.write_state()
        self.stop("Which tab did you mean, Billing or Orders?")
        self.stop("q1: which of the two tabs should the button live on?")
        self.assertEqual(len(rj(self.state)["questions"]), 1)

    def test_a_message_without_a_question_records_nothing(self):
        self.write_state()
        self.stop("The Task settled and the tests pass.")
        self.assertEqual(rj(self.state)["questions"], [])

    def test_without_a_state_file_the_hook_is_silent_and_writes_nothing(self):
        self.assertEqual(self.prompt("please fix the save button on the billing tab"), "")
        self.assertEqual(self.stop("Which tab did you mean?"), "")
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual(os.listdir(os.path.join(self.cfg, "orchestrator")), [])

    def test_a_state_file_without_the_keys_still_gets_a_request(self):
        wj(self.state, {"run_id": "run_42", "self_handle": "term_self", "dispatches": []})
        self.prompt("please fix the save button on the billing tab")
        self.assertEqual(len(rj(self.state)["requests"]), 1)

    def test_d12_a_question_of_a_continued_turn_is_recorded(self):
        self.write_state()
        r = sh(["bash", ASK], self.tmp, self.env,
               inp=json.dumps({"hook_event_name": "Stop", "stop_hook_active": True,
                               "last_assistant_message": "Done with the migration.\n\n"
                                                         "Should I also delete the legacy table users_old now?"}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")  # it still does not block a continued turn
        qs = rj(self.state)["questions"]
        self.assertEqual(len(qs), 1)
        self.assertIn("users_old", qs[0]["text"])

    def test_d13_every_question_paragraph_is_recorded_up_to_ten(self):
        self.write_state()
        self.stop("\n\n".join(f"Question {i}: should the export include column c{i} by default?"
                              for i in range(1, 6)))
        self.assertEqual(len(rj(self.state)["questions"]), 5)
        self.write_state()
        self.stop("\n\n".join(f"Should the report show row number {i} by default?" for i in range(1, 13)))
        self.assertEqual(len(rj(self.state)["questions"]), 10)

    def test_d14_only_a_leading_id_or_the_same_text_is_a_repeat(self):
        self.write_state()
        self.stop("Which port should the dev server use for the admin app?")
        self.stop("Still waiting on q1. Separately, may I force-push the release branch now?")
        self.assertEqual(len(rj(self.state)["questions"]), 2)
        self.stop("q1: which of the two ports should the admin app use?")
        self.assertEqual(len(rj(self.state)["questions"]), 2)
        self.stop("Should the pricing page show the Q3 discount banner to all users?")
        self.assertEqual(len(rj(self.state)["questions"]), 3)

    def test_d15_the_hook_names_the_request_it_recorded_for_this_prompt(self):
        self.write_state(requests=[{"id": f"r{i}", "at": "", "text": f"thing {i}", "image": False, "restated": None,
                                    "screen": None, "no_screen": None, "status": "open", "note": None, "tasks": []}
                                   for i in range(1, 8)])
        out = self.prompt("add a dark mode toggle to the settings page")
        first = out.splitlines()[0]
        self.assertIn("r8", first)
        self.assertIn("request-restate", first)
        self.assertIn("- r8 [open]", out)
        self.assertIn("- r1 [open]", out)
        self.assertIn("- and 3 more", out)
        r = sh(["bash", RESUME], self.tmp, self.env, inp='{"source":"compact"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- r8 [open]", r.stdout)
        self.assertIn("- r1 [open]", r.stdout)

    def test_d16_a_long_prompt_is_cut_with_a_marker(self):
        self.write_state()
        text = "please change " + " and ".join(f"setting number {i} on the billing tab" for i in range(1, 100))
        self.prompt(text)
        stored = rj(self.state)["requests"][0]["text"]
        self.assertIn(str(len(text)), stored)
        self.assertIn("user-said", stored)
        self.assertIn(os.path.basename(self.state) + "l", stored)
        said = os.path.join(self.cfg, "orchestrator", "user-said", os.path.basename(self.state) + "l")
        self.assertIn(text[:4000], rd(said))

    def test_d17_a_png_in_a_url_or_in_code_is_not_an_image(self):
        self.write_state()
        self.prompt("the docs link https://example.com/guide/logo.png returns 404, fix the link")
        self.prompt("the build fails:\n```\ncp assets/icon.png dist/\n```\nfix the copy step please")
        self.prompt("rename banner.png to hero.png in the assets folder")
        self.assertEqual([r["image"] for r in rj(self.state)["requests"]], [False, False, True])

    def test_d18_closed_entries_are_pruned_to_the_last_hundred(self):
        self.write_state(requests=[{"id": f"r{i}", "at": "", "text": f"thing {i}", "image": False, "restated": None,
                                    "screen": None, "no_screen": None, "tasks": [],
                                    "status": "open" if i < 3 else "no_work", "note": "x"}
                                   for i in range(1, 151)])
        self.prompt("and one more change to the header of the page")
        reqs = rj(self.state)["requests"]
        self.assertEqual([r["id"] for r in reqs][:3], ["r1", "r2", "r51"])
        self.assertEqual(reqs[-1]["id"], "r151")
        self.assertEqual(len(reqs), 103)

    def test_the_resume_hook_prints_the_same_lists(self):
        self.write_state()
        self.prompt("please fix the save button on the billing tab")
        self.stop("Which tab did you mean, Billing or Orders?")
        r = sh(["bash", RESUME], self.tmp, self.env, inp='{"source":"compact"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("r1 [open]", r.stdout)
        self.assertIn("request-close", r.stdout)
        self.assertIn("Which tab did you mean", r.stdout)
        self.assertIn("ask it again", r.stdout)


if __name__ == "__main__":
    unittest.main()
