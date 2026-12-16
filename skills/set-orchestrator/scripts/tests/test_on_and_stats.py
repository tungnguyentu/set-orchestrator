"""`on` as one script, and the measurement of what the request ledger costs.

Covers scripts/on.sh (the steps that need no decision, idempotence, --dry-run) and
orch_state.py request-stats.

Run:  python3 -m unittest discover -s tests -p test_on_and_stats.py
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
ST = os.path.join(SCRIPTS, "orch_state.py")
ON = os.path.join(SCRIPTS, "on.sh")

FAKE_ORCA = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_ORCA_LOG"
case "$1 $2" in
  "status --json") [ -n "${FAKE_ORCA_DOWN:-}" ] && exit 1; echo '{"ok":true,"result":{}}' ;;
  "terminal list") cat "$FAKE_TERMINALS" ;;
  "orchestration run-current")
    if [ -n "${FAKE_RUN:-}" ]; then printf '{"ok":true,"result":{"run":{"id":"%s"}}}\\n' "$FAKE_RUN"
    else echo '{"ok":true,"result":{}}'; fi ;;
  "orchestration run-create") echo '{"ok":true,"result":{"run":{"id":"run_new01"}}}' ;;
  *) echo '{"ok":true,"result":{}}' ;;
esac
"""


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def rd(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def terminal(handle, agent, title, pane):
    return {"handle": handle, "agentIdentity": agent, "title": title, "worktreePath": pane,
            "connected": True, "writable": True, "preview": ""}


class OnBase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="orca-on-"))
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        for c in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]):
            subprocess.run(c, cwd=self.repo, check=True, capture_output=True)
        self.cfg = os.path.join(self.tmp, "cfg")
        self.state = os.path.join(self.cfg, "orchestrator", "term_self.json")
        self.orca = os.path.join(self.tmp, "fake-orca")
        with open(self.orca, "w") as f:
            f.write(FAKE_ORCA)
        os.chmod(self.orca, os.stat(self.orca).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.tmp, "orca.log")
        self.terms = os.path.join(self.tmp, "terminals.json")
        self.roster(["claude", "codex", "claude"])
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=self.cfg, FAKE_ORCA_LOG=self.log,
                        FAKE_TERMINALS=self.terms, ORCH_LAUNCH_FILE=os.path.join(self.tmp, "launch.json"),
                        ORCH_LOCK_DIR=os.path.join(self.tmp, "locks"), HOME=self.tmp)
        for k in ("ORCA_TERMINAL_HANDLE", "ORCA_AGENT_SESSION_ID", "ORCA_CLI_COMMAND"):
            self.env.pop(k, None)

    def tearDown(self):
        for root, dirs, _ in os.walk(self.tmp):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o755)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def roster(self, agents):
        rows = [terminal("term_self", "claude", "orchestrator", self.repo)]
        for i, agent in enumerate(agents, start=1):
            rows.append(terminal("term_w%d" % i, agent, "%s-%d" % (agent, i), self.repo))
        with open(self.terms, "w") as f:
            json.dump({"ok": True, "result": {"terminals": rows}}, f)

    def on(self, *extra, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", self.orca, "--skills", "none", *extra],
                           cwd=self.repo, capture_output=True, text=True, env=env)
        return r

    def ok(self, *extra, **kw):
        r = self.on(*extra, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def log_text(self):
        return rd(self.log) if os.path.isfile(self.log) else ""


class TestOnScript(OnBase):
    def test_one_run_does_every_step_that_needs_no_decision(self):
        out = self.ok()
        self.assertEqual(out["self_handle"], "term_self")
        self.assertEqual(out["pane"], self.repo)
        self.assertEqual((out["run_id"], out["run_created"]), ("run_new01", True))
        self.assertFalse(out["resumed"])
        self.assertEqual(out["skill_family"], "none")
        self.assertEqual(out["state"], self.state)
        self.assertEqual(sorted(r["handle"] for r in out["roster"] if not r["self"]),
                         ["term_w1", "term_w2", "term_w3"])
        self.assertEqual(out["roles"]["planner"]["agent"], "codex")
        self.assertEqual(out["roles"]["evaluator"]["agent"], "claude")
        self.assertEqual([g["agent"] for g in out["roles"]["generators"]], ["claude"])
        self.assertEqual(out["roles"]["missing"], [])
        self.assertTrue(out["worker_contract"]["ok"])
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".orca", "worker-contract.md")))

        st = rj(self.state)
        self.assertEqual((st["run_id"], st["pane_path"], st["skill_family"]), ("run_new01", self.repo, "none"))
        self.assertEqual((st["requests"], st["questions"], st["dispatches"]), ([], [], []))
        roles = {r["handle"]: r.get("role") for r in st["roster"]}
        self.assertEqual((roles["term_w2"], roles["term_w3"]), ("planner", "evaluator"))
        self.assertTrue(any("Rename the tabs" in n for n in out["next"]))
        self.assertTrue(any("autocompact" in n for n in out["next"]))
        self.assertTrue(any("orchestrator for pane" in n for n in out["next"]))

    def test_a_second_run_keeps_the_ledger_the_dispatches_and_the_worker_models(self):
        self.ok()
        st = rj(self.state)
        st["dispatches"] = [{"task_id": "task_1", "status": "settled"}]
        st["requests"] = [{"id": "r1", "status": "open", "text": "do it"}]
        st["questions"] = [{"id": "q1", "status": "open", "text": "which tab?"}]
        st["opened"] = ["term_w3"]
        st["autocompact"] = ["term_w1"]
        st["frontier_accepted"] = {"task_1": {"quote": "yes"}}
        st["context_resets"] = {"term_w1": {"at": "2026-12-10T10:00:00+0700"}}
        st["started"] = "2026-12-01T00:00:00+0700"
        for r in st["roster"]:
            if r["handle"] == "term_w1":
                r.update({"model": "opus", "effort": "high"})
        with open(self.state, "w") as f:
            json.dump(st, f)

        out = self.ok(env={"FAKE_RUN": "run_new01"})
        self.assertTrue(out["resumed"])
        self.assertFalse(out["run_created"])
        after = rj(self.state)
        self.assertEqual(after["dispatches"], st["dispatches"])
        self.assertEqual(after["requests"], st["requests"])
        self.assertEqual(after["questions"], st["questions"])
        self.assertEqual((after["opened"], after["autocompact"]), (["term_w3"], ["term_w1"]))
        self.assertEqual(after["frontier_accepted"], st["frontier_accepted"])
        self.assertEqual(after["context_resets"], st["context_resets"])
        self.assertEqual(after["started"], "2026-12-01T00:00:00+0700")
        w1 = next(r for r in after["roster"] if r["handle"] == "term_w1")
        self.assertEqual((w1["model"], w1["effort"]), ("opus", "high"))
        roles = {r["handle"]: r.get("role") for r in after["roster"]}
        self.assertEqual((roles["term_w2"], roles["term_w3"]), ("planner", "evaluator"))

    def test_dry_run_writes_nothing(self):
        out = self.ok("--dry-run")
        self.assertTrue(out["dry_run"])
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".orca", "worker-contract.md")))
        self.assertNotIn("run-create", self.log_text())
        self.assertIn("terminal list", self.log_text())

    def test_a_missing_role_asks_for_its_launch_command_first(self):
        self.roster(["claude"])
        out = self.ok()
        self.assertEqual(sorted(out["roles"]["missing"]), ["evaluator", "planner"])
        self.assertEqual(sorted(out["roles"]["need_command"]), ["claude", "codex"])
        self.assertTrue(any("launch-set" in n for n in out["next"]))
        self.assertTrue(any("open-agents.sh" in n and "wait for one yes" in n for n in out["next"]))

    def test_it_stops_when_orca_is_not_up(self):
        r = self.on(env={"FAKE_ORCA_DOWN": "1"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("status", r.stderr)
        self.assertFalse(os.path.exists(self.state))

    def test_it_stops_without_a_self_handle(self):
        r = subprocess.run(["bash", ON, "--orca", self.orca], cwd=self.repo, capture_output=True,
                           text=True, env=self.env)
        self.assertEqual(r.returncode, 3)
        self.assertIn("self-handle.sh", r.stderr)

    def test_a_bad_skill_family_is_refused(self):
        r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", self.orca, "--skills", "nope"],
                           cwd=self.repo, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 2)

    def test_an_option_without_its_value_is_refused_instead_of_hanging(self):
        for flag in ("--from", "--objective", "--skills", "--orca"):
            with self.subTest(flag=flag):
                r = subprocess.run(["bash", ON, "--orca", self.orca, flag], cwd=self.repo,
                                   capture_output=True, text=True, env=self.env, timeout=30)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn("needs a value", r.stderr)


class TestOnTrustsTheStateFile(OnBase):
    """Orca answering with nothing is not news that the Run, the roster or the family is gone."""

    def test_a_resume_keeps_the_run_that_orca_did_not_name(self):
        self.ok(env={"FAKE_RUN": "run_orig"})
        self.assertEqual(rj(self.state)["run_id"], "run_orig")
        out = self.ok()  # run-current answers with no Run this time
        self.assertEqual(out["run_id"], "run_orig")
        self.assertFalse(out["run_created"])
        self.assertEqual(rj(self.state)["run_id"], "run_orig")
        self.assertNotIn("run-create", self.log_text())
        self.assertTrue(any("did not answer with a Run" in n for n in out["next"]), out["next"])

    def test_a_fresh_start_without_any_run_writes_nothing(self):
        orca = os.path.join(self.tmp, "runless-orca")
        with open(orca, "w") as f:
            f.write(FAKE_ORCA.replace("'{\"ok\":true,\"result\":{\"run\":{\"id\":\"run_new01\"}}}'",
                                      "'{\"ok\":true,\"result\":{}}'"))
        os.chmod(orca, os.stat(orca).st_mode | stat.S_IEXEC)
        r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", orca, "--skills", "none"],
                           cwd=self.repo, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("no Run", r.stderr)
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".orca", "worker-contract.md")))

    def test_a_listing_with_no_worker_keeps_the_stored_roster(self):
        self.ok()
        st = rj(self.state)
        for r in st["roster"]:
            if r["handle"] == "term_w1":
                r.update({"model": "opus", "effort": "high"})
        with open(self.state, "w") as f:
            json.dump(st, f)
        self.roster([])
        out = self.ok(env={"FAKE_RUN": "run_new01"})
        after = rj(self.state)
        self.assertEqual([r["handle"] for r in after["roster"]], ["term_w1", "term_w2", "term_w3"])
        w1 = next(r for r in after["roster"] if r["handle"] == "term_w1")
        self.assertEqual((w1["model"], w1["effort"], w1.get("role")), ("opus", "high", None))
        self.assertTrue(any("listed no worker agent" in n for n in out["next"]), out["next"])

    def test_a_resume_keeps_the_skill_family_unless_skills_says_otherwise(self):
        r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", self.orca, "--skills", "ak"],
                           cwd=self.repo, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rj(self.state)["skill_family"], "ak")
        r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", self.orca],
                           cwd=self.repo, capture_output=True, text=True,
                           env=dict(self.env, FAKE_RUN="run_new01"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["skill_family"], "ak")
        self.assertEqual(self.ok("--skills", "none", env={"FAKE_RUN": "run_new01"})["skill_family"], "none")

    def test_a_removed_skill_family_is_refused_and_a_stored_one_is_detected_again(self):
        for family in ("ce", "superpowers"):
            r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", self.orca, "--skills", family],
                               cwd=self.repo, capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("ak, pstack or none", r.stderr)
        self.ok("--skills", "none")
        st = rj(self.state)
        st["skill_family"] = "ce"  # what a Run of an older version stored
        with open(self.state, "w") as f:
            json.dump(st, f)
        r = subprocess.run(["bash", ON, "--from", "term_self", "--orca", self.orca],
                           cwd=self.repo, capture_output=True, text=True, env=dict(self.env, FAKE_RUN="run_new01"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("'ce' is no longer supported", r.stderr)
        self.assertIn(json.loads(r.stdout)["skill_family"], ("ak", "pstack", "none"))

    def chat(self, cwd, **env):
        """on.sh from an Orca chat tab: the listing holds no terminal of this handle, so no pane."""
        r = subprocess.run(["bash", ON, "--from", "term_chat", "--orca", self.orca, "--skills", "none"],
                           cwd=cwd, capture_output=True, text=True, env=dict(self.env, **env))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_a_fresh_start_in_a_subdirectory_takes_the_repository_as_the_pane(self):
        sub = os.path.join(self.repo, "src", "deep")
        os.makedirs(sub)
        self.assertEqual(self.chat(sub)["pane"], self.repo)

    def test_a_resume_from_a_subdirectory_keeps_the_stored_pane(self):
        self.assertEqual(self.chat(self.repo)["pane"], self.repo)
        sub = os.path.join(self.repo, "src", "deep")
        os.makedirs(sub)
        self.assertEqual(self.chat(sub, FAKE_RUN="run_new01")["pane"], self.repo)


T0 = "2026-12-10T10:00:00+0700"


def req(rid, words, status, at, closed_at=None):
    rec = {"id": rid, "at": at, "text": " ".join(["word"] * words), "status": status,
           "restated": None, "screen": None, "tasks": []}
    if closed_at is not None:
        rec["closed_at"] = closed_at
    return rec


class TestRequestStats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-stats-")
        self.state = os.path.join(self.tmp, "term_self.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stats(self, requests, questions=()):
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"run_id": "run_1", "requests": list(requests), "questions": list(questions)}, f)
        r = subprocess.run([PY, ST, "request-stats", self.state], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_counts_and_the_no_work_share(self):
        s = self.stats([req("r1", 3, "no_work", T0, "2026-12-10T10:05:00+0700"),
                        req("r2", 3, "no_work", T0, "2026-12-10T10:05:00+0700"),
                        req("r3", 20, "done", T0, "2026-12-10T10:30:00+0700"),
                        req("r4", 20, "open", T0)])
        self.assertEqual(s["total"], 4)
        self.assertEqual(s["counts"], {"open": 1, "done": 1, "partial": 0, "no_work": 2})
        self.assertEqual(s["noWorkShare"], 0.5)

    def test_the_short_prompts_are_the_no_work_ones(self):
        s = self.stats([req("r1", 3, "no_work", T0, T0), req("r2", 5, "no_work", T0, T0),
                        req("r3", 20, "done", T0, T0), req("r4", 30, "done", T0, T0)])
        self.assertEqual((s["medianWordsNoWork"], s["medianWordsOther"]), (4.0, 25.0))

    def test_requests_opened_while_a_question_waited(self):
        q = [{"id": "q1", "at": "2026-12-10T09:00:00+0700", "status": "answered",
              "closed_at": "2026-12-10T11:00:00+0700"}]
        s = self.stats([req("r1", 3, "no_work", "2026-12-10T10:00:00+0700", "2026-12-10T10:05:00+0700"),
                        req("r2", 9, "done", "2026-12-10T10:30:00+0700", "2026-12-10T10:40:00+0700"),
                        req("r3", 3, "no_work", "2026-12-10T12:00:00+0700", "2026-12-10T12:05:00+0700")], q)
        self.assertEqual(s["openedWhileQuestionOpen"], 2)
        self.assertEqual(s["noWorkOpenedWhileQuestionOpen"], 1)

    def test_how_long_a_request_stays_open(self):
        s = self.stats([req("r1", 3, "done", T0, "2026-12-10T10:10:00+0700"),
                        req("r2", 3, "done", T0, "2026-12-10T10:30:00+0700"),
                        req("r3", 3, "no_work", T0, "2026-12-10T10:20:00+0700")])
        self.assertEqual(s["openMinutesMedian"], 20.0)
        self.assertEqual((s["openMinutesSamples"], s["openMinutesUnknown"]), (3, 0))

    def test_a_request_closed_before_close_times_existed_is_reported_as_unknown(self):
        s = self.stats([req("r1", 3, "done", T0), req("r2", 3, "done", T0, "2026-12-10T10:10:00+0700")])
        self.assertEqual((s["openMinutesSamples"], s["openMinutesUnknown"]), (1, 1))
        self.assertIn("closed_at", s["note"])

    def test_an_empty_ledger_says_nothing_instead_of_dividing_by_zero(self):
        s = self.stats([])
        self.assertEqual((s["total"], s["noWorkShare"], s["openMinutesMedian"]), (0, None, None))

    def test_the_ledger_commands_now_record_a_close_time(self):
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"run_id": "run_1", "requests": [], "questions": []}, f)
        subprocess.run([PY, ST, "request-add", self.state, "--text", "please make the header blue"], check=True,
                       capture_output=True)
        subprocess.run([PY, ST, "request-close", self.state, "r1", "--no-work", "nothing to build"],
                       check=True, capture_output=True)
        r = subprocess.run([PY, ST, "request-stats", self.state], capture_output=True, text=True)
        s = json.loads(r.stdout)
        self.assertEqual(s["counts"]["no_work"], 1)
        self.assertEqual(s["openMinutesUnknown"], 0)


if __name__ == "__main__":
    unittest.main()
