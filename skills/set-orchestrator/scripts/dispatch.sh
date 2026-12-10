#!/usr/bin/env bash
# One-line dispatch of one Task to one idle worker terminal (compact brief path).
#
# Usage:
#   dispatch.sh --to <terminal> --title "<task title>" --spec-file <spec.md> \
#     --goal "<original goal>" --change "<1-2 sentences>" --ownership "<paths>" \
#     --acceptance "<cmd>" [--acceptance ...] [--protected <glob>]... \
#     [--out-of-scope "<short>"] [--item "<Done-when N>"]... [--task <existing task id>] \
#     [--deps '<json array>'] [--from <self handle>] [--state <state file>] [--pane <path>] \
#     [--agent <type>] [--agent-title <claude-1>] [--wave N] [--attempt 2 --retry-of <failed task id>] \
#     [--family ak|ce|superpowers|pstack|none] [--orca <exe>] [--force-checklist] [--resend] [--accept-gate-change] [--dry-run] \
#     --tier light|standard|heavy|frontier [--tier-override "<reason>"] [--frontier-accepted "<user's words>"] \
#     [--max-per-context N] [--keep-context "<reason>"] [--role-override "<reason>"] [--allow-overlap "<reason>"] \
#     (--request <r1>[,<r2>...] | --no-request "<reason>")
#
# Request ledger: while the state file has a "requests" key (orchestrator-ask-hook.sh writes one
# request per user prompt), every dispatch names the user requests it serves with --request, or
# says with --no-request "<reason>" that it serves none (your own regression Task, for example).
# Without the key (a Run started before the ledger) neither flag is required. Ids are split on commas
# and on any whitespace, newlines included, and none is dropped: an id that looks like a flag, and an
# empty list, are exit 2. A Task that already has requests in its entry keeps them when neither flag
# is given (a --resend writes its Request and Screen lines again), and --no-request on such a Task is
# refused. Exit 2 as well when both flags are missing, when an id is unknown or closed, and when a
# request has no restatement yet: then run
# "orch_state.py request-restate <state> <id> --text ..." and show that sentence to the user in the
# same turn, without waiting for an answer. The brief gets a "Request:" line per id, and a "Screen:"
# line for a request whose restatement names a screen (the exact tab and control of the user's
# screenshot). A verify- Task of such a request is also told to open that screen in the running
# application and compare it with the request. The entry records request[] and screen, and each
# request records the Task id in its tasks[].
# Steps: task-create (unless --task) -> init-checklist.py (specHash + coordinator-side spec copy
# in <state dir>/specs/<task>.json) -> install-worker-contract.sh (no-op when current) ->
# orchestration dispatch (no --inject) -> state entry -> short brief (<state dir>/briefs/<task>.txt,
# Finish line carries --expect-spec-hash) -> terminal send -> tab rename -> state entry "active".
# Done-when items come from --item, else from the spec's numbered "Done-when" list; fewer than 3 or
# more than 8 = exit 2 before anything is created.
# Re-running for the same --task is safe: an existing checklist whose specHash equals the state
# entry's spec_hash is reused, and an existing dispatch_id is reused instead of dispatching again.
# A Task whose state entry is already "active" (brief sent) is not sent twice: exit 3, unless
# --resend (for example after the worker's /clear lost the brief).
# Gate snapshot: before anything is created, the gate scripts are frozen (read-only) into
# <state dir>/gate/<hash>/ via orch_state.py gate-snapshot (trust on first use per state file);
# the entry records gate_hash and the output JSON prints the frozen settle.sh to use later. If the
# skill's scripts changed since the last snapshot it stops with exit 4, unless
# --accept-gate-change (only when you changed them yourself).
# Tier guard (before anything is created): --tier is the Task's tier, chosen by the coordinator
# (references/model-routing.md). The worker's tier comes from its roster[] model in the state file
# (orch_state.py model-tier). A different tier exits 5 and lists the roster workers of the Task's
# tier; --tier-override "<reason>" lets it through and stores the reason as tier_override. --tier is
# required (exit 2 without it). The entry records tier, model and effort.
# Retry: one only. --attempt 2 needs --retry-of <task id of the failed attempt>, and the worker must
# not run the same model and effort as that attempt (exit 5; --tier-override "<reason>" lets it
# through). --attempt 3 or more is exit 2. The entry records retry_of.
# Frontier (fable) is an ordinary tier: the user allows it without a question, so there is no
# acceptance step. --frontier-accepted "<user's words>" and "orch_state.py accept-frontier" are
# still accepted and recorded as frontier_quote, but nothing requires them.
# Open-dispatch guard (before anything is created, after the input checks): one open Dispatch per
# terminal. Any other Task of the state file with this --to terminal and status dispatched or active
# exits 7, naming the worker and each open Task (id, title, start time). Settle each with the frozen
# settle.sh. A Task the user gave up is marked with "orch_state.py abandon ... --user-said". There is no
# override flag.
# Context guard (next): a Claude worker (agent from the roster entry, else --agent; its name starts
# with "claude") that already took the limit's number of Tasks since its last context reset
# (orch_state.py tasks-since-reset; context_resets in the state file) exits 8 and the message gives the
# fresh-worker.sh command to run. The limit is 3, set with --max-per-context N or the env
# ORCH_MAX_TASKS_PER_CONTEXT (the flag wins; an integer from 1 to 6). --keep-context "<reason>" lets the
# Task through (it continues the previous one) and stores keep_context, but only below the hard cap of
# 6 Tasks since the last reset: from the 7th on, exit 8 has no override and fresh-worker.sh must run.
# Other agents (codex, grok, antigravity) are not checked. A --resend of a Task already in the state is not blocked by, nor
# counted with, its own entry.
# Exit: 0 dispatched and sent; 4 gate scripts changed (nothing created); 2 bad input; 3 already active (nothing sent); 1 an Orca step failed;
# 5 Task tier differs from the worker's tier (nothing created); 6 not used any more (was: frontier dispatch without the user's acceptance);
# 7 the terminal has another open Dispatch (nothing created); 8 the Claude worker's context is full (nothing created);
# 9 role mismatch (nothing created): a roster worker with role "evaluator" (orch_state.py roster-set --role evaluator)
# takes only Tasks whose title starts with "verify-", and while the roster has an evaluator a "verify-" Task goes
# to one. The planner (orch_state.py planner: the first Codex worker that is not the evaluator) takes only Tasks whose
# title starts with "plan-", as long as another worker that is not the evaluator can build.
# A verify- Task whose --deps name a Task this terminal did is also a role mismatch.
# --role-override "<reason>" lets a mismatch through and stores role_override. No evaluator and no planner: no check.
# 10 path overlap (nothing created): the Ownership meets the Ownership or Protected paths of an open Task of
# another terminal, or the Protected paths meet its Ownership (orch_state.py overlap). Chain it with --deps,
# or --allow-overlap "<reason>" (stored as overlap_override). The entry records ownership and protected.
# 11 the terminal is in another pane (nothing created): Orca's worktreePath for --to differs from the pane.
# Skipped when Orca does not report the path, and in --dry-run.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
ST="$HERE/orch_state.py"
TO=""; TITLE=""; SPEC_FILE=""; GOAL=""; CHANGE=""; OWN=""; OOS="see Task spec"; TASK=""; DEPS=""
SELF="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"; FROM_GIVEN=0; STATE=""; PANE=""; AGENT=""; AGENT_TITLE=""
TIER=""; TIER_OVERRIDE=""; FRONTIER_QUOTE=""; OVERRIDE_GIVEN=0; QUOTE_GIVEN=0; ROLE_OVERRIDE=""; ROLE_GIVEN=0
MAX_CTX=""; MAX_GIVEN=0; KEEP_CONTEXT=""; KEEP_GIVEN=0
HARD_CTX=6  # Tasks one Claude context may take since its last reset; --keep-context stops working here
RETRY_OF=""; OVERLAP_OK=""; OVERLAP_GIVEN=0
REQ_IDS=(); REQ_RAW=""; REQ_GIVEN=0; NO_REQUEST=""; NO_REQ_GIVEN=0
WAVE=1; ATTEMPT=1; FAMILY=""; ORCA=""; FORCE_CL=0; DRY=0; RESEND=0; ACCEPT_GATE=()
ITEMS=(); PROT=(); ACC=()
die() { echo "dispatch.sh: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --to) TO="${2:-}"; shift 2 ;;
    --title) TITLE="${2:-}"; shift 2 ;;
    --spec-file) SPEC_FILE="${2:-}"; shift 2 ;;
    --goal) GOAL="${2:-}"; shift 2 ;;
    --change) CHANGE="${2:-}"; shift 2 ;;
    --ownership) OWN="${2:-}"; shift 2 ;;
    --out-of-scope) OOS="${2:-}"; shift 2 ;;
    --item) ITEMS+=("${2:-}"); shift 2 ;;
    --protected) PROT+=("--protected" "${2:-}"); shift 2 ;;
    --acceptance) ACC+=("--acceptance" "${2:-}"); shift 2 ;;
    --task) TASK="${2:-}"; shift 2 ;;
    --deps) DEPS="${2:-}"; shift 2 ;;
    --from) SELF="${2:-}"; FROM_GIVEN=1; shift 2 ;;
    --state) STATE="${2:-}"; shift 2 ;;
    --pane) PANE="${2:-}"; shift 2 ;;
    --agent) AGENT="${2:-}"; shift 2 ;;
    --agent-title) AGENT_TITLE="${2:-}"; shift 2 ;;
    --wave) WAVE="${2:-}"; shift 2 ;;
    --attempt) ATTEMPT="${2:-}"; shift 2 ;;
    --retry-of) RETRY_OF="${2:-}"; shift 2 ;;
    --allow-overlap) OVERLAP_OK="${2:-}"; OVERLAP_GIVEN=1; shift 2 ;;
    --request) REQ_RAW="$REQ_RAW
