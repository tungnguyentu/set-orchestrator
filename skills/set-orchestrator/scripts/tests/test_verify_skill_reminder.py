"""The orchestrator is told to create the verification skill when the project has none."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS)
import verify_skill  # noqa: E402


class TestVerifySkillReminder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pane = os.path.join(self.tmp, "pane")
        os.makedirs(self.pane)
        self.state_path = os.path.join(self.tmp, "cfg", "orchestrator", "term_self.json")
        os.makedirs(os.path.join(os.path.dirname(self.state_path), "briefs"))
        self.state = {"run_id": "run1", "pane_path": self.pane, "dispatches": []}

    def line(self):
        return verify_skill.reminder(self.state, self.state_path)

    def add_task(self, task, ownership, status="dispatched"):
        self.state["dispatches"].append({"task_id": task, "status": status})
        with open(os.path.join(os.path.dirname(self.state_path), "briefs", task + ".txt"), "w") as f:
            f.write(f"=== TASK ===\nGoal: x\nOwnership: {ownership}\n")

    def test_no_skill_asks_for_the_task(self):
        self.assertIn("dispatch the Task verification-skill-<app> now", self.line())

    def test_existing_skill_is_silent(self):
        d = os.path.join(self.pane, ".claude", "skills", "verify-shop")
        os.makedirs(d)
        self.assertNotEqual(self.line(), "")  # a directory without SKILL.md is not a skill
        open(os.path.join(d, "SKILL.md"), "w").close()
        self.assertEqual(self.line(), "")

    def test_a_task_that_owns_the_skill_is_enough(self):
        self.add_task("t1", "src/app.py")
        self.assertNotEqual(self.line(), "")
        self.add_task("t2", ".claude/skills/verify-shop/")
        self.assertEqual(self.line(), "")

    def test_an_abandoned_task_does_not_count(self):
        self.add_task("t1", ".claude/skills/verify-shop/", status="abandoned")
        self.assertNotEqual(self.line(), "")

    def test_no_run_or_unknown_pane_is_silent(self):
        self.state["pane_path"] = os.path.join(self.tmp, "gone")
        self.assertEqual(self.line(), "")
        self.state.update(pane_path=self.pane, run_id="")
        self.assertEqual(self.line(), "")

    def test_ask_hook_prints_it_on_a_prompt(self):
        with open(self.state_path, "w") as f:
            json.dump(self.state, f)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "cfg"), ORCA_TERMINAL_HANDLE="term_self")
        env.pop("ORCA_AGENT_SESSION_ID", None)
        r = subprocess.run(["bash", os.path.join(SCRIPTS, "orchestrator-ask-hook.sh")], cwd=self.tmp, env=env,
                           input=json.dumps({"hook_event_name": "UserPromptSubmit",
                                             "prompt": "thêm nút xuất báo cáo cho trang chi phí"}),
                           capture_output=True, text=True)
        self.assertIn("no verify-<app> skill", r.stdout)


if __name__ == "__main__":
    unittest.main()
