"""Rules that used to live only in the skill's markdown, now checks in the scripts.

Covers the worker-contract version, open-agents.sh --state, a worker without a model in the tier guard,
the human-review list in settle.sh, verify and plan routing, the brief's branch and git lines, retry
hygiene, --keep-context, mark-item.py's progress note, orch_state.py report, the family table as data,
fresh-worker.sh and the tier table, --change, and the one lookup of the Orca executable.
Orca is replaced by fake CLIs.

Run:  python3 -m unittest discover -s tests -p test_prose_checks.py
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

import test_checklist_gate as base
from test_checklist_gate import PY, SCRIPTS, rd, rj, sh, wj, wr
from test_dispatch_context_guards import OLD
from test_on_and_stats import OnBase

sys.path.insert(0, SCRIPTS)
import orch_state  # noqa: E402

SKILL = os.path.dirname(SCRIPTS)
ST = os.path.join(SCRIPTS, "orch_state.py")
INSTALL = os.path.join(SCRIPTS, "install-worker-contract.sh")
TEMPLATE = os.path.join(SKILL, "references", "worker-contract.md")
MARK = os.path.join(SCRIPTS, "mark-item.py")
FRESH = os.path.join(SCRIPTS, "fresh-worker.sh")


def executable(path, text):
    wr(path, text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class ProseBase(base.DispatchBase):
    """Three Claude workers with a model and one Codex planner, and a dispatch helper."""

    TIERS = {"term_w3": "heavy"}

    def setUp(self):
        super().setUp()
        self.write_spec(3)
        st = rj(self.state)
        st["roster"] = [
            {"handle": "term_w1", "agent": "claude", "title": "claude-1", "model": "sonnet", "effort": "medium"},
            {"handle": "term_w2", "agent": "claude", "title": "claude-2", "model": "sonnet", "effort": "medium"},
            {"handle": "term_w3", "agent": "claude", "title": "claude-3", "model": "opus", "effort": "high"},
            {"handle": "term_w4", "agent": "codex", "title": "codex-4", "model": "unknown"},
        ]
        wj(self.state, st)

    def to(self, handle, *extra, env=None):
        tier = () if "--tier" in extra else ("--tier", self.TIERS.get(handle, "standard"))
        return sh(["bash", os.path.join(SCRIPTS, "dispatch.sh"), "--from", "term_self", "--orca", self.orca,
                   "--to", handle, "--title", "fix app", "--spec-file", self.spec, "--goal", "fix it",
                   "--change", "edit a", "--ownership", "src/app.py", "--acceptance", "true",
                   "--protected", "tests/", *tier, *extra], self.repo, {**self.env, **(env or {})})

    def ok(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def entries(self):
        return rj(self.state)["dispatches"]

    def set_fields(self, task, **fields):
        st = rj(self.state)
        for d in st["dispatches"]:
            if d["task_id"] == task:
                d.update(fields)
        wj(self.state, st)

    def seed(self, *entries):
        st = rj(self.state)
        st["dispatches"].extend(entries)
        wj(self.state, st)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def mark_all(self, task, ev="src/app.py:1"):
        cl = next(d for d in self.entries() if d["task_id"] == task)["checklist"]
        for i in ("1", "2", "3"):
            r = sh([PY, MARK, "--checklist", cl, "--id", i, "--evidence", ev], self.repo)
            self.assertEqual(r.returncode, 0, r.stderr)

    def settle_task(self, task, *extra, env=None):
        return sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", task,
                   "--orca", self.orca, "--no-report", *extra], self.repo, {**self.env, **(env or {})})


# ---- the worker contract is rewritten whole when its version changed ----------------------------
class TestContractVersion(ProseBase):
    def install(self):
        return sh(["bash", INSTALL, "--pane", self.repo, "--skill", SKILL, "--family", "none", "--orca", self.orca],
                  self.repo, self.env)

    def contract(self):
        return os.path.join(self.repo, ".orca", "worker-contract.md")

    def test_an_installed_contract_of_an_older_version_is_rewritten_whole(self):
        self.assertEqual(self.install().returncode, 0)
        marker = re.search(r"worker-contract:v\d+", rd(TEMPLATE)).group(0)
        wr(self.contract(), rd(self.contract()).replace(marker, "worker-contract:v1") + "\nSTALE RULE of v1\n")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        text = rd(self.contract())
        self.assertIn(marker, text)
        self.assertNotIn("STALE RULE", text)

    def test_the_same_version_rewrites_only_the_marked_blocks(self):
        self.assertEqual(self.install().returncode, 0)
        wr(self.contract(), rd(self.contract()) + "\nLOCAL NOTE\n")
        self.assertEqual(self.install().returncode, 0)
        self.assertIn("LOCAL NOTE", rd(self.contract()))

    def test_a_file_without_any_marker_is_refused(self):
        os.makedirs(os.path.dirname(self.contract()))
        wr(self.contract(), "my own notes\n")
        r = self.install()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("--force", r.stderr)
        self.assertEqual(rd(self.contract()), "my own notes\n")

    def test_a_file_with_a_version_marker_but_without_the_blocks_is_refused(self):
        os.makedirs(os.path.dirname(self.contract()))
        current = re.search(r"worker-contract:v\d+", rd(TEMPLATE)).group(0)
        for marker in ("worker-contract:v1", current):
            text = f"# my own contract\n<!-- {marker} -->\nhand-written rules, no blocks\n"
            wr(self.contract(), text)
            r = self.install()
            self.assertEqual(r.returncode, 1, (marker, r.stdout, r.stderr))
            self.assertIn("--force", r.stderr)
            self.assertEqual(rd(self.contract()), text)


# ---- open-agents.sh --state records what it opened ----------------------------------------------
OPEN_ORCA = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_ORCA_LOG"
case "$1 $2" in
  "terminal create") printf '{"ok":true,"result":{"handle":"term_new%d"}}\\n' "$(grep -c '^terminal create' "$FAKE_ORCA_LOG")" ;;
  "terminal show") case "$4" in term_new1) a=claude ;; *) a=codex ;; esac
    printf '{"ok":true,"result":{"terminal":{"agentIdentity":"%s"}}}\\n' "$a" ;;
  *) echo '{"ok":true,"result":{}}' ;;
esac
"""


