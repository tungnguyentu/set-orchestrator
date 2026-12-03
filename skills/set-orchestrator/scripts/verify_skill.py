#!/usr/bin/env python3
"""Does the pane's project have a verification skill (verify-<app>)?

  verify_skill.py STATE      print the reminder line when the project has none and no Task creates one;
                             print nothing otherwise. Always exit 0.

Used by the orchestrator hooks, so the orchestrator dispatches the Task that creates the skill
and does not only tell the user that the skill is missing (the user's decision, 2026-12-03).
"""
import glob
import json
import os
import subprocess
import sys

BASES = (".claude", ".cursor", ".agents", ".codex")


def roots(pane):
    """The pane's checkout, then the main repository when the pane is a git worktree."""
    out = [pane]
    try:
        common = subprocess.run(["git", "-C", pane, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, timeout=5).stdout.decode().strip()
        main = os.path.dirname(common) if common else ""
        if main and main not in out:
            out.append(main)
    except Exception:
        pass
    return out


def find(pane):
    """Directories of verify-* skills that have a SKILL.md."""
    return [d for r in roots(pane) for b in BASES for d in sorted(glob.glob(os.path.join(r, b, "skills", "verify-*")))
            if os.path.isfile(os.path.join(d, "SKILL.md"))]


def task_exists(state, state_path):
    """True when a Task of this Run that was not given up owns a verify-* skill directory (its brief says so)."""
    briefs = os.path.join(os.path.dirname(os.path.abspath(state_path)), "briefs")
    for d in state.get("dispatches") or []:
        if not isinstance(d, dict) or d.get("status") == "abandoned":
            continue
        try:
            with open(os.path.join(briefs, f"{d.get('task_id')}.txt"), encoding="utf-8") as f:
                if any(l.startswith("Ownership:") and "skills/verify-" in l for l in f):
                    return True
        except OSError:
            pass
    return False


def reminder(state, state_path):
    """The line for the orchestrator, or '' when a skill exists, a Task creates one, or the pane is unknown."""
    pane = str(state.get("pane_path") or "")
    if not state.get("run_id") or not os.path.isdir(pane) or find(pane) or task_exists(state, state_path):
        return ""
    return ("This project has no verify-<app> skill and no Task creates one. Do not tell the user that workers "
            "cannot run the application: dispatch the Task verification-skill-<app> now, before any Task that "
            "changes something a user can see, and do not ask first (coordinator-loop.md, \"Agents verify, the "
            "user does not\"). It goes to a generator, not to the planner or the evaluator. Other Tasks that do "
            "not need the application may run in parallel.")


if __name__ == "__main__":
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            line = reminder(json.load(f) or {}, sys.argv[1])
        if line:
            print(line)
    except Exception:
        pass
