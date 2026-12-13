"""Tests for two ways a Task costs less than a full worker round:

- orch_state.py method-lines: the brief names only the method skills the Task's kind and tier need, in the
  one spelling the worker's agent reads, and none for a light Task;
- orch_state.py local-task: work the orchestrator's own subagent did without a worker (it changed no
  product file) is recorded, so the final report and the request ledger still account for it.

Run:  python3 -m unittest discover -s scripts/tests -p test_method_and_local_tasks.py
"""
import json
import os
import shutil
import tempfile
import unittest

from test_checklist_gate import PY, SCRIPTS, rj, sh, wj

ST = os.path.join(SCRIPTS, "orch_state.py")
HEAD = "Method skills you may invoke:"


def lines(*args):
    r = sh([PY, ST, "method-lines", *args], SCRIPTS)
    return r.returncode, r.stdout.splitlines(), r.stderr


def names(out):
    row = [ln for ln in out if ln.startswith(HEAD)]
    return row[0][len(HEAD):].split() if row else []


class TestMethodLines(unittest.TestCase):
    def pstack(self, title="fix save", tier="standard", agent="claude", plugin="1", *more):
        code, out, err = lines("--family", "pstack", "--title", title, "--tier", tier, "--agent", agent,
                               "--plugin", plugin, *more)
        self.assertEqual(code, 0, err)
        return out

    def test_a_light_task_names_no_skill_and_says_to_work_directly(self):
        out = self.pstack(tier="light")
        self.assertEqual(names(out), [])
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith("Method: work directly"), out)
        self.assertNotIn("/pstack:", out[0])

    def test_a_standard_task_names_the_build_skills_once(self):
        got = names(self.pstack())
        self.assertEqual(got, ["/pstack:poteto-mode", "/pstack:tdd", "/pstack:how", "/pstack:why", "/pstack:architect",
                               "/pstack:blast-radius", "/pstack:interrogate"])

    def test_a_long_task_adds_the_decision_log(self):
        for tier in ("heavy", "frontier"):
            out = self.pstack(tier=tier)
            self.assertIn("/pstack:show-me-your-work", names(out))
            self.assertIn("/pstack:figure-it-out", names(out))
            self.assertEqual(len(names(out)), 9)
            self.assertTrue(any(ln.startswith("Long Task:") for ln in out), out)

    def test_plan_verify_and_docs_tasks_get_their_own_skills_at_any_tier(self):
        for title, want, kind in (
            ("plan-import flow", ["in-your-own-words", "sharpen", "figure-it-out", "how", "why"], "Plan Task:"),
            ("verify-fix save", ["interrogate", "statechart", "benchmark-checklist", "how"], "Verify Task:"),
            ("docs-readme", ["technical-writing", "unslop", "how"], "Docs Task:"),
        ):
            for tier in ("light", "heavy"):
                out = self.pstack(title=title, tier=tier)
                self.assertEqual(names(out), ["/pstack:" + n for n in want], (title, tier))
                self.assertTrue(any(ln.startswith(kind) for ln in out), out)
                self.assertFalse(any(ln.startswith("Long Task:") for ln in out), out)

    def test_the_title_matches_without_case(self):
        self.assertIn("/pstack:sharpen", names(self.pstack(title="Plan-Import")))

    def test_the_spelling_follows_the_install_of_the_workers_agent(self):
        for agent in ("claude", "codex"):
            self.assertTrue(all(n.startswith("/pstack:") for n in names(self.pstack(agent=agent, plugin="1"))))
        for agent in ("claude", "codex", "opencode", "pi", ""):
            got = names(self.pstack(agent=agent, plugin="0"))
            self.assertTrue(got and all(n.startswith("/") and ":" not in n for n in got), (agent, got))
        out = self.pstack(title="plan-x", agent="codex", plugin="0")
        self.assertIn("/in-your-own-words", " ".join(out))
        self.assertNotIn("/pstack:", " ".join(out))

    def test_method_sets_the_skills_of_one_task(self):
        out = self.pstack("fix save", "light", "claude", "1", "--method", "correct, tdd")
        self.assertEqual(names(out), ["/pstack:correct", "/pstack:tdd"])
        out = self.pstack("fix save", "heavy", "claude", "1", "--method", "none")
        self.assertEqual(names(out), [])
        self.assertTrue(out[0].startswith("Method: work directly"))
        out = self.pstack("verify-skill", "standard", "claude", "1", "--method", "create-verification-skill")
        self.assertEqual(names(out), ["/pstack:create-verification-skill"])

    def test_an_unknown_method_skill_is_bad_input(self):
        for bad in ("swarm", "arena", "poteto-mode,nope", "", "/pstack:tdd extra"):
            code, out, err = lines("--family", "pstack", "--title", "t", "--tier", "standard", "--agent", "claude",
                                   "--plugin", "1", "--method", bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(out, [])
            self.assertIn("--method", err)

    def test_another_family_gets_no_line(self):
        for family in ("ak", "ce", "superpowers", "none"):
            code, out, err = lines("--family", family, "--title", "fix", "--tier", "heavy", "--agent", "claude", "--plugin", "1")
            self.assertEqual((code, out), (0, []), err)


class TestLocalTask(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-local-")
        self.state = os.path.join(self.tmp, "term_self.json")
        wj(self.state, {"run_id": "run_1", "pane_path": self.tmp, "dispatches": [], "requests": [
            {"id": "r1", "text": "xoá dữ liệu báo cáo trên server test", "status": "open", "restated": "Xoá dữ liệu báo cáo"},
            {"id": "r2", "text": "old", "status": "done", "note": "done before"}]})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def local(self, *args):
        return sh([PY, ST, "local-task", self.state, *args], SCRIPTS)

    def test_a_local_task_is_recorded_with_its_request(self):
        r = self.local("--title", "xoá dữ liệu KQTH", "--result", "backup at plans/x/backup.sql, 0 rows left",
                       "--request", "r1", "--report", "plans/x/report.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["id"], "local_1")
        self.assertIn("request-close", out["next"])
        self.assertIn("r1", out["next"])
        row = rj(self.state)["local_tasks"][0]
        self.assertEqual((row["id"], row["title"], row["request"], row["report"]),
                         ("local_1", "xoá dữ liệu KQTH", ["r1"], "plans/x/report.md"))
        self.assertIn("0 rows left", row["result"])
        self.assertTrue(row["at"])
        r = self.local("--title", "đọc log", "--result", "không có lỗi", "--no-request", "the user asked nothing new")
        self.assertEqual(json.loads(r.stdout)["id"], "local_2")
        self.assertEqual(rj(self.state)["dispatches"], [])  # never a Dispatch: nothing to wait for or settle

    def test_bad_input_records_nothing(self):
        for args in (
            ("--result", "x", "--request", "r1"),                                  # no title
            ("--title", "t", "--request", "r1"),                                   # no result
            ("--title", "t", "--result", " ", "--request", "r1"),
            ("--title", "t", "--result", "x"),                                     # neither request flag
            ("--title", "t", "--result", "x", "--request", "r1", "--no-request", "why"),
            ("--title", "t", "--result", "x", "--no-request", ""),
            ("--title", "t", "--result", "x", "--request", "r9"),                  # no such request
            ("--title", "t", "--result", "x", "--request", "r2"),                  # a closed request
        ):
            r = self.local(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertTrue(r.stderr.strip(), args)
        self.assertNotIn("local_tasks", rj(self.state))

    def test_the_final_report_lists_local_tasks(self):
        text = sh([PY, ST, "report", self.state], SCRIPTS).stdout
        self.assertIn("Local Tasks (0)", text)
        self.local("--title", "xoá dữ liệu KQTH", "--result", "0 rows left", "--request", "r1")
        text = sh([PY, ST, "report", self.state], SCRIPTS).stdout
        self.assertIn("Local Tasks (1)", text)
        self.assertIn("local_1 xoá dữ liệu KQTH: 0 rows left", text)

    def test_the_request_closes_with_the_local_task_as_evidence(self):
        self.local("--title", "xoá dữ liệu KQTH", "--result", "0 rows left", "--request", "r1")
        r = sh([PY, ST, "request-close", self.state, "r1", "--done", "đã xoá", "--evidence", "local_1: 0 rows left"], SCRIPTS)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