class TestOpenAgentsState(ProseBase):
    def open_agents(self, *extra):
        orca = os.path.join(self.tmp, "open-orca")
        executable(orca, OPEN_ORCA)
        env = {**self.env, "ORCH_LAUNCH_FILE": os.path.join(self.tmp, "launch.json")}
        return sh(["bash", os.path.join(SCRIPTS, "open-agents.sh"), "--pane", self.repo, "--orca", orca, *extra],
                  self.repo, env)

    def test_new_terminals_go_into_opened_and_the_roster_with_their_model(self):
        r = self.open_agents("--open", "claude@sonnet/high,codex", "--next", "5", "--state", self.state)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        st = rj(self.state)
        self.assertEqual(st["opened"], ["term_new1", "term_new2"])
        rows = {x["handle"]: x for x in st["roster"]}
        self.assertEqual({k: rows["term_new1"].get(k) for k in ("agent", "title", "model", "effort")},
                         {"agent": "claude", "title": "claude-5", "model": "sonnet", "effort": "high"})
        self.assertEqual((rows["term_new2"]["agent"], rows["term_new2"]["title"]), ("codex", "codex-6"))
        self.assertEqual(rows["term_new2"].get("model"), "unknown")  # not Claude, opened without @model
        self.assertIn("term_w1", rows)  # the workers that were there stay

    def test_another_agent_without_a_model_can_take_a_task_and_claude_still_needs_one(self):
        r = self.open_agents("--open", "claude,codex", "--next", "5", "--state", self.state)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = {x["handle"]: x for x in rj(self.state)["roster"]}
        self.assertNotIn("model", rows["term_new1"])
        self.assertEqual(rows["term_new2"].get("model"), "unknown")
        os.remove(self.log)
        self.ok(self.to("term_new2", "--ownership", "src/n.py"))
        r = self.to("term_new1", "--ownership", "src/m.py")
        self.assertEqual(r.returncode, 5, r.stderr)
        self.assertIn("roster-set", r.stderr)

    def test_a_missing_state_file_stops_before_anything_opens(self):
        r = self.open_agents("--open", "claude", "--state", os.path.join(self.tmp, "nope.json"))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("state file", r.stderr)
        self.assertFalse(os.path.exists(self.log))


class TestOnNamesTheStateFlag(OnBase):
    def test_the_open_agents_step_passes_the_state_file(self):
        self.roster(["claude"])
        out = self.ok()
        line = next(n for n in out["next"] if "open-agents.sh" in n)
        self.assertIn("--state", line)
        self.assertIn(self.state, line)
        self.assertNotIn("yourself", line)


