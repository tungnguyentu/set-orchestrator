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
#    A Bash command that writes such a file is denied the same way (orch_state.bash_write_targets): a
#    redirection to a file, tee, sed -i, perl -i, the destination of cp, mv, install and ln, git apply
#    and patch, also inside `bash -c`. Not caught: a path that holds a variable or a glob, a write made
#    by a script or an interpreter (python3 -c), rm, and a command of more than 50,000 characters.
# 2. No foreground wait. A Bash command that runs "<orca> orchestration check ... --wait" without
#    run_in_background is denied: in the foreground it holds the session for up to 9 minutes and dies
#    at the 10-minute tool limit, while a background run wakes the session when it returns. A check
#    without --wait, terminal wait, dispatch.sh, fresh-worker.sh and settle.sh are not matched, nor is
#    text that only mentions the wait inside one word (grep "orchestration check --wait" file), in a
#    here-document body (a spec written with cat <<EOF) or in a comment (orch_state.is_check_wait).
#    A command of more than 50,000 characters is not split (the split can outlast the hook's timeout):
#    when its text names both "orchestration" and "--wait" and it is no background command, it is denied.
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
import fnmatch, json, os, re, sys

state, here = sys.argv[1], sys.argv[2]
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
ALLOWED_DIRS = ("plans", ".orca")  # see the header for where each comes from
CODEX = os.environ.get("ORCH_HOST") == "codex"  # set by the hook command that install-codex.sh writes
PATCH_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", re.M)
try:
    d = json.loads(sys.stdin.read() or "{}")
    with open(state, encoding="utf-8") as f:
        st = json.load(f)
    if not isinstance(d, dict) or not isinstance(st, dict) or not st.get("run_id"):
        sys.exit(0)
    tool = d.get("tool_name")
    if tool not in FILE_TOOLS + ("Bash", "apply_patch"):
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


LARGE = 50000  # characters; the split of a larger command can outlast this hook's timeout
pane = st.get("pane_path")
root = os.path.realpath(pane) if isinstance(pane, str) and pane else ""
config = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
cwd = str(d.get("cwd") or os.getcwd())


def product_rel(target):
    """The path of target relative to the pane when an edit of it is an edit of product code, else None."""
    if not root or root in (os.sep, config):
        return None  # a pane at the root or at the config dir holds no product code of its own
    real = os.path.realpath(os.path.join(cwd, os.path.expanduser(target)))
    if not under(real, root) or (under(config, root) and under(real, config)):
        return None  # a config dir that the pane holds is not product code; a pane inside the config dir is
    if root == os.path.realpath(os.path.expanduser("~")) and not in_work_tree_below(real, root):
        return None  # a pane at home: only a repository below it holds product code
    rel = os.path.relpath(real, root).replace(os.sep, "/")
    if rel.split("/")[0] in ALLOWED_DIRS:
        return None
    for e in orch_state.allowed_edits(st):
        p = str(e.get("path") or "").strip().rstrip("/")
        if p and (rel == p or rel.startswith(p + "/") or fnmatch.fnmatchcase(rel, p)):
            return None
    return rel


def no_edit(rel, how):
    deny(f"This session is the orchestrator of pane {root} and does not edit product code: {how}. "
         f"Dispatch a Task for the change with bash {here}/dispatch.sh (SKILL.md, step 3). Specs, plans and notes go "
         "under plans/ or outside the pane. When the user told you to edit this file yourself, record their words first, "
         f"then retry: python3 {here}/orch_state.py allow-edit {q(state)} --path {q(rel)} --user-said \"<the user's words>\"")


if tool == "Bash":
    command = ti.get("command") if isinstance(ti.get("command"), str) else ""
    bg = ti.get("run_in_background")
    background = bg is True or str(bg).lower() == "true"
    if len(command) > LARGE:
        plain = command.translate(orch_state.UNQUOTED)
        if "orchestration" in plain and "--wait" in plain and not background and not CODEX:
            deny(f"This command is too large to check ({len(command)} characters) and names 'orchestration check "
                 "--wait'. This session is the orchestrator: run the wait as a command of its own with "
                 "run_in_background: true, and write a long text to a file with the Write tool.")
        sys.exit(0)
    if orch_state.is_check_wait(command) and not background and not CODEX:  # Codex has no background command
        deny("This session is the orchestrator: run 'orchestration check --wait' only as a background command. In the "
             "foreground it holds the session for up to 9 minutes and dies at the 10-minute tool limit. Rerun the same "
             "command with run_in_background: true. The harness wakes this session when the wait returns.")
    for written in orch_state.bash_write_targets(command, cwd):
        rel = product_rel(written)
        if rel is not None:
            no_edit(rel, f"this command writes {rel if rel != '.' else 'files of the pane (a patch)'}, which is inside the pane")
    sys.exit(0)
if tool == "apply_patch":  # Codex: the patch text names every file it adds, changes, deletes or moves
    patch = ti.get("command") if isinstance(ti.get("command"), str) else ""
    for m in PATCH_FILE.finditer(patch):
        rel = product_rel(m.group(1).strip())
        if rel is not None:
            no_edit(rel, f"{rel} is inside the pane")
    sys.exit(0)
target = ti.get("file_path") or ti.get("notebook_path")
if not isinstance(target, str) or not target.strip():
    sys.exit(0)
rel = product_rel(target)
if rel is not None:
    no_edit(rel, f"{rel} is inside the pane")
PY
python3 -c "$SRC" "$STATE" "$HERE" 2>/dev/null
exit 0
