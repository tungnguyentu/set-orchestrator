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
# Task's Ownership (for a Task dispatched with --no-commit, the pane's uncommitted files as well) fail the
# Task (errors "scope: ...") until you judged each one and rerun with
# --accept-scope "<reason>", which is stored as verify.scope_accepted. No data for the check: a warning.
# Files a person must look at even when every check passed (migrations, SQL, deploy, infrastructure, CI,
# .env: scope-check.py's `critical`) become a "human review: ..." warning and verify.critical.
# Orca executable: --orca, else orch_state.py orca-exe (the lookup every script shares).
# Each run sets bind_pending in the state (orch_state.py bind-pending): the hooks bind this Claude session.
# Worker's open items: the report (entry.report, read whether or not --no-report is given) may carry
# notDone[] and questions[] from orca-done.sh --not-done / --question. Any entry there fails the Task
# (RC=2, error "worker left N item(s) not done or open: ...") until you judged them and rerun with
# --accept-partial "<reason>" (you accept the Task as it is and tell the user what is missing) or
# --follow-up <task id> (the Task that does the rest). The follow-up must be a dispatch of this state
# file, not this Task, that started at or after it and that can still deliver: a verify_failed,
# abandoned or dispatch_failed Task is refused with exit 2, and so is an older one.
# Prose counts too: the report's summary, its doneSummary (the worker's last orca-done.sh --summary) and
# each step's notes are scanned for phrases that say a part was left out, in English and Vietnamese
# (scripts/report_flags.py holds the list). A hit is stored as verify.summary_flags with the sentence that
# matched and fails the Task with the same two ways out, so a worker cannot bury a gap in a summary line.
# A report that is there but cannot be read as an object is a warning that the prose was NOT scanned, and
# a read step that dies outright fails the Task: an unreadable report is never a pass.
# Acceptance duration: verify-checklist.py records durationSec per command. For a Task whose title is not
# verify-*, a command over 60 seconds (ORCH_SLOW_ACCEPTANCE_SEC) adds a warning, never a failure, because
# the gate reruns the acceptance three times per Task. verify.acceptanceLockWaitSec holds how long this run
# waited for the repository's acceptance lock.
# Recorded as verify.not_done, verify.worker_questions, verify.summary_flags, and verify.partial_accepted
# or verify.follow_up.
# A request is reported done only once those are settled too (orch_state.py request-close).
# Verify: a passed Task records changes_code (true when it changed a file outside plans/ and .orca/ that is
# not a .md file; read from scope-check.py's `changed`). A Task with changes_code holds its request open until
# a verify-<title> Task with --deps on it passed: that settle writes verified_by {task, worker, agent, model, at}
# into each dep. Files the worker left uncommitted in its own Ownership count as changed. A Task whose files
# cannot be listed ("scope not checked") counts as a code change, unless its title starts with plan-, verify- or docs-. After a Task that changed code this script prints "NEXT ... dispatch verify-..." with the
# evaluator's name. Only "orch_state.py verify-waive ... --user-said" lifts it.
# Exit: verify-checklist's exit code (0 pass, 2 fail); 2 also for bad input, for files outside Ownership,
# and for a worker's open items.
# Not done here: the performance checklist and skill use
# (SKILL.md loop step 5) and the reuse/retain/release accounting (step 6).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ST="$HERE/orch_state.py"
TASK=""; SELF="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"; STATE=""; RENAME=0; ACCEPT=1; REPORT_REQ=1; ORCA=""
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
    -h|--help) sed -n '2,53p' "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
done
[ -n "$ORCA" ] || ORCA="$(python3 "$ST" orca-exe)"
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
python3 "$ST" bind-pending "$STATE" >/dev/null 2>&1 || true  # only the live orchestrator settles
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

# A value can be larger than one command line may carry (a working tree with thousands of files):
# every step gets such a value as a file, never as an argument.
VAL_DIR="$(mktemp -d "${TMPDIR:-/tmp}/orch-settle.XXXXXX")" || die "cannot make a temporary directory"
trap 'rm -rf "$VAL_DIR"' EXIT
val() { printf '%s' "$2" > "$VAL_DIR/$1" && printf '%s' "$VAL_DIR/$1"; }
RD='def rd(p):
    with open(p, encoding="utf-8") as f:
        return f.read()