class TestOnNamesWorkersWithoutAModel(OnBase):
    def model_lines(self, out):
        return [n for n in out["next"] if "roster-set" in n and "--model" in n]

    def test_one_next_line_names_each_worker_without_a_model_and_the_command(self):
        lines = self.model_lines(self.ok())
        self.assertEqual(len(lines), 1, lines)
        for want in ("term_w1", "term_w2", "term_w3", self.state, "--model <model> [--effort <effort>]",
                     "status line"):
            self.assertIn(want, lines[0])
        for h in ("term_w1", "term_w2"):
            r = sh([PY, ST, "roster-set", self.state, h, "--model", "sonnet"], self.tmp, self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
        lines = self.model_lines(self.ok())
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("term_w3", lines[0])
        self.assertNotIn("term_w1", lines[0])
        sh([PY, ST, "roster-set", self.state, "term_w3", "--model", "unknown"], self.tmp, self.env)
        self.assertEqual(self.model_lines(self.ok()), [])


# ---- a worker with no model does not pass the tier guard as standard ----------------------------
class TestWorkerWithoutModel(ProseBase):
    def test_a_handle_missing_from_the_roster_is_refused(self):
        r = self.to("term_zz")
        self.assertEqual(r.returncode, 5, r.stderr)
        for want in ("term_zz", "on.sh", "roster-set", "--model", "--tier-override"):
            self.assertIn(want, r.stderr)
        self.assertEqual(self.entries(), [])
        self.assertFalse(os.path.exists(self.log))

    def test_a_roster_worker_without_a_model_is_refused(self):
        st = rj(self.state)
        st["roster"].append({"handle": "term_w5", "agent": "claude", "title": "claude-5"})
        wj(self.state, st)
        r = self.to("term_w5")
        self.assertEqual(r.returncode, 5, r.stderr)
        self.assertIn("roster-set", r.stderr)
        self.assertEqual(self.entries(), [])

    def test_an_override_lets_it_through_and_is_recorded(self):
        self.ok(self.to("term_zz", "--tier-override", "opened by hand, model not known"))
        self.assertEqual(self.entries()[0]["tier_override"], "opened by hand, model not known")

    def test_a_recorded_unknown_model_counts_as_standard(self):
        self.ok(self.to("term_w4", "--title", "plan-x", "--ownership", "plans/x/outcome.md"))

    def test_a_resend_reuses_the_model_effort_and_tier_its_entry_recorded(self):
        task = self.ok(self.to("term_w1"))["taskId"]
        st = rj(self.state)
        for k in ("model", "effort"):
            st["roster"][0].pop(k)
        wj(self.state, st)
        r = self.to("term_w1", "--task", task, "--resend")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("WARNING", r.stderr)
        self.assertIn("roster-set", r.stderr)
        e = next(d for d in self.entries() if d["task_id"] == task)
        self.assertEqual((e["model"], e["effort"], e["tier"]), ("sonnet", "medium", "standard"))
        self.set_fields(task, model=None)  # an entry written while the roster had no model: its tier still counts
        self.ok(self.to("term_w1", "--task", task, "--resend"))
        self.assertEqual(next(d for d in self.entries() if d["task_id"] == task)["tier"], "standard")


# ---- settle.sh shows the files a person must look at --------------------------------------------
class TestHumanReviewInSettle(ProseBase):
    def test_critical_files_reach_the_warnings_and_the_state(self):
        task = self.ok(self.to("term_w1", "--ownership", "src/app.py migrations/"))["taskId"]
        self.set_fields(task, started=OLD)  # the commit below is surely after the start
        os.makedirs(os.path.join(self.repo, "migrations"))
        wr(os.path.join(self.repo, "migrations", "0001_add.py"), "x\n")
        wr(os.path.join(self.repo, "src", "app.py"), "a = 9\n")
        self.git("add", "migrations/0001_add.py", "src/app.py")
        self.git("commit", "-qm", "schema")
        self.mark_all(task)
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        v = json.loads(s.stdout.strip().splitlines()[-1])
        self.assertTrue([w for w in v["warnings"] if "human review" in w and "migrations/0001_add.py" in w],
                        v["warnings"])
        e = next(d for d in self.entries() if d["task_id"] == task)
        self.assertEqual(e["verify"]["critical"], ["migrations/0001_add.py"])

    def test_ordinary_files_add_no_review_warning(self):
        task = self.ok(self.to("term_w1"))["taskId"]
        self.set_fields(task, started=OLD)
        wr(os.path.join(self.repo, "src", "app.py"), "a = 9\n")
        self.git("commit", "-qam", "ordinary")
        self.mark_all(task)
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        self.assertFalse([w for w in json.loads(s.stdout.strip().splitlines()[-1]).get("warnings") or []
                          if "human review" in w])
        self.assertEqual(next(d for d in self.entries() if d["task_id"] == task)["verify"]["critical"], [])


class TestNoCommitScope(ProseBase):
    def test_the_working_tree_of_a_no_commit_task_gets_the_scope_and_review_checks(self):
        task = self.ok(self.to("term_w1", "--no-commit"))["taskId"]
        self.assertIs(next(d for d in self.entries() if d["task_id"] == task).get("no_commit"), True)
        self.set_fields(task, started=OLD)
        os.makedirs(os.path.join(self.repo, "migrations"))
        wr(os.path.join(self.repo, "migrations", "0001_add.py"), "x\n")
        wr(os.path.join(self.repo, "src", "other.py"), "y\n")
        wr(os.path.join(self.repo, "src", "app.py"), "a = 9\n")
        self.mark_all(task)
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 2, s.stdout + s.stderr)
        v = json.loads(s.stdout.strip().splitlines()[-1])
        self.assertTrue([x for x in v["errors"] if x.startswith("scope:") and "src/other.py" in x
                         and "migrations/0001_add.py" in x and "--accept-scope" in x], v["errors"])
        self.assertTrue([w for w in v["warnings"] if "human review" in w and "migrations/0001_add.py" in w],
                        v["warnings"])
        s = self.settle_task(task, "--accept-scope", "the coordinator commits the migration with the fix")
        self.assertEqual(s.returncode, 0, s.stdout + s.stderr)
        e = next(d for d in self.entries() if d["task_id"] == task)
        self.assertEqual(e["verify"]["critical"], ["migrations/0001_add.py"])
        self.assertEqual(sorted(e["verify"]["scope_outside"]), ["migrations/0001_add.py", "src/other.py"])

    def test_a_working_tree_with_thousands_of_files_still_settles_and_records_the_state(self):
        task = self.ok(self.to("term_w1", "--no-commit"))["taskId"]
        self.set_fields(task, started=OLD)
        junk = os.path.join(self.repo, "junk")
        os.makedirs(junk)
        count = 9000  # the list of these paths is over 1 MB, more than one command line can carry
        for i in range(count):
            open(os.path.join(junk, "%05d-%s.txt" % (i, "x" * 120)), "w").close()
        self.mark_all(task)
        s = self.settle_task(task)
        self.assertEqual(s.returncode, 2, s.stdout[-500:] + s.stderr[-500:])
        self.assertNotIn("could not update state", s.stderr)
        v = json.loads(s.stdout.strip().splitlines()[-1])
        self.assertTrue([x for x in v["errors"] if x.startswith("scope: %d file(s)" % count)], v["errors"])
        s = self.settle_task(task, "--accept-scope", "the files were in the tree before the Task")
        self.assertEqual(s.returncode, 0, s.stdout[-500:] + s.stderr[-500:])
        self.assertNotIn("could not update state", s.stderr)
        e = next(d for d in self.entries() if d["task_id"] == task)
        self.assertEqual(e["status"], "settled")
        self.assertEqual(len(e["verify"]["scope_outside"]), count)


# ---- verify and plan routing, and the verify brief ----------------------------------------------
class TestVerifyAndPlanRouting(ProseBase):
    def settled_dep(self):
        task = self.ok(self.to("term_w1"))["taskId"]  # sonnet, medium
        self.set_fields(task, status="settled")
        return task

    def test_verify_on_the_model_and_effort_of_its_dependency_is_refused(self):
        dep = self.settled_dep()
        r = self.to("term_w2", "--title", "verify-fix app", "--deps", json.dumps([dep]))
        self.assertEqual(r.returncode, 9, r.stderr)
        for want in (dep, "sonnet", "medium", "--role-override"):
            self.assertIn(want, r.stderr)
        self.assertEqual(len(self.entries()), 1)
        self.ok(self.to("term_w2", "--title", "verify-fix app", "--deps", json.dumps([dep]),
                        "--role-override", "the only idle worker"))
        self.assertEqual(self.entries()[-1]["role_override"], "the only idle worker")

    def test_verify_on_another_model_goes_through(self):
        dep = self.settled_dep()
        self.ok(self.to("term_w3", "--title", "verify-fix app", "--deps", json.dumps([dep])))

    def test_a_plan_task_goes_to_the_planner(self):
        plan = ("--title", "plan-import", "--ownership", "plans/import/outcome.md")
        r = self.to("term_w1", *plan)
        self.assertEqual(r.returncode, 9, r.stderr)
        for want in ("codex-4", "--role-override"):
            self.assertIn(want, r.stderr)
        self.assertFalse(os.path.exists(self.log))
        self.ok(self.to("term_w1", *plan, "--role-override", "the user asked claude-1 to plan it"))

    def test_a_plan_task_owns_only_paths_under_plans(self):
        r = self.to("term_w4", "--title", "plan-import")  # Ownership src/app.py
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("plans/", r.stderr)
        self.assertFalse(os.path.exists(self.log))
        self.ok(self.to("term_w4", "--title", "plan-import", "--ownership", "plans/import/outcome.md"))

    def test_every_verify_brief_says_to_be_skeptical(self):
        self.assertIn("skeptical", rd(self.ok(self.to("term_w3", "--title", "verify-fix app"))["brief"]))
        implement = self.ok(self.to("term_w1", "--title", "fix other", "--ownership", "src/other.py"))
        self.assertNotIn("skeptical", rd(implement["brief"]))


