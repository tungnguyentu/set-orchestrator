#!/usr/bin/env bash
# Coordinator gate after worker_done: verify one Task against the TRUSTED specHash in the state file.
#
# Usage:
#   settle.sh --task <task id> [--from <self handle> | --state <state file>] [--rename-back]
#             [--allow-protected <path>]... [--no-acceptance] [--no-report] [--orca <exe>]
#             [--allow-gate-change] [--accept-scope "<reason>"]
#             [--accept-partial "<reason>"] [--follow-up <task id>]
#
# Reads dispatches[] entry <task id> from ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self>.json,
# runs verify-checklist.py --checklist <entry.checklist> --expect-spec-hash <entry.spec_hash>
# --protected-diff --rerun-acceptance --cwd <entry.pane> [--require-report <entry.report>],
# then sets the entry's status to "settled" (gate passed) or "verify_failed", settled time and a verify summary
# (errors, warnings, unverifiedItems). A missing spec_hash in the entry is a failure, never a skip.
# --rename-back renames the worker tab back to entry.base_title (its roster title).
# Gate integrity: the entry's gate_hash names the frozen copy <state dir>/gate/<hash>/ made by
# dispatch.sh. Run THAT copy (dispatch.sh prints its path as "settle"); this script re-executes
# itself from there when started from the skill dir. Before verifying it checks that the copy
# still matches its hash and that the skill dir's gate scripts (which the worker's orca-done.sh
# ran) equal the copy; either difference fails the Task (--allow-gate-change turns the second
# into a warning when you changed the skill yourself). A missing gate_hash is a failure.
# Scope: after a passed gate it runs scope-check.py (frozen with the gate). Committed files outside the
# Task's Ownership fail the Task (errors "scope: ...") until you judged each one and rerun with
# --accept-scope "<reason>", which is stored as verify.scope_accepted. No data for the check: a warning.
# Worker's open items: the report (entry.report, read whether or not --no-report is given) may carry
# notDone[] and questions[] from orca-done.sh --not-done / --question. Any entry there fails the Task
# (RC=2, error "worker left N item(s) not done or open: ...") until you judged them and rerun with
# --accept-partial "<reason>" (you accept the Task as it is and tell the user what is missing) or
# --follow-up <task id> (the Task that does the rest). The follow-up must be a dispatch of this state
# file, not this Task, that started at or after it and that can still deliver: a verify_failed,
# abandoned or dispatch_failed Task is refused with exit 2, and so is an older one.
# Recorded as verify.not_done, verify.worker_questions, and verify.partial_accepted or verify.follow_up.
# A request is reported done only once those are settled too (orch_state.py request-close).
# Exit: verify-checklist's exit code (0 pass, 2 fail); 2 also for bad input, for files outside Ownership,
# and for a worker's open items.
# Not done here: the performance checklist and skill use
# (SKILL.md loop step 5) and the reuse/retain/release accounting (step 6).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ST="$HERE/orch_state.py"
TASK=""; SELF="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"; STATE=""; RENAME=0; ACCEPT=1; REPORT_REQ=1; ORCA="${ORCA_CLI_COMMAND:-orca}"
ALLOW=(); ALLOW_GATE=(); SCOPE_OK=""; SCOPE_GIVEN=0; PARTIAL_OK=""; PARTIAL_GIVEN=0; FOLLOW_UP=""; FOLLOW_GIVEN=0
ORIG_ARGS=("$@")
die() { echo "settle.sh: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --task) TASK="${2:-}"; shift 2 ;;
    --from) SELF="${2:-}"; shift 2 ;;
    --state) STATE="${2:-}"; shift 2 ;;
    --rename-back) RENAME=1; shift ;;
    --allow-protected) ALLOW+=(--allow-protected "${2:-}"); shift 2 ;;
    --no-acceptance) ACCEPT=0; shift ;;
    --no-report) REPORT_REQ=0; shift ;;
    --orca) ORCA="${2:-}"; shift 2 ;;
    --allow-gate-change) ALLOW_GATE=(--allow-gate-change); shift ;;
    --accept-scope) SCOPE_OK="${2:-}"; SCOPE_GIVEN=1; shift 2 ;;
    --accept-partial) PARTIAL_OK="${2:-}"; PARTIAL_GIVEN=1; shift 2 ;;
    --follow-up) FOLLOW_UP="${2:-}"; FOLLOW_GIVEN=1; shift 2 ;;
    -h|--help) sed -n '2,37p' "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
