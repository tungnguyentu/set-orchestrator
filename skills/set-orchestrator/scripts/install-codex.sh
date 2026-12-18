#!/usr/bin/env bash
# Make the set-orchestrator skill usable from a Codex session, with the hooks that keep a Codex
# orchestrator in its role: the Codex session can then be the orchestrator with $set-orchestrator on.
#
# Usage: install-codex.sh [--uninstall]
# It does two things in ${CODEX_HOME:-$HOME/.codex}:
#   skills/set-orchestrator  a symbolic link to this skill directory, so Codex runs the same scripts
#                            as Claude Code
#   hooks.json               four entries, each with ORCH_HOST=codex in its command:
#                            SessionStart (compact|resume)  orchestrator-resume-hook.sh: the role reminder
#                            UserPromptSubmit               orchestrator-ask-hook.sh: the work log lookup
#                            Stop                           orchestrator-ask-hook.sh: the lookup before a
#                                                           question, and the wait for an open Dispatch
#                            PreToolUse (Bash|apply_patch)  orchestrator-guard-hook.sh: no product edits
#                            Each is added after the entries already there, because Codex keeps its trust
#                            of a hook by the hook's position. The file is copied to
#                            hooks.json.bak-set-orchestrator before the first change.
# Codex skips a new hook until you trust it: run /hooks in a Codex session once after this script.
# An existing skills/set-orchestrator that is not a link is left alone (exit 3).
# --uninstall removes the link and the hook entries.
# Exit: 0 done; 2 bad input; 3 the target exists and is not ours; 4 hooks.json is not valid JSON.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
UNINSTALL=0
while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "install-codex.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
DEST="$CODEX_DIR/skills/set-orchestrator"
HOOKS="$CODEX_DIR/hooks.json"

if [ -e "$DEST" ] && [ ! -L "$DEST" ]; then
  echo "install-codex.sh: $DEST exists and is not a link; left alone" >&2; exit 3
fi

edit_hooks() {  # $1: add | remove
  python3 - "$HOOKS" "$1" "$DEST/scripts" <<'PY'
import json, os, shutil, sys

path, mode, scripts = sys.argv[1:4]
MARK = "/set-orchestrator/scripts/orchestrator-"


def entry(script, timeout, matcher=None):
    e = {"hooks": [{"type": "command", "command": f"ORCH_HOST=codex bash '{scripts}/{script}'", "timeout": timeout}]}
    return {"matcher": matcher, **e} if matcher else e


WANTED = {"SessionStart": entry("orchestrator-resume-hook.sh", 10, "compact|resume"),
          "UserPromptSubmit": entry("orchestrator-ask-hook.sh", 20),
          "Stop": entry("orchestrator-ask-hook.sh", 20),
          "PreToolUse": entry("orchestrator-guard-hook.sh", 10, "Bash|apply_patch")}
data = {}
if os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError:
        sys.exit(4)
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        sys.exit(4)
elif mode == "remove":
    sys.exit(0)
before = json.dumps(data, sort_keys=True)
hooks = data.setdefault("hooks", {})


def ours(e):
    return isinstance(e, dict) and any(
        isinstance(h, dict) and MARK in str(h.get("command", "")) for h in e.get("hooks") or [])


for event in sorted(set(hooks) | set(WANTED)):
    have = hooks.get(event) if isinstance(hooks.get(event), list) else []
    mine = [e for e in have if ours(e)]
    want = [WANTED[event]] if mode == "add" and event in WANTED else []
    if not mine and not want:
        continue
    new = have if mine == want else [e for e in have if not ours(e)] + want
    if new:
        hooks[event] = new
    else:
        hooks.pop(event, None)
if json.dumps(data, sort_keys=True) == before:
    sys.exit(0)
backup = path + ".bak-set-orchestrator"
if os.path.exists(path) and not os.path.exists(backup):
    shutil.copy2(path, backup)
tmp = path + ".tmp-set-orchestrator"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
    f.write("\n")
os.replace(tmp, path)
PY
}

fail_hooks() {
  [ "$1" = 4 ] && echo "install-codex.sh: $HOOKS is not valid JSON; fix it and run again" >&2
  exit "$1"
}

if [ "$UNINSTALL" = 1 ]; then
  edit_hooks remove || fail_hooks $?
  [ -L "$DEST" ] && unlink "$DEST"
  echo "install-codex.sh: removed from $CODEX_DIR"
  exit 0
fi

mkdir -p "$CODEX_DIR/skills" || exit 1
[ -L "$DEST" ] && unlink "$DEST"
ln -s "$SKILL" "$DEST" || exit 1
edit_hooks add || fail_hooks $?
echo "install-codex.sh: skill linked and four hooks added in $CODEX_DIR. Run /hooks in a Codex session and trust them, then: \$set-orchestrator on"