class TestVerifyOnTheBuildersModel(ProseBase):
    def settled(self, handle, *extra):
        task = self.ok(self.to(handle, *extra))["taskId"]
        self.set_fields(task, status="settled")
        return task

    def verify(self, handle, deps, title="verify-fix app"):
        return self.to(handle, "--title", title, "--ownership", "reports/v.md", "--deps", json.dumps(deps))

    def test_deps_on_every_model_leave_a_worker_and_a_warning(self):
        a = self.settled("term_w1")
        b = self.settled("term_w3", "--title", "add b", "--ownership", "src/b.py")
        r = self.verify("term_w2", [a, b], "verify-regression-run1")
        self.assertEqual(r.returncode, 0, r.stderr)
        warning = [ln for ln in r.stderr.splitlines() if "WARNING" in ln]
        self.assertTrue(warning, r.stderr)
        for want in (a, "sonnet", "medium"):
            self.assertIn(want, warning[0])

    def test_the_evaluator_takes_a_verify_task_on_the_builders_model(self):
        st = rj(self.state)
        st["roster"][1]["role"] = "evaluator"
        wj(self.state, st)
        a = self.settled("term_w1")
        self.ok(self.verify("term_w2", [a]))

    def test_another_name_of_the_same_model_counts_as_the_same_model(self):
        st = rj(self.state)
        st["roster"][1]["model"] = "claude-sonnet-4-5"
        wj(self.state, st)
        a = self.settled("term_w1")
        r = self.verify("term_w2", [a])
        self.assertEqual(r.returncode, 9, r.stderr)
        for want in (a, "claude-3", "--role-override"):  # claude-3 runs another model: the worker to send it to
            self.assertIn(want, r.stderr)


class TestPathSpellings(ProseBase):
    def retry_check(self, own, prev_own="src/app.py src/lib/"):
        self.seed({"task_id": "t1", "task_title": "fix app", "status": "verify_failed", "attempt": 1,
                   "terminal": "term_w1", "ownership": prev_own, "deps": [], "started": OLD})
        r = sh([PY, ST, "retry-check", self.state, "--title", "fix app", "--attempt", "2", "--retry-of", "t1",
                "--own", own, "--deps", "", "--task", ""], self.tmp)
        st = rj(self.state)
        st["dispatches"] = []
        wj(self.state, st)
        return r

    def test_a_retry_may_spell_the_same_ownership_another_way(self):
        for own in ("./src/app.py ./src/lib/", "src/app.py src/lib/**", "'src/app.py', \"src/lib\"",
                    "src/lib src/app.py (fixed in place)"):
            r = self.retry_check(own)
            self.assertEqual(r.returncode, 0, (own, r.stderr))
        r = self.retry_check("src/app.py src/lib/ src/other.py")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--ownership", r.stderr)
        self.assertEqual(self.retry_check("./app/(marketing)/page.tsx", "app/(marketing)/page.tsx").returncode, 0)
        self.assertEqual(self.retry_check("app/page.tsx", "app/(marketing)/page.tsx").returncode, 2)

    def test_keep_context_meets_a_glob_by_its_fixed_part(self):
        for prev, own in (("src/**/*.py", "src/app.py"), ("src/app.py", "./src/app.py"), ("src/lib/**", "src/lib/")):
            self.seed({"task_id": "t_prev", "terminal": "term_w1", "status": "settled", "started": OLD,
                       "ownership": prev})
            r = sh([PY, ST, "keep-context-check", self.state, "term_w1", "--own", own], self.tmp)
            self.assertEqual(r.returncode, 0, (prev, own, r.stderr))
            st = rj(self.state)
            st["dispatches"] = []
            wj(self.state, st)

    def test_a_plan_task_spelled_another_way_still_lies_under_plans(self):
        for own in ("./plans/x/outcome.md", "plans/x/outcome.md (new file)"):
            r = self.to("term_w4", "--title", "plan-x", "--ownership", own, "--dry-run")
            self.assertEqual(r.returncode, 0, (own, r.stderr))
        r = self.to("term_w4", "--title", "plan-x", "--ownership", "plans/../src/app.py", "--dry-run")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("src/app.py", r.stderr)
        self.assertIn("--ownership plans/", r.stderr)
        self.assertFalse(os.path.exists(self.log))


