#!/usr/bin/env bash
# OPTIONAL, Claude Code orchestrator session only. PreToolUse hook, matcher "Edit|Write|MultiEdit|NotebookEdit|Bash".
#
# Two rules of SKILL.md, held by the harness instead of by the model's memory:
# 1. The orchestrator does not edit product code. An Edit, Write, MultiEdit or NotebookEdit whose file
#    (tool_input.file_path, or notebook_path) is inside the pane (state pane_path; real paths compared)
#    is denied, unless it is:
#    - under plans/: the outcome (plans/<slug>/outcome.md), the session handoff
#      (plans/handoffs/session-handoff.md), the page /ak-preview writes for a plan (plans/visuals/),
#      and a Task spec the orchestrator writes before dispatch.sh --spec-file;
#    - under .orca/: the worker contract and the Task checklists and reports (install-worker-contract.sh,
#      init-checklist.py), which scope-check.py already leaves out of a Task's scope;
#    - recorded with orch_state.py allow-edit <state> --path <path or glob> --user-said "<the user's words>".
#    A path outside the pane is never denied: the project memory, the state dir, temp files, a
#    subagent's report. The config dir (${CLAUDE_CONFIG_DIR:-$HOME/.claude}) counts as outside even
#    when the pane holds it (a pane at $HOME). A pane inside the config dir (a skill repo under it) is
#    guarded like any other pane. A pane at "/" or at the config dir itself has no product code of its
#    own: nothing is denied. A pane at $HOME denies only a file inside a git work tree below $HOME (a
#    folder between the file and $HOME holds .git), so dotfiles and notes stay writable.
#    The rule holds in the orchestrator's subagents too: Claude Code runs this hook for their tool
#    calls with the parent's session_id, and a subagent that edits product code breaks the same rule.
#    Not caught: a write made through Bash (sed -i, a redirect, cp, git apply, a script). The hook sees
#    only the file tools.
# 2. No foreground wait. A Bash command that runs "<orca> orchestration check ... --wait" without
#    run_in_background is denied: in the foreground it holds the session for up to 9 minutes and dies
#    at the 10-minute tool limit, while a background run wakes the session when it returns. A check
#    without --wait, terminal wait, dispatch.sh, fresh-worker.sh and settle.sh are not matched, nor is
#    text that only mentions the wait inside one word (grep "orchestration check --wait" file), in a
#    here-document body (a spec written with cat <<EOF) or in a comment (orch_state.is_check_wait).
#
# Session: both rules hold only in the Claude session the state is bound to (orch_state.session_bound).
# on.sh, dispatch.sh and settle.sh set bind_pending; the next call of this hook (or of the Stop check of
# orchestrator-ask-hook.sh) stores its input's session_id. Another session with the same terminal
# handle (a later claude in that terminal, a stale state file of an old Run) is let through, and so is
# every call while the state holds neither, until one of those scripts runs.
#
# Deny: one JSON object {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision":
# "deny", "permissionDecisionReason": ...}}; Claude reads the reason, which names the next command.
# Every other case prints nothing and exits 0. The hook runs on every tool call of every session that
# shares settings.json, workers included: when this handle has no readable state file it exits before
# Python starts, and any error (bad input, unreadable state, no run_id) lets the call through. Python
# reads the hook input from stdin, so its size has no limit of the environment.
ME="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"
[ -n "$ME" ] || exit 0
STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${ME//:/_}.json"
[ -r "$STATE" ] || exit 0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IFS= read -r -d '' SRC <<'PY'
import fnmatch, json, os, sys

state, here = sys.argv[1], sys.argv[2]
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
ALLOWED_DIRS = ("plans", ".orca")  # see the header for where each comes from
try:
    d = json.loads(sys.stdin.read() or "{}")
    with open(state, encoding="utf-8") as f:
        st = json.load(f)
    if not isinstance(d, dict) or not isinstance(st, dict) or not st.get("run_id"):
        sys.exit(0)
    tool = d.get("tool_name")
    if tool not in FILE_TOOLS + ("Bash",):
        sys.exit(0)
    ti = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    sys.path.insert(0, here)
    import orch_state
    if not orch_state.session_bound(state, st, d.get("session_id")):
        sys.exit(0)  # another Claude session, or a state no script has bound yet
except Exception:
    sys.exit(0)


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
    sys.exit(0)


def under(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def in_work_tree_below(path, top):
    """True when a folder between path and top (top itself not counted) holds .git (a folder or a file)."""
    p = os.path.dirname(path)
    while p != top and under(p, top):
        if os.path.exists(os.path.join(p, ".git")):
            return True
        p = os.path.dirname(p)
    return False


def q(text):
    return "'" + text.replace("'", "'\\''") + "'"


if tool == "Bash":
    bg = ti.get("run_in_background")
    if orch_state.is_check_wait(ti.get("command")) and not (bg is True or str(bg).lower() == "true"):
        deny("This session is the orchestrator: run 'orchestration check --wait' only as a background command. In the "
             "foreground it holds the session for up to 9 minutes and dies at the 10-minute tool limit. Rerun the same "
             "command with run_in_background: true. The harness wakes this session when the wait returns.")
    sys.exit(0)
target, pane = ti.get("file_path") or ti.get("notebook_path"), st.get("pane_path")
if not isinstance(target, str) or not target.strip() or not isinstance(pane, str) or not pane:
    sys.exit(0)
real = os.path.realpath(os.path.join(str(d.get("cwd") or os.getcwd()), os.path.expanduser(target)))
root = os.path.realpath(pane)
config = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
if root in (os.sep, config):
    sys.exit(0)  # a pane at the root or at the config dir holds no product code of its own
if not under(real, root) or (config != root and under(config, root) and under(real, config)):
    sys.exit(0)  # a config dir that the pane holds is not product code; a pane inside the config dir is
if root == os.path.realpath(os.path.expanduser("~")) and not in_work_tree_below(real, root):
    sys.exit(0)  # a pane at home: only a repository below it holds product code
rel = os.path.relpath(real, root).replace(os.sep, "/")
if rel.split("/")[0] in ALLOWED_DIRS:
    sys.exit(0)
for e in orch_state.allowed_edits(st):
    p = str(e.get("path") or "").strip().rstrip("/")
    if p and (rel == p or rel.startswith(p + "/") or fnmatch.fnmatchcase(rel, p)):
        sys.exit(0)
deny(f"This session is the orchestrator of pane {root} and does not edit product code: {rel} is inside the pane. "
     f"Dispatch a Task for the change with bash {here}/dispatch.sh (SKILL.md, step 3). Specs, plans and notes go "
     "under plans/ or outside the pane. When the user told you to edit this file yourself, record their words first, "
     f"then retry: python3 {here}/orch_state.py allow-edit {q(state)} --path {q(rel)} --user-said \"<the user's words>\"")
PY
python3 -c "$SRC" "$STATE" "$HERE" 2>/dev/null
exit 0
