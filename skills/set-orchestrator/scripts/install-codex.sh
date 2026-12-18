#!/usr/bin/env bash
# Make the set-orchestrator skill usable from a Codex session, and keep the orchestrator role after
# Codex compacts its context: the Codex session can then be the orchestrator with $set-orchestrator on.
#
# Usage: install-codex.sh [--uninstall]
# It does two things in ${CODEX_HOME:-$HOME/.codex}:
#   skills/set-orchestrator  a symbolic link to this skill directory, so Codex runs the same scripts
#                            as Claude Code
#   hooks.json               one SessionStart entry (matcher compact|resume) that runs
#                            orchestrator-resume-hook.sh. It is added after the entries already there,
#                            because Codex keeps its trust of a hook by the hook's position. The file
#                            is copied to hooks.json.bak-set-orchestrator before the first change.
# Codex skips a new hook until you trust it: run /hooks in a Codex session once after this script.
# An existing skills/set-orchestrator that is not a link is left alone (exit 3).
# --uninstall removes the link and the hook entry.
# Exit: 0 done; 2 bad input; 3 the target exists and is not ours; 4 hooks.json is not valid JSON.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
UNINSTALL=0
while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "install-codex.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
DEST="$CODEX_DIR/skills/set-orchestrator"
HOOKS="$CODEX_DIR/hooks.json"

if [ -e "$DEST" ] && [ ! -L "$DEST" ]; then
  echo "install-codex.sh: $DEST exists and is not a link; left alone" >&2; exit 3
fi

edit_hooks() {  # $1: add | remove
  python3 - "$HOOKS" "$1" "bash '$DEST/scripts/orchestrator-resume-hook.sh'" <<'PY'
import json, os, shutil, sys

path, mode, command = sys.argv[1:4]
MARK = "orchestrator-resume-hook.sh"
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
hooks = data.setdefault("hooks", {})
start = hooks.get("SessionStart")
if not isinstance(start, list):
    start = []


def ours(entry):
    return isinstance(entry, dict) and any(
        isinstance(h, dict) and MARK in str(h.get("command", "")) for h in entry.get("hooks") or [])


kept = [e for e in start if not ours(e)]
if mode == "add":
    wanted = {"matcher": "compact|resume",
              "hooks": [{"type": "command", "command": command, "timeout": 10}]}
    new = start if wanted in start and len(kept) == len(start) - 1 else kept + [wanted]
else:
    new = kept
if new == start:
    sys.exit(0)
if new:
    hooks["SessionStart"] = new
else:
    hooks.pop("SessionStart", None)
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
echo "install-codex.sh: skill linked and SessionStart hook added in $CODEX_DIR. Run /hooks in a Codex session and trust the new hook, then: \$set-orchestrator on"