'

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
    N_OUT="$(printf '%s' "$SCOPE_JSON" | python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("outside") or []))')" || N_OUT=unknown
    if [ "$N_OUT" != 0 ] && [ -z "$SCOPE_OK" ]; then
      OUT="$(python3 -c "$RD"'import json,sys
v = json.loads(rd(sys.argv[1]).strip().splitlines()[-1]); s = json.loads(rd(sys.argv[2]))
files = ", ".join(f["path"] for f in s["outside"][:10])
n = len(s["outside"])  # no quotes inside the f-string: Python before 3.12 cannot read them
v["ok"] = False
v.setdefault("errors", []).append(f"scope: {n} file(s) outside Ownership: {files}. Judge each one; revert it, or rerun settle.sh with --accept-scope \"<reason>\"")
print(json.dumps(v))' "$(val out "$OUT")" "$(val scope "$SCOPE_JSON")")"
      RC=2
      echo "settle.sh: FAIL - $N_OUT file(s) outside the Task's Ownership; judge each, then revert it or rerun with --accept-scope \"<reason>\"" >&2
    fi
    # files a person must look at even when every check passed: a warning in the verify output
    CRIT_OUT="$(python3 -c "$RD"'import json,sys
lines = rd(sys.argv[1]).strip().splitlines()
v = json.loads(lines[-1]) if lines else {}
crit = json.loads(rd(sys.argv[2])).get("critical") or []
if crit:
    files = ", ".join(c["path"] + (" (" + str(c.get("commit"))[:12] + ")" if c.get("commit") else "") for c in crit[:20])
    v.setdefault("warnings", []).append(f"human review: {len(crit)} file(s) change the schema, the data, the deploy, the "
                                        f"infrastructure or CI: {files}. A person looks at each one before you report the Task done")
    print(json.dumps(v))' "$(val out "$OUT")" "$(val scope "$SCOPE_JSON")" 2>/dev/null || true)"
    [ -z "$CRIT_OUT" ] || OUT="$CRIT_OUT"
  else
    SCOPE_JSON='null'
    echo "settle.sh: WARNING scope not checked (scope-check.py had no data for $TASK)" >&2
  fi
fi

# what the worker said it did not do, or still asks, plus what its prose says it left out: each of
# them reaches the user only if it stops this Task
OPEN_JSON="$(ORCH_HERE="$HERE" python3 - "${REPORT:-}" <<'PY'
import json, os, sys
sys.path.insert(0, os.environ["ORCH_HERE"])
path = sys.argv[1] if len(sys.argv) > 1 else ""
out = {"notDone": [], "questions": [], "summaryFlags": [], "scanError": ""}


def safe(value):
    """The text without characters this process cannot write out (a lone surrogate from a report)."""
    return str(value).encode("utf-8", "replace").decode("utf-8")


# A report that exists but is not an object is reported, never passed over: unreadable prose is a
# way around the gate. A report that is not there at all is the --no-report case and says nothing.
d = None
if path and os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("the report's top level is not an object")
    except Exception as e:
        d = None
        out["scanError"] = safe(f"{type(e).__name__}: {e}")
if isinstance(d, dict):
    for k in ("notDone", "questions"):
        v = d.get(k)
        out[k] = [safe(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []
    # the prose scan is kept apart: it must never swallow notDone, and it must say when it failed
    try:
        import report_flags
        out["summaryFlags"] = [{k: safe(v) for k, v in f.items()} for f in report_flags.scan_report(d)]
    except Exception as e:
        out["scanError"] = safe(f"{type(e).__name__}: {e}")
print(json.dumps(out, ensure_ascii=False))
PY
)"
# No JSON at all means the step died, so nothing about the report was read: fail closed.
if [ -z "$OPEN_JSON" ]; then
  OPEN_JSON='{"notDone": [], "questions": [], "summaryFlags": [], "scanError": ""}'
  OUT="$(python3 - "$(val out "$OUT")" "${REPORT:-the report}" <<'PY'
import json, sys
out = open(sys.argv[1], encoding="utf-8").read()
v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
v["ok"] = False
v.setdefault("errors", []).append(
    "the report's open items and prose could not be read at all (%s): the step that reads them "
    "produced nothing. Read the report yourself before you settle this Task" % sys.argv[2])
print(json.dumps(v, ensure_ascii=False))
PY
)"
  RC=2
  echo "settle.sh: FAIL - the report's open items could not be read; read ${REPORT:-the report} yourself" >&2
