import json
"""Tests for the role guard and the dispatch rules of dispatch.sh, the flags that were removed, the
model a state entry records, and the orchestrator resume hook. Orca is replaced by the fake CLI of the
gate tests.

Run:  python3 -m unittest discover -s scripts/tests
"""
import os
import shutil
import tempfile
import unittest

import test_checklist_gate as base
from test_checklist_gate import PY, SCRIPTS, rj, sh, wj

ST = os.path.join(SCRIPTS, "orch_state.py")
HOOK = os.path.join(SCRIPTS, "orchestrator-resume-hook.sh")


class TierBase(base.DispatchBase):
    def setUp(self):
        super().setUp()
        self.write_spec(3)
        st = rj(self.state)
        st["roster"] = [
            {"handle": "term_w1", "agent": "claude", "title": "claude-1", "model": "sonnet", "effort": "medium"},
            {"handle": "term_w2", "agent": "claude", "title": "claude-2", "model": "opus", "effort": "high"},
            {"handle": "term_w3", "agent": "claude", "title": "claude-3", "model": "fable", "effort": "high"},
            {"handle": "term_w4", "agent": "codex", "title": "codex-4", "model": "unknown"},
        ]
        wj(self.state, st)

    def to(self, handle, *extra):
        return sh(["bash", os.path.join(SCRIPTS, "dispatch.sh"), "--from", "term_self", "--orca", self.orca,
                   "--to", handle, "--title", "fix app", "--spec-file", self.spec, "--goal", "fix it",
                   "--change", "edit a", "--ownership", "src/app.py", "--acceptance", "true",
                   "--protected", "tests/", *extra], self.repo, self.env)

    def created_nothing(self):
        self.assertFalse(os.path.exists(self.log), "orca was called")
        self.assertEqual(rj(self.state)["dispatches"], [])


class TestEntryModel(TierBase):
    def test_the_entry_records_model_and_effort_and_no_tier(self):
        r = self.to("term_w1")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        self.assertEqual((e["model"], e["effort"]), ("sonnet", "medium"))
        for key in ("tier", "tier_override", "gate_hash", "frontier_quote", "keep_context"):
            self.assertNotIn(key, e)
        self.assertNotIn("WARNING", r.stderr)

    def test_any_worker_takes_a_build_task_whatever_its_model(self):
        for handle, model in (("term_w2", "opus"), ("term_w3", "fable")):
            r = self.to(handle, "--task", "task_" + model)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(rj(self.state)["dispatches"][-1]["model"], model)

    def test_state_roster_is_the_only_model_source(self):
        # a handle that is not in the roster has no model: the entry records none
        r = self.to("term_zz")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("model", self.entry())

    def test_a_resend_keeps_the_model_and_effort(self):
        self.assertEqual(self.to("term_w3").returncode, 0)
        r = self.to("term_w3", "--task", "task_fake01", "--resend")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        self.assertEqual((e["model"], e["effort"]), ("fable", "high"))

    def test_settle_keeps_the_model_in_the_entry(self):
        self.assertEqual(self.to("term_w1").returncode, 0)
        e = self.entry()
        for i in ("1", "2", "3"):
            sh([PY, os.path.join(SCRIPTS, "mark-item.py"), "--checklist", e["checklist"], "--id", i,
                "--evidence", "src/app.py:1"], self.repo)
        self.assertEqual(self.settle().returncode, 0)
        e = self.entry()
        self.assertEqual((e["status"], e["model"], e["effort"]), ("settled", "sonnet", "medium"))


class TestRemovedFlags(TierBase):
    """A flag of an older version fails at once with one sentence, so an open Run's orchestrator fixes its command."""

    DISPATCH = ("--tier", "--tier-override", "--frontier-accepted", "--accept-gate-change", "--keep-context",
                "--max-per-context")

    def test_dispatch_names_the_removed_flag_and_creates_nothing(self):
        for flag in self.DISPATCH:
            for value in ((), ("standard",)):
                with self.subTest(flag=flag, value=value):
                    r = self.to("term_w1", flag, *value)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertEqual(r.stderr.strip(), f"dispatch.sh: {flag} was removed in 1.0.58: drop the flag")
        self.created_nothing()

    def test_a_removed_skill_family_creates_nothing(self):
        r = self.to("term_w1", "--family", "ce")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("'ce' is not ak, pstack or none", r.stderr)
        st = rj(self.state)
        st["skill_family"] = "superpowers"  # what a Run of an older version stored
        wj(self.state, st)
        r = self.to("term_w1")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("on.sh --skills", r.stderr)
        self.created_nothing()
        self.assertEqual(self.to("term_w1", "--family", "none").returncode, 0)

    def test_settle_names_the_removed_flag_and_settles_nothing(self):
        self.assertEqual(self.to("term_w1").returncode, 0)
        r = sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", "task_fake01",
                "--orca", self.orca, "--no-report", "--allow-gate-change"], self.repo, self.env)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stderr.strip(), "settle.sh: --allow-gate-change was removed in 1.0.58: drop the flag")
        self.assertEqual(self.entry()["status"], "active")


