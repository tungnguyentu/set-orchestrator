#!/usr/bin/env bash
# Coordinator gate after worker_done: verify one Task against the TRUSTED specHash in the state file.
#
# Usage:
#   settle.sh --task <task id> [--from <self handle> | --state <state file>]
#             [--allow-protected <path>]... [--no-acceptance] [--no-report] [--orca <exe>]
#             [--accept-partial "<reason>"] [--follow-up <task id>]
#
# Reads dispatches[] entry <task id> from ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self>.json,
# runs verify-checklist.py --checklist <entry.checklist> --expect-spec-hash <entry.spec_hash>
# --protected-diff --rerun-acceptance --cwd <entry.pane> [--require-report <entry.report>],
# then sets the entry's status to "settled" (gate passed) or "verify_failed", settled time and a verify summary
# (errors, warnings, unverifiedItems). A missing spec_hash in the entry is a failure, never a skip.
# The worker tab is always renamed back to entry.base_title (its roster title) when the entry has a
# terminal and a base_title.
# An entry of an older version may hold gate_hash, tier or verify.scope_accepted, and its state a top-level
# "gate" key: they are ignored and left as they are. A flag that version 1.0.58 or 1.0.59 removed
# (--allow-gate-change, --accept-scope, --rename-back) is exit 2 with one sentence that says to drop it.
# Two checks stop a Task until a flag says you judged them: protected paths (--allow-protected) and the
# worker's open items (--accept-partial, --follow-up). The scope check and the prose scan only warn.
# Scope: after a passed gate it runs scope-check.py. Committed files outside the
# Task's Ownership (for a Task dispatched with --no-commit, the pane's uncommitted files as well) are a
# warning ("scope: N file(s) outside Ownership: ... Judge each one.") in the verify output and on stderr,
# never a failure. They are stored as verify.scope_outside. No data for the check: a warning.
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
# Prose is read too: the report's summary, its doneSummary (the worker's last orca-done.sh --summary) and
# each step's notes are scanned for phrases that say a part was left out, in English and Vietnamese
# (scripts/report_flags.py holds the list). A hit is stored as verify.summary_flags with the sentence that
# matched and is a warning in the verify output and on stderr, never a failure: read each sentence yourself.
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
# cannot be listed ("scope not checked") counts as a code change, unless its title starts with plan-, verify- or
# docs-. Only "orch_state.py verify-waive ... --user-said" lifts it.
# Next step: once the status is written, stderr gets one "settle.sh: NEXT ..." line per step that is now due
# (orch_state.py settle_next_lines). A Task that changed code: dispatch verify-<title> to the evaluator. A failed
# gate: the one retry with dispatch.sh --attempt 2 --retry-of, or that the Task stops after a second failure.
# Open items of the worker: the rerun with --accept-partial or --follow-up. A verify Task that did not pass: the
# retry of the Task it checked. Every Task dispatched for a request settled and verified (not after a plan- Task):
# the request-close --done command. No Task open after a code change: verify-regression-<run>.
# A Claude worker at 6 Tasks since its last context reset: the fresh-worker.sh command.
# Exit: verify-checklist's exit code (0 pass, 2 fail); 2 also for bad input and for a worker's open items.
# Not done here: the performance checklist and skill use
# (SKILL.md loop step 5) and the reuse/retain/release accounting (step 6).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ST="$HERE/orch_state.py"
TASK=""; SELF="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"; STATE=""; ACCEPT=1; REPORT_REQ=1; ORCA=""
ALLOW=(); PARTIAL_OK=""; PARTIAL_GIVEN=0; FOLLOW_UP=""; FOLLOW_GIVEN=0
die() { echo "settle.sh: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --task) TASK="${2:-}"; shift 2 ;;
    --from) SELF="${2:-}"; shift 2 ;;
    --state) STATE="${2:-}"; shift 2 ;;
    --allow-protected) ALLOW+=(--allow-protected "${2:-}"); shift 2 ;;
    --no-acceptance) ACCEPT=0; shift ;;
    --no-report) REPORT_REQ=0; shift ;;
    --orca) ORCA="${2:-}"; shift 2 ;;
    --accept-partial) PARTIAL_OK="${2:-}"; PARTIAL_GIVEN=1; shift 2 ;;
    --follow-up) FOLLOW_UP="${2:-}"; FOLLOW_GIVEN=1; shift 2 ;;
    -h|--help) sed -n '2,64p' "$0"; exit 0 ;;
    --allow-gate-change)
      die "$1 was removed in 1.0.58: drop the flag" ;;
    --accept-scope|--rename-back)
      die "$1 was removed in 1.0.59: drop the flag" ;;
    *) die "unknown argument $1" ;;
  esac
done
[ -n "$ORCA" ] || ORCA="$(python3 "$ST" orca-exe)"
[ -n "$TASK" ] || die "--task is required"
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
if [ -z "$HASH" ]; then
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
    if [ "$N_OUT" != 0 ]; then  # a warning, never a failure: the coordinator judges each file
      SCOPE_OUT="$(python3 -c "$RD"'import json,sys