# ---- the brief carries the branch and the git rule ----------------------------------------------
class TestBriefGitLines(ProseBase):
    def brief(self, *extra):
        return rd(self.ok(self.to("term_w1", *extra))["brief"]).splitlines()

    def test_every_brief_names_the_branch_and_the_git_rule(self):
        lines = self.brief()
        self.assertIn("Branch: " + self.git("branch", "--show-current"), lines)
        git = [ln for ln in lines if ln.startswith("Git:")]
        self.assertEqual(len(git), 1, lines)
        for want in ("commit", "do not push", "git add -A"):
            self.assertIn(want, git[0])
        self.assertFalse([ln for ln in lines if "does not reach the coordinator" in ln])

    def test_no_commit_says_so_instead(self):
        lines = self.brief("--no-commit")
        self.assertIn("Branch: " + self.git("branch", "--show-current"), lines)
        git = [ln for ln in lines if ln.startswith("Git:")]
        self.assertEqual(len(git), 1, lines)
        self.assertIn("do not commit", git[0])

    def test_the_method_line_stays_last(self):
        self.assertTrue(self.brief("--family", "pstack")[-1].startswith("Method skills you may invoke:"))

    def test_a_light_task_names_no_method_skill(self):
        lines = self.brief("--family", "pstack", "--tier", "light", "--tier-override", "a one-line change")
        self.assertTrue(lines[-1].startswith("Method: work directly"), lines[-1])
        self.assertFalse([ln for ln in lines if "Method skills you may invoke" in ln or "/pstack:" in ln or "/poteto-mode" in ln])

    def test_the_method_line_names_each_skill_once_in_the_spelling_of_the_install(self):
        line = self.brief("--family", "pstack")[-1]
        self.assertEqual(line.split(":", 1)[1].split(), ["/poteto-mode", "/tdd", "/how", "/why", "/architect",
                                                         "/blast-radius", "/interrogate"])
        os.makedirs(os.path.join(self.env["CLAUDE_CONFIG_DIR"], "plugins", "cache", "cursor-plugins", "pstack"))
        sent = self.ok(self.to("term_w2", "--family", "pstack", "--allow-overlap", "both Tasks only exist in this test"))
        line = rd(sent["brief"]).splitlines()[-1]
        self.assertTrue(all(n.startswith("/pstack:") for n in line.split(": ", 1)[1].split()), line)
        self.assertEqual(len(line.split(": ", 1)[1].split()), 7)

    def test_a_codex_worker_with_the_plugin_gets_the_plugin_spelling(self):
        os.makedirs(os.path.join(self.env["CODEX_HOME"], "plugins", "cache", "cursor-plugins", "pstack"))
        sent = self.ok(self.to("term_w4", "--family", "pstack", "--title", "plan-import", "--ownership", "plans/import/outcome.md"))
        tail = rd(sent["brief"]).splitlines()[-2:]
        self.assertEqual(tail[0], "Method skills you may invoke: /pstack:in-your-own-words /pstack:sharpen "
                                  "/pstack:figure-it-out /pstack:how /pstack:why")
        self.assertTrue(tail[1].startswith("Plan Task: first /pstack:in-your-own-words"), tail[1])

    def test_method_sets_the_skills_and_a_resend_keeps_them(self):
        sent = self.ok(self.to("term_w1", "--family", "pstack", "--method", "correct,tdd"))
        self.assertEqual(rd(sent["brief"]).splitlines()[-1], "Method skills you may invoke: /correct /tdd")
        self.assertEqual(self.entries()[0]["method"], "correct,tdd")
        again = self.ok(self.to("term_w1", "--family", "pstack", "--task", sent["taskId"], "--resend"))
        self.assertEqual(rd(again["brief"]).splitlines()[-1], "Method skills you may invoke: /correct /tdd")

    def test_an_unknown_method_skill_creates_nothing(self):
        r = self.to("term_w1", "--family", "pstack", "--method", "swarm")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--method", r.stderr)
        self.assertEqual(self.entries(), [])

    def test_a_light_task_that_owns_only_plans_gets_the_subagent_note(self):
        r = self.to("term_w1", "--tier", "light", "--tier-override", "an operation", "--ownership", "plans/ops/**")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("local-task", r.stderr)
        r = self.to("term_w2", "--tier", "light", "--tier-override", "a one-line change")
        self.assertNotIn("local-task", r.stderr)


# ---- a retry keeps the failed Task's shape, and a failed title needs --retry-of -----------------
class TestRetryHygiene(ProseBase):
    def failed(self, *extra):
        task = self.ok(self.to("term_w1", *extra))["taskId"]
        self.set_fields(task, status="verify_failed")
        return task

    def test_a_retry_keeps_the_ownership_and_the_deps(self):
        t = self.failed("--deps", '["task_base"]')
        retry = ("--attempt", "2", "--retry-of", t)
        r = self.to("term_w3", *retry, "--deps", '["task_base"]', "--ownership", "src/app.py src/other.py")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("src/other.py", r.stderr)
        r = self.to("term_w3", *retry)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("task_base", r.stderr)
        self.assertEqual(len(self.entries()), 1)
        self.ok(self.to("term_w3", *retry, "--deps", '["task_base"]', "--ownership", "src/app.py,"))

    def test_a_resend_of_a_retry_keeps_the_deps_it_was_created_with(self):
        t = self.failed("--deps", '["task_base"]')
        retry = ("--attempt", "2", "--retry-of", t)
        r2 = self.ok(self.to("term_w3", *retry, "--deps", '["task_base"]'))["taskId"]
        r = self.to("term_w3", *retry, "--task", r2, "--resend")  # the Task exists: its deps are fixed
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_retry_adds_no_deps(self):
        t = self.failed()
        r = self.to("term_w3", "--attempt", "2", "--retry-of", t, "--deps", '["task_base"]')
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("task_base", r.stderr)
        self.assertIn("and no --deps", r.stderr)
        self.assertEqual(len(self.entries()), 1)

    def test_a_first_attempt_with_a_failed_title_is_refused(self):
        t = self.failed()
        r = self.to("term_w3")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn(f"--attempt 2 --retry-of {t}", r.stderr)
        self.assertEqual(len(self.entries()), 1)
        self.ok(self.to("term_w3", "--title", "fix app header"))

    def test_a_title_is_free_again_once_a_retry_of_it_settled(self):
        t = self.failed()
        r2 = self.ok(self.to("term_w3", "--attempt", "2", "--retry-of", t))["taskId"]
        self.set_fields(r2, status="verify_failed")
        r = self.to("term_w2")  # the retry failed too: the title stays refused
        self.assertEqual(r.returncode, 2, r.stderr)
        self.set_fields(r2, status="settled")
        self.ok(self.to("term_w2"))  # a later, different Task under the same title

    def test_a_verify_task_may_take_the_title_of_a_failed_verify_task(self):
        self.seed({"task_id": "v1", "task_title": "verify-fix app", "status": "verify_failed", "attempt": 1,
                   "terminal": "term_w2", "ownership": "reports/v.md", "deps": ["t_old"], "started": OLD})
        self.ok(self.to("term_w3", "--title", "verify-fix app", "--ownership", "reports/v.md"))

    def test_a_resend_of_a_retry_needs_no_retry_flags_and_stays_a_retry(self):
        t = self.failed()
        r2 = self.ok(self.to("term_w3", "--attempt", "2", "--retry-of", t))["taskId"]
        self.ok(self.to("term_w3", "--task", r2, "--resend"))
        e = next(d for d in self.entries() if d["task_id"] == r2)
        self.assertEqual((e["attempt"], e["retry_of"]), (2, t))


