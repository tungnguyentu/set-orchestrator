"""`on` fills the three roles from the open workers and opens a terminal only for a missing role."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS)
import roles  # noqa: E402


def row(n, agent, **kw):
    return dict({"handle": f"term_{n}", "agent": agent, "title": f"{agent}-{n}", "samePane": True,
                 "connected": True, "self": False}, **kw)


def summary(p):
    return (p["planner"] and p["planner"]["handle"], p["evaluator"] and p["evaluator"]["handle"],
            [g["handle"] for g in p["generators"]], p["open_spec"])


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TestRolePlan(unittest.TestCase):
    def plan(self, rows, state=None, launch=None):
        return roles.plan(rows, state or {}, launch or {})

    def test_decision_table(self):
        cases = [
            ("empty pane", [], (None, None, [], "codex,claude:2")),
            ("one claude builds, a second one is opened to check", [row(1, "claude")],
             (None, None, ["term_1"], "codex,claude")),
            ("one codex", [row(1, "codex")], ("term_1", None, [], "claude:2")),
            ("codex and claude", [row(1, "codex"), row(2, "claude")], ("term_1", None, ["term_2"], "claude")),
            ("codex and two claude: the last claude checks", [row(1, "codex"), row(2, "claude"), row(3, "claude")],
             ("term_1", "term_3", ["term_2"], "")),
            ("antigravity builds", [row(1, "codex"), row(2, "claude"), row(3, "antigravity")],
             ("term_1", None, ["term_2", "term_3"], "claude")),
            ("two codex", [row(1, "codex"), row(2, "codex")], ("term_1", None, ["term_2"], "claude")),
            ("opencode builds", [row(1, "opencode"), row(2, "codex"), row(3, "claude"), row(4, "claude")],
             ("term_2", "term_4", ["term_1", "term_3"], "")),
            ("three claude", [row(1, "claude"), row(2, "claude"), row(3, "claude")],
             (None, "term_3", ["term_1", "term_2"], "codex")),
            ("two codex and claude", [row(1, "codex"), row(2, "codex"), row(3, "claude")],
             ("term_1", None, ["term_2", "term_3"], "claude")),
        ]
        for name, rows, want in cases:
            with self.subTest(name):
                self.assertEqual(summary(self.plan(rows)), want)

    def test_the_planner_is_the_one_dispatch_sh_locks(self):
        import orch_state
        for rows in ([row(1, "codex")], [row(1, "codex"), row(2, "claude")], [row(1, "codex"), row(2, "codex")],
                     [row(1, "opencode"), row(2, "codex"), row(3, "claude")],
                     [row(1, "codex"), row(2, "codex"), row(3, "claude")], [row(1, "claude"), row(2, "claude")]):
            p = self.plan(rows)
            roster = [dict(r, **({"role": "evaluator"} if r["handle"] == p["set_evaluator"] else
                                 {"role": "planner"} if r["handle"] == p["set_planner"] else {})) for r in rows]
            locked, _ = orch_state.planner({"roster": roster})
            self.assertEqual(locked and locked["handle"], p["planner"] and p["planner"]["handle"], rows)

    def test_full_pane_opens_nothing_and_marks_the_evaluator_once(self):
        rows = [row(1, "codex"), row(2, "claude"), row(3, "claude"), row(4, "opencode")]
        p = self.plan(rows)
        self.assertEqual((p["missing"], p["open"], p["set_evaluator"]), ([], [], "term_3"))
        marked = {"roster": [{"handle": "term_3", "role": "evaluator"}]}
        self.assertIsNone(self.plan(rows, marked)["set_evaluator"])

    def test_the_marked_evaluator_is_kept(self):
        rows = [row(1, "codex"), row(2, "codex"), row(3, "claude")]
        p = self.plan(rows, {"roster": [{"handle": "term_1", "role": "evaluator"}]})
        self.assertEqual(summary(p), ("term_2", "term_1", ["term_3"], ""))

    def test_other_panes_self_and_plain_shells_are_not_workers(self):
        rows = [row(1, "codex", samePane=False), row(2, "claude", self=True), row(3, ""),
                row(4, "claude", connected=False)]
        self.assertEqual(summary(self.plan(rows)), (None, None, [], "codex,claude:2"))

    def test_a_busy_worker_still_fills_its_role(self):
        self.assertEqual(self.plan([row(1, "codex", busy=True, eligible=False), row(2, "claude")])["missing"],
                         ["evaluator"])

    def test_need_command_lists_only_agents_without_a_saved_command(self):
        p = self.plan([], launch={"commands": {"codex": {"command": "codex --yolo"}}})
        self.assertEqual(p["need_command"], ["claude"])
        p = self.plan([], launch={"commands": {"codex": {"command": ""}, "claude": {"command": "x"}}})
        self.assertEqual(p["need_command"], [])

    def test_the_user_picks_the_agent_of_each_role(self):
        launch = {"roles": {"planner": "claude", "evaluator": "opencode", "generator": "grok", "boss": "pi"}}
        p = self.plan([], launch=launch)
        self.assertEqual(p["roles"], {"planner": "claude", "evaluator": "opencode", "generator": "grok"})
        self.assertEqual(p["open_spec"], "claude,opencode,grok")
        rows = [row(1, "codex"), row(2, "claude"), row(3, "opencode"), row(4, "grok")]
        p = self.plan(rows, launch=launch)
        self.assertEqual(summary(p), ("term_2", "term_3", ["term_1", "term_4"], ""))
        self.assertEqual((p["set_planner"], p["set_evaluator"]), ("term_2", "term_3"))

    def test_one_agent_type_for_two_roles_takes_two_workers(self):
        launch = {"roles": {"evaluator": "codex"}}
        self.assertEqual(self.plan([], launch=launch)["open_spec"], "codex:2,claude")
        p = self.plan([row(1, "codex"), row(2, "codex"), row(3, "claude")], launch=launch)
        self.assertEqual(summary(p), ("term_1", "term_2", ["term_3"], ""))

    def test_a_marked_planner_is_kept(self):
        rows = [row(1, "codex"), row(2, "claude"), row(3, "claude"), row(4, "claude")]
        p = self.plan(rows, {"roster": [{"handle": "term_3", "role": "planner"}]})
        self.assertEqual(summary(p), ("term_3", "term_4", ["term_1", "term_2"], ""))
        self.assertIsNone(p["set_planner"])


class TestLaunchCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        with open(os.path.join(self.tmp, ".bashrc"), "w") as f:
            f.write("alias cc2='CLAUDE_CONFIG_DIR=~/.acc1 cc-launch --skip'\n")
        self.launch = os.path.join(self.tmp, "cfg", "launch.json")
        self.environ = dict(os.environ, ORCH_LAUNCH_FILE=self.launch, SHELL="/bin/bash", HOME=self.tmp)

    def run_roles(self, *args, inp=None):
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, "roles.py"), *args], env=self.environ,
                              input=inp, capture_output=True, text=True)

    def test_set_get_and_default(self):
        self.assertEqual(self.run_roles("launch-get", "codex").stdout.strip(), "")
        self.assertEqual(self.run_roles("launch-set", "codex", "codex --yolo").stdout.strip(), "codex --yolo")
        self.assertEqual(self.run_roles("launch-get", "codex").stdout.strip(), "codex --yolo")
        self.assertEqual(self.run_roles("launch-set", "claude", "default").stdout.strip(), "default")
        self.assertEqual(self.run_roles("launch-get", "claude").stdout.strip(), "")
        p = json.loads(self.run_roles("plan", "--roster", "-", inp="[]").stdout)
        self.assertEqual((p["open_spec"], p["need_command"]), ("codex,claude:2", []))
        self.assertEqual(self.run_roles("launch-set", "vim", "vim").returncode, 2)

    def test_role_set_is_remembered(self):
        out = json.loads(self.run_roles("role-set", "evaluator", "opencode").stdout)
        self.assertEqual(out, {"planner": "codex", "evaluator": "opencode", "generator": "claude"})
        self.run_roles("launch-set", "codex", "codex --yolo")  # another write keeps the roles
        p = json.loads(self.run_roles("plan", "--roster", "-", inp="[]").stdout)
        self.assertEqual((p["roles"]["evaluator"], p["open_spec"]), ("opencode", "codex,opencode,claude"))
        self.assertEqual(self.run_roles("role-set", "boss", "claude").returncode, 2)
        self.assertEqual(self.run_roles("role-set", "planner", "vim").returncode, 2)

    def test_an_alias_is_stored_expanded(self):
        out = self.run_roles("launch-set", "claude", "cc2 --model opus").stdout.strip()
        self.assertEqual(out, "CLAUDE_CONFIG_DIR=~/.acc1 cc-launch --skip --model opus")
        saved = json.loads(read(self.launch))["commands"]["claude"]
        self.assertEqual(saved["as_typed"], "cc2 --model opus")

    def test_plan_reads_the_pane_roster_output(self):
        doc = {"pane": "/p", "terminals": [row(1, "codex"), row(2, "claude"), row(9, "claude", samePane=False)]}
        p = json.loads(self.run_roles("plan", "--roster", "-", inp=json.dumps(doc)).stdout)
        self.assertEqual((p["missing"], p["open_spec"]), (["evaluator"], "claude"))

    def test_open_agents_uses_the_saved_command_and_keeps_the_model_flags(self):
        self.run_roles("launch-set", "codex", "codex --yolo")
        orca = os.path.join(self.tmp, "fake-orca")
        log = os.path.join(self.tmp, "orca.log")
        with open(orca, "w") as f:
            f.write('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "' + log + '"\n'
                    'case "$1 $2" in\n "terminal create") echo \'{"result":{"handle":"term_new"}}\' ;;\n'
                    ' "terminal show") case "$(grep -c "terminal create" "' + log + '")" in\n'
                    '   1) echo \'{"result":{"terminal":{"agentIdentity":"codex"}}}\' ;;\n'
                    '   *) echo \'{"result":{"terminal":{"agentIdentity":"claude"}}}\' ;; esac ;;\n'
                    ' *) echo "{}" ;;\nesac\n')
        os.chmod(orca, os.stat(orca).st_mode | stat.S_IEXEC)
        r = subprocess.run(["bash", os.path.join(SCRIPTS, "open-agents.sh"), "--pane", self.tmp, "--orca", orca,
                            "--open", "codex@gpt-5/high,claude@sonnet"], env=self.environ, capture_output=True,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        created = [line for line in read(log).splitlines() if line.startswith("terminal create")]
        self.assertIn("--command codex --yolo -m gpt-5 -c model_reasoning_effort=high", created[0])
        self.assertIn("--permission-mode auto --model sonnet", created[1])


if __name__ == "__main__":
    unittest.main()
