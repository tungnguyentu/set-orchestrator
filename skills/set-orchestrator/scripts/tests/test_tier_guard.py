import json
"""Tests for the tier guard and frontier acceptance in dispatch.sh, the model-to-tier table in
orch_state.py, and the orchestrator resume hook. Orca is replaced by the fake CLI of the gate tests.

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


class TestModelTier(unittest.TestCase):
    def tier(self, model):
        r = sh([PY, ST, "model-tier", model], SCRIPTS)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_mapping(self):
        cases = {"haiku": "light", "claude-haiku-4-5": "light", "sonnet": "standard", "Claude Sonnet 5.5": "standard",
                 "opus": "heavy", "claude-opus-4-1": "heavy", "fable": "frontier", "claude-fable-5-1": "frontier",
                 "": "standard", "unknown": "standard", "gpt-5-codex": "standard", "grok-code": "standard"}
        for model, want in cases.items():
            with self.subTest(model=model):
                self.assertEqual(self.tier(model), want)

    def test_missing_argument_is_standard(self):
        r = sh([PY, ST, "model-tier"], SCRIPTS)
        self.assertEqual(r.stdout.strip(), "standard")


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

    TIERS = {"term_w2": "heavy", "term_w3": "frontier"}  # the tier of each worker's model in setUp

    def to(self, handle, *extra):
        return sh(["bash", os.path.join(SCRIPTS, "dispatch.sh"), "--from", "term_self", "--orca", self.orca,
                   "--to", handle, "--title", "fix app", "--spec-file", self.spec, "--goal", "fix it",
                   "--change", "edit a", "--ownership", "src/app.py", "--acceptance", "true",
                   "--protected", "tests/", *(() if "--tier" in extra else ("--tier", self.TIERS.get(handle, "standard"))),
                   *extra], self.repo, self.env)

    def created_nothing(self):
        self.assertFalse(os.path.exists(self.log), "orca was called")
        self.assertEqual(rj(self.state)["dispatches"], [])


class TestTierGuard(TierBase):
    def test_match_goes_through_and_is_recorded(self):
        r = self.to("term_w1", "--tier", "standard")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        self.assertEqual((e["tier"], e["model"], e["effort"]), ("standard", "sonnet", "medium"))
        self.assertNotIn("tier_override", e)
        self.assertNotIn("WARNING", r.stderr)

    def test_mismatch_exits_5_and_creates_nothing(self):
        r = self.to("term_w1", "--tier", "heavy")
        self.assertEqual(r.returncode, 5, r.stderr)
        for want in ("'heavy'", "claude-1", "sonnet", "tier standard", "claude-2 (opus)"):
            self.assertIn(want, r.stderr)
        self.created_nothing()

    def test_mismatch_with_no_matching_worker_lists_none(self):
        r = self.to("term_w1", "--tier", "light")
        self.assertEqual(r.returncode, 5)
        self.assertIn("tier light: none", r.stderr)
        self.created_nothing()

    def test_override_lets_it_through_and_stores_reason(self):
        r = self.to("term_w1", "--tier", "heavy", "--tier-override", "no opus worker is idle")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        self.assertEqual((e["tier"], e["model"], e["tier_override"]), ("heavy", "sonnet", "no opus worker is idle"))

    def test_override_without_mismatch_is_not_recorded(self):
        r = self.to("term_w1", "--tier", "standard", "--tier-override", "just in case")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("tier_override", self.entry())

    def test_empty_override_is_bad_input(self):
        r = self.to("term_w1", "--tier", "heavy", "--tier-override", "")
        self.assertEqual(r.returncode, 2)
        self.created_nothing()

    def test_bad_tier_value_is_bad_input(self):
        r = self.to("term_w1", "--tier", "gold")
        self.assertEqual(r.returncode, 2)
        self.created_nothing()

    def test_unrecognized_model_counts_as_standard(self):
        self.assertEqual(self.to("term_w4", "--tier", "standard", "--title", "plan-app",
                                 "--ownership", "plans/app/outcome.md").returncode, 0)
        self.assertEqual(self.entry()["tier"], "standard")

    def test_tier_is_required(self):
        r = self.to("term_w2", "--tier", "")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--tier light|standard|heavy|frontier is required", r.stderr)
        self.created_nothing()

    def test_state_roster_is_the_only_model_source(self):
        # a handle that is not in the roster has no model, so its tier is unknown: refused, never "standard"
        r = self.to("term_zz", "--tier", "standard")
        self.assertEqual(r.returncode, 5)
        self.assertIn("is not in roster[]", r.stderr)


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
        self.assertEqual(self.to("term_w2", "--title", "docs-readme", "--family", "pstack", "--task", "task_d",
                                 "--allow-overlap", "both Tasks only exist in this test").returncode, 0)

    def test_long_task_keeps_a_decision_log_and_other_families_get_no_line(self):
        self.assertEqual(self.to("term_w2", "--tier", "heavy", "--family", "pstack").returncode, 0)
        self.assertIn("Long Task: keep a decision log with /show-me-your-work", self.brief())

    def test_standard_task_and_other_family_get_no_kind_line(self):
        self.assertEqual(self.to("term_w1", "--tier", "standard", "--family", "pstack").returncode, 0)
        line = self.brief().split("Method skills you may invoke:")[1]
        self.assertNotIn("Task: ", line)
        self.assertEqual(len(line.split()), 7, line)  # the build skills once, in one spelling
        self.assertEqual(self.to("term_w2", "--tier", "heavy", "--family", "ak", "--task", "task_a",
                                 "--allow-overlap", "both Tasks only exist in this test").returncode, 0)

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
    """Rules that used to be prose only: Done-when count, retry rung, verify worker, overlap, pane."""

    def last(self):
        return rj(self.state)["dispatches"][-1]

    def test_fewer_than_three_done_when_items_is_refused(self):
        self.write_spec(2)
        r = self.to("term_w1")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("(min 3)", r.stderr)
        self.created_nothing()

    def test_retry_needs_the_failed_task_and_one_rung_up(self):
        self.assertEqual(self.to("term_w1").returncode, 0)  # task_fake01 on sonnet/medium
        st = rj(self.state)
        st["dispatches"][0]["status"] = "verify_failed"
        wj(self.state, st)
        self.assertEqual(self.to("term_w2", "--attempt", "2").returncode, 2)  # no --retry-of
        self.assertEqual(self.to("term_w2", "--attempt", "3", "--retry-of", "task_fake01").returncode, 2)
        st["roster"].append({"handle": "term_w5", "agent": "claude", "title": "claude-5", "model": "sonnet",
                             "effort": "medium"})
        wj(self.state, st)
        r = self.to("term_w5", "--attempt", "2", "--retry-of", "task_fake01")
        self.assertEqual(r.returncode, 5, r.stderr)
        self.assertIn("retry on the same rung", r.stderr)
        r = self.to("term_w2", "--attempt", "2", "--retry-of", "task_fake01")  # opus: one tier up
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.last()["attempt"], self.last()["retry_of"]), (2, "task_fake01"))

    def test_same_rung_retry_with_a_reason_is_recorded(self):
        self.to("term_w1")
        st = rj(self.state)
        st["dispatches"][0]["status"] = "verify_failed"
        st["roster"].append({"handle": "term_w5", "agent": "claude", "title": "claude-5", "model": "sonnet",
                             "effort": "medium"})
        wj(self.state, st)
        r = self.to("term_w5", "--attempt", "2", "--retry-of", "task_fake01", "--tier-override", "the spec was wrong")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.last()["tier_override"], "the spec was wrong")

    def test_verify_task_never_goes_back_to_its_implementer(self):
        self.to("term_w1")
        st = rj(self.state)
        st["dispatches"][0]["status"] = "settled"
        wj(self.state, st)
        r = self.to("term_w1", "--title", "verify-fix app", "--deps", '["task_fake01"]')
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertIn("did itself", r.stderr)
        self.assertEqual(self.to("term_w2", "--title", "verify-fix app", "--deps", '["task_fake01"]').returncode, 0)

    def test_overlapping_paths_are_refused_unless_a_reason_is_given(self):
        self.assertEqual(self.to("term_w1").returncode, 0)  # owns src/app.py, protects tests/
        r = self.to("term_w2")
        self.assertEqual(r.returncode, 10, r.stderr)
        self.assertIn("task_fake01 on claude-1: src/app.py / src/app.py", r.stderr)
        self.assertEqual(len(rj(self.state)["dispatches"]), 1)
        r = self.to("term_w2", "--allow-overlap", "same file, different function")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.last()["overlap_override"], "same file, different function")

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


class TestFrontierGuard(TierBase):
    QUOTE = "yes, use fable for this one"

    def test_frontier_task_needs_no_acceptance(self):
        r = self.to("term_w3", "--tier", "frontier")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        self.assertEqual((e["tier"], e["model"]), ("frontier", "fable"))
        self.assertNotIn("frontier_quote", e)
        self.assertNotIn("frontier_accepted", rj(self.state))

    def test_fable_worker_without_tier_goes_through(self):
        r = self.to("term_w3")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_accepted_flag_is_optional_and_stores_quote(self):
        r = self.to("term_w3", "--tier", "frontier", "--frontier-accepted", self.QUOTE)
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = rj(self.state)["frontier_accepted"]["task_fake01"]
        self.assertEqual(rec["quote"], self.QUOTE)
        self.assertTrue(rec["at"])
        e = self.entry()
        self.assertEqual((e["tier"], e["model"], e["frontier_quote"]), ("frontier", "fable", self.QUOTE))

    def test_fable_worker_with_another_tier_is_a_mismatch(self):
        r = self.to("term_w3", "--tier", "standard")
        self.assertEqual(r.returncode, 5, r.stderr)
        self.created_nothing()
        r = self.to("term_w3", "--tier", "standard", "--tier-override", "only idle worker")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["tier_override"], "only idle worker")

    def test_frontier_task_on_non_fable_worker_needs_override(self):
        r = self.to("term_w2", "--tier", "frontier")
        self.assertEqual(r.returncode, 5, r.stderr)
        self.created_nothing()
        r = self.to("term_w2", "--tier", "frontier", "--tier-override", "no fable worker")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_prior_accept_record_with_task_id(self):
        r = sh([PY, ST, "accept-frontier", self.state, "task_fake01", "--quote", self.QUOTE], self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.to("term_w3", "--tier", "frontier", "--task", "task_fake01")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.entry()["frontier_quote"], self.QUOTE)

    def test_empty_quote_is_an_error(self):
        for args in (["--quote", ""], ["--quote", "  "], []):
            r = sh([PY, ST, "accept-frontier", self.state, "task_fake01", *args], self.repo)
            self.assertEqual(r.returncode, 2, args)
        self.assertNotIn("frontier_accepted", rj(self.state))
        r = self.to("term_w3", "--tier", "frontier", "--frontier-accepted", "")
        self.assertEqual(r.returncode, 2)
        self.created_nothing()

    def test_resend_keeps_tier_fields(self):
        self.assertEqual(self.to("term_w3", "--tier", "frontier", "--frontier-accepted", self.QUOTE).returncode, 0)
        r = self.to("term_w3", "--task", "task_fake01", "--resend")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.entry()
        self.assertEqual((e["tier"], e["frontier_quote"]), ("frontier", self.QUOTE))

    def test_settle_keeps_tier_data_in_the_entry(self):
        self.assertEqual(self.to("term_w1", "--tier", "heavy", "--tier-override", "no opus").returncode, 0)
        e = self.entry()
        for i in ("1", "2", "3"):
            sh([PY, os.path.join(SCRIPTS, "mark-item.py"), "--checklist", e["checklist"], "--id", i,
                "--evidence", "src/app.py:1"], self.repo)
        self.assertEqual(self.settle().returncode, 0)
        e = self.entry()
        self.assertEqual((e["status"], e["tier"], e["model"], e["tier_override"]),
                         ("settled", "heavy", "sonnet", "no opus"))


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
                     "- agy-2 (antigravity, model unknown): term_w2", "- t9 on claude-1 (tier standard)"):
            self.assertIn(want, out)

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
