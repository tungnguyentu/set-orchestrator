"""Tests for the rules that hold the orchestrator to its role without relying on prose:

- orchestrator-guard-hook.sh (PreToolUse): no edit of product code inside the pane, no foreground
  `orchestration check --wait`;
- the Stop check of orchestrator-ask-hook.sh: no end of turn while a Dispatch is open and no wait for
  it runs in the background;
- orch_state.py allow-edit: the recorded permission that lets one edit through;
- dispatch.sh: a terminal that Orca does not report idle gets no brief (exit 12, --send-busy);
- on.sh: hooks_missing names the guard hook while settings.json does not.

The cases that must NOT be refused come first: every hook also runs in the workers' sessions and on
every tool call, so a false block costs more than a missed one.

Run:  python3 -m unittest discover -s scripts/tests -p test_guard_hooks.py
"""
import json
import os
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
import unittest

import test_checklist_gate as base
from test_checklist_gate import PY, SCRIPTS, rj, sh, wj, wr
from test_on_and_stats import OnBase

GUARD = os.path.join(SCRIPTS, "orchestrator-guard-hook.sh")
ASK = os.path.join(SCRIPTS, "orchestrator-ask-hook.sh")
ST = os.path.join(SCRIPTS, "orch_state.py")
WAIT = 'orca orchestration check --wait --types "worker_done,escalation,question" --timeout-ms 540000 --terminal term_self'
OPEN = {"task_id": "task_a", "status": "active", "terminal": "term_w1", "base_title": "claude-1",
        "title": "claude-1 · fix save"}
SID = "sess_orch"  # the Claude session the state is bound to (state.session_id), and the hook input's by default

# Bash commands that only write or mention the wait: none of them runs it
MENTIONS = (
    "cat > plans/spec.md <<'EOF'\nTarget: SKILL.md step 4\nDone-when:\n1. the doc says to run\n"
    "orca orchestration check --wait --terminal x\nin the background\nEOF",
    "cat >> plans/notes.md <<EOF\nNever run orchestration check --wait in the foreground\nEOF\nls",
    "cat > /tmp/s.md <<EOF\n4. Wait. `ORCA orchestration check --wait --types \"worker_done\"` with bg\nEOF",
    "cat > plans/spec.md <<'EOF'\n# Spec\nthe user's words: orca orchestration check --wait\nEOF",
    "ls\n# later: orca orchestration check --wait\n",
    "ls  # then orca orchestration check --wait",
    'git commit -m "docs: orchestration check --wait must be background"',
    "git commit -m \"$(cat <<'EOF'\nfeat: guard\n\ndeny orca orchestration check --wait in foreground\nEOF\n)\"",
    "python3 - <<PY\ncmd = [\"orca\", \"orchestration\", \"check\", \"--wait\"]\nPY",
    "orca orchestration check --json && orca terminal wait --wait",
    "sed -n '/orchestration check --wait/p' SKILL.md",
)
# Bash commands that run the wait in the foreground, in the spellings a model writes
RUNS = (
    "# wait for the workers\norca orchestration check --wait --terminal t",
    "orca orchestration check \\\n  --wait --terminal t",
    "curl -s http://x/y#frag ; orca orchestration check --wait",
    "echo a#b && orca orchestration check --wait",
    "echo done # note\norca orchestration check --wait",
    "bash <<'EOF'\norca orchestration check --wait\nEOF",
    "cat > plans/s.md <<EOF\nnotes\nEOF\norca orchestration check --wait",
    'bash -c "orca orchestration check --wait --terminal t"',
    "sh -c 'orca orchestration check --wait'",
    'zsh -c "orca orchestration check --wait"',
    'bash -lc "cd /pane && orca orchestration check --wait"',
    "timeout 600 orca orchestration check --wait", "env X=1 orca orchestration check --wait",
    "OUT=$(orca orchestration check --wait --json)", "orca orchestration check --wait | jq .",
    "if orca orchestration check --wait; then echo ok; fi",
)