done
[ -n "$TASK" ] || die "--task is required"
[ "$SCOPE_GIVEN" = 0 ] || [ -n "$SCOPE_OK" ] || die "--accept-scope needs a non-empty reason"
[ "$PARTIAL_GIVEN" = 0 ] || [ -n "$PARTIAL_OK" ] || die "--accept-partial needs a reason: what you accept and what you tell the user is missing"
[ "$FOLLOW_GIVEN" = 0 ] || [ -n "$FOLLOW_UP" ] || die "--follow-up needs the task id of the Task that does the rest"
[ "$FOLLOW_UP" != "$TASK" ] || die "--follow-up $FOLLOW_UP is this Task itself: name the other Task that does the rest"
if [ -z "$STATE" ]; then
  [ -n "$SELF" ] || die "--from <self handle> or --state is required outside an Orca terminal"
  STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${SELF//:/_}.json"  # chat addresses contain ":"
fi
[ -f "$STATE" ] || die "state file not found: $STATE"
python3 "$ST" get "$STATE" "$TASK" >/dev/null || die "no dispatches[] entry for $TASK in $STATE"
[ -z "$FOLLOW_UP" ] || python3 "$ST" follow-up-check "$STATE" "$TASK" "$FOLLOW_UP" || exit 2
field() { python3 "$ST" get "$STATE" "$TASK" "$1" 2>/dev/null || true; }
GATE_HASH="$(field gate_hash)"
if [ -n "$GATE_HASH" ]; then
  GATE_DIR="$(cd "$(dirname "$STATE")" && pwd)/gate/$GATE_HASH"
  if [ "$HERE" != "$GATE_DIR" ] && [ -f "$GATE_DIR/settle.sh" ] && [ -z "${ORCH_SETTLE_FROZEN:-}" ]; then
    ORCH_SETTLE_FROZEN=1 exec bash "$GATE_DIR/settle.sh" ${ORIG_ARGS[@]+"${ORIG_ARGS[@]}"} --state "$STATE"
  fi
fi
HASH="$(field spec_hash)"; CHECKLIST="$(field checklist)"; PANE="$(field pane)"; REPORT="$(field report)"
TERM_H="$(field terminal)"; BASE="$(field base_title)"
[ -n "$PANE" ] || PANE="$(python3 "$ST" field "$STATE" pane_path 2>/dev/null || true)"
[ -n "$CHECKLIST" ] || CHECKLIST="$PANE/.orca/tasks/$TASK/checklist.json"

args=(--checklist "$CHECKLIST" --protected-diff --cwd "$PANE")
[ "$ACCEPT" = 1 ] && args+=(--rerun-acceptance)
[ "$REPORT_REQ" = 1 ] && [ -n "$REPORT" ] && args+=(--require-report "$REPORT")
[ ${#ALLOW[@]} -gt 0 ] && args+=("${ALLOW[@]}")
GATE_JSON='null'
if [ -z "$GATE_HASH" ]; then
  OUT='{"ok": false, "errors": ["state entry has no gate_hash: the gate scripts were not frozen at dispatch; re-dispatch with dispatch.sh"]}'
  RC=2
  echo "settle.sh: FAIL - no gate_hash for $TASK in $STATE; acceptance not run" >&2
elif ! GATE_JSON="$(python3 "$ST" gate-check "$STATE" "$GATE_HASH" ${ALLOW_GATE[@]+"${ALLOW_GATE[@]}"})"; then
  OUT="$(python3 -c 'import json,sys; g=json.loads(sys.argv[1]); print(json.dumps({"ok": False, "specIntegrity": "not checked", "errors": ["gate integrity: "+e for e in g.get("errors", [])]}))' "$GATE_JSON")"
  RC=2
  echo "settle.sh: FAIL - gate scripts changed; checklist not trusted, acceptance not run" >&2
elif [ -z "$HASH" ]; then
  OUT='{"ok": false, "errors": ["state entry has no spec_hash: cannot trust the checklist; re-dispatch with dispatch.sh"]}'
  RC=2
  echo "settle.sh: FAIL - no spec_hash for $TASK in $STATE; acceptance not run" >&2
else
  OUT="$(python3 "$HERE/verify-checklist.py" "${args[@]}" --expect-spec-hash "$HASH")"; RC=$?
fi

SCOPE_JSON='null'
if [ "$RC" = 0 ]; then
  if SCOPE_JSON="$(python3 "$HERE/scope-check.py" --task "$TASK" --state "$STATE" --json 2>/dev/null)" && [ -n "$SCOPE_JSON" ]; then
    N_OUT="$(python3 -c 'import json,sys; print(len(json.loads(sys.argv[1]).get("outside") or []))' "$SCOPE_JSON" 2>/dev/null || echo 0)"
    if [ "$N_OUT" != 0 ] && [ -z "$SCOPE_OK" ]; then
      OUT="$(python3 -c 'import json,sys
v = json.loads(sys.argv[1].strip().splitlines()[-1]); s = json.loads(sys.argv[2])
files = ", ".join(f["path"] for f in s["outside"][:10])
v["ok"] = False
v.setdefault("errors", []).append(f"scope: {len(s["outside"])} committed file(s) outside Ownership: {files}. Judge each one; revert it, or rerun settle.sh with --accept-scope \"<reason>\"")
print(json.dumps(v))' "$OUT" "$SCOPE_JSON")"
      RC=2
      echo "settle.sh: FAIL - $N_OUT committed file(s) outside the Task's Ownership" >&2
    fi
  else
    SCOPE_JSON='null'
    echo "settle.sh: WARNING scope not checked (scope-check.py had no data for $TASK)" >&2
  fi
fi

# what the worker said it did not do, or still asks: it reaches the user only if it stops this Task
OPEN_JSON="$(python3 - "${REPORT:-}" <<'PY'
import json, sys
path = sys.argv[1] if len(sys.argv) > 1 else ""
out = {"notDone": [], "questions": []}
try:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    for k in out:
        out[k] = [str(x).strip() for x in (d.get(k) or []) if str(x).strip()]
except Exception:
    pass
print(json.dumps(out, ensure_ascii=False))
PY
)"
N_OPEN="$(printf '%s' "$OPEN_JSON" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d["notDone"])+len(d["questions"]))')"
if [ "$RC" = 0 ] && [ "${N_OPEN:-0}" != 0 ] && [ -z "$PARTIAL_OK" ] && [ -z "$FOLLOW_UP" ]; then
  OUT="$(python3 -c 'import json,sys
v = json.loads(sys.argv[1].strip().splitlines()[-1]) if sys.argv[1].strip() else {}
o = json.loads(sys.argv[2]); items = o["notDone"] + o["questions"]
v["ok"] = False
v.setdefault("errors", []).append(
    f"worker left {len(items)} item(s) not done or open: " + "; ".join(items[:5]) +
    ". Tell the user, then rerun settle.sh with --accept-partial \"<reason>\" or --follow-up <task id>")
print(json.dumps(v, ensure_ascii=False))' "$OUT" "$OPEN_JSON")"
  RC=2
  echo "settle.sh: FAIL - the worker left $N_OPEN item(s) not done or open; read them in ${REPORT:-the report}" >&2
fi

STATUS="settled"; [ "$RC" = 0 ] || STATUS="verify_failed"
ORCH_HERE="$HERE" python3 - "$STATE" "$TASK" "$STATUS" "$OUT" "$GATE_JSON" "$SCOPE_JSON" "$SCOPE_OK" "$OPEN_JSON" "$PARTIAL_OK" "$FOLLOW_UP" <<'PY' || echo "settle.sh: WARNING could not update state" >&2
import json, sys, time, os
state, task, status, out, gate, scope, scope_ok, open_items, partial_ok, follow_up = sys.argv[1:11]
try:
    v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
except Exception:
    v = {"raw": out[-500:]}
patch = {"task_id": task, "status": status, "settled": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "verify": {k: v.get(k) for k in ("ok", "specIntegrity", "passed", "total", "errors", "warnings",
                                           "unverifiedItems", "protectedViolations", "acceptance")}}
try:
    g = json.loads(gate)
except Exception:
    g = None
try:
    sc = json.loads(scope)
except Exception:
    sc = None
if isinstance(sc, dict):
    patch["verify"]["scope_outside"] = [f.get("path") for f in sc.get("outside") or []]
    if scope_ok and sc.get("outside"):
        patch["verify"]["scope_accepted"] = scope_ok
if isinstance(g, dict):
    patch["verify"]["gate"] = {k: g.get(k) for k in ("ok", "hash", "errors", "warnings")}
try:
    o = json.loads(open_items)
except Exception:
    o = {}
patch["verify"]["not_done"] = o.get("notDone") or []
patch["verify"]["worker_questions"] = o.get("questions") or []
if patch["verify"]["not_done"] or patch["verify"]["worker_questions"]:
    if partial_ok:
        patch["verify"]["partial_accepted"] = partial_ok
    if follow_up:
        patch["verify"]["follow_up"] = follow_up
sys.path.insert(0, os.environ["ORCH_HERE"])
import orch_state
orch_state.upsert(state, patch)
PY
printf '%s\n' "$OUT"
if [ "$RENAME" = 1 ] && [ -n "$TERM_H" ] && [ -n "$BASE" ]; then
  "$ORCA" terminal rename --terminal "$TERM_H" --title "$BASE" --json >/dev/null 2>&1 || echo "settle.sh: WARNING rename failed" >&2
fi
exit "$RC"