${2:-}"; REQ_GIVEN=1; shift; [ $# -eq 0 ] || shift ;;
    --no-request) NO_REQUEST="${2:-}"; NO_REQ_GIVEN=1; shift 2 ;;
    --family) FAMILY="${2:-}"; shift 2 ;;
    --orca) ORCA="${2:-}"; shift 2 ;;
    --force-checklist) FORCE_CL=1; shift ;;
    --resend) RESEND=1; shift ;;
    --accept-gate-change) ACCEPT_GATE=(--accept-gate-change); shift ;;
    --dry-run) DRY=1; shift ;;
    --tier) TIER="${2:-}"; shift 2 ;;
    --tier-override) TIER_OVERRIDE="${2:-}"; OVERRIDE_GIVEN=1; shift 2 ;;
    --frontier-accepted) FRONTIER_QUOTE="${2:-}"; QUOTE_GIVEN=1; shift 2 ;;
    --role-override) ROLE_OVERRIDE="${2:-}"; ROLE_GIVEN=1; shift 2 ;;
    --max-per-context) MAX_CTX="${2:-}"; MAX_GIVEN=1; shift 2 ;;
    --keep-context) KEEP_CONTEXT="${2:-}"; KEEP_GIVEN=1; shift 2 ;;
    -h|--help) sed -n '2,84p' "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
done

