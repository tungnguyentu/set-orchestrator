#!/usr/bin/env bash
# Open agent terminals in the orchestrator's pane, each started with its
# bypass-permissions flag, and wait until Orca reports the agent identity.
#
# Usage: open-agents.sh --pane <worktreePath> --open <spec> [--next <n>] [--orca <exe>] [--state <state file>]
#   --open   comma list of <agent>[:<count>][@<model>[/<effort>]], agents: claude, grok, codex, agy, pi, opencode
#            OpenCode takes its model as provider/model and has no effort: opencode@anthropic/claude-sonnet-4-5
#            e.g. claude:2@sonnet,claude@opus/high,codex. Without @model the agent uses its default.
#   --next   first number to use in the "<agent>-<n>" title (default 1)
#   --state  the orchestrator's state file: each terminal created goes into opened[] (so `off` closes it),
#            and each one that came up into roster[] with its agent, title, model and effort (orch_state.py
#            opened-add, under the state lock). A missing file is exit 2 before anything opens. An agent other
#            than Claude opened without @model gets model "unknown" (standard tier). A Claude agent opened
#            without @model gets no model: record it with orch_state.py roster-set before its first dispatch.
# Orca executable: --orca, else orch_state.py orca-exe (the lookup every script shares).
# Prints one JSON object per line: {"handle","agent","title","ok","error","model","effort"}.
# Exit 0 when every requested terminal reports an agent identity, 1 otherwise.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ORCA=""; STATE=""
PANE=""; SPEC=""; NEXT=1
while [ $# -gt 0 ]; do
  case "$1" in
    --pane) PANE="$2"; shift 2 ;;
    --open) SPEC="$2"; shift 2 ;;
    --next) NEXT="$2"; shift 2 ;;
    --orca) ORCA="$2"; shift 2 ;;
    --state) STATE="$2"; shift 2 ;;
    *) echo "open-agents.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$PANE" ] && [ -n "$SPEC" ] || { echo "open-agents.sh: --pane and --open are required" >&2; exit 2; }
if [ -n "$STATE" ] && [ ! -f "$STATE" ]; then
  echo "open-agents.sh: state file not found: $STATE; nothing opened. Pass the file on.sh created (its 'state' field), or run on.sh first" >&2
  exit 2
fi
[ -n "$ORCA" ] || ORCA="$(python3 "$HERE/orch_state.py" orca-exe)"

# Launch commands. Claude starts in auto mode (bypass is disabled in the global
# settings); the others keep their bypass flag. Pi has no permission prompts and so
# no flag; its effort is --thinking. ORCH_PI_CMD replaces the command "pi", for a
# machine where the default node is older than Pi needs (Node 22.19), for example
# ORCH_PI_CMD="/opt/homebrew/bin/node /opt/homebrew/bin/pi". CC_LAUNCH keeps the shared
# Serena wrapper when it is installed; CLAUDE_CONFIG_DIR is inherited from the
# orchestrator so the worker uses the same account.
# OpenCode starts with --auto (it approves every permission that its configuration does not deny). Its
# installer puts the binary in ~/.opencode/bin, which is not always on PATH; ORCH_OPENCODE_CMD replaces it.
OC_CMD="${ORCH_OPENCODE_CMD:-}"
if [ -z "$OC_CMD" ]; then
  if command -v opencode >/dev/null 2>&1 || [ ! -x "$HOME/.opencode/bin/opencode" ]; then OC_CMD="opencode"; else OC_CMD="$HOME/.opencode/bin/opencode"; fi
fi
CC_LAUNCH="$HOME/.local/bin/cc-launch"
[ -x "$CC_LAUNCH" ] || CC_LAUNCH="claude"
# The user's own launch command for an agent type (roles.py launch-set, for example `cc2` or
# `codex --yolo`) replaces the built-in command and its permission flag; model and effort are still added.
launch_cmd() {  # <agent> [model] [effort]
  local m="${2:-}" e="${3:-}" a="$1" own=""
  [ "$a" = antigravity ] && a=agy
  own="$(python3 "$HERE/roles.py" launch-get "$a" 2>/dev/null || true)"
  case "$a" in
    claude) printf '%s%s%s' "${own:-${CLAUDE_CONFIG_DIR:+CLAUDE_CONFIG_DIR=$CLAUDE_CONFIG_DIR }$CC_LAUNCH --permission-mode auto}" "${m:+ --model $m}" "${e:+ --effort $e}" ;;
    grok) printf '%s%s%s' "${own:-grok --permission-mode bypassPermissions}" "${m:+ -m $m}" "${e:+ --effort $e}" ;;
    codex) printf '%s%s%s' "${own:-codex --dangerously-bypass-approvals-and-sandbox}" "${m:+ -m $m}" "${e:+ -c model_reasoning_effort=$e}" ;;
    agy) printf '%s%s%s' "${own:-agy --dangerously-skip-permissions}" "${m:+ --model $m}" "${e:+ --effort $e}" ;;
    pi) printf '%s%s%s' "${own:-${ORCH_PI_CMD:-pi}}" "${m:+ --model $m}" "${e:+ --thinking $e}" ;;
    opencode) printf '%s%s' "${own:-$OC_CMD --auto}" "${m:+ -m $m}" ;;
    *) return 1 ;;
  esac
}
# Model and effort end up inside a shell command line, so only plain id characters pass.
safe_id() { case "$1" in ''|*[!A-Za-z0-9._\[\]-]*) return 1 ;; esac; }
identity_of() {  # agentIdentity Orca reports for the agent id
  case "$1" in agy) echo antigravity ;; *) echo "$1" ;; esac
}