class HookBase(unittest.TestCase):
    """A pane, a config dir with the orchestrator's state file, and helpers that run a hook script."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="orca-guard-")
        self.cfg = os.path.join(self.tmp, "cfg")
        self.state_dir = os.path.join(self.cfg, "orchestrator")
        os.makedirs(self.state_dir)
        self.pane = os.path.join(self.tmp, "pane")
        for d in ("src", "plans", "docs"):
            os.makedirs(os.path.join(self.pane, d))
        wr(os.path.join(self.pane, "src", "app.py"), "a = 1\n")
        self.state = os.path.join(self.state_dir, "term_self.json")
        self.write_state()
        self.env = {"CLAUDE_CONFIG_DIR": self.cfg, "ORCA_TERMINAL_HANDLE": "term_self", "ORCA_AGENT_SESSION_ID": "",
                    "ORCA_CLI_COMMAND": "orca"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_state(self, **kw):
        data = {"run_id": "run_1", "self_handle": "term_self", "pane_path": self.pane, "dispatches": [],
                "requests": [], "questions": [], "session_id": SID}
        data.update(kw)
        wj(self.state, data)

    def run_hook(self, script, payload, handle="term_self"):
        if isinstance(payload, dict) and "session_id" not in payload:
            payload = dict(payload, session_id=SID)
        inp = payload if isinstance(payload, str) else json.dumps(payload)
        r = sh(["bash", script], self.tmp, {**self.env, "ORCA_TERMINAL_HANDLE": handle}, inp=inp)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def orch(self, *args):
        return sh([PY, ST, *args], self.tmp, self.env)

    def src(self, name="app.py"):
        return os.path.join(self.pane, "src", name)


class GuardBase(HookBase):
    def tool(self, name, handle="term_self", cwd=None, session=SID, **tool_input):
        return self.run_hook(GUARD, {"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": tool_input,
                                     "cwd": cwd or self.tmp, "session_id": session}, handle)

    def edit(self, path, **kw):
        return self.tool("Edit", file_path=path, old_string="a = 1", new_string="a = 2", **kw)

    def bash(self, command, background=None, **kw):
        extra = {} if background is None else {"run_in_background": background}
        return self.tool("Bash", command=command, **extra, **kw)

    def denied(self, out):
        self.assertNotEqual(out, "", "expected a deny, got nothing")
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((d["hookEventName"], d["permissionDecision"]), ("PreToolUse", "deny"))
        return d["permissionDecisionReason"]


class TestGuardDoesNotBlock(GuardBase):
    def test_a_worker_session_without_a_state_file_is_never_denied(self):
        self.assertEqual(self.edit(self.src(), handle="term_w1"), "")
        self.assertEqual(self.bash(WAIT, handle="term_w1"), "")
        self.denied(self.edit(self.src()))  # the same call in the orchestrator's session

    def test_a_state_without_run_id_is_not_an_open_run(self):
        self.write_state(run_id="")
        self.assertEqual(self.edit(self.src()), "")
        self.assertEqual(self.bash(WAIT), "")

    def test_a_path_outside_the_pane_is_never_denied(self):
        report = os.path.join(self.tmp, "reports", "review.md")
        self.assertEqual(self.tool("Write", file_path=report, content="x"), "")
        memory = os.path.join(self.cfg, "projects", "pane", "memory", "MEMORY.md")
        self.assertEqual(self.tool("Write", file_path=memory, content="x"), "")

    def test_the_config_dir_inside_the_pane_is_not_product_code(self):
        self.write_state(pane_path=self.tmp)  # a pane above the config dir, as a pane at $HOME would be
        self.assertEqual(self.tool("Write", file_path=os.path.join(self.state_dir, "notes.md"), content="x"), "")
        self.denied(self.edit(self.src()))

    def test_a_pane_inside_the_config_dir_still_guards_its_product_code(self):
        pane = os.path.join(self.cfg, "skills", "tool")  # a skill repo kept under the config dir
        os.makedirs(os.path.join(pane, "src"))
        self.write_state(pane_path=pane)
        self.denied(self.edit(os.path.join(pane, "src", "app.py")))
        self.assertEqual(self.tool("Write", file_path=os.path.join(pane, "plans", "a.md"), content="x"), "")
        memory = os.path.join(self.cfg, "projects", "tool", "memory", "MEMORY.md")
        self.assertEqual(self.tool("Write", file_path=memory, content="x"), "")  # outside the pane

    def test_allow_listed_paths_inside_the_pane(self):
        for rel in ("plans/billing/outcome.md", "plans/handoffs/session-handoff.md", "plans/visuals/plan.html",
                    ".orca/tasks/task_a/checklist.json", ".orca/worker-contract.md"):
            with self.subTest(rel=rel):
                self.assertEqual(self.tool("Write", file_path=os.path.join(self.pane, rel), content="x"), "")
        self.denied(self.tool("Write", file_path=os.path.join(self.pane, "plansx", "a.md"), content="x"))

    def test_a_recorded_allow_edit_lets_that_path_through(self):
        r = self.orch("allow-edit", self.state, "--path", "src/app.py", "--user-said", "sửa file này luôn đi")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.edit(self.src()), "")
        self.denied(self.edit(self.src("other.py")))

    def test_a_recorded_glob_or_directory_lets_its_files_through(self):
        self.orch("allow-edit", self.state, "--path", "docs/*.md", "--user-said", "you fix the docs yourself")
        self.orch("allow-edit", self.state, "--path", os.path.join(self.pane, "src", "legacy") + "/",
                  "--user-said", "the legacy folder is yours")
        self.assertEqual(self.tool("Write", file_path=os.path.join(self.pane, "docs", "a.md"), content="x"), "")
        self.assertEqual(self.edit(os.path.join(self.pane, "src", "legacy", "old.py")), "")
        self.denied(self.tool("Write", file_path=os.path.join(self.pane, "docs", "a.txt"), content="x"))

    def test_a_subagent_writing_outside_the_pane_is_not_denied(self):
        out = self.run_hook(GUARD, {"hook_event_name": "PreToolUse", "tool_name": "Write", "agent_id": "a1",
                                    "agent_type": "Explore", "cwd": self.pane,
                                    "tool_input": {"file_path": os.path.join(self.tmp, "review.md"), "content": "x"}})
        self.assertEqual(out, "")

    def test_a_background_wait_is_allowed(self):
        self.assertEqual(self.bash(WAIT, background=True), "")
        self.assertEqual(self.bash(WAIT, background="true"), "")

    def test_commands_that_only_look_like_the_wait_are_allowed(self):
        for cmd in ("orca orchestration check --terminal term_self --json",
                    "orca terminal wait --terminal term_w1 --for tui-idle --timeout-ms 60000 --json",
                    "bash scripts/dispatch.sh --to term_w1 --title t --change 'then orchestration check --wait'",
                    "bash scripts/fresh-worker.sh --terminal term_w1", "bash /x/gate/h/settle.sh --task t --from s",
                    "grep -n 'orchestration check --wait' SKILL.md",
                    "orca orchestration check --peek --json; echo --wait",
                    "echo 'unbalanced"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), "")

    def test_malformed_input_is_ignored(self):
        for raw in ("", "not json", "[]", "null", '{"tool_name": "Edit", "tool_input": "x"}',
                    '{"tool_name": "Write", "tool_input": {}}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.run_hook(GUARD, raw), "")

    def test_an_unreadable_state_file_is_ignored(self):
        wr(self.state, "{broken")
        self.assertEqual(self.edit(self.src()), "")

    def test_a_heredoc_or_a_comment_that_names_the_wait_is_allowed(self):
        for cmd in MENTIONS:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), "")

    def test_another_session_with_the_same_handle_is_not_guarded(self):
        # a state file left by an earlier Run of this terminal, bound to the Claude session of that Run
        self.write_state(session_id="sess_earlier_run", dispatches=[dict(OPEN)])
        self.assertEqual(self.edit(self.src()), "")
        self.assertEqual(self.bash(WAIT), "")
        self.denied(self.edit(self.src(), session="sess_earlier_run"))

    def test_a_state_that_no_script_bound_is_not_guarded(self):
        self.write_state(session_id=None)  # written by 1.0.50 or older: no session, no pending bind
        self.assertEqual(self.edit(self.src()), "")
        self.assertEqual(self.bash(WAIT), "")
        self.write_state(session_id=None, bind_pending=True)  # input without a session id: nothing to bind to
        raw = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": self.tmp,
               "tool_input": {"file_path": self.src(), "old_string": "a", "new_string": "b"}}
        self.assertEqual(self.run_hook(GUARD, json.dumps(raw)), "")
        self.assertTrue(rj(self.state).get("bind_pending"))

    def test_a_pane_at_the_root_or_at_the_config_dir_guards_nothing(self):
        self.write_state(pane_path="/")
        self.assertEqual(self.edit(self.src()), "")
        self.assertEqual(self.tool("Write", file_path=os.path.join(self.tmp, "scratch.txt"), content="x"), "")
        self.write_state(pane_path=self.cfg)
        for rel in ("orchestrator/notes.md", "projects/p/memory/MEMORY.md", "settings.local.json"):
            with self.subTest(rel=rel):
                self.assertEqual(self.tool("Write", file_path=os.path.join(self.cfg, rel), content="x"), "")

    def test_a_pane_at_home_guards_only_git_work_trees_below_home(self):
        home = os.path.join(self.tmp, "home")
        cfg = os.path.join(home, ".claude-account1")
        os.makedirs(os.path.join(cfg, "orchestrator"))
        os.makedirs(os.path.join(home, ".git"))  # dotfiles kept in git at home itself do not count
        repo = os.path.join(home, "code", "repo")
        os.makedirs(os.path.join(repo, ".git"))
        tree = os.path.join(home, "code", "linked")  # a linked worktree: .git is a file
        os.makedirs(tree)
        wr(os.path.join(tree, ".git"), "gitdir: /x/.git/worktrees/linked\n")
        self.env.update(HOME=home, CLAUDE_CONFIG_DIR=cfg)
        self.state = os.path.join(cfg, "orchestrator", "term_self.json")
        self.write_state(pane_path=home)
        for path in (".zshrc", ".claude/CLAUDE.md", "notes/todo.md", "Library/Application Support/x.json",
                     ".claude-account1/projects/x/memory/MEMORY.md", "plans/reports/r.md", "code/loose.txt"):
            with self.subTest(path=path):
                self.assertEqual(self.tool("Write", file_path=os.path.join(home, path), content="x"), "")
        self.assertIn("code/repo/src/app.py", self.denied(self.edit(os.path.join(repo, "src", "app.py"))))
        self.denied(self.tool("Write", file_path=os.path.join(tree, "a.py"), content="x"))

    def test_a_large_bash_command_that_names_no_wait_is_answered_at_once(self):
        # Claude Code stops a hook after its timeout (10 s in the example): every Bash call would wait that long
        for cmd in ("python3 -c '" + "x = 1\n" * 200_000 + "'", "echo " + "a" * 1_200_000,
                    "cat <<EOF\nbody line\n" * 10_000):
            with self.subTest(size=len(cmd), start=cmd[:12]):
                start = time.time()
                self.assertEqual(self.bash(cmd), "")
                self.assertLess(time.time() - start, 8)


class TestGuardBlocks(GuardBase):
    def test_a_product_edit_inside_the_pane_is_denied_with_the_next_commands(self):
        reason = self.denied(self.edit(self.src()))
        for want in ("orchestrator", "src/app.py", "dispatch.sh", "plans/",
                     f"orch_state.py allow-edit '{self.state}' --path 'src/app.py' --user-said"):
            self.assertIn(want, reason)

    def test_write_multiedit_and_notebookedit_are_denied_too(self):
        self.denied(self.tool("Write", file_path=self.src("new.py"), content="x"))
        self.denied(self.tool("MultiEdit", file_path=self.src(), edits=[]))
        self.denied(self.tool("NotebookEdit", notebook_path=os.path.join(self.pane, "nb.ipynb"), new_source="x"))

    def test_a_subagent_editing_product_code_is_denied(self):
        out = self.run_hook(GUARD, {"hook_event_name": "PreToolUse", "tool_name": "Edit", "agent_id": "a1",
                                    "agent_type": "general-purpose", "cwd": self.pane,
                                    "tool_input": {"file_path": self.src(), "old_string": "a", "new_string": "b"}})
        self.denied(out)

    def test_a_relative_path_is_read_against_the_cwd(self):
        self.denied(self.edit("src/app.py", cwd=self.pane))
        self.assertEqual(self.edit("src/app.py", cwd=self.tmp), "")  # <tmp>/src/app.py is outside the pane

    def test_paths_compare_by_their_real_location(self):
        link = os.path.join(self.tmp, "pane-link")
        os.symlink(self.pane, link)
        self.write_state(pane_path=link)
        self.denied(self.edit(os.path.realpath(self.src())))
        self.write_state(pane_path=self.pane)
        self.denied(self.edit(os.path.join(link, "src", "app.py")))

    def test_a_foreground_wait_is_denied_with_the_background_flag(self):
        for cmd in (WAIT, '"$ORCA" orchestration check --wait --terminal term_self --json 2>&1',
                    "cd /pane && /usr/local/bin/orca orchestration check --types question --wait"):
            for bg in (None, False):
                with self.subTest(cmd=cmd, bg=bg):
                    reason = self.denied(self.bash(cmd, background=bg))
                    self.assertIn("run_in_background: true", reason)
                    self.assertIn("same command", reason)

    def test_a_foreground_wait_in_other_spellings_is_denied(self):
        for cmd in RUNS:
            with self.subTest(cmd=cmd):
                self.denied(self.bash(cmd))
                self.assertEqual(self.bash(cmd, background=True), "")

    def test_a_pending_bind_binds_the_next_session_and_its_subagents(self):
        self.write_state(session_id=None, bind_pending=True)  # on.sh, dispatch.sh or settle.sh just ran
        self.denied(self.edit(self.src(), session="sess_live"))
        st = rj(self.state)
        self.assertEqual(st.get("session_id"), "sess_live")
        self.assertNotIn("bind_pending", st)
        # Claude Code gives a subagent's tool call the session_id of its parent
        sub = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "agent_id": "a1", "agent_type": "general-purpose",
               "session_id": "sess_live", "cwd": self.pane,
               "tool_input": {"file_path": self.src(), "old_string": "a", "new_string": "b"}}
        self.denied(self.run_hook(GUARD, sub))
        self.denied(self.bash(WAIT, session="sess_live"))
        self.assertEqual(self.edit(self.src(), session="sess_other"), "")
        self.assertEqual(self.bash(WAIT, session="sess_other"), "")
        # after /clear the session id changes: the next script run binds the new one
        self.write_state(session_id="sess_live", bind_pending=True)
        self.denied(self.edit(self.src(), session="sess_after_clear"))
        self.assertEqual(rj(self.state).get("session_id"), "sess_after_clear")
        self.assertEqual(self.edit(self.src(), session="sess_live"), "")

    def test_a_five_megabyte_write_to_product_code_is_denied(self):
        self.denied(self.tool("Write", file_path=self.src("big.py"), content="x" * 5_000_000))


    def test_allow_edits_of_another_type_counts_as_empty(self):
        for odd in (5, True, "src/app.py", {"path": "src/app.py"}):
            with self.subTest(allow_edits=odd):
                self.write_state(allow_edits=odd)
                self.denied(self.edit(self.src()))
                r = self.orch("report", self.state)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("Edits the user allowed (0):", r.stdout)
        r = self.orch("allow-edit", self.state, "--path", "src/app.py", "--user-said", "you fix it yourself")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([e["path"] for e in rj(self.state)["allow_edits"]], ["src/app.py"])
        self.assertEqual(self.edit(self.src()), "")

    def test_the_deny_reason_quotes_a_path_that_holds_a_quote(self):
        reason = self.denied(self.edit(self.src("it's.py")))
        words = shlex.split(reason[reason.index("python3 "):])
        self.assertEqual(words[words.index("--path") + 1], "src/it's.py")
        self.assertEqual(words[words.index("allow-edit") + 1], self.state)


class TestAllowEditCommand(HookBase):
    def test_it_needs_a_path_and_the_users_words(self):
        before = rj(self.state)
        for args in (["--path", "src/app.py"], ["--path", "src/app.py", "--user-said", "  "],
                     ["--path", "", "--user-said", "you do it"], ["--user-said", "you do it"]):
            with self.subTest(args=args):
                r = self.orch("allow-edit", self.state, *args)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn("allow-edit:", r.stderr)
        self.assertEqual(rj(self.state), before)

    def test_a_path_outside_the_pane_is_refused_as_nothing_to_record(self):
        r = self.orch("allow-edit", self.state, "--path", os.path.join(self.tmp, "x.py"), "--user-said", "ok")
        self.assertEqual(r.returncode, 2)
        self.assertIn("outside the pane", r.stderr)

    def test_an_absolute_path_inside_the_pane_is_stored_relative(self):
        r = self.orch("allow-edit", self.state, "--path", self.src(), "--user-said", "do it yourself")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([e["path"] for e in rj(self.state)["allow_edits"]], ["src/app.py"])

    def test_a_path_that_names_no_file_inside_the_pane_is_refused(self):
        before = rj(self.state)
        for path, want in ((".", "--path '*'"), ("./", "--path '*'"), (self.pane, "--path '*'"),
                           (self.pane + "/", "--path '*'"), ("../x.py", "outside the pane"),
                           ("src/../../x.py", "outside the pane"), ("", "--path")):
            with self.subTest(path=path):
                r = self.orch("allow-edit", self.state, "--path", path, "--user-said", "do it yourself")
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(want, r.stderr)
        self.assertEqual(rj(self.state), before)

    def test_a_path_is_stored_in_its_normal_form(self):
        for path, stored in (("plans/../src/app.py", "src/app.py"), ("./src//legacy/", "src/legacy/"),
                             (os.path.join(self.pane, "docs", "..", "src", "x.py"), "src/x.py")):
            with self.subTest(path=path):
                r = self.orch("allow-edit", self.state, "--path", path, "--user-said", "fix it yourself")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout), {"allowed": stored})
                self.assertEqual(rj(self.state)["allow_edits"][-1]["path"], stored)

    def test_a_missing_state_file_is_bad_input(self):
        r = self.orch("allow-edit", os.path.join(self.tmp, "none.json"), "--path", "src/app.py", "--user-said", "ok")
        self.assertEqual(r.returncode, 2)
        self.assertIn("allow-edit:", r.stderr)
        self.assertIn("/set-orchestrator on", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_the_report_lists_it_and_a_rerun_of_on_keeps_it(self):
        self.orch("allow-edit", self.state, "--path", "src/app.py", "--user-said", "sửa luôn file này")
        r = self.orch("on-write", self.state, json.dumps({"run_id": "run_1", "pane_path": self.pane, "roster": []}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(rj(self.state)["allow_edits"]), 1)
        out = self.orch("report", self.state).stdout
        self.assertIn("Edits the user allowed (1):", out)
        self.assertIn('src/app.py (the user said: "sửa luôn file này")', out)


class StopBase(HookBase):
    def stop(self, message="Wave 1 is running on claude-1.", tasks=(), **extra):
        payload = {"hook_event_name": "Stop", "last_assistant_message": message, **extra}
        if tasks is not None:
            payload["background_tasks"] = list(tasks)
        return self.run_hook(ASK, payload)

    def blocked(self, out):
        self.assertNotEqual(out, "", "expected a block, got nothing")
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1, out)  # one block, never two
        d = json.loads(lines[0])
        self.assertEqual(d["decision"], "block")
        return d["reason"]


class TestStopDoesNotBlock(StopBase):
    def setUp(self):
        super().setUp()
        self.write_state(dispatches=[dict(OPEN)])

    def test_a_worker_session_and_malformed_input_are_ignored(self):
        self.assertEqual(self.run_hook(ASK, {"hook_event_name": "Stop", "background_tasks": []}, "term_w1"), "")
        for raw in ("", "not json", "[]"):
            self.assertEqual(self.run_hook(ASK, raw), "")
        self.blocked(self.stop())

    def test_a_state_without_run_id_does_not_block(self):
        self.write_state(run_id="", dispatches=[dict(OPEN)])
        self.assertEqual(self.stop(), "")
        self.write_state(dispatches=[dict(OPEN)])
        self.blocked(self.stop())

    def test_a_live_background_wait_lets_the_turn_end(self):
        live = {"id": "b1", "type": "shell", "status": "running", "description": "wait", "command": WAIT}
        self.assertEqual(self.stop(tasks=[live]), "")
        self.blocked(self.stop(tasks=[dict(live, status="completed")]))
        self.assertEqual(self.stop(tasks=[live]), "")  # a live wait again: the next lapse is blocked again
        self.blocked(self.stop(tasks=[dict(live, command="npm test")]))

    def test_a_live_wait_in_another_spelling_or_entry_shape_lets_the_turn_end(self):
        run = {"id": "b1", "type": "shell", "status": "running", "description": "wait"}
        for task in (dict(run, command="# wait for the workers\n" + WAIT),
                     dict(run, command="orca orchestration check \\\n  --wait --terminal term_self"),
                     dict(run, command="bash -c 'orca orchestration check --wait --terminal term_self'"),
                     dict(run, command="git commit -m \"#12 fix\" && orca orchestration check --wait"),
                     dict(run, command="bash plans/wait.sh", description="orca orchestration check --wait for worker_done"),
                     WAIT, {"status": "running", "cmd": WAIT}, {"status": "running", "shell": {"command": WAIT}}):
            with self.subTest(task=task):
                self.assertEqual(self.stop(tasks=[task]), "")
        self.blocked(self.stop(tasks=[dict(run, command="bash plans/wait.sh")]))  # a wrapper that names nothing

    def test_an_entry_of_an_unknown_shape_lets_the_turn_end(self):
        for task in (42, None, ["orca"], {"status": "running", "id": "b1"}, {"status": "running", "shell": "x"},
                     {"status": "running", "command": 7}):
            with self.subTest(task=task):
                self.assertEqual(self.stop(tasks=[task]), "")
        self.blocked(self.stop(tasks=[{"status": "completed", "id": "b2"}]))  # a finished task is no wait, any shape

    def test_the_same_wait_block_is_not_repeated_for_the_same_open_dispatches(self):
        self.blocked(self.stop())
        self.assertEqual(self.stop(), "")  # a fresh Stop, same input
        self.write_state(dispatches=[dict(OPEN), dict(OPEN, task_id="task_b", status="dispatched")])
        self.assertIn("task_b", self.blocked(self.stop()))  # another set of open Dispatches
        self.assertEqual(self.stop(), "")
        live = {"id": "b1", "type": "shell", "status": "running", "command": WAIT}
        self.assertEqual(self.stop(tasks=[live]), "")
        self.blocked(self.stop())  # the wait ran in between: this is a new lapse

    def test_a_stop_of_another_session_is_not_blocked(self):
        self.write_state(dispatches=[dict(OPEN)], session_id="sess_earlier_run")
        self.assertEqual(self.stop(), "")
        self.write_state(dispatches=[dict(OPEN)], session_id=None)  # a state no script bound
        self.assertEqual(self.stop(), "")
        # the question check is older than the binding and stays as it was
        self.write_state(dispatches=[dict(OPEN)], session_id="sess_earlier_run")
        msg = "Wave 1 runs.\n\nShould the export button also go on the invoices tab of the billing screen?"
        self.assertIn("Before this question reaches the user", self.blocked(self.stop(msg)))

    def test_a_stop_that_a_hook_already_continued_is_not_blocked_again(self):
        self.assertEqual(self.stop(stop_hook_active=True), "")
        self.blocked(self.stop(stop_hook_active=False))

    def test_an_open_question_of_the_ledger_lets_the_turn_end(self):
        q = {"id": "q1", "status": "open", "text": "Which tab did you mean?"}
        self.write_state(dispatches=[dict(OPEN)], questions=[q])
        self.assertEqual(self.stop(), "")
        self.write_state(dispatches=[dict(OPEN)], questions=[dict(q, status="answered")])
        self.blocked(self.stop())

    def test_without_the_task_list_the_hook_cannot_tell_and_does_not_block(self):
        self.assertEqual(self.stop(tasks=None), "")
        self.blocked(self.stop(tasks=[]))  # an empty list means: nothing runs

    def test_settled_dispatches_do_not_block(self):
        self.write_state(dispatches=[dict(OPEN, status=s) for s in ("settled", "verify_failed", "abandoned",
                                                                      "send_failed", "dispatch_failed")])
        self.assertEqual(self.stop(), "")
        self.write_state(dispatches=[dict(OPEN, status="settled"), dict(OPEN, task_id="task_c", status="dispatched")])
        self.assertIn("task_c", self.blocked(self.stop()))


class TestStopBlocks(StopBase):
    def setUp(self):
        super().setUp()
        self.write_state(dispatches=[dict(OPEN), dict(OPEN, task_id="task_b", status="dispatched", base_title="codex-2")])

    def test_an_open_dispatch_with_nothing_waiting_blocks_with_the_exact_wait(self):
        reason = self.blocked(self.stop())
        self.assertIn(WAIT, reason)
        self.assertIn("run_in_background: true", reason)
        for want in ("task_a", "task_b", "claude-1", "codex-2"):
            self.assertIn(want, reason)

    def test_a_question_to_the_user_wins_over_the_open_dispatch(self):
        msg = "Wave 1 runs.\n\nShould the export button also go on the invoices tab of the billing screen?"
        reason = self.blocked(self.stop(msg))
        self.assertNotIn("orchestration check", reason)
        self.assertIn("Before this question reaches the user", reason)
        # the same question again: the question path lets it through, and no wait block replaces it
        self.assertEqual(self.stop(msg), "")
        self.assertEqual(rj(self.state)["questions"][0]["status"], "open")  # it waits for the user's answer
        self.write_state(dispatches=[dict(OPEN)])  # no open question: a stop that asks nothing is blocked
        self.assertIn("orchestration check", self.blocked(self.stop("Wave 1 runs. Ok?")))

    def test_a_pending_bind_binds_the_session_that_stops(self):
        self.write_state(dispatches=[dict(OPEN)], session_id=None, bind_pending=True)
        self.blocked(self.stop(session_id="sess_live"))
        st = rj(self.state)
        self.assertEqual(st.get("session_id"), "sess_live")
        self.assertNotIn("bind_pending", st)
        self.write_state(dispatches=[dict(OPEN), dict(OPEN, task_id="task_c")], session_id="sess_live")
        self.assertEqual(self.stop(session_id="sess_other"), "")
        self.blocked(self.stop(session_id="sess_live"))

    def test_every_stop_of_the_session_consumes_a_pending_bind(self):
        # a turn may end on a question, or in a Stop another hook continued: the flag must not wait for
        # the next session of this terminal
        msg = "Wave 1 runs.\n\nShould the export button also go on the invoices tab of the billing screen?"
        for extra in ({"message": msg}, {"stop_hook_active": True}, {"tasks": None}):
            with self.subTest(extra=list(extra)):
                self.write_state(dispatches=[dict(OPEN)], session_id=None, bind_pending=True)
                self.stop(session_id="sess_live", **extra)
                st = rj(self.state)
                self.assertEqual(st.get("session_id"), "sess_live")
                self.assertNotIn("bind_pending", st)
                edit = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": self.pane, "session_id": "sess_next",
                        "tool_input": {"file_path": self.src(), "old_string": "a", "new_string": "b"}}
                self.assertEqual(self.run_hook(GUARD, edit), "")

    def test_a_continued_stop_that_sees_the_wait_lets_the_next_lapse_block(self):
        live = {"id": "b1", "type": "shell", "status": "running", "command": WAIT}
        self.blocked(self.stop())
        self.assertEqual(self.stop(stop_hook_active=True, tasks=[live]), "")  # the model started the wait
        self.blocked(self.stop(tasks=[dict(live, status="completed")]))  # it ended; the same Dispatch is still open

    def test_the_reason_quotes_an_orca_path_with_a_space(self):
        exe = "/Applications/Orca App.app/Contents/MacOS/orca"
        self.env["ORCA_CLI_COMMAND"] = exe
        reason = self.blocked(self.stop())
        self.assertIn(shlex.quote(exe) + " orchestration check --wait", reason)

    def test_a_large_stop_input_still_blocks(self):
        self.blocked(self.stop("Wave 1 is running on claude-1. " * 60_000))  # about 1.9 MB


class BusyBase(base.DispatchBase):
    """dispatch.sh with the fake Orca CLI; FAKE_ORCA_BUSY makes every tui-idle wait time out."""

    def setUp(self):
        super().setUp()
        self.write_spec(3)
        fake = base.FAKE_ORCA.replace(
            """echo '{"ok":false,"error":{"code":"timeout"}}'""",
            """echo "{\\"ok\\":false,\\"error\\":{\\"code\\":\\"${FAKE_WAIT_CODE:-timeout}\\"}}\"""")
        self.assertNotEqual(fake, base.FAKE_ORCA)
        wr(self.orca, fake)
        os.chmod(self.orca, os.stat(self.orca).st_mode | stat.S_IEXEC)

    def args(self, *extra):
        return ["bash", os.path.join(SCRIPTS, "dispatch.sh"), "--from", "term_self", "--orca", self.orca,
                "--to", "term_w1", "--title", "fix app", "--spec-file", self.spec, "--goal", "fix it",
                "--change", "edit a", "--ownership", "src/app.py", "--acceptance", "true",
                "--protected", "tests/", "--tier", "standard", *extra]

    def go(self, *extra, busy=False, env=None):
        e = dict(self.env, **(env or {}))
        if busy:
            e["FAKE_ORCA_BUSY"] = "1"
        return sh(self.args(*extra), self.repo, e)

    def log_lines(self):
        return open(self.log).read().splitlines() if os.path.exists(self.log) else []

    def set_agent(self, agent):
        st = rj(self.state)
        st["roster"][0]["agent"] = agent
        wj(self.state, st)