# ---- request ids: split on commas and on any whitespace, and drop none of them silently ----
if [ "$REQ_GIVEN" = 1 ]; then
  while IFS= read -r _r; do [ -z "$_r" ] || REQ_IDS+=("$_r"); done < <(printf '%s' "$REQ_RAW" | python3 -c '
import re, sys
for t in re.split(r"[,\s]+", sys.stdin.read()):
    if t:
        print(t)')
  [ ${#REQ_IDS[@]} -gt 0 ] || die "--request needs at least one request id (open ones: orch_state.py request-list <state> --open), or use --no-request \"<reason>\""
  for _r in "${REQ_IDS[@]}"; do
    case "$_r" in --*) die "--request got '$_r', which is a flag and not a request id. Write the ids after --request, separated by commas or spaces" ;; esac
  done
fi

# ---- resolve ORCA (SKILL.md section 0) and the state file ----
if [ -z "$ORCA" ]; then
  if [ -n "${ORCA_CLI_COMMAND:-}" ]; then ORCA="$ORCA_CLI_COMMAND"
  elif [ -n "${ORCA_DEV_REPO_ROOT:-}" ]; then ORCA="orca-dev"
  elif [ "$(uname -s)" = Linux ] && [ -z "${ORCA_TERMINAL_HANDLE:-}" ] && command -v orca-ide >/dev/null 2>&1; then ORCA="orca-ide"
  else ORCA="orca"; fi
fi
if [ -z "$STATE" ]; then
  [ -n "$SELF" ] || die "--from <self handle> or --state is required outside an Orca terminal"
  STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${SELF//:/_}.json"  # chat addresses contain ":"
fi
[ -f "$STATE" ] || die "state file not found: $STATE (run '/set-orchestrator on' first)"
STATE_DIR="$(cd "$(dirname "$STATE")" && pwd)"
[ -n "$SELF" ] || SELF="$(python3 "$ST" field "$STATE" self_handle 2>/dev/null || true)"
[ -n "$PANE" ] || PANE="$(python3 "$ST" field "$STATE" pane_path 2>/dev/null || true)"
[ -n "$PANE" ] && [ -d "$PANE" ] || die "pane path not found: '$PANE' (--pane or state pane_path)"
[ -n "$FAMILY" ] || FAMILY="$(python3 "$ST" field "$STATE" skill_family 2>/dev/null || echo none)"

# ---- validate input ----
[ -n "$TO" ] || die "--to <terminal handle> is required"
[ -n "$TITLE" ] || die "--title is required"
[ -n "$GOAL" ] || die "--goal is required"
[ -n "$CHANGE" ] || die "--change is required"
[ -n "$OWN" ] || die "--ownership is required"
[ ${#ACC[@]} -gt 0 ] || die "at least one --acceptance command is required"
if [ -n "$SPEC_FILE" ]; then [ -f "$SPEC_FILE" ] || die "spec file not found: $SPEC_FILE"; fi
[ -n "$TASK" ] || [ -n "$SPEC_FILE" ] || die "--spec-file is required to create a Task (or pass --task <id>)"
if [ ${#ITEMS[@]} -eq 0 ] && [ -n "$SPEC_FILE" ]; then
  while IFS= read -r line; do [ -n "$line" ] && ITEMS+=("$line"); done < <(python3 "$ST" parse-done-when "$SPEC_FILE")
fi
[ ${#ITEMS[@]} -gt 0 ] || die "Done-when missing: give --item ... or a numbered 'Done-when:' list in the spec"
[ ${#ITEMS[@]} -le 8 ] || die "${#ITEMS[@]} Done-when items (max 8): split into Tasks chained with --deps"
[ ${#ITEMS[@]} -ge 3 ] || die "${#ITEMS[@]} Done-when item(s) (min 3): name the observable results a check can confirm"
if [ -n "$SPEC_FILE" ] && ! grep -qi 'done[- ]when' "$SPEC_FILE"; then
  die "spec file has no Done-when section; the Task spec must carry the same numbered list as the checklist"
fi
FROM=(); [ "$FROM_GIVEN" = 1 ] && FROM=(--from "$SELF")
[ -n "$AGENT" ] || AGENT="$(python3 -c 'import json,sys
for r in json.load(open(sys.argv[1])).get("roster") or []:
    if r.get("handle")==sys.argv[2]: print(r.get("agent","")); break' "$STATE" "$TO" 2>/dev/null)"
[ -n "$AGENT_TITLE" ] || AGENT_TITLE="$(python3 "$ST" roster-title "$STATE" "$TO" 2>/dev/null || true)"
[ -n "$AGENT_TITLE" ] || AGENT_TITLE="${AGENT:-worker}"

# ---- guards (nothing is created before they pass): input, open dispatch, context, tier, frontier ----
case "$TIER" in light|standard|heavy|frontier) ;; *) die "--tier light|standard|heavy|frontier is required (got '$TIER'): model-routing.md, Tiers" ;; esac
[ "$OVERLAP_GIVEN" = 0 ] || [ -n "$OVERLAP_OK" ] || die "--allow-overlap needs a non-empty reason"
case "$ATTEMPT" in 1) [ -z "$RETRY_OF" ] || die "--retry-of needs --attempt 2" ;;
  2) [ -n "$RETRY_OF" ] || die "--attempt 2 needs --retry-of <task id of the failed attempt>"
     python3 "$ST" get "$STATE" "$RETRY_OF" >/dev/null 2>&1 || die "--retry-of $RETRY_OF: no such Task in the state file" ;;
  *) die "--attempt $ATTEMPT: one retry only; a second failure stops the Task (coordinator-loop.md, Failed Task retry)" ;; esac
[ "$OVERRIDE_GIVEN" = 0 ] || [ -n "$TIER_OVERRIDE" ] || die "--tier-override needs a non-empty reason"
[ "$QUOTE_GIVEN" = 0 ] || [ -n "$FRONTIER_QUOTE" ] || die "--frontier-accepted needs the user's words (non-empty)"
[ "$ROLE_GIVEN" = 0 ] || [ -n "$ROLE_OVERRIDE" ] || die "--role-override needs a non-empty reason"
[ "$KEEP_GIVEN" = 0 ] || [ -n "$KEEP_CONTEXT" ] || die "--keep-context needs a reason (non-empty)"
if [ "$MAX_GIVEN" = 0 ]; then MAX_CTX="${ORCH_MAX_TASKS_PER_CONTEXT:-3}"; fi
case "$MAX_CTX" in ''|*[!0-9]*) die "--max-per-context / ORCH_MAX_TASKS_PER_CONTEXT must be an integer from 1 to $HARD_CTX (got '$MAX_CTX')" ;; esac
{ [ "$MAX_CTX" -ge 1 ] && [ "$MAX_CTX" -le "$HARD_CTX" ]; } || die "--max-per-context / ORCH_MAX_TASKS_PER_CONTEXT must be an integer from 1 to $HARD_CTX (got '$MAX_CTX')"

# request ledger: say which of the user's requests this Task serves (only for a Run that has the ledger)
REQ_JSON=""
if python3 "$ST" field "$STATE" requests >/dev/null 2>&1; then
  [ "$NO_REQ_GIVEN" = 0 ] || [ -n "$NO_REQUEST" ] || die "--no-request needs a reason (non-empty)"
  # a Task already dispatched for a request keeps it: a resend carries the same Request and Screen lines
  PREV_REQ=""
  [ -z "$TASK" ] || PREV_REQ="$(python3 "$ST" get "$STATE" "$TASK" request 2>/dev/null || true)"
  if [ -n "$PREV_REQ" ] && [ "$PREV_REQ" != "[]" ] && [ ${#REQ_IDS[@]} -eq 0 ]; then
    [ -z "$NO_REQUEST" ] || die "--no-request on $TASK, which was dispatched for request(s) $PREV_REQ: a Task does not stop serving a request. Leave both flags out to keep them, or name the requests with --request"
    while IFS= read -r _r; do [ -z "$_r" ] || REQ_IDS+=("$_r"); done < <(printf '%s' "$PREV_REQ" | python3 -c '
import json, sys
for x in json.load(sys.stdin):
    print(x)')
  fi
  if [ ${#REQ_IDS[@]} -gt 0 ]; then
    REQ_JSON="$(python3 "$ST" request-check "$STATE" "${REQ_IDS[@]}")" || exit 2
  elif [ -z "$NO_REQUEST" ]; then
    die "--request <id>[,<id>...] or --no-request \"<reason>\" is required: name the user request(s) this Task serves. Open ones: python3 $ST request-list $STATE --open. The list is empty when no ask hook runs (Pi, or the hook not installed): add the request yourself with python3 $ST request-add $STATE --text \"<the user's words>\" [--image], then restate it"
  fi
fi
SCREEN_ANY=""
if [ -n "$REQ_JSON" ]; then
  SCREEN_ANY="$(printf '%s' "$REQ_JSON" | python3 -c 'import json,sys
print(next((r.get("screen") or "" for r in json.load(sys.stdin)["requests"] if r.get("screen")), ""))')"
fi

EXCLUDE=(); [ -z "$TASK" ] || EXCLUDE=(--exclude "$TASK")  # a Task already in the state is not blocked or counted by its own entry

OPEN="$(python3 "$ST" open-dispatches "$STATE" "$TO" ${EXCLUDE[@]+"${EXCLUDE[@]}"})"
if [ -n "$OPEN" ]; then
  echo "dispatch.sh: worker $AGENT_TITLE ($TO) still has open dispatches; nothing created. Open Tasks:" >&2
  printf '%s\n' "$OPEN" | sed 's/^/  /' >&2
  echo "Settle each with the frozen settle.sh (<state dir>/gate/<gate_hash>/settle.sh --from $SELF --task <id>). Only a Task the user gave up is marked with: python3 $ST abandon $STATE --task <id> --reason \"<why>\" --user-said \"<the user's words>\"" >&2
  exit 7
fi

W_AGENT="$(python3 "$ST" worker-info "$STATE" "$TO" agent 2>/dev/null || true)"; [ -n "$W_AGENT" ] || W_AGENT="$AGENT"
case "$W_AGENT" in
  claude*)
    CTX_N="$(python3 "$ST" tasks-since-reset "$STATE" "$TO" ${EXCLUDE[@]+"${EXCLUDE[@]}"})"
    if [ "${CTX_N:-0}" -ge "$HARD_CTX" ]; then
      echo "dispatch.sh: worker $AGENT_TITLE ($TO) already took $CTX_N Tasks since its last context reset (hard cap $HARD_CTX); nothing created. --keep-context does not apply past the cap. Give it a fresh context first: bash $HERE/fresh-worker.sh --terminal $TO --state $STATE" >&2
      exit 8
    elif [ "${CTX_N:-0}" -ge "$MAX_CTX" ]; then
      if [ -n "$KEEP_CONTEXT" ]; then
        echo "dispatch.sh: keeping the context of $AGENT_TITLE ($CTX_N Tasks since its last reset, limit $MAX_CTX): $KEEP_CONTEXT" >&2
      else
        echo "dispatch.sh: worker $AGENT_TITLE ($TO) already took $CTX_N Tasks since its last context reset (limit $MAX_CTX); nothing created. Give it a fresh context first: bash $HERE/fresh-worker.sh --terminal $TO --state $STATE   (or pass --keep-context \"<reason>\" when this Task continues the previous one)." >&2
        exit 8
      fi
    fi ;;
esac

W_MODEL="$(python3 "$ST" worker-info "$STATE" "$TO" model 2>/dev/null || true)"
W_EFFORT="$(python3 "$ST" worker-info "$STATE" "$TO" effort 2>/dev/null || true)"
W_TIER="$(python3 "$ST" model-tier "$W_MODEL")"
ACCEPTED_QUOTE="$FRONTIER_QUOTE"
if [ -z "$ACCEPTED_QUOTE" ] && [ -n "$TASK" ]; then ACCEPTED_QUOTE="$(python3 "$ST" frontier-accepted "$STATE" "$TASK" quote 2>/dev/null || true)"; fi
IS_FRONTIER=0; { [ "$TIER" = frontier ] || [ "$W_TIER" = frontier ]; } && IS_FRONTIER=1
[ "$IS_FRONTIER" = 1 ] || ACCEPTED_QUOTE=""
TIER_OVERRIDE_RAW="$TIER_OVERRIDE"
if [ -z "$TIER" ]; then
  echo "dispatch.sh: WARNING no --tier given; the Task's tier was not checked against the worker (${AGENT_TITLE} on '${W_MODEL:-unknown}' = $W_TIER)." >&2
elif [ "$TIER" != "$W_TIER" ]; then
  if [ -n "$TIER_OVERRIDE" ]; then
    echo "dispatch.sh: tier override accepted ($TIER Task on $W_TIER worker): $TIER_OVERRIDE" >&2
  else
    MATCHES="$(python3 "$ST" tier-workers "$STATE" "$TIER" | paste -sd ',' - | sed 's/,/, /g')"
    echo "dispatch.sh: tier mismatch: Task tier '$TIER' but worker $AGENT_TITLE runs '${W_MODEL:-unknown}' (tier $W_TIER); nothing created. Roster workers of tier $TIER: ${MATCHES:-none}. Send it to one of them, switch a worker's model, or pass --tier-override \"<reason>\"." >&2
    exit 5
  fi
else
  TIER_OVERRIDE=""  # nothing to override: do not record a reason for a matching dispatch
fi
# a retry goes one rung up: never the same model and effort as the attempt that failed
RETRY_SAME_OK="$TIER_OVERRIDE_RAW"
if [ -n "$RETRY_OF" ]; then
  P_MODEL="$(python3 "$ST" get "$STATE" "$RETRY_OF" model 2>/dev/null || true)"
  P_EFFORT="$(python3 "$ST" get "$STATE" "$RETRY_OF" effort 2>/dev/null || true)"
  if [ "${P_MODEL:-unknown}/${P_EFFORT}" = "${W_MODEL:-unknown}/${W_EFFORT}" ]; then
    if [ -n "$RETRY_SAME_OK" ]; then
      TIER_OVERRIDE="$TIER_OVERRIDE_RAW"
      echo "dispatch.sh: retry on the same model and effort accepted: $TIER_OVERRIDE" >&2
    else
      echo "dispatch.sh: retry on the same rung: $RETRY_OF failed on '${P_MODEL:-unknown}' effort '${P_EFFORT:-default}' and $AGENT_TITLE runs the same; nothing created. Send it one rung up (a higher effort or the next tier), or pass --tier-override \"<reason>\"." >&2
      exit 5
    fi
  fi
fi

# role guard: the evaluator checks work and never writes it; the planner plans and never builds
PLANNER="$(python3 "$ST" planner "$STATE" 2>/dev/null || true)"
IS_PLAN=0; case "$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in plan-*) IS_PLAN=1 ;; esac
W_ROLE="$(python3 "$ST" worker-info "$STATE" "$TO" role 2>/dev/null || true)"
EVALUATORS="$(python3 "$ST" role-workers "$STATE" evaluator 2>/dev/null | paste -sd ',' - | sed 's/,/, /g')"
IS_VERIFY=0; case "$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in verify-*) IS_VERIFY=1 ;; esac
ROLE_MSG=""
if [ -n "$PLANNER" ] && [ "${PLANNER%%$'\t'*}" = "$TO" ] && [ "${PLANNER##*$'\t'}" = locked ] && [ "$IS_PLAN" = 0 ]; then
  ROLE_MSG="worker $AGENT_TITLE is the planner and takes only Tasks titled plan-<title> (got '$TITLE')"
elif [ "$W_ROLE" = evaluator ] && [ "$IS_VERIFY" = 0 ]; then
  ROLE_MSG="worker $AGENT_TITLE is the evaluator and takes only Tasks titled verify-<title> (got '$TITLE')"
elif [ "$W_ROLE" != evaluator ] && [ "$IS_VERIFY" = 1 ] && [ -n "$EVALUATORS" ]; then
  ROLE_MSG="'$TITLE' is a verify Task and worker $AGENT_TITLE is not an evaluator. Evaluators in the roster: $EVALUATORS"
fi
# a verify Task never goes back to the worker that did the work it checks (its --deps)
if [ -z "$ROLE_MSG" ] && [ "$IS_VERIFY" = 1 ] && [ -n "$DEPS" ]; then
  for dep in $(python3 -c 'import json,sys
try: print(" ".join(str(x) for x in json.loads(sys.argv[1])))
except Exception: pass' "$DEPS"); do
    if [ "$(python3 "$ST" get "$STATE" "$dep" terminal 2>/dev/null || true)" = "$TO" ]; then
      ROLE_MSG="'$TITLE' checks $dep, which worker $AGENT_TITLE did itself; send it to another worker"; break
    fi
  done
fi
if [ -z "$ROLE_MSG" ]; then
  ROLE_OVERRIDE=""
elif [ -n "$ROLE_OVERRIDE" ]; then
  echo "dispatch.sh: role override accepted: $ROLE_OVERRIDE" >&2
else
  echo "dispatch.sh: role mismatch: $ROLE_MSG; nothing created. Send it to a matching worker or pass --role-override \"<reason>\"." >&2
  exit 9
fi

# parallel Tasks only on disjoint Ownership and Protected paths
PROT_ONLY=(); for ((i=1; i<${#PROT[@]}; i+=2)); do PROT_ONLY+=(--protected "${PROT[$i]}"); done
OVERLAPS="$(python3 "$ST" overlap "$STATE" --own "$OWN" ${PROT_ONLY[@]+"${PROT_ONLY[@]}"} --task "${TASK:-none}" 2>/dev/null || true)"
if [ -z "$OVERLAPS" ]; then
  OVERLAP_OK=""
elif [ -n "$OVERLAP_OK" ]; then
  echo "dispatch.sh: overlap accepted: $OVERLAP_OK" >&2
else
  printf 'dispatch.sh: path overlap with open Tasks; nothing created. Chain it with --deps, narrow the Ownership, or pass --allow-overlap "<reason>":\n%s\n' "$OVERLAPS" >&2
  exit 10
fi
# only terminals of this pane (Orca does not enforce it); skipped when Orca does not report the path
if [ "$DRY" = 0 ]; then
  T_PANE="$("$ORCA" terminal show --terminal "$TO" --json 2>/dev/null | python3 -c 'import json,sys
try: d=json.load(sys.stdin).get("result") or {}
except Exception: d={}
print((d.get("terminal") or d).get("worktreePath") or "")' 2>/dev/null || true)"
  if [ -n "$T_PANE" ] && [ "$(cd "$T_PANE" 2>/dev/null && pwd -P)" != "$(cd "$PANE" && pwd -P)" ]; then
    echo "dispatch.sh: worker $AGENT_TITLE ($TO) is in another pane ($T_PANE), not $PANE; nothing created. Send work only to this pane's terminals." >&2
    exit 11
  fi
fi

ITEM_ARGS=(); for it in "${ITEMS[@]}"; do ITEM_ARGS+=(--item "$it"); done

if [ "$DRY" = 1 ]; then
  echo "DRY RUN ($ORCA, state $STATE, pane $PANE, ${#ITEMS[@]} items):"
  [ -n "$TASK" ] || echo "  $ORCA orchestration task-create --spec @$SPEC_FILE --task-title \"$TITLE\" ${DEPS:+--deps '$DEPS'} --json"
  echo "  (cd $PANE && python3 $HERE/init-checklist.py --task \${TASK:-<new>} ... ${#ITEMS[@]} items --spec-out $STATE_DIR/specs/<task>.json)"
  echo "  bash $HERE/install-worker-contract.sh --pane $PANE --skill $SKILL --family $FAMILY"
  echo "  $ORCA orchestration dispatch --task <task> --to $TO --json"
  echo "  $ORCA terminal send --terminal $TO --text \"\$(cat brief)\" --enter --wait-submit 15 --json"
  echo "  $ORCA terminal rename --terminal $TO --title \"$AGENT_TITLE · $TITLE\""
  exit 0
fi

orca_json() { # run an orca command, print its stdout; fail on exit != 0, ok:false or state:failed
  local out rc err
  err="$(mktemp)"
  out="$("$ORCA" "$@" 2>"$err")"; rc=$?
  if [ $rc -eq 0 ] && ! printf '%s' "$out" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: sys.exit(0)
r=d.get("result") if isinstance(d,dict) else None
bad=(isinstance(d,dict) and d.get("ok") is False) or (isinstance(r,dict) and r.get("state")=="failed")
sys.exit(1 if bad else 0)'; then rc=1; fi
  if [ $rc -ne 0 ]; then
    echo "dispatch.sh: '$ORCA $1 $2' failed (exit $rc): $(cat "$err") $out" >&2
    rm -f "$err"; return 1
  fi
  rm -f "$err"; printf '%s' "$out"
}
now() { python3 "$ST" now; }
upsert() { python3 "$ST" upsert "$STATE" "$1" || echo "dispatch.sh: WARNING could not update $STATE" >&2; }
jstr() { python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"; }

# ---- 0. freeze the gate scripts (workers can edit the skill dir) ----
GATE_OUT="$(python3 "$ST" gate-snapshot "$STATE" "$HERE" ${ACCEPT_GATE[@]+"${ACCEPT_GATE[@]}"})"; grc=$?
if [ $grc -ne 0 ]; then
  echo "dispatch.sh: gate snapshot refused (exit $grc): $GATE_OUT" >&2; exit 4
fi
GATE_HASH="$(printf '%s' "$GATE_OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["hash"])')"
GATE_SETTLE="$(printf '%s' "$GATE_OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["settle"])')"

# ---- 1. Task ----
if [ -z "$TASK" ]; then
  DEP_ARGS=(); [ -n "$DEPS" ] && DEP_ARGS=(--deps "$DEPS")
  out="$(orca_json orchestration task-create --spec "$(cat "$SPEC_FILE")" --task-title "$TITLE" ${DEP_ARGS[@]+"${DEP_ARGS[@]}"} ${FROM[@]+"${FROM[@]}"} --json)" || exit 1
  TASK="$(printf '%s' "$out" | python3 "$ST" extract-id task)" || { echo "dispatch.sh: no task id in task-create output: $out" >&2; exit 1; }
fi
if [ -n "$FRONTIER_QUOTE" ]; then
  python3 "$ST" accept-frontier "$STATE" "$TASK" --quote "$FRONTIER_QUOTE" || { echo "dispatch.sh: could not record the frontier acceptance for $TASK" >&2; exit 1; }
fi
CHECKLIST="$PANE/.orca/tasks/$TASK/checklist.json"
REPORT="$PANE/.orca/tasks/$TASK/report.json"
SPEC_COPY="$STATE_DIR/specs/$TASK.json"
mkdir -p "$STATE_DIR/specs" "$STATE_DIR/briefs"

# ---- 1b. never send the same brief twice ----
PREV_STATUS="$(python3 "$ST" get "$STATE" "$TASK" status 2>/dev/null || true)"
if [ "$PREV_STATUS" = active ] && [ "$RESEND" = 0 ]; then
  echo "dispatch.sh: $TASK is already active (brief sent); nothing sent. Use --resend to send the brief again." >&2
  exit 3
fi

# ---- 2. checklist + specHash ----
PREV_HASH="$(python3 "$ST" get "$STATE" "$TASK" spec_hash 2>/dev/null || true)"
SPEC_HASH=""
if [ -f "$CHECKLIST" ] && [ "$FORCE_CL" = 0 ]; then
  CUR="$(python3 "$HERE/checklist_spec.py" "$CHECKLIST" 2>/dev/null || true)"
  if [ -n "$PREV_HASH" ] && [ "$CUR" = "$PREV_HASH" ]; then
    SPEC_HASH="$PREV_HASH"; echo "dispatch.sh: reusing checklist $CHECKLIST (specHash matches state)" >&2
  else
    die "checklist exists and does not match the state's spec_hash: $CHECKLIST (new Task id, or --force-checklist)"
  fi
else
  FORCE=(); [ "$FORCE_CL" = 1 ] && FORCE=(--force)
  out="$(cd "$PANE" && python3 "$HERE/init-checklist.py" --task "$TASK" --goal "$GOAL" --worker "$TO" \
        ${PROT[@]+"${PROT[@]}"} "${ACC[@]}" "${ITEM_ARGS[@]}" --spec-out "$SPEC_COPY" ${FORCE[@]+"${FORCE[@]}"} 2>"$STATE_DIR/briefs/$TASK.init.err")" \
    || { echo "dispatch.sh: init-checklist.py failed for $TASK: $(cat "$STATE_DIR/briefs/$TASK.init.err")" >&2; exit 1; }
  rm -f "$STATE_DIR/briefs/$TASK.init.err"
  SPEC_HASH="$(printf '%s' "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin)["specHash"])')" \
    || { echo "dispatch.sh: init-checklist.py printed no specHash: $out" >&2; exit 1; }
fi

# ---- 3. worker contract (once per pane; no-op when current) ----
bash "$HERE/install-worker-contract.sh" --pane "$PANE" --skill "$SKILL" --family "$FAMILY" --orca "$ORCA" >/dev/null \
  || { echo "dispatch.sh: install-worker-contract.sh failed" >&2; exit 1; }

# ---- 4. dispatch (reuse an existing dispatch_id on re-run) ----
DISPATCH="$(python3 "$ST" get "$STATE" "$TASK" dispatch_id 2>/dev/null || true)"
if [ -z "$DISPATCH" ]; then
  out="$(orca_json orchestration dispatch --task "$TASK" --to "$TO" ${FROM[@]+"${FROM[@]}"} --json)" || {
    upsert "{\"task_id\": $(jstr "$TASK"), \"status\": \"dispatch_failed\", \"spec_hash\": $(jstr "$SPEC_HASH")}"; exit 1; }
  DISPATCH="$(printf '%s' "$out" | python3 "$ST" extract-id dispatch)" || { echo "dispatch.sh: no dispatch id in: $out" >&2; exit 1; }
fi
upsert "$(python3 - "$TASK" "$DISPATCH" "$TO" "$AGENT" "$WAVE" "$ATTEMPT" "$SPEC_HASH" "$CHECKLIST" "$REPORT" "$SPEC_COPY" "$PANE" "$AGENT_TITLE" "$(now)" "$GATE_HASH" "$TIER" "$W_MODEL" "$W_EFFORT" "$TIER_OVERRIDE" "$ACCEPTED_QUOTE" "$KEEP_CONTEXT" "$ROLE_OVERRIDE" "$OWN" "$RETRY_OF" "$OVERLAP_OK" "${REQ_IDS[*]:-}" "$SCREEN_ANY" "$NO_REQUEST" ${PROT_ONLY[@]+"${PROT_ONLY[@]}"} <<'PY'
import json, sys
t, d, to, ag, wave, att, h, cl, rep, spec, pane, base, now, gate, tier, model, effort, override, quote, keep, role_override, own, retry_of, overlap_ok, requests, screen, no_request = sys.argv[1:28]
protected = [sys.argv[i + 1] for i in range(28, len(sys.argv) - 1) if sys.argv[i] == "--protected"]
entry = {"task_id": t, "dispatch_id": d, "terminal": to, "agent": ag, "wave": int(wave),
         "attempt": int(att), "status": "dispatched", "started": now, "settled": None,
         "spec_hash": h, "checklist": cl, "report": rep, "spec_path": spec, "pane": pane,
         "base_title": base, "gate_hash": gate}
# optional keys are written only when known, so a --resend without them keeps the earlier values
for key, val in (("tier", tier), ("model", model), ("effort", effort), ("tier_override", override),
                 ("frontier_quote", quote), ("keep_context", keep), ("role_override", role_override),
                 ("ownership", own), ("protected", protected), ("retry_of", retry_of), ("overlap_override", overlap_ok),
                 ("request", requests.split()), ("screen", screen), ("no_request", no_request)):
    if val:
        entry[key] = val
print(json.dumps(entry))
PY
)"

# ---- 5. short brief + send ----
BRIEF="$STATE_DIR/briefs/$TASK.txt"
FIRST_ACC="$(python3 -c 'import sys; a=sys.argv[1:]; print(a[1] if len(a)>1 else "")' "${ACC[@]}")"
[ ${#REQ_IDS[@]} -eq 0 ] || python3 "$ST" request-link "$STATE" "$TASK" "${REQ_IDS[@]}" \
  || echo "dispatch.sh: WARNING could not link $TASK to the requests" >&2
cat > "$BRIEF" <<EOF
Read once if new: .orca/worker-contract.md
Coordinator: $SELF | Task: $TASK | Dispatch: $DISPATCH | You: $TO
Checklist: $CHECKLIST
Report: $REPORT
Skill: $SKILL
Finish ONLY: bash $SKILL/scripts/orca-done.sh --from $TO --task $TASK --dispatch $DISPATCH --checklist $CHECKLIST --report $REPORT --expect-spec-hash $SPEC_HASH --summary "…"
Not done or a question: add --not-done "<the part of the spec you did not do>" and --question "<your question>" to that same line, once per item. A summary line does not reach the coordinator.
=== TASK ===
Goal: $GOAL
EOF
if [ -n "$REQ_JSON" ]; then
  printf '%s' "$REQ_JSON" | VERIFY_TASK="$IS_VERIFY" python3 -c '
import json, os, sys
for r in json.load(sys.stdin)["requests"]:
    print("Request " + r["id"] + ": " + r["restated"])
    if r.get("screen"):
        print("Screen: " + r["screen"] + " - the user\x27s screenshot shows this screen. Change exactly this control "
              "and check the result on it. Another tab or another control is not the request.")
        if os.environ.get("VERIFY_TASK") == "1":
            print("On that screen: open it in the running application, capture it, and compare what you see with "
                  "the request above.")' >> "$BRIEF"
fi
cat >> "$BRIEF" <<EOF
Change: $CHANGE
Ownership: $OWN
Out of scope: $OOS
Acceptance: $FIRST_ACC
Done-when: see checklist (mark with: python3 $SKILL/scripts/mark-item.py --checklist $CHECKLIST --id N --evidence "…" or --run "<cmd>")
EOF
# pstack skills set disable-model-invocation: Claude Code lets a worker call one only when the message it
# received holds the command as a separate word, so the brief must carry them (plugin and plain-skill names).
case "$FAMILY" in
  pstack)
    PS_NAMES="poteto-mode architect how why tdd blast-radius interrogate sharpen in-your-own-words figure-it-out statechart benchmark-checklist show-me-your-work technical-writing unslop create-verification-skill maintain-verification-skill correct"
    PS_LINE="Method skills you may invoke:"
    for n in $PS_NAMES; do PS_LINE="$PS_LINE /pstack:$n"; done
    for n in $PS_NAMES; do PS_LINE="$PS_LINE /$n"; done
    echo "$PS_LINE" >> "$BRIEF"
    # the skills that fit this kind of Task, named in the brief so the worker does not have to remember them
    case "$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in
      plan-*) echo "Plan Task: first /pstack:in-your-own-words (restate the goal), then /pstack:sharpen on the request; for a large migration /pstack:figure-it-out. Write no product code." >> "$BRIEF" ;;
      verify-*) echo "Verify Task: /pstack:statechart when the change moves something between states (approval, payment, retry); /pstack:benchmark-checklist when a Done-when item is a measured number." >> "$BRIEF" ;;
      docs-*) echo "Docs Task: /pstack:technical-writing, then /pstack:unslop on the text you wrote." >> "$BRIEF" ;;
      *) case "$TIER" in heavy|frontier) echo "Long Task: keep a decision log with /pstack:show-me-your-work and name its path in your report." >> "$BRIEF" ;; esac ;;
    esac ;;
esac
"$ORCA" terminal wait --terminal "$TO" --for tui-idle --timeout-ms 120000 --json >/dev/null 2>&1 || true
if ! orca_json terminal send --terminal "$TO" --text "$(cat "$BRIEF")" --enter --wait-submit 15 --json >/dev/null; then
  upsert "{\"task_id\": $(jstr "$TASK"), \"status\": \"send_failed\"}"; exit 1
fi

# ---- 6. tab title + state ----
TAB="$(python3 -c 'import sys; s=f"{sys.argv[1]} · {sys.argv[2]}"; print(s if len(s)<=40 else s[:39]+"…")' "$AGENT_TITLE" "$TITLE")"
"$ORCA" terminal rename --terminal "$TO" --title "$TAB" --json >/dev/null 2>&1 || echo "dispatch.sh: WARNING rename failed for $TO" >&2
# title is the tab name; task_title is the Task's own title, which settle.sh reads to tell a
# verify- Task (its acceptance may be the whole suite) from an implement Task (it may not).
upsert "{\"task_id\": $(jstr "$TASK"), \"status\": \"active\", \"title\": $(jstr "$TAB"), \"task_title\": $(jstr "$TITLE")}"
python3 -c 'import json,sys; print(json.dumps(dict(zip(["ok","taskId","dispatchId","terminal","specHash","checklist","report","brief","state","gateHash","settle"],[True]+sys.argv[1:]))))' \
  "$TASK" "$DISPATCH" "$TO" "$SPEC_HASH" "$CHECKLIST" "$REPORT" "$BRIEF" "$STATE" "$GATE_HASH" "$GATE_SETTLE"