class TestRoleGuard(TierBase):
    def set_role(self, handle, role):
        r = sh([PY, ST, "roster-set", self.state, handle, "--role", role], SCRIPTS)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_evaluator_means_no_check(self):
        self.assertEqual(self.to("term_w1", "--title", "verify-fix app").returncode, 0)
        self.assertNotIn("role_override", self.entry())

    def test_evaluator_refuses_an_implement_task(self):
        self.set_role("term_w4", "evaluator")
        self.assertEqual(rj(self.state)["roster"][3]["role"], "evaluator")
        r = self.to("term_w4")
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("is the evaluator", r.stderr)
        self.created_nothing()

    def test_evaluator_takes_a_verify_task(self):
        self.set_role("term_w4", "evaluator")
        r = self.to("term_w4", "--title", "Verify-fix app")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("role_override", self.entry())

    def test_verify_task_goes_to_the_evaluator(self):
        self.set_role("term_w4", "evaluator")
        r = self.to("term_w1", "--title", "verify-fix app")
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("codex-4", r.stderr)
        self.created_nothing()

    def test_override_goes_through_and_is_recorded(self):
        self.set_role("term_w4", "evaluator")
        r = self.to("term_w1", "--title", "verify-fix app", "--role-override", "the evaluator is busy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["role_override"], "the evaluator is busy")

    def test_empty_override_is_bad_input(self):
        self.assertEqual(self.to("term_w1", "--role-override", "").returncode, 2)
        self.created_nothing()

    def test_role_worker_removes_the_role_and_bad_role_is_refused(self):
        self.set_role("term_w4", "evaluator")
        self.set_role("term_w4", "worker")
        self.assertNotIn("role", rj(self.state)["roster"][3])
        self.assertEqual(self.to("term_w4", "--title", "plan-app", "--ownership", "plans/app/outcome.md").returncode, 0)
        self.assertEqual(sh([PY, ST, "roster-set", self.state, "term_w4", "--role", "boss"], SCRIPTS).returncode, 2)

    def test_planner_refuses_an_implement_task(self):
        r = self.to("term_w4")
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("is the planner", r.stderr)
        self.created_nothing()

    def test_planner_takes_a_plan_task(self):
        self.assertEqual(self.to("term_w4", "--title", "Plan-import flow", "--ownership", "plans/import/outcome.md").returncode,
                         0)
        self.assertNotIn("role_override", self.entry())

    def test_planner_never_verifies(self):
        r = self.to("term_w4", "--title", "verify-fix app")
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("is the planner", r.stderr)
        self.created_nothing()

    def test_planner_does_not_verify_while_an_evaluator_exists(self):
        self.set_role("term_w2", "evaluator")
        r = self.to("term_w4", "--title", "verify-fix app")
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("is the planner", r.stderr)

    def test_planner_override_is_recorded(self):
        r = self.to("term_w4", "--role-override", "the user sent this one to Codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["role_override"], "the user sent this one to Codex")

    def test_evaluator_codex_is_not_the_planner_and_the_next_codex_is(self):
        st = rj(self.state)
        st["roster"].append({"handle": "term_w5", "agent": "codex", "title": "codex-5", "model": "unknown"})
        wj(self.state, st)
        self.set_role("term_w4", "evaluator")
        out = sh([PY, ST, "planner", self.state], SCRIPTS).stdout.strip()
        self.assertEqual(out, "term_w5\tcodex-5\tlocked")
        self.assertEqual(self.to("term_w5").returncode, 9)

    def test_no_lock_when_no_other_worker_can_build(self):
        st = rj(self.state)
        st["roster"] = [st["roster"][3], dict(st["roster"][0], role="evaluator")]
        wj(self.state, st)
        self.assertTrue(sh([PY, ST, "planner", self.state], SCRIPTS).stdout.strip().endswith("\topen"))
        self.assertEqual(self.to("term_w4").returncode, 0)

    def test_second_codex_stays_a_generator(self):
        st = rj(self.state)
        st["roster"].append({"handle": "term_w5", "agent": "codex", "title": "codex-5", "model": "unknown"})
        wj(self.state, st)
        self.assertEqual(self.to("term_w5").returncode, 0)

    def brief(self):
        d = os.path.join(os.path.dirname(self.state), "briefs")
        with open(os.path.join(d, sorted(os.listdir(d))[0]), encoding="utf-8") as f:
            return f.read()

    def test_brief_names_the_pstack_skills_of_a_plan_task(self):
        self.assertEqual(self.to("term_w4", "--title", "plan-import flow", "--family", "pstack",
                                 "--ownership", "plans/import/outcome.md").returncode, 0)
        b = self.brief()
        self.assertIn("Plan Task: first /in-your-own-words", b)
        self.assertIn(" /sharpen ", b.split("Method skills you may invoke:")[1].splitlines()[0] + " ")
        self.assertNotIn("Long Task:", b)

    def test_brief_names_the_pstack_skills_of_a_verify_and_a_docs_task(self):
        self.assertEqual(self.to("term_w1", "--title", "verify-fix app", "--family", "pstack").returncode, 0)
        self.assertIn("Verify Task: /statechart", self.brief())
        self.assertEqual(self.to("term_w2", "--title", "docs-readme", "--family", "pstack", "--task", "task_d").returncode, 0)

    def test_build_task_and_other_family_get_no_kind_line(self):
        self.assertEqual(self.to("term_w2", "--family", "pstack").returncode, 0)
        line = self.brief().split("Method skills you may invoke:")[1]
        self.assertNotIn("Task: ", line)
        self.assertEqual(len(line.split()), 7, line)  # the build skills once, in one spelling
        self.assertEqual(self.to("term_w1", "--family", "ak", "--task", "task_a").returncode, 0)

    def test_a_marked_planner_replaces_the_codex_default(self):
        self.set_role("term_w2", "planner")
        self.assertEqual(sh([PY, ST, "planner", self.state], SCRIPTS).stdout.strip(), "term_w2\tclaude-2\tlocked")
        self.assertEqual(self.to("term_w2").returncode, 9)
        self.assertEqual(self.to("term_w4").returncode, 0)  # the Codex worker now builds
        self.set_role("term_w1", "planner")  # one planner per Run
        self.assertNotIn("role", rj(self.state)["roster"][1])

    def test_model_change_keeps_the_role(self):
        self.set_role("term_w2", "evaluator")
        sh([PY, ST, "roster-set", self.state, "term_w2", "--model", "sonnet"], SCRIPTS)
        e = rj(self.state)["roster"][1]
        self.assertEqual((e["model"], e["role"]), ("sonnet", "evaluator"))


class TestDispatchRules(TierBase):
    """Rules that used to be prose only: Done-when count, one retry, verify worker, overlap, pane."""

    def last(self):
        return rj(self.state)["dispatches"][-1]

    def test_fewer_than_three_done_when_items_is_refused(self):
        self.write_spec(2)
        r = self.to("term_w1")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("(min 3)", r.stderr)
        self.created_nothing()

    def test_retry_needs_the_failed_task_and_any_worker_takes_it(self):
        self.assertEqual(self.to("term_w1").returncode, 0)  # task_fake01 on sonnet/medium
        st = rj(self.state)
        st["dispatches"][0]["status"] = "verify_failed"
        wj(self.state, st)
        self.assertEqual(self.to("term_w2", "--attempt", "2").returncode, 2)  # no --retry-of
        self.assertEqual(self.to("term_w2", "--attempt", "3", "--retry-of", "task_fake01").returncode, 2)
        st["roster"].append({"handle": "term_w5", "agent": "claude", "title": "claude-5", "model": "sonnet",
                             "effort": "medium"})
        wj(self.state, st)
        r = self.to("term_w5", "--attempt", "2", "--retry-of", "task_fake01")  # the model and effort that failed
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.last()["attempt"], self.last()["retry_of"]), (2, "task_fake01"))
        self.assertEqual((self.last()["model"], self.last()["effort"]), ("sonnet", "medium"))

    def test_verify_task_never_goes_back_to_its_implementer(self):
        self.to("term_w1")
        st = rj(self.state)
        st["dispatches"][0]["status"] = "settled"
        wj(self.state, st)
        r = self.to("term_w1", "--title", "verify-fix app", "--deps", '["task_fake01"]')
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("did itself", r.stderr)
        self.assertEqual(self.to("term_w2", "--title", "verify-fix app", "--deps", '["task_fake01"]').returncode, 0)

    def test_overlapping_paths_are_a_warning_and_the_entry_records_them(self):
        r = self.to("term_w1")  # owns src/app.py, protects tests/
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("path overlap", r.stderr)
        self.assertNotIn("overlap", self.last())
        r = self.to("term_w2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("dispatch.sh: WARNING path overlap with open Tasks", r.stderr)
        self.assertIn("task_fake01 on claude-1: src/app.py / src/app.py", r.stderr)
        self.assertEqual(len(rj(self.state)["dispatches"]), 2)
        self.assertEqual(self.last()["overlap"], "task_fake01 on claude-1: src/app.py / src/app.py")
        self.assertNotIn("overlap_override", self.last())

    def test_the_removed_overlap_flag_is_named_and_creates_nothing(self):
        for value in ((), ("same file, different function",)):
            with self.subTest(value=value):
                r = self.to("term_w1", "--allow-overlap", *value)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(r.stderr.strip(), "dispatch.sh: --allow-overlap was removed in 1.0.59: drop the flag")
        self.assertEqual(rj(self.state)["dispatches"], [])

    def test_overlap_rules(self):
        import orch_state
        st = {"dispatches": [{"task_id": "t1", "status": "active", "ownership": "src/ui/, docs/a.md",
                              "protected": ["tests/"]},
                             {"task_id": "t2", "status": "settled", "ownership": "src/api.py"}]}
        self.assertTrue(orch_state.overlaps(st, "t9", "src/ui/button.tsx", []))
        self.assertTrue(orch_state.overlaps(st, "t9", "tests/test_x.py", []))  # we own what they protect
        self.assertTrue(orch_state.overlaps(st, "t9", "src/x.py", ["docs/*.md"]))  # we protect what they own
        self.assertFalse(orch_state.overlaps(st, "t9", "src/api.py", ["tests/"]))  # settled, and protect+protect
        self.assertFalse(orch_state.overlaps(st, "t1", "src/ui/", []))  # a --resend of the same Task

    def test_a_terminal_of_another_pane_is_refused(self):
        self.env["FAKE_ORCA_PANE"] = os.path.join(self.tmp, "other-pane")
        os.makedirs(self.env["FAKE_ORCA_PANE"])
        r = self.to("term_w1")
        self.assertEqual(r.returncode, 11, r.stderr)
        self.assertIn("another pane", r.stderr)
        self.assertEqual(rj(self.state)["dispatches"], [])
        self.env["FAKE_ORCA_PANE"] = self.repo
        self.assertEqual(self.to("term_w1").returncode, 0)


class TestResumeHook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-hook-")
        self.cfg = os.path.join(self.tmp, "cfg")
        os.makedirs(os.path.join(self.cfg, "orchestrator"))
        self.hook_env = {"CLAUDE_CONFIG_DIR": self.cfg, "ORCA_TERMINAL_HANDLE": "term_self",
                         "ORCA_AGENT_SESSION_ID": ""}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def state(self, name="term_self.json", **kw):
        path = os.path.join(self.cfg, "orchestrator", name)
        data = {"run_id": "run_42", "self_handle": "term_self", "pane_path": "/work/pane", "secret": "do-not-print",
                "dispatches": [{"task_id": "t1", "status": "active"}, {"task_id": "t2", "status": "settled"},
                               {"task_id": "t3", "status": "dispatched"}]}
        data.update(kw)
        wj(path, data)
        return path

    def run_hook(self, env=None):
        r = sh(["bash", HOOK], self.tmp, env if env is not None else self.hook_env, inp='{"source":"compact"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_open_run_prints_reminder(self):
        path = self.state()
        out = self.run_hook()
        for want in ("ORCHESTRATOR", "run_42", "/work/pane", path, "not yet settled: 2", "/set-orchestrator status",
                     "Do not edit code"):
            self.assertIn(want, out)
        self.assertLess(len(out.splitlines()[0]), 600)
        self.assertNotIn("do-not-print", out)
        self.assertIn("- t1 on", out)
        self.assertNotIn("- t2 on", out)  # settled

    def test_user_words_are_saved_and_printed_back(self):
        path = self.state()
        ask = os.path.join(os.path.dirname(HOOK), "orchestrator-ask-hook.sh")
        for text in ("bỏ màn hình import export đi", "/set-orchestrator status", "1", "x" * 900):
            r = sh(["bash", ask], self.tmp, self.hook_env,
                   inp=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": text}))
            self.assertEqual(r.returncode, 0, r.stderr)
        log = os.path.join(self.cfg, "orchestrator", "user-said", "term_self.jsonl")
        rows = [json.loads(l) for l in open(log, encoding="utf-8").read().splitlines()]
        self.assertEqual([r["text"] for r in rows], ["bỏ màn hình import export đi", "1", "x" * 900])  # no slash command
        out = self.run_hook()
        self.assertIn("word for word", out)
        self.assertIn("] bỏ màn hình import export đi", out)
        self.assertIn("x" * 400 + " ...", out)
        self.assertNotIn("x" * 401, out)
        self.assertNotIn(path + "l", out)

    def test_no_user_words_no_section(self):
        self.state()
        self.assertNotIn("word for word", self.run_hook())

    def test_precompact_hook_only_for_an_open_run(self):
        pre = os.path.join(os.path.dirname(HOOK), "orchestrator-precompact-hook.sh")
        r = sh(["bash", pre], self.tmp, self.hook_env, inp='{"trigger":"auto"}')
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.state()
        r = sh(["bash", pre], self.tmp, self.hook_env, inp='{"trigger":"auto"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        for want in ("word for word", "decision the user made", "not settled"):
            self.assertIn(want, r.stdout)
        self.assertFalse(r.stdout.lstrip().startswith("{"))  # plain text: Claude Code takes it as summary instructions

    def test_reminder_lists_the_workers(self):
        self.state(roster=[{"handle": "term_w1", "title": "claude-1", "agent": "claude", "model": "sonnet",
                            "effort": "unknown"},
                           {"handle": "term_w2", "title": "agy-2", "agent": "antigravity", "model": "unknown"}],
                   dispatches=[{"task_id": "t9", "status": "active", "base_title": "claude-1", "tier": "standard"}])
        out = self.run_hook()
        for want in ("Your workers in this pane (2)", "- claude-1 (claude, sonnet): term_w1",
                     "- agy-2 (antigravity, model unknown): term_w2", "- t9 on claude-1"):
            self.assertIn(want, out)
        self.assertNotIn("(tier", out)  # the tier key of an older entry is not printed

    def test_no_roster_and_no_open_dispatch_lists_neither(self):
        self.state(dispatches=[{"task_id": "t2", "status": "settled"}])
        out = self.run_hook()
        self.assertTrue(out.startswith("ORCHESTRATOR ROLE ACTIVE"))
        self.assertNotIn("Your workers", out)
        self.assertNotIn("Dispatches still open", out)
        for want in ("Closing rules:", "Work log:", "0 of 0 Tasks"):
            self.assertIn(want, out)

    def test_chat_session_address_maps_to_file_name(self):
        self.state("orca_session_id_abc.json")
        out = self.run_hook({**self.hook_env, "ORCA_TERMINAL_HANDLE": "", "ORCA_AGENT_SESSION_ID": "abc"})
        self.assertIn("run_42", out)

    def test_no_state_file_prints_nothing(self):
        self.assertEqual(self.run_hook(), "")

    def test_closed_run_prints_nothing(self):
        path = self.state()
        os.remove(path)  # `off` deletes the state file
        self.assertEqual(self.run_hook(), "")

    def test_no_handle_prints_nothing(self):
        self.state()
        self.assertEqual(self.run_hook({**self.hook_env, "ORCA_TERMINAL_HANDLE": ""}), "")

    def test_garbage_state_prints_nothing_and_exits_0(self):
        path = self.state()
        with open(path, "w") as f:
            f.write("{not json")
        self.assertEqual(self.run_hook(), "")

    def test_state_without_run_id_prints_nothing(self):
        self.state(run_id="")
        self.assertEqual(self.run_hook(), "")

    def test_long_and_multiline_values_stay_short(self):
        self.state(pane_path="/p\nINJECT " + "x" * 5000)
        out = self.run_hook()
        self.assertLess(len(out), 2400)
        self.assertFalse([ln for ln in out.splitlines() if ln.startswith("INJECT")])


if __name__ == "__main__":
    unittest.main()