fi
N_OPEN="$(printf '%s' "$OPEN_JSON" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d["notDone"])+len(d["questions"]))')"
if [ "$RC" = 0 ] && [ "${N_OPEN:-0}" != 0 ] && [ -z "$PARTIAL_OK" ] && [ -z "$FOLLOW_UP" ]; then
  OUT="$(python3 -c "$RD"'import json,sys
out = rd(sys.argv[1])
v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
o = json.loads(rd(sys.argv[2])); items = o["notDone"] + o["questions"]
v["ok"] = False
v.setdefault("errors", []).append(
    f"worker left {len(items)} item(s) not done or open: " + "; ".join(items[:5]) +
    ". Tell the user, then rerun settle.sh with --accept-partial \"<reason>\" or --follow-up <task id>")
print(json.dumps(v, ensure_ascii=False))' "$(val out "$OUT")" "$(val open "$OPEN_JSON")")"
  RC=2
  echo "settle.sh: FAIL - the worker left $N_OPEN item(s) not done or open; read them in ${REPORT:-the report}" >&2
fi

# a gap the worker wrote only in prose: the summary or a step's notes say a part was left out
N_FLAG="$(printf '%s' "$OPEN_JSON" | python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("summaryFlags") or []))')"
if [ "$RC" = 0 ] && [ "${N_FLAG:-0}" != 0 ] && [ -z "$PARTIAL_OK" ] && [ -z "$FOLLOW_UP" ]; then
  OUT="$(python3 - "$(val out "$OUT")" "$(val open "$OPEN_JSON")" <<'PY'
import json, sys
out = open(sys.argv[1], encoding="utf-8").read()
v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
flags = json.loads(open(sys.argv[2], encoding="utf-8").read())["summaryFlags"]
shown = "; ".join("%s: '%s'" % (f["where"], f["sentence"]) for f in flags[:3])
v["ok"] = False
v.setdefault("errors", []).append(
    "the report says %d part(s) were left out, in prose only: %s. Read each sentence, tell the user, "
    "then rerun settle.sh with --accept-partial \"<reason>\" or --follow-up <task id>" % (len(flags), shown))
print(json.dumps(v, ensure_ascii=False))
PY
)"
  RC=2
  echo "settle.sh: FAIL - the report says $N_FLAG part(s) were left out; read ${REPORT:-the report}" >&2
fi

# the prose scan failing silently would be a way around the gate: say so instead
SCAN_ERR="$(printf '%s' "$OPEN_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("scanError") or "")')"
if [ -n "$SCAN_ERR" ]; then
  OUT="$(python3 - "$(val out "$OUT")" "$SCAN_ERR" <<'PY'
import json, sys
out = open(sys.argv[1], encoding="utf-8").read()
v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
v.setdefault("warnings", []).append(
    "the report's summary and notes were NOT scanned for left-out work (%s): read them yourself" % sys.argv[2])
print(json.dumps(v, ensure_ascii=False))
PY
)"
  echo "settle.sh: WARNING the prose scan did not run ($SCAN_ERR): read the report's summary yourself" >&2
fi

# an implement Task's acceptance runs three times per Task, so a slow command is a warning, never a failure
T_TITLE="$(field task_title)"; [ -n "$T_TITLE" ] || T_TITLE="$(field title)"
SLOW_OUT="$(ORCH_HERE="$HERE" python3 - "$(val out "$OUT")" "$T_TITLE" "${ORCH_SLOW_ACCEPTANCE_SEC:-}" <<'PY'
import json, os, sys
sys.path.insert(0, os.environ["ORCH_HERE"])
import orch_state
out = open(sys.argv[1], encoding="utf-8").read()
v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
try:
    limit = float(sys.argv[3] or orch_state.SLOW_ACCEPTANCE_SEC)
except ValueError:  # a limit that is not a number falls back, and never costs the verify output
    limit = float(orch_state.SLOW_ACCEPTANCE_SEC)