json_field() { python3 -c 'import json,sys; d=json.load(sys.stdin)
for k in sys.argv[1].split("."):
    d = d.get(k) if isinstance(d, dict) else None
print("" if d is None else d)' "$1" 2>/dev/null; }

# --state: record a created terminal (opened[] only with --failed, else its roster row too)
record() {  # <handle> <agent> <title> <model> <effort> [--failed]
  [ -n "$STATE" ] || return 0
  python3 "$HERE/orch_state.py" opened-add "$STATE" "$1" --agent "$2" --title "$3" --model "$4" --effort "$5" ${6:+"$6"} \
    || { echo "open-agents.sh: could not record $1 in $STATE; add it to opened[] and roster[] by hand" >&2; rc=1; }
}

emit() { python3 -c 'import json,sys; a=sys.argv+["",""]; print(json.dumps(dict(zip(["handle","agent","title","ok","error","model","effort"], [a[1], a[2], a[3], a[4]=="1", a[5], a[6], a[7]]))))' "$@"; }

rc=0; n="$NEXT"
IFS=',' read -r -a items <<< "$SPEC"
for item in "${items[@]}"; do
  base="${item%%@*}"; model=""; effort=""
  if [ "$item" != "$base" ]; then
    model="${item#*@}"
    if [ "${base%%:*}" = opencode ]; then
      # provider/model is one model id for OpenCode, and it has no effort flag
      case "$model" in
        */*/*) emit "" "$base" "" 0 "OpenCode takes <provider>/<model> and no effort in '$item'"; rc=1; continue ;;
        */*) if ! safe_id "${model%%/*}" || ! safe_id "${model#*/}"; then emit "" "$base" "" 0 "bad model in '$item' (use opencode@<provider>/<model>)"; rc=1; continue; fi ;;
        *) emit "" "$base" "" 0 "OpenCode needs <provider>/<model> in '$item' (list them with: opencode models)"; rc=1; continue ;;
      esac
    elif case "$model" in */*) effort="${model#*/}"; model="${model%%/*}" ;; esac; ! safe_id "$model" || { [ -n "$effort" ] && ! safe_id "$effort"; }; then
      emit "" "$base" "" 0 "bad model or effort in '$item' (use <agent>[:<count>][@<model>[/<effort>]])"; rc=1; continue
    fi
  fi
  agent="${base%%:*}"; count=1
  [ "$base" != "$agent" ] && count="${base#*:}"
  case "$count" in ''|*[!0-9]*) emit "" "$agent" "" 0 "bad count in '$item'"; rc=1; continue ;; esac
  cmd="$(launch_cmd "$agent" "$model" "$effort")" || { emit "" "$agent" "" 0 "unknown agent id (use claude, grok, codex, agy, pi, opencode)"; rc=1; continue; }
  want="$(identity_of "$agent")"
  i=0
  while [ "$i" -lt "$count" ]; do
    i=$((i+1)); title="$want-$n"; n=$((n+1))
    out="$("$ORCA" terminal create --worktree "path:$PANE" --title "$title" --command "$cmd" --json 2>&1)"
    h="$(printf '%s' "$out" | json_field result.handle)"
    [ -n "$h" ] || h="$(printf '%s' "$out" | json_field result.terminal.handle)"
    [ -n "$h" ] || h="$(printf '%s' "$out" | json_field handle)"
    if [ -z "$h" ]; then emit "" "$want" "$title" 0 "terminal create failed: $(printf '%s' "$out" | head -c 300)" "$model" "$effort"; rc=1; continue; fi
    record "$h" "$want" "$title" "$model" "$effort" --failed   # in opened[] at once, so `off` closes it whatever happens next
    "$ORCA" terminal wait --terminal "$h" --for tui-idle --timeout-ms 90000 --json >/dev/null 2>&1
    got=""
    for _ in 1 2 3 4 5 6; do
      got="$("$ORCA" terminal show --terminal "$h" --json 2>/dev/null | json_field result.terminal.agentIdentity)"
      [ -n "$got" ] && break; sleep 2
    done
    # roster model: dispatch.sh needs one. Another agent opened without @model is "unknown" (standard tier);
    # a Claude agent's model is read from its status line and recorded with roster-set (on.sh names the command)
    rmodel="$model"; [ -n "$rmodel" ] || [ "$want" = claude ] || rmodel=unknown
    if [ "$got" = "$want" ]; then record "$h" "$want" "$title" "$rmodel" "$effort"; emit "$h" "$want" "$title" 1 "" "$model" "$effort"
    else emit "$h" "$want" "$title" 0 "agentIdentity is '${got:-none}' after 90 s; the launch command may have failed: $cmd" "$model" "$effort"; rc=1; fi
  done
done
exit "$rc"