class TestBusyTerminalNotRefused(BusyBase):
    def test_an_agent_orca_cannot_report_idle_for_is_not_refused(self):
        self.set_agent("opencode")
        r = self.go(busy=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("does not report whether", r.stderr)
        self.assertNotIn("send_busy", rj(self.state)["dispatches"][0])

    def test_an_orca_error_other_than_a_timeout_is_not_a_refusal(self):
        r = self.go(busy=True, env={"FAKE_WAIT_CODE": "runtime_access_denied"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("runtime_access_denied", r.stderr)

    def test_an_idle_terminal_goes_through_and_records_no_override(self):
        r = self.go("--send-busy", "the user said it queues")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("send_busy", rj(self.state)["dispatches"][0])
        log = self.log_lines()
        first_wait = next(i for i, ln in enumerate(log) if ln.startswith("terminal wait"))
        create = next(i for i, ln in enumerate(log) if ln.startswith("orchestration task-create"))
        self.assertLess(first_wait, create, "idleness is checked before anything is created")

    def test_dry_run_calls_no_orca(self):
        r = self.go("--dry-run", busy=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.log_lines(), [])
        self.assertIn("tui-idle", r.stdout)

    def test_a_later_idle_send_clears_the_busy_reason(self):
        r = self.go("--send-busy", "queued behind its running turn", busy=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rj(self.state)["dispatches"][0]["send_busy"], "queued behind its running turn")
        r = self.go("--task", "task_fake01", "--resend")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(rj(self.state)["dispatches"][0].get("send_busy"))
        self.assertNotIn("sent to a busy terminal", sh([PY, ST, "report", self.state], self.repo).stdout)

    def test_dispatch_and_settle_ask_the_hooks_to_bind_this_session(self):
        self.assertEqual(self.go("--dry-run").returncode, 0)
        self.assertNotIn("bind_pending", rj(self.state))  # a dry run writes nothing
        r = self.go()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIs(rj(self.state).get("bind_pending"), True)
        st = rj(self.state)
        st.pop("bind_pending")
        st["session_id"] = SID  # what the hooks write when they bind
        wj(self.state, st)
        self.settle()  # its verdict does not matter here
        st = rj(self.state)
        self.assertIs(st.get("bind_pending"), True)
        self.assertEqual(st.get("session_id"), SID)


class TestBusyTerminalRefused(BusyBase):
    def test_a_busy_terminal_is_refused_and_nothing_is_created(self):
        r = self.go(busy=True)
        self.assertEqual(r.returncode, 12, r.stderr)
        for want in ("claude-1", "term_w1", "busy", "nothing created", "--send-busy", "pane-roster.py"):
            self.assertIn(want, r.stderr)
        self.assertFalse(any(ln.startswith("orchestration") for ln in self.log_lines()))
        self.assertEqual(rj(self.state)["dispatches"], [])

    def test_send_busy_needs_a_reason(self):
        r = self.go("--send-busy", " ", busy=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--send-busy needs a reason", r.stderr)
        self.assertEqual(self.log_lines(), [])

    def test_send_busy_sends_and_the_report_lists_the_reason(self):
        r = self.go("--send-busy", "the user wants it queued behind the running turn", busy=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        e = rj(self.state)["dispatches"][0]
        self.assertEqual((e["status"], e["send_busy"]), ("active", "the user wants it queued behind the running turn"))
        out = sh([PY, ST, "report", self.state], self.repo).stdout
        self.assertIn("sent to a busy terminal: the user wants it queued behind the running turn", out)

    def test_a_resend_to_a_busy_terminal_is_refused_too(self):
        self.assertEqual(self.go().returncode, 0)
        r = self.go("--task", "task_fake01", "--resend", busy=True)
        self.assertEqual(r.returncode, 12, r.stderr)
        r = self.go("--task", "task_fake01", "--resend", "--send-busy", "its /clear lost the brief", busy=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_rerun_for_an_active_task_exits_3_before_the_busy_probe(self):
        self.assertEqual(self.go().returncode, 0)
        calls = len(self.log_lines())
        for extra in ((), ("--send-busy", "queue it")):
            with self.subTest(extra=extra):
                r = self.go("--task", "task_fake01", *extra, busy=True)
                self.assertEqual(r.returncode, 3, r.stderr)
                self.assertIn("already active", r.stderr)
                self.assertIn("--resend", r.stderr)
                self.assertNotIn("sending", r.stderr)
                self.assertEqual(self.log_lines()[calls:], [], "no Orca call, so no busy probe")

    def test_a_trailing_flag_without_its_value_exits_2_at_once(self):
        env = dict(os.environ, **self.env)
        for k in ("ORCA_TERMINAL_HANDLE", "ORCA_CLI_COMMAND"):
            env.pop(k, None)
        for flag in ("--send-busy", "--keep-context", "--tier-override"):
            with self.subTest(flag=flag):
                try:
                    r = subprocess.run(self.args(flag), cwd=self.repo, env=env, capture_output=True, text=True,
                                       timeout=15)
                except subprocess.TimeoutExpired:
                    self.fail(f"{flag} as the last argument did not return")
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(flag, r.stderr)
                self.assertEqual(self.log_lines(), [])

    def test_agent_names_match_without_case(self):
        for agent in ("Claude", "CODEX", "Pi"):
            with self.subTest(agent=agent):
                self.set_agent(agent)
                r = self.go(busy=True)
                self.assertEqual(r.returncode, 12, r.stderr)


class TestOnNamesTheGuardHook(OnBase):
    def test_on_lists_the_guard_hook_while_settings_json_does_not_name_it(self):
        old = ("orchestrator-resume-hook.sh", "orchestrator-ask-hook.sh", "orchestrator-precompact-hook.sh")
        os.makedirs(self.cfg, exist_ok=True)
        wr(os.path.join(self.cfg, "settings.json"), json.dumps({"hooks": {"Stop": [{"command": " ".join(old)}]}}))
        self.assertEqual(self.ok()["hooks_missing"], ["orchestrator-guard-hook.sh"])
        wr(os.path.join(self.cfg, "settings.json"), " ".join(old + ("orchestrator-guard-hook.sh",)))
        self.assertEqual(self.ok()["hooks_missing"], [])

    def test_on_asks_the_hooks_to_bind_this_session(self):
        self.ok("--dry-run")
        self.assertFalse(os.path.exists(self.state))  # a dry run writes nothing
        self.ok()
        self.assertIs(rj(self.state).get("bind_pending"), True)
        st = rj(self.state)
        st.pop("bind_pending")
        st["session_id"] = "sess_before_clear"  # what the hooks write when they bind
        wj(self.state, st)
        self.ok()  # on again, as after /clear
        st = rj(self.state)
        self.assertIs(st.get("bind_pending"), True)
        self.assertEqual(st.get("session_id"), "sess_before_clear")  # the next hook call rebinds it


RESUME = os.path.join(SCRIPTS, "orchestrator-resume-hook.sh")


class TestBashWritesToProductCode(GuardBase):
    """A write made through Bash is the same edit as one made with the file tools."""

    def in_pane(self, command, **kw):
        return self.bash(command, cwd=self.pane, **kw)

    def test_a_bash_command_that_writes_no_product_code_is_allowed(self):
        out = os.path.join(self.tmp, "out.txt")
        for command in (
            "git status", "git diff src/app.py", "ls -la src 2>/dev/null", "cat src/app.py | head -3",
            "grep -n a src/app.py 2>&1", "python3 -m pytest -q > /dev/null 2>&1",
            f"git diff > {shlex.quote(out)}", f"cp src/app.py {shlex.quote(out)}",
            "git log --oneline > plans/log.txt", "echo note >> plans/notes.md", "tee plans/a.md < /dev/null",
            "cat > plans/spec.md <<'EOF'\nTarget: src/app.py\nrun: echo x > src/app.py\nEOF",
            "cp src/app.py plans/app.copy", "sed -n '1,3p' src/app.py", "sed 's/a/b/' src/app.py",
            "mkdir -p .orca/tasks && echo '{}' > .orca/tasks/x.json",
            'echo x > "$OUT_DIR/app.py"', "echo 'a > b' && echo \"src/app.py > x\"",
            "git merge --no-ff feature", "git commit -m 'fix: a > b in src/app.py'",
            "wc -l < src/app.py", "diff <(git show HEAD:src/app.py) src/app.py",
        ):
            self.assertEqual(self.in_pane(command), "", command)

    def test_a_bash_write_outside_the_pane_is_allowed(self):
        self.assertEqual(self.bash("echo x > notes.txt && sed -i '' 's/a/b/' notes.txt"), "")  # cwd is not the pane

    def test_a_bash_write_to_product_code_is_denied(self):
        app = shlex.quote(self.src())
        for command in (
            "echo 'a = 2' > src/app.py", "echo 'b = 1' >> src/app.py", f"echo x > {app}", "echo x >src/app.py",
            "git show HEAD:src/app.py >| src/app.py", "make build &> src/app.py",
            "sed -i '' 's/1/2/' src/app.py", "sed -i.bak -e 's/1/2/' src/app.py", "sed --in-place 's/1/2/' src/app.py",
            "perl -pi -e 's/1/2/' src/app.py", "echo x | tee src/app.py", "echo x | tee -a docs/new.md",
            "cp /etc/hosts src/app.py", "mv plans/new.py src/new.py", "cat > src/new.py <<'EOF'\na = 3\nEOF",
            "cat <<'EOF' > src/new.py\na = 3\nEOF", "cd src && echo x > app.py", "ls; echo x > src/app.py; ls",
            "git apply plans/fix.patch", "patch -p1 < plans/fix.patch", 'bash -c "echo x > src/app.py"',
        ):
            reason = self.denied(self.in_pane(command))
            self.assertIn("allow-edit", reason, command)
            self.assertIn("dispatch.sh", reason, command)

    def test_the_reason_names_the_file_the_command_writes(self):
        self.assertIn("src/app.py", self.denied(self.in_pane("echo x > src/app.py")))

    def test_an_allowed_edit_also_lets_the_bash_write_through(self):
        self.assertEqual(self.orch("allow-edit", self.state, "--path", "src/app.py", "--user-said", "sửa luôn đi").returncode, 0)
        self.assertEqual(self.in_pane("sed -i '' 's/1/2/' src/app.py"), "")
        self.denied(self.in_pane("echo x > docs/readme.md"))

    def test_a_bash_write_in_another_session_is_allowed(self):
        self.assertEqual(self.in_pane("echo x > src/app.py", session="sess_other"), "")
        self.assertEqual(self.in_pane("echo x > src/app.py", handle="term_w1"), "")


class TestLargeBashCommand(GuardBase):
    def test_a_large_command_that_names_the_wait_is_denied_at_once(self):
        started = time.time()
        reason = self.denied(self.bash("echo " + "A" * 1_200_000 + "\n" + WAIT))
        self.assertLess(time.time() - started, 8)
        self.assertIn("run_in_background", reason)
        reason = self.denied(self.bash("echo '" + "a b " * 300_000 + "'\n" + WAIT))
        self.assertIn("too large", reason)

    def test_a_large_command_in_the_background_or_without_the_wait_is_allowed(self):
        self.assertEqual(self.bash("echo " + "A" * 1_200_000 + "\n" + WAIT, background=True), "")
        self.assertEqual(self.bash("echo " + "A" * 1_200_000), "")


class TestClearKeepsTheBinding(HookBase):
    """/clear starts a new Claude session id: SessionEnd (reason clear, the old id), then SessionStart (source clear)."""

    def end(self, reason="clear", session=SID):
        return self.run_hook(ASK, {"hook_event_name": "SessionEnd", "reason": reason, "session_id": session})

    def start(self, source):
        return self.run_hook(RESUME, {"hook_event_name": "SessionStart", "source": source, "session_id": "sess_new"})

    def edit(self, session):
        return self.run_hook(GUARD, {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": self.pane,
                                     "session_id": session, "tool_input": {"file_path": self.src()}})

    def test_a_clear_of_the_bound_session_binds_the_session_that_follows(self):
        self.assertEqual(self.end(), "")
        self.assertTrue(rj(self.state).get("bind_pending"))
        self.assertIn("ORCHESTRATOR ROLE ACTIVE", self.start("clear"))
        self.assertNotEqual(self.edit("sess_new"), "")
        self.assertEqual(rj(self.state).get("session_id"), "sess_new")
        self.assertEqual(self.edit(SID), "")  # the cleared session id is gone

    def test_a_clear_of_another_session_changes_nothing(self):
        before = rj(self.state)
        self.assertEqual(self.end(session="sess_other"), "")
        self.assertEqual(rj(self.state), before)
        self.assertEqual(self.start("clear"), "")  # no reminder for a session the state was never bound to
        self.assertEqual(self.edit("sess_new"), "")

    def test_an_end_that_is_no_clear_changes_nothing(self):
        before = rj(self.state)
        for reason in ("prompt_input_exit", "logout", "other", ""):
            self.assertEqual(self.end(reason=reason), "")
        self.assertEqual(rj(self.state), before)

    def test_compact_and_resume_still_print_the_reminder(self):
        for source in ("compact", "resume"):
            self.assertIn("ORCHESTRATOR ROLE ACTIVE", self.start(source))
        self.assertIn("ORCHESTRATOR ROLE ACTIVE", self.run_hook(RESUME, ""))  # no input at all, as before


ANSWER = ("Theo plan, giới hạn được tính trên từng dòng con chứ không trên cả công trình. Cột `asset_code` hiện là "
          "nvarchar(4000), còn TT 7 sau khi gộp khoảng 55.000 ký tự nên vẫn qua trần 64.000 ký tự của mỗi dòng. "
          "Vì vậy công trình có bao nhiêu mã cũng không bị vượt giới hạn của API.")


class TestAnswerNeedsALookup(StopBase):
    """An answer that states facts about the product must come from a turn that read something."""

    def turn(self, *tools, prompt="phần ký tự đang để như nào ?"):
        """A transcript whose last turn holds these tool calls: (name, input) pairs."""
        path = os.path.join(self.tmp, "transcript.jsonl")
        rows = [{"type": "user", "message": {"content": "an earlier prompt"}},
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "/x/old.cs"}}]}},
                {"type": "user", "message": {"content": [{"type": "text", "text": prompt}]}}]
        for name, inp in tools:
            rows.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}})
            rows.append({"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}})
        wr(path, "\n".join(json.dumps(r) for r in rows) + "\n")
        return path

    LEDGER = (("Bash", {"command": "python3 /s/scripts/orch_state.py request-restate '/c/st.json' r85 --text \"Trả lời\""}),
              ("Poll", {}),
              ("REPL", {"code": "await Bash({command: `python3 ${S}/scripts/orch_state.py request-close '${ST}' r85 --done \"theo plan\"`})"}),
              ("Read", {"file_path": "/c/orchestrator/ask-hook/term_self.json.txt"}))

    def test_an_answer_from_a_turn_that_read_something_is_not_blocked(self):
        for tool in (("Read", {"file_path": "/pane/backend/Snapshot.cs"}), ("Grep", {"pattern": "MaxLength"}),
                     ("Bash", {"command": "git grep -n 4000 main -- backend"}), ("Agent", {"prompt": "measure the row"}),
                     ("mcp__serena__find_symbol", {"name": "Normalizer"}),
                     ("Bash", {"command": "python3 /s/scripts/worklog.py search limit --state /c/st.json"}),
                     ("Bash", {"command": "python3 /s/scripts/orch_state.py report /c/st.json"}),
                     ("Bash", {"command": "bash /s/scripts/dispatch.sh --to term_w1 --title x"})):
            out = self.stop(ANSWER, transcript_path=self.turn(*self.LEDGER, tool))
            self.assertEqual(out, "", tool)

    def test_a_short_or_factless_message_is_not_blocked(self):
        for message in ("Đã giao cho claude-1, tôi đang chờ kết quả.", "Vâng, tôi làm ngay.",
                        "Tôi sẽ giao worker sửa phần kiểm tra của API rồi báo lại anh khi worker làm xong và tôi đã chạy "
                        "lệnh nghiệm thu. Trong lúc đó anh không cần làm gì thêm, tôi sẽ tự theo dõi và tự xử lý nếu worker "
                        "hỏi lại hoặc báo lỗi trong quá trình làm việc này."):
            self.assertEqual(self.stop(message, transcript_path=self.turn(*self.LEDGER)), "", message)

    def test_no_transcript_or_a_continued_stop_is_not_blocked(self):
        self.assertEqual(self.stop(ANSWER), "")
        self.assertEqual(self.stop(ANSWER, transcript_path=os.path.join(self.tmp, "missing.jsonl")), "")
        self.assertEqual(self.stop(ANSWER, transcript_path=self.turn(*self.LEDGER), stop_hook_active=True), "")

    def test_another_session_is_not_blocked(self):
        self.assertEqual(self.stop(ANSWER, transcript_path=self.turn(*self.LEDGER), session_id="sess_other"), "")

    def test_an_answer_from_a_turn_that_only_wrote_the_ledger_is_blocked_once(self):
        path = self.turn(*self.LEDGER)
        reason = self.blocked(self.stop(ANSWER, transcript_path=path))
        note = reason.split("read ", 1)[1].split(" with the Read tool")[0]
        text = open(note, encoding="utf-8").read()
        for want in ("read nothing", "plan", "estimate", "not checked"):
            self.assertIn(want, text)
        self.assertEqual(self.stop(ANSWER, transcript_path=path), "")  # the same message is not blocked twice

    def test_an_answer_from_a_turn_with_no_tool_call_is_blocked(self):
        self.blocked(self.stop(ANSWER, transcript_path=self.turn()))

    def test_the_fact_check_comes_before_the_wait_check_and_never_with_it(self):
        self.write_state(dispatches=[OPEN])
        out = self.stop(ANSWER, tasks=[], transcript_path=self.turn(*self.LEDGER))
        self.assertIn("read", self.blocked(out))  # one block, the fact check

    def test_a_question_block_also_asks_for_the_facts_behind_it(self):
        reason = self.blocked(self.stop(ANSWER + "\n\nq34: anh có muốn tôi giao worker làm phương án này không?",
                                        transcript_path=self.turn(("Bash", {"command": "git grep -n funding main"}))))
        note = reason.split("read ", 1)[1].split(" with the Read tool")[0]
        self.assertIn("estimate", open(note, encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