# ---- a resend never changes the deps a Task was created with ------------------------------------
class TestResendKeepsDeps(ProseBase):
    def test_resend_with_other_deps_keeps_the_recorded_ones(self):
        a = self.ok(self.to("term_w1", "--deps", '["task_base"]'))["taskId"]
        self.ok(self.to("term_w1", "--task", a, "--resend", "--deps", '["task_other"]'))
        self.assertEqual(next(d for d in self.entries() if d["task_id"] == a)["deps"], ["task_base"])


# ---- --keep-context only for a Task on the same files -------------------------------------------
class TestKeepContextOwnership(ProseBase):
    def test_keep_context_needs_a_path_shared_with_the_previous_task(self):
        self.seed({"task_id": "t_prev", "terminal": "term_w1", "status": "settled", "started": OLD,
                   "agent": "claude", "ownership": "docs/"})
        r = self.to("term_w1", "--keep-context", "continues the docs work")
        self.assertEqual(r.returncode, 8, r.stderr)
        for want in ("t_prev", "docs/", "src/app.py", "fresh-worker.sh"):
            self.assertIn(want, r.stderr)
        self.assertFalse(os.path.exists(self.log))
        self.ok(self.to("term_w1", "--keep-context", "continues the docs work", "--ownership", "docs/guide.md"))
        self.assertEqual(self.entries()[-1]["keep_context"], "continues the docs work")

    def test_after_a_context_reset_there_is_nothing_to_continue(self):
        self.seed({"task_id": "t_prev", "terminal": "term_w1", "status": "settled", "started": OLD,
                   "agent": "claude", "ownership": "docs/"})
        r = sh([PY, ST, "context-reset", self.state, "term_w1"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.ok(self.to("term_w1", "--keep-context", "the first Task of the new context"))


# ---- mark-item.py posts the step as a progress note ---------------------------------------------
NOTE_ORCA = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_ORCA_LOG"
[ -z "${FAKE_ORCA_SLEEP:-}" ] || sleep "$FAKE_ORCA_SLEEP"
echo '{"ok":true,"result":{}}'
"""


class TestMarkItemProgress(base.Repo):
    def setUp(self):
        super().setUp()
        self.init(items=("edit src/app.py", "run the tests", "write the report"), extra=["--worker", "term_w1"])
        self.orca = os.path.join(self.tmp, "note-orca")
        executable(self.orca, NOTE_ORCA)
        self.log = os.path.join(self.tmp, "orca.log")

    def mark(self, env, *args):
        return sh([PY, MARK, "--checklist", self.cl, *args], self.repo,
                  {"FAKE_ORCA_LOG": self.log, "ORCA_CLI_COMMAND": self.orca, **env})

    def test_a_mark_posts_step_k_of_n_as_a_task_note(self):
        r = self.mark({"ORCA_TERMINAL_HANDLE": "term_w1"}, "--id", "2", "--evidence", "src/app.py:1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["progress"], "1/3")
        calls = rd(self.log).splitlines()
        self.assertEqual(len(calls), 1, calls)
        self.assertTrue(calls[0].startswith("orchestration task-update "), calls)
        self.assertIn("--note step 2/3: run the tests", calls[0])
        self.assertIn("--from term_w1", calls[0])
        self.assertNotIn("--id", calls[0])

    def test_outside_an_orca_terminal_nothing_is_sent(self):
        r = self.mark({}, "--id", "1", "--evidence", "src/app.py:1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.log))

    def test_a_slow_orca_never_fails_or_holds_the_mark(self):
        start = time.time()
        r = self.mark({"ORCA_TERMINAL_HANDLE": "term_w1", "FAKE_ORCA_SLEEP": "20"}, "--id", "1",
                      "--evidence", "src/app.py:1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(time.time() - start, 12)
        self.assertTrue(self.load()["items"][0]["passes"])


# ---- orch_state.py report ----------------------------------------------------------------------
class TestRunReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-report-")
        self.state = os.path.join(self.tmp, "term_self.json")
        wj(self.state, {
            "dispatches": [
                {"task_id": "t1", "task_title": "fix app", "base_title": "claude-1", "tier": "standard",
                 "attempt": 1, "status": "settled", "verify": {"scope_accepted": "the helper the spec named"}},
                {"task_id": "t2", "task_title": "add export", "base_title": "claude-2", "tier": "heavy",
                 "attempt": 1, "status": "verify_failed"},
                {"task_id": "t3", "task_title": "add export", "base_title": "claude-3", "tier": "heavy",
                 "attempt": 2, "retry_of": "t2", "status": "settled", "tier_override": "no opus idle",
                 "verify": {"partial_accepted": "the second tab comes later"}},
                {"task_id": "t4", "task_title": "drop import", "base_title": "codex-4", "tier": "standard",
                 "attempt": 1, "status": "abandoned", "abandon_reason": "user dropped it", "abandon_user_said": "bỏ đi"},
                {"task_id": "t5", "task_title": "verify-export", "base_title": "claude-1", "tier": "standard",
                 "attempt": 1, "status": "active", "role_override": "the evaluator is busy"},
            ],
            "requests": [
                {"id": "r1", "status": "open", "text": "change the save button", "restated": "Billing tab, Save"},
                {"id": "r2", "status": "partial", "text": "export", "restated": "Export both tabs",
                 "note": "only the first tab"},
                {"id": "r3", "status": "done", "text": "fix the app", "restated": "Fix it", "note": "done"},
            ],
            "questions": [{"id": "q1", "status": "open", "text": "Which tab first?"},
                          {"id": "q2", "status": "answered", "text": "Old question"}],
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def report(self):
        r = sh([PY, ST, "report", self.state], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_the_report_holds_every_part(self):
        out = self.report()
        rows = [ln for ln in out.splitlines() if re.search(r"\bt[1-5]\b", ln) and "|" in ln]
        for task, words in (("t1", ("fix app", "claude-1", "standard", "settled")),
                            ("t3", ("add export", "claude-3", "heavy", "2", "settled")),
                            ("t4", ("drop import", "codex-4", "abandoned"))):
            row = next(ln for ln in rows if re.search(rf"\b{task}\b", ln))
            for w in words:
                self.assertIn(w, row)
        first = next(ln for ln in out.splitlines() if ln.lower().startswith("first-attempt"))
        self.assertIn("standard 1/1", first)
        self.assertIn("heavy 0/1", first)
        for want in ("no opus idle", "the evaluator is busy", "the helper the spec named", "the second tab comes later",
                     "user dropped it", "bỏ đi", "r1", "Billing tab, Save", "r2", "only the first tab", "q1",
                     "Which tab first?"):
            self.assertIn(want, out)
        for absent in ("r3", "q2", "Old question"):
            self.assertNotIn(absent, out)
        self.assertTrue([ln for ln in out.splitlines() if "verify-regression-" in ln])
        self.assertTrue([ln for ln in out.splitlines() if ln.startswith("reflect")])
        self.assertEqual(out, self.report())

    def test_a_settled_regression_task_and_no_retry_drop_their_lines(self):
        st = rj(self.state)
        st["dispatches"] = [d for d in st["dispatches"] if d["task_id"] not in ("t2", "t3")]
        st["dispatches"].append({"task_id": "t6", "task_title": "verify-regression-run1", "base_title": "claude-2",
                                 "tier": "standard", "attempt": 1, "status": "settled"})
        wj(self.state, st)
        out = self.report()
        self.assertFalse([ln for ln in out.splitlines() if "verify-regression-" in ln and "t6" not in ln])
        self.assertFalse([ln for ln in out.splitlines() if ln.startswith("reflect")])


# ---- the family table is data that the installer reads -----------------------------------------
class TestFamilyTableIsData(unittest.TestCase):
    def test_the_installer_does_not_need_coordinator_loop(self):
        tmp = tempfile.mkdtemp(prefix="orca-family-")
        try:
            skill = os.path.join(tmp, "skill")
            for sub in ("scripts", "references"):
                shutil.copytree(os.path.join(SKILL, sub), os.path.join(skill, sub),
                                ignore=shutil.ignore_patterns("tests", "__pycache__"))
            os.remove(os.path.join(skill, "references", "coordinator-loop.md"))
            pane = os.path.join(tmp, "pane")
            os.makedirs(pane)
            r = sh(["bash", os.path.join(skill, "scripts", "install-worker-contract.sh"), "--pane", pane,
                    "--skill", skill, "--family", "ak", "--orca", "orca"], tmp, {"CLAUDE_CONFIG_DIR": tmp})
            self.assertEqual(r.returncode, 0, r.stderr)
            text = rd(os.path.join(pane, ".orca", "worker-contract.md"))
            self.assertIn("Skill family: `ak`", text)
            self.assertIn("/ak-cook", text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---- fresh-worker.sh only for Claude, and the tier table matches the code ----------------------
class TestFreshWorkerClaudeOnly(ProseBase):
    def test_a_worker_that_is_not_claude_is_refused(self):
        for extra in ((), ("--dry-run",)):
            r = sh(["bash", FRESH, "--terminal", "term_w4", "--state", self.state, "--orca", self.orca, *extra],
                   self.repo, self.env)
            self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
            self.assertIn("codex", r.stderr)
            self.assertIn("not Claude", r.stderr)
        self.assertFalse(os.path.exists(self.log))


class TestTierTableMatchesTheCode(unittest.TestCase):
    def test_every_claude_model_of_the_tier_table_maps_to_its_tier(self):
        text = rd(os.path.join(SKILL, "references", "model-routing.md"))
        section = text.split("\n## Tiers", 1)[1].split("\n## ", 1)[0]
        lines = section.splitlines()
        header = [c.strip() for c in next(ln for ln in lines if ln.startswith("| Tier")).strip().strip("|").split("|")]
        col = header.index("Claude worker")
        rows = [ln for ln in lines if ln.startswith("| `")]
        self.assertGreaterEqual(len(rows), 4, section)
        for row in rows:
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            tier = re.match(r"`(\w+)`", cells[0]).group(1)
            models = re.findall(r"`([^`]+)`", cells[col])
            self.assertTrue(models, row)
            for m in models:
                self.assertEqual(orch_state.model_tier(m), tier, f"{m} in the {tier} row of model-routing.md")


# ---- --change never carries the worker contract or the Method line -----------------------------
class TestChangeText(ProseBase):
    def test_contract_text_or_the_method_line_in_change_is_refused(self):
        lines = [ln.lstrip("-0123456789. ").strip() for ln in rd(TEMPLATE).splitlines() if "{{" not in ln]
        contract_line = max(lines, key=len)
        for change in ("Method skills you may invoke: /pstack:poteto-mode", "edit a. " + contract_line,
                       "<!-- worker-contract:method:start -->"):
            with self.subTest(change=change[:40]):
                r = self.to("term_w1", "--change", change)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("--change", r.stderr)
        self.assertFalse(os.path.exists(self.log))
        self.ok(self.to("term_w1", "--change", "fix the marker parser in install-worker-contract.sh"))


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


class TestChangeTextShape(unittest.TestCase):
    def check(self, text):
        return sh([PY, ST, "change-check", text, "--template", TEMPLATE], SCRIPTS)

    def test_a_task_about_the_method_line_may_name_it(self):
        r = self.check("Add /pstack:reframe to the 'Method skills you may invoke' line that dispatch.sh writes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.check("Method skills you may invoke: /pstack:poteto-mode /pstack:how").returncode, 2)

    def test_one_sentence_of_the_contract_or_of_a_family_cell_is_refused(self):
        found = []
        for line in rd(TEMPLATE).splitlines():
            line = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).strip()
            if line.startswith(("#", "<!--")) or "{{" in line:
                continue
            found += [s for s in sentences(line) if len(s) >= 40 and len(s) < len(line)][:1]
        self.assertTrue(found, "no contract line holds two sentences")
        cells = []
        families = rd(os.path.join(SKILL, "references", "skill-families.md"))
        for row in families.splitlines():
            if row.startswith("| `"):
                cells += [c.strip() for c in row.strip().strip("|").split("|")][1:3]
        for kind, cell in (("Method", cells[0]), ("Context", cells[1])):
            found += [(kind, s) for s in sentences(cell) if len(s) >= 40][:1]
        self.assertGreaterEqual(len(found), 3, found)
        for item in found:
            s = item[1] if isinstance(item, tuple) else item
            with self.subTest(sentence=s[:50]):
                r = self.check("Edit the import screen. " + s)
                self.assertEqual(r.returncode, 2, r.stderr)


# ---- a roster row that is not an object is skipped ---------------------------------------------
class TestRosterRowsThatAreNotObjects(ProseBase):
    def test_a_row_that_is_not_an_object_is_skipped_everywhere(self):
        st = rj(self.state)
        st["roster"].insert(0, "term_x")
        st["roster"][3]["role"] = "evaluator"  # claude-3
        wj(self.state, st)
        self.ok(self.to("term_w1"))
        r = self.to("term_w2", "--title", "verify-fix app", "--ownership", "reports/v.md")
        self.assertEqual(r.returncode, 9, r.stderr)  # the evaluator is still found
        self.assertIn("claude-3", r.stderr)
        r = sh([PY, ST, "roster-set", self.state, "term_w2", "--model", "opus"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(rj(self.state)["roster"][2]["model"], "opus")

    def test_opened_add_accepts_a_null_roster_and_a_null_opened(self):
        st = rj(self.state)
        st["roster"], st["opened"] = None, None
        wj(self.state, st)
        r = sh([PY, ST, "opened-add", self.state, "term_new", "--agent", "codex", "--title", "codex-9"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        st = rj(self.state)
        self.assertEqual(st["opened"], ["term_new"])
        self.assertEqual(st["roster"], [{"handle": "term_new", "agent": "codex", "title": "codex-9"}])


# ---- one lookup of the Orca executable ---------------------------------------------------------
LOOKUP_ORCA = """#!/usr/bin/env bash
echo "NAME $*" >> "$FAKE_ORCA_LOG"
echo '{"ok":true,"result":{}}'
"""


class TestOneOrcaLookup(ProseBase):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for name in ("orca", "orca-dev"):
            executable(os.path.join(self.bin, name), LOOKUP_ORCA.replace("NAME", name))
        self.dev_log = os.path.join(self.tmp, "dev.log")
        self.dev_env = {"PATH": self.bin + os.pathsep + "/usr/bin:/bin:/usr/sbin:/sbin", "FAKE_ORCA_LOG": self.dev_log,
                        "ORCA_DEV_REPO_ROOT": self.tmp, "CLAUDE_CONFIG_DIR": self.env["CLAUDE_CONFIG_DIR"]}

    def calls(self):
        return rd(self.dev_log).splitlines() if os.path.exists(self.dev_log) else []

    def test_orch_state_names_the_executable_in_the_lookup_order(self):
        for env, want in (({"ORCA_CLI_COMMAND": "/x/orca-cli", "ORCA_DEV_REPO_ROOT": "/r"}, "/x/orca-cli"),
                          ({"ORCA_DEV_REPO_ROOT": "/r"}, "orca-dev"), ({}, "orca")):
            r = sh([PY, ST, "orca-exe"], self.tmp, {"PATH": "/usr/bin:/bin", **env})
            self.assertEqual((r.returncode, r.stdout.strip()), (0, want), env)

    def test_every_script_that_calls_orca_uses_that_lookup(self):
        task = self.ok(self.to("term_w1"))["taskId"]
        e = next(d for d in self.entries() if d["task_id"] == task)
        self.mark_all(task)
        r = sh(["bash", INSTALL, "--pane", self.repo, "--skill", SKILL, "--family", "none"], self.repo, self.dev_env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("`orca-dev`", rd(os.path.join(self.repo, ".orca", "worker-contract.md")))
        r = sh(["bash", os.path.join(SCRIPTS, "orca-done.sh"), "--from", "term_w1", "--task", task, "--dispatch",
                e["dispatch_id"], "--checklist", e["checklist"], "--cwd", self.repo, "--dry-run"], self.repo, self.dev_env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("orca-dev orchestration send", r.stdout)
        r = sh(["bash", os.path.join(SCRIPTS, "settle.sh"), "--from", "term_self", "--task", task, "--no-report",
                "--rename-back"], self.repo, self.dev_env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sh(["bash", os.path.join(SCRIPTS, "open-agents.sh"), "--pane", self.repo, "--open", "claude"], self.repo,
           {**self.dev_env, "ORCH_LAUNCH_FILE": os.path.join(self.tmp, "launch.json")})
        sh([PY, MARK, "--checklist", e["checklist"], "--id", "1", "--evidence", "src/app.py:1"], self.repo,
           {**self.dev_env, "ORCA_TERMINAL_HANDLE": "term_w1"})
        calls = self.calls()
        for want in ("orca-dev terminal rename", "orca-dev terminal create", "orca-dev orchestration task-update"):
            self.assertTrue([c for c in calls if c.startswith(want)], (want, calls))
        self.assertFalse([c for c in calls if c.startswith("orca ")], calls)


if __name__ == "__main__":
    unittest.main()