v = json.loads(rd(sys.argv[1]).strip().splitlines()[-1]); s = json.loads(rd(sys.argv[2]))
files = ", ".join(f["path"] for f in s["outside"][:10])
n = len(s["outside"])  # no quotes inside the f-string: Python before 3.12 cannot read them
v.setdefault("warnings", []).append(f"scope: {n} file(s) outside Ownership: {files}. Judge each one.")
print(json.dumps(v))' "$(val out "$OUT")" "$(val scope "$SCOPE_JSON")" 2>/dev/null || true)"
      [ -z "$SCOPE_OUT" ] || OUT="$SCOPE_OUT"   # a step that printed nothing must not lose the verify output
      echo "settle.sh: WARNING $N_OUT file(s) outside the Task's Ownership; judge each one" >&2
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

# what the worker said it did not do, or still asks: each of them reaches the user only if it stops
# this Task. What its prose says it left out is read here too and becomes a warning below.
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
OPEN_ONLY=0  # 1: the gate passed and only the worker's open items fail the Task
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
  RC=2; OPEN_ONLY=1
  echo "settle.sh: FAIL - the worker left $N_OPEN item(s) not done or open; read them in ${REPORT:-the report}" >&2
fi

# a gap the worker wrote only in prose: the summary or a step's notes say a part was left out.
# A warning, never a failure: the phrase list cannot tell a real gap from a sentence about one.
N_FLAG="$(printf '%s' "$OPEN_JSON" | python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("summaryFlags") or []))')"
if [ "${N_FLAG:-0}" != 0 ]; then
  FLAG_OUT="$(python3 - "$(val out "$OUT")" "$(val open "$OPEN_JSON")" <<'PY'
import json, sys
out = open(sys.argv[1], encoding="utf-8").read()
v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
flags = json.loads(open(sys.argv[2], encoding="utf-8").read())["summaryFlags"]
shown = "; ".join("%s: '%s'" % (f["where"], f["sentence"]) for f in flags[:3])
v.setdefault("warnings", []).append(
    "the report says %d part(s) were left out, in prose only: %s. Read each sentence and tell the user "
    "what is missing" % (len(flags), shown))
print(json.dumps(v, ensure_ascii=False))
PY
)"
  [ -z "$FLAG_OUT" ] || OUT="$FLAG_OUT"   # a step that printed nothing must not lose the verify output
  echo "settle.sh: WARNING the report says $N_FLAG part(s) were left out; read ${REPORT:-the report}" >&2
fi

# the prose scan failing silently would hide a gap: say so instead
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
ORCH_HERE="$HERE" OPEN_ONLY="$OPEN_ONLY" python3 - "$STATE" "$TASK" "$STATUS" "$(val out "$OUT")" "$(val scope "$SCOPE_JSON")" "$(val open "$OPEN_JSON")" "$PARTIAL_OK" "$FOLLOW_UP" <<'PY' || echo "settle.sh: WARNING could not update state" >&2
import json, sys, time, os
state, task, status, out, scope, open_items, partial_ok, follow_up = sys.argv[1:9]
out, scope, open_items = (open(p, encoding="utf-8").read() for p in (out, scope, open_items))
try:
    v = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
except Exception:
    v = {"raw": out[-500:]}
patch = {"task_id": task, "status": status, "settled": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "verify": {k: v.get(k) for k in ("ok", "specIntegrity", "passed", "total", "errors", "warnings",
                                           "unverifiedItems", "protectedViolations", "acceptance",
                                           "acceptanceLockWaitSec")}}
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
    patch["verify"]["critical"] = [f.get("path") for f in sc.get("critical") or []]
if not isinstance(sc, dict) and status == "settled":
    # the Task's files could not be listed: not knowing is not a pass, so it counts as a code change
    kind = orch_state.task_title(orch_state.find_entry(orch_state.load(state), task) or {}).strip().lower()
    if not kind.startswith(("plan-", "verify-", "docs-")):
        patch["changes_code"] = True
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
try:  # the next step is advice: a failure here never costs the status that was just written
    for line in orch_state.settle_next_lines(orch_state.load(state), state, task, os.environ["ORCH_HERE"],
                                             open_only=os.environ.get("OPEN_ONLY") == "1"):
        print("settle.sh: " + line, file=sys.stderr)
except Exception as e:
    print("settle.sh: WARNING could not work out the next step (%s)" % e, file=sys.stderr)
PY
printf '%s\n' "$OUT"
if [ -n "$TERM_H" ] && [ -n "$BASE" ]; then
  "$ORCA" terminal rename --terminal "$TERM_H" --title "$BASE" --json >/dev/null 2>&1 || echo "settle.sh: WARNING rename failed" >&2
fi
exit "$RC"
