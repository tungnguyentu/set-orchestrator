#!/usr/bin/env python3
"""Which roles of a Run are filled by the pane's open workers, what to open for the rest, and the
launch command the user wants for each agent type.

  roles.py plan --roster FILE|- [--state STATE]
        FILE is the output of `pane-roster.py --json`. Prints one JSON object:
        planner, evaluator, generators (rows of the pane), set_evaluator (handle to mark with
        `orch_state.py roster-set <state> <handle> --role evaluator`, or null), missing (roles with
        no worker), open (one {role, agent} per terminal to open), open_spec (for open-agents.sh
        --open), need_command (agent types to open that have no saved launch command: ask the user).
  roles.py launch-get AGENT            print the saved launch command ('' when none or "default")
  roles.py launch-set AGENT COMMAND    save it. COMMAND is what the user types, for example `cc2` or
                                       `codex --yolo`; a shell alias is stored expanded, because a
                                       new terminal does not always load aliases. COMMAND `default`
                                       means the command built into open-agents.sh.
  roles.py launch-list                 print the saved commands as JSON

The file is ${ORCH_LAUNCH_FILE:-$HOME/.config/set-orchestrator/launch.json}: per machine, outside
every repository. Its optional "roles" object picks the agent type opened for a missing evaluator or
generator ({"evaluator": "agy", "generator": "claude"}; never codex); the planner is always Codex.

Rules (the user's decisions): the planner is the first Codex worker that is not the evaluator; the
evaluator is the worker marked in the state file, else a worker that is neither Codex nor Claude
(Antigravity, which runs Gemini, OpenCode, Grok, Pi), else the last Claude worker when two or more are
open, and never a Codex worker, because the user's Codex usage is limited and Codex only plans; every other worker
is a generator, and a Run needs at least one.
"""
import json
import os
import re
import subprocess
import sys

OPEN_DEFAULT = {"planner": "codex", "evaluator": "agy", "generator": "claude"}
AGENTS = ("claude", "codex", "grok", "agy", "pi", "opencode")


def launch_file():
    return os.environ.get("ORCH_LAUNCH_FILE") or os.path.expanduser("~/.config/set-orchestrator/launch.json")


def load_launch():
    try:
        with open(launch_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def kind(row):
    return str(row.get("agent") or "").lower()


def plan(rows, state, launch):
    workers = [r for r in rows if isinstance(r, dict) and r.get("handle") and r.get("agent")
               and r.get("samePane", True) and r.get("connected", True) and not r.get("self")]
    marked = {r.get("handle") for r in (state.get("roster") or [])
              if isinstance(r, dict) and r.get("role") == "evaluator"}
    evaluator = next((w for w in workers if w["handle"] in marked), None)
    set_evaluator = None
    if evaluator is None:
        other = [w for w in workers if not kind(w).startswith(("codex", "claude"))]
        claude = [w for w in workers if kind(w).startswith("claude")]
        evaluator = other[0] if other else claude[-1] if len(claude) > 1 else None
        set_evaluator = evaluator["handle"] if evaluator else None
    planner = next((w for w in workers if kind(w).startswith("codex") and w is not evaluator), None)
    generators = [w for w in workers if w is not planner and w is not evaluator]
    missing = [role for role, got in (("planner", planner), ("evaluator", evaluator), ("generator", generators))
               if not got]
    agent_for = dict(OPEN_DEFAULT)
    for role, agent in (launch.get("roles") or {}).items():
        if role in ("evaluator", "generator") and agent in AGENTS and agent != "codex":
            agent_for[role] = agent
    to_open = [{"role": role, "agent": agent_for[role]} for role in missing]
    counts = {}
    for o in to_open:
        counts[o["agent"]] = counts.get(o["agent"], 0) + 1
    commands = launch.get("commands") or {}

    def slim(w):
        return {"handle": w["handle"], "agent": w["agent"], "title": w.get("title") or ""} if w else None

    return {"planner": slim(planner), "evaluator": slim(evaluator), "generators": [slim(w) for w in generators],
            "set_evaluator": set_evaluator, "missing": missing, "open": to_open,
            "open_spec": ",".join(a if n == 1 else f"{a}:{n}" for a, n in counts.items()),
            "need_command": [a for a in counts if a not in commands]}


def expand_alias(command):
    """The command with a leading shell alias replaced by its definition (the user's login shell is asked)."""
    word = command.split()[0] if command.split() else ""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", word):
        return command
    shell = os.environ.get("SHELL") or "/bin/sh"
    try:
        out = subprocess.run([shell, "-ic", f"alias {word}"], capture_output=True, timeout=15,
                             stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace")
    except Exception:
        return command
    for line in out.splitlines():
        m = re.match(rf"(?:alias )?{re.escape(word)}=(.*)$", line.strip())
        if m:
            body = m.group(1).strip()
            if len(body) >= 2 and body[0] == body[-1] and body[0] in "'\"":
                body = body[1:-1]
            return body + command[len(word):] if body else command
    return command


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "plan":
        opts = {"--roster": "", "--state": ""}
        for i in range(2, len(argv) - 1, 2):
            if argv[i] in opts:
                opts[argv[i]] = argv[i + 1]
        if not opts["--roster"]:
            print("plan: --roster FILE|- is required", file=sys.stderr)
            return 2
        raw = sys.stdin.read() if opts["--roster"] == "-" else open(opts["--roster"], encoding="utf-8").read()
        rows = json.loads(raw)
        rows = rows.get("rows") or rows.get("terminals") or [] if isinstance(rows, dict) else rows
        state = {}
        if opts["--state"] and os.path.isfile(opts["--state"]):
            with open(opts["--state"], encoding="utf-8") as f:
                state = json.load(f) or {}
        print(json.dumps(plan(rows, state, load_launch()), ensure_ascii=False))
        return 0
    if cmd == "launch-list":
        print(json.dumps(load_launch(), ensure_ascii=False, indent=1))
        return 0
    if cmd == "launch-get" and len(argv) == 3:
        print(((load_launch().get("commands") or {}).get(argv[2]) or {}).get("command") or "")
        return 0
    if cmd == "launch-set" and len(argv) >= 4:
        agent, typed = argv[2], " ".join(argv[3:]).strip()
        if agent not in AGENTS or not typed or "\n" in typed:
            print(f"launch-set: agent must be one of {', '.join(AGENTS)} and the command one line", file=sys.stderr)
            return 2
        d = load_launch()
        command = "" if typed == "default" else expand_alias(typed)
        d.setdefault("commands", {})[agent] = {"command": command, "as_typed": typed}
        os.makedirs(os.path.dirname(launch_file()), exist_ok=True)
        tmp = launch_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, launch_file())
        print(command or "default")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
