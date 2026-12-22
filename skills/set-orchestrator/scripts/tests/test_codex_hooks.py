"""The hooks in a Codex session: install-codex.sh sets ORCH_HOST=codex in each hook command.

Codex edits files with apply_patch (the patch text is tool_input.command), has no background
command, and writes its session file in another shape than Claude Code.

Run:  python3 -m unittest discover -s tests -p test_codex_hooks.py
"""
import json
import os
import unittest

from test_checklist_gate import SCRIPTS, rj, wr
from test_guard_hooks import ASK, GUARD, OPEN, WAIT, GuardBase, StopBase

RESUME = os.path.join(SCRIPTS, "orchestrator-resume-hook.sh")
FACTS = "The upload limit is 5242880 bytes and the contract file is 9835520 bytes. " * 4


class TestCodexGuard(GuardBase):
    def setUp(self):
        super().setUp()
        self.env["ORCH_HOST"] = "codex"

    def patch(self, *headers):
        body = "*** Begin Patch\n" + "\n".join(headers) + "\n@@\n-a = 1\n+a = 2\n*** End Patch\n"
        return self.tool("apply_patch", cwd=self.pane, command=body)

    def test_a_patch_of_product_code_is_denied(self):
        for headers in (("*** Update File: src/app.py",), ("*** Add File: src/new.py",),
                        ("*** Delete File: " + self.src(),),
                        ("*** Update File: plans/notes.md", "*** Move to: src/notes.md")):
            self.assertIn("does not edit product code", self.denied(self.patch(*headers)))

    def test_a_patch_of_a_plan_or_an_allowed_file_passes(self):
        self.assertEqual(self.patch("*** Add File: plans/spec.md"), "")
        self.orch("allow-edit", self.state, "--path", "src/app.py", "--user-said", "sửa luôn file này")
        self.assertEqual(self.patch("*** Update File: src/app.py"), "")

    def test_the_wait_runs_in_the_foreground_and_a_shell_write_is_still_denied(self):
        self.assertEqual(self.bash(WAIT), "")
        self.denied(self.bash("echo x > src/app.py", cwd=self.pane))
        del self.env["ORCH_HOST"]
        self.denied(self.bash(WAIT))


class TestCodexStop(StopBase):
    def setUp(self):
        super().setUp()
        self.env["ORCH_HOST"] = "codex"

    def session_file(self, *calls):
        path = os.path.join(self.tmp, "rollout.jsonl")
        rows = [{"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "cat old.py"}},
                {"type": "event_msg", "payload": {"type": "task_started"}}]
        rows += [{"type": "response_item", "payload": dict(call, status="completed")} for call in calls]
        wr(path, "".join(json.dumps(r) + "\n" for r in rows))
        return path

    def test_an_open_dispatch_blocks_the_end_of_the_turn_once(self):
        self.write_state(dispatches=[dict(OPEN)])
        reason = self.blocked(self.stop(tasks=None))
        self.assertIn("as a normal command", reason)
        self.assertNotIn("run_in_background", reason)
        self.assertEqual(self.stop(tasks=None), "")
        del self.env["ORCH_HOST"]
        os.remove(os.path.join(self.state_dir, "ask-hook", "term_self.json.wait"))
        self.assertEqual(self.stop(tasks=None), "")  # Claude Code without the task list cannot tell

    def test_facts_need_a_lookup_in_the_same_turn(self):
        looked = self.session_file({"type": "custom_tool_call", "name": "exec", "input": "wc -c contract.pdf"})
        self.assertEqual(self.stop(FACTS, tasks=None, transcript_path=looked), "")
        idle = self.session_file({"type": "function_call", "name": "wait", "arguments": '{"cell_id":"1"}'})
        self.assertIn("ask-hook", self.blocked(self.stop(FACTS, tasks=None, transcript_path=idle)))

    def test_a_question_is_looked_up_unless_the_turn_read_the_work_log(self):
        asked = "The export screen is gone from the menu. Should the export button come back there?"
        read = self.session_file({"type": "custom_tool_call", "name": "exec", "input": "python3 worklog.py search export"})
        self.assertEqual(self.stop(asked, tasks=None, transcript_path=read), "")
        self.blocked(self.stop(asked, tasks=None, transcript_path=self.session_file()))


class TestCodexPrompt(StopBase):
    def prompt(self, text):
        return self.run_hook(ASK, {"hook_event_name": "UserPromptSubmit", "prompt": text})

    def said(self):
        path = os.path.join(self.state_dir, "user-said", "term_self.jsonl")
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_a_skill_command_is_not_a_request(self):
        self.env["ORCH_HOST"] = "codex"
        self.assertEqual(self.prompt("$set-orchestrator status of the run"), "")
        self.assertEqual((rj(self.state)["requests"], self.said()), ([], ""))
        self.prompt("Add an export button to the invoice list screen")
        self.assertEqual(len(rj(self.state)["requests"]), 1)
        self.assertIn("export button", self.said())


class TestCodexReminder(StopBase):
    def test_the_reminder_names_the_codex_command(self):
        self.env["ORCH_HOST"] = "codex"
        out = self.run_hook(RESUME, {"hook_event_name": "SessionStart", "source": "compact"})
        self.assertIn("ORCHESTRATOR ROLE ACTIVE", out)
        self.assertIn("`$set-orchestrator status`", out)
        self.assertNotIn("/set-orchestrator ", out)


if __name__ == "__main__":
    unittest.main()