if not orch_state.is_verify_title(sys.argv[2]):
    for a in v.get("acceptance") or []:
        try:
            secs = float(a.get("durationSec"))
        except (TypeError, ValueError):
            continue
        if secs > limit:
            cmd = str(a.get("command") or "")[:80]
            v.setdefault("warnings", []).append(
                "acceptance command ran %.0fs, over the %.0fs limit: %s. The gate runs it three times per "
                "Task. Put only the tests of the touched modules in an implement Task. The whole suite goes "
                "to verify-regression-<run>" % (secs, limit, cmd))
            print("settle.sh: WARNING acceptance took %.0fs (limit %.0fs): %s" % (secs, limit, cmd),
                  file=sys.stderr)
print(json.dumps(v, ensure_ascii=False))
PY
)"
[ -z "$SLOW_OUT" ] || OUT="$SLOW_OUT"   # a step that printed nothing must not lose the verify output

STATUS="settled"; [ "$RC" = 0 ] || STATUS="verify_failed"
ORCH_HERE="$HERE" python3 - "$STATE" "$TASK" "$STATUS" "$(val out "$OUT")" "$(val gate "$GATE_JSON")" "$(val scope "$SCOPE_JSON")" "$SCOPE_OK" "$(val open "$OPEN_JSON")" "$PARTIAL_OK" "$FOLLOW_UP" <<'PY' || echo "settle.sh: WARNING could not update state" >&2
import json, sys, time, os
state, task, status, out, gate, scope, scope_ok, open_items, partial_ok, follow_up = sys.argv[1:11]
out, gate, scope, open_items = (open(p, encoding="utf-8").read() for p in (out, gate, scope, open_items))
try:
    v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
except Exception:
    v = {"raw": out[-500:]}
patch = {"task_id": task, "status": status, "settled": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "verify": {k: v.get(k) for k in ("ok", "specIntegrity", "passed", "total", "errors", "warnings",
                                           "unverifiedItems", "protectedViolations", "acceptance",
                                           "acceptanceLockWaitSec")}}
try:
    g = json.loads(gate)
except Exception:
    g = None
try:
    sc = json.loads(scope)
except Exception:
    sc = None
sys.path.insert(0, os.environ["ORCH_HERE"])
import orch_state
if isinstance(sc, dict):
    if status == "settled" and isinstance(sc.get("changed"), list):  # what the verify rule reads
        patch["changes_code"] = any(orch_state.is_product_file(f) for f in sc["changed"])
    patch["verify"]["scope_outside"] = [f.get("path") for f in sc.get("outside") or []]
    if scope_ok and sc.get("outside"):
        patch["verify"]["scope_accepted"] = scope_ok
    patch["verify"]["critical"] = [f.get("path") for f in sc.get("critical") or []]
if not isinstance(sc, dict) and status == "settled":
    # the Task's files could not be listed: not knowing is not a pass, so it counts as a code change
    kind = orch_state.task_title(orch_state.find_entry(orch_state.load(state), task) or {}).strip().lower()
    if not kind.startswith(("plan-", "verify-", "docs-")):
        patch["changes_code"] = True
if isinstance(g, dict):
    patch["verify"]["gate"] = {k: g.get(k) for k in ("ok", "hash", "errors", "warnings")}
try:
    o = json.loads(open_items)
except Exception:
    o = {}
patch["verify"]["not_done"] = o.get("notDone") or []
patch["verify"]["worker_questions"] = o.get("questions") or []
patch["verify"]["summary_flags"] = o.get("summaryFlags") or []
if patch["verify"]["not_done"] or patch["verify"]["worker_questions"] or patch["verify"]["summary_flags"]:
    if partial_ok:
        patch["verify"]["partial_accepted"] = partial_ok
    if follow_up:
        patch["verify"]["follow_up"] = follow_up
orch_state.upsert(state, patch)
if status == "settled":
    orch_state.record_verified(state, task)
    line = orch_state.verify_next_line(orch_state.load(state), task)
    if line:
        print("settle.sh: " + line, file=sys.stderr)
PY
printf '%s\n' "$OUT"
if [ "$RENAME" = 1 ] && [ -n "$TERM_H" ] && [ -n "$BASE" ]; then
  "$ORCA" terminal rename --terminal "$TERM_H" --title "$BASE" --json >/dev/null 2>&1 || echo "settle.sh: WARNING rename failed" >&2
fi
exit "$RC"
