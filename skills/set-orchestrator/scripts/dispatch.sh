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
#     [--send-busy "<reason>"] [--no-commit] [--method "<skill>[,<skill>]"|none] (--request <r1>[,<r2>...] | --no-request "<reason>")
#
# Orca executable: --orca, else orch_state.py orca-exe (the lookup every script shares).
# Method skills (family pstack): the brief names only the skills of the Task's kind and tier (orch_state.py
# method-lines). A light Task names none and says "Method: work directly". Titles that start with plan-, verify-
# or docs- get their own skills. --method "<a,b>" sets the list for this Task (a /pstack:correct or
# create-verification-skill Task), --method none names no skill; an unknown name is exit 2. The names are
# /pstack:<n> when the worker's agent has pstack as a plugin (Claude Code: the orchestrator's config dir;
# Codex: ${CODEX_HOME:-$HOME/.codex}), else /<n> (plain skills: Pi, OpenCode).
# A light Task whose Ownership is only under plans/ changes no product file: a note says that your own
# subagent can do it without a worker (coordinator-loop.md, "Own subagent or a worker").
# Input checks (exit 2, nothing created): --change must not hold the Method line ("Method skills you may invoke:
# /..."; a Task about that line may name it), a contract marker, or a line or sentence of 40 characters or more of
# the worker contract or of a Method or Context cell of references/skill-families.md, because the pane's contract
# and the brief already carry them. A plan- Task's Ownership lies under plans/. A retry (--attempt 2 --retry-of)
# has the failed Task's Ownership and deps, and an --attempt 1 Task may not take the title of a verify_failed Task
# (that is a retry: --attempt 2 --retry-of <its id>) until a retry of it settled; a verify- title is not checked.
# A --task of an entry that is a retry keeps its attempt 2 and retry_of without the two flags.
# Ownership paths compare in one spelling (orch_state.py path_tokens): quotes, a leading ./, a trailing / or /**
# and a note in parentheses such as "(new file)" are dropped, and plans/../src is src. A glob meets a path under
# its fixed part (src/**/*.py meets src/app.py).
# Brief lines the script writes itself: "Branch: <current branch of the pane>", and "Git: commit your work on this
# branch, do not push, never git add -A" (--no-commit: "Git: do not commit"). A verify- Task also gets a line that
# says to be skeptical, use the product the way a user does, and pass or fail each item hard, and a line that
# says to compare the running application with each Request line and to name what is not done.
# --no-commit: the entry records no_commit, and settle.sh's scope check then reads the pane's uncommitted files too.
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
# required (exit 2 without it). A --to worker with no model in roster[] (not in it, or no model there) is
# exit 5 as well, never a silent "standard": rerun on.sh for a missing handle, record the model with
# "orch_state.py roster-set <state> <handle> --model <m> [--effort <e>]" (unknown counts as standard), or
# pass --tier-override "<reason>". The entry records tier, model and effort. A --resend of a Task already in
# the state is not refused for a worker with no model: it warns and reuses the entry's model, effort and tier.
# Retry: one only. --attempt 2 needs --retry-of <task id of the failed attempt>, and the worker must
# not run the same model and effort as that attempt (exit 5; --tier-override "<reason>" lets it
# through). --attempt 3 or more is exit 2. The entry records retry_of, and deps only when the Task is
# created: a --resend with --deps never changes them.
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
# counted with, its own entry. --keep-context, for any agent, is exit 8 when the Ownership shares no path with
# the last Task that terminal took (orch_state.py keep-context-check); a previous Task without Ownership, or one
# that started before the terminal's last context reset, is not checked.
# Exit: 0 dispatched and sent; 4 gate scripts changed (nothing created); 2 bad input (also a flag with no value);
# 3 already active (nothing sent; tested before 11 and 12, so a worker busy on that Task gets no probe); 1 an Orca step failed;
# 5 Task tier differs from the worker's tier (nothing created); 6 not used any more (was: frontier dispatch without the user's acceptance);
# 7 the terminal has another open Dispatch (nothing created); 8 the Claude worker's context is full (nothing created);
# 12 the terminal is busy (nothing created, see below);
# 9 role mismatch (nothing created): a roster worker with role "evaluator" (orch_state.py roster-set --role evaluator)
# takes only Tasks whose title starts with "verify-", and while the roster has an evaluator a "verify-" Task goes
# to one. The planner (orch_state.py planner: the first Codex worker that is not the evaluator) takes only Tasks whose
# title starts with "plan-", as long as another worker that is not the evaluator can build. While the Run has a
# planner, a plan- Task goes to it.
# A verify- Task whose --deps name a Task this terminal did is also a role mismatch. So is one whose --deps name a
# Task that ran on this worker's known model and effort (sonnet = claude-sonnet-4-5; orch_state.py
# verify-model-check), but only while another roster worker (not the planner, not a terminal of the deps) runs
# another known model or effort; with none it goes through with a WARNING. Never for a worker with role evaluator.
# --role-override "<reason>" lets a mismatch through and stores role_override. No evaluator and no planner: no check.
# 10 path overlap (nothing created): the Ownership meets the Ownership or Protected paths of an open Task of
# another terminal, or the Protected paths meet its Ownership (orch_state.py overlap). Chain it with --deps,
# or --allow-overlap "<reason>" (stored as overlap_override). The entry records ownership and protected.
# 11 the terminal is in another pane (nothing created): Orca's worktreePath for --to differs from the pane.
# Skipped when Orca does not report the path, and in --dry-run.
# 12 the terminal is busy (nothing created): next, "terminal wait --for tui-idle" gets 10 s, and a timeout refuses the
# Task. Orca reports tui-idle for Claude Code, Codex, Gemini, Antigravity, OMP, Pi and Grok (names match without
# case). For any other agent (OpenCode, a terminal with no agent type) it cannot tell idle from busy, so that terminal
# is not checked and a warning says so. An Orca error other than a timeout is a warning, not a refusal. --send-busy
# "<reason>" lets a busy terminal through and stores send_busy (orch_state.py report lists it). A send without it
# clears an earlier send_busy of the Task. A --resend is checked too. Skipped in --dry-run. The wait right before the
# send (up to 2 minutes, then it sends) stays. Each run but --dry-run sets bind_pending (orch_state.py bind-pending).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
ST="$HERE/orch_state.py"
TO=""; TITLE=""; SPEC_FILE=""; GOAL=""; CHANGE=""; OWN=""; OOS="see Task spec"; TASK=""; DEPS=""
SELF="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"; FROM_GIVEN=0; STATE=""; PANE=""; AGENT=""; AGENT_TITLE=""
TIER=""; TIER_OVERRIDE=""; FRONTIER_QUOTE=""; OVERRIDE_GIVEN=0; QUOTE_GIVEN=0; ROLE_OVERRIDE=""; ROLE_GIVEN=0
MAX_CTX=""; MAX_GIVEN=0; KEEP_CONTEXT=""; KEEP_GIVEN=0
HARD_CTX=6  # Tasks one Claude context may take since its last reset; --keep-context stops working here
RETRY_OF=""; OVERLAP_OK=""; OVERLAP_GIVEN=0; SEND_BUSY=""; SEND_BUSY_GIVEN=0; METHOD=""; METHOD_GIVEN=0; METHOD_OUT=""
IDLE_MS=10000  # how long a terminal gets to report tui-idle before the Task is refused (exit 12)
REQ_IDS=(); REQ_RAW=""; REQ_GIVEN=0; NO_REQUEST=""; NO_REQ_GIVEN=0
WAVE=1; ATTEMPT=1; ATTEMPT_GIVEN=0; FAMILY=""; ORCA=""; FORCE_CL=0; DRY=0; RESEND=0; ACCEPT_GATE=(); NO_COMMIT=0
ITEMS=(); PROT=(); ACC=()
die() { echo "dispatch.sh: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  ARGS_LEFT=$#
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
    --attempt) ATTEMPT="${2:-}"; ATTEMPT_GIVEN=1; shift 2 ;;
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
    --no-commit) NO_COMMIT=1; shift ;;
    --send-busy) SEND_BUSY="${2:-}"; SEND_BUSY_GIVEN=1; shift 2 ;;
    --method) METHOD="${2:-}"; METHOD_GIVEN=1; shift 2 ;;
    -h|--help) sed -n '2,128p' "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
  # a flag that takes a value came last: "shift 2" failed and shifted nothing
  [ $# -lt "$ARGS_LEFT" ] || die "$1 needs a value: $1 \"<value>\" (dispatch.sh --help lists the flags)"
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

# ---- resolve ORCA (the shared lookup) and the state file ----
[ -n "$ORCA" ] || ORCA="$(python3 "$ST" orca-exe)"
if [ -z "$STATE" ]; then
  [ -n "$SELF" ] || die "--from <self handle> or --state is required outside an Orca terminal"
  STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${SELF//:/_}.json"  # chat addresses contain ":"
fi
[ -f "$STATE" ] || die "state file not found: $STATE (run '/set-orchestrator on' first)"
# only the live orchestrator runs this: the hooks bind its Claude session on their next call
[ "$DRY" = 1 ] || python3 "$ST" bind-pending "$STATE" >/dev/null 2>&1 || true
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
CHANGE_ERR="$(python3 "$ST" change-check "$CHANGE" --template "$SKILL/references/worker-contract.md" 2>&1 >/dev/null)" \
  || die "--change holds $CHANGE_ERR; nothing created. The pane's .orca/worker-contract.md and the brief already carry it: write only what this Task changes, in one or two sentences"
IS_PLAN=0; case "$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in plan-*) IS_PLAN=1 ;; esac
IS_VERIFY=0; case "$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in verify-*) IS_VERIFY=1 ;; esac
if [ "$IS_PLAN" = 1 ]; then
  NOT_PLANS="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import orch_state
print(" ".join(p for p in orch_state.path_tokens(sys.argv[2]) if p != "plans" and not p.startswith("plans/")))' "$HERE" "$OWN")"
  [ -z "$NOT_PLANS" ] || die "a plan- Task writes only its plan, so its Ownership lies under plans/ (outside it: $NOT_PLANS); nothing created. Use --ownership plans/<slug>/outcome.md, or title the Task without plan- when it changes product code"
fi
FROM=(); [ "$FROM_GIVEN" = 1 ] && FROM=(--from "$SELF")
[ -n "$AGENT" ] || AGENT="$(python3 "$ST" worker-info "$STATE" "$TO" agent 2>/dev/null || true)"
[ -n "$AGENT_TITLE" ] || AGENT_TITLE="$(python3 "$ST" roster-title "$STATE" "$TO" 2>/dev/null || true)"
[ -n "$AGENT_TITLE" ] || AGENT_TITLE="${AGENT:-worker}"

# ---- guards (nothing is created before they pass): input, open dispatch, context, tier, frontier ----
case "$TIER" in light|standard|heavy|frontier) ;; *) die "--tier light|standard|heavy|frontier is required (got '$TIER'): model-routing.md, Tiers" ;; esac
[ "$OVERLAP_GIVEN" = 0 ] || [ -n "$OVERLAP_OK" ] || die "--allow-overlap needs a non-empty reason"
[ "$SEND_BUSY_GIVEN" = 0 ] || [ -n "${SEND_BUSY// /}" ] || die "--send-busy needs a reason (non-empty): why this brief may go to a busy terminal"
# a Task that is already a retry stays one: its resend takes attempt and retry_of from its entry
if [ "$ATTEMPT_GIVEN" = 0 ] && [ -z "$RETRY_OF" ] && [ -n "$TASK" ]; then
  _of="$(python3 "$ST" get "$STATE" "$TASK" retry_of 2>/dev/null || true)"
  [ -z "$_of" ] || { ATTEMPT=2; RETRY_OF="$_of"; }
fi
case "$ATTEMPT" in 1) [ -z "$RETRY_OF" ] || die "--retry-of needs --attempt 2" ;;
  2) [ -n "$RETRY_OF" ] || die "--attempt 2 needs --retry-of <task id of the failed attempt>"
     python3 "$ST" get "$STATE" "$RETRY_OF" >/dev/null 2>&1 || die "--retry-of $RETRY_OF: no such Task in the state file" ;;
  *) die "--attempt $ATTEMPT: one retry only; a second failure stops the Task (coordinator-loop.md, Failed Task retry)" ;; esac
RETRY_ERR="$(python3 "$ST" retry-check "$STATE" --title "$TITLE" --attempt "$ATTEMPT" --retry-of "$RETRY_OF" \
  --own "$OWN" --deps "$DEPS" --task "$TASK" 2>&1 >/dev/null)" || die "$RETRY_ERR; nothing created"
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

# --keep-context means "this Task continues the previous one": only on files that Task owned
if [ -n "$KEEP_CONTEXT" ]; then
  KEEP_ERR="$(python3 "$ST" keep-context-check "$STATE" "$TO" --own "$OWN" ${EXCLUDE[@]+"${EXCLUDE[@]}"} 2>&1 >/dev/null)" || {
    echo "dispatch.sh: $KEEP_ERR; nothing created. Drop --keep-context: a Task on other files is a new Task. If $AGENT_TITLE then took its limit of Tasks per context, send the Task to another worker, or (a Claude worker) give it a fresh context first: bash $HERE/fresh-worker.sh --terminal $TO --state $STATE" >&2
    exit 8; }
fi

W_AGENT="$(python3 "$ST" worker-info "$STATE" "$TO" agent 2>/dev/null || true)"; [ -n "$W_AGENT" ] || W_AGENT="$AGENT"
W_AGENT="$(printf '%s' "$W_AGENT" | tr '[:upper:]' '[:lower:]')"  # agent names match without case
# the method skills this brief names; a resend keeps the list the Task was sent with
if [ "$METHOD_GIVEN" = 0 ] && [ -n "$TASK" ]; then
  METHOD="$(python3 "$ST" get "$STATE" "$TASK" method 2>/dev/null || true)"; [ -z "$METHOD" ] || METHOD_GIVEN=1
fi
PS_PLUGIN=0  # 1: this worker's agent has pstack as a plugin, so its skills are /pstack:<name>
case "$W_AGENT" in
  claude*) compgen -G "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache/*/pstack" >/dev/null 2>&1 && PS_PLUGIN=1 ;;
  codex*) compgen -G "${CODEX_HOME:-$HOME/.codex}/plugins/cache/*/pstack" >/dev/null 2>&1 && PS_PLUGIN=1 ;;
esac
METHOD_ARGS=(); [ "$METHOD_GIVEN" = 0 ] || METHOD_ARGS=(--method "$METHOD")
METHOD_OUT="$(python3 "$ST" method-lines --family "$FAMILY" --title "$TITLE" --tier "$TIER" --agent "$W_AGENT" --plugin "$PS_PLUGIN" ${METHOD_ARGS[@]+"${METHOD_ARGS[@]}"})" || exit 2
case "$TIER:$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in
  light:plan-*|light:verify-*|light:docs-*) ;;
  light:*)
    if python3 -c 'import re,sys
t = [x for x in re.split(r"[\s,]+", sys.argv[1]) if x]
sys.exit(0 if t and all(x.startswith("plans/") for x in t) else 1)' "$OWN" 2>/dev/null; then
      echo "dispatch.sh: note: this light Task owns only files under plans/, so it changes no product file. Your own subagent can do such work without a worker; record it with: python3 $ST local-task $STATE --title \"<t>\" --result \"<what was done and how you checked it>\" --request <id> (coordinator-loop.md, Own subagent or a worker)." >&2
    fi ;;
esac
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
# a resend of a Task already in the state: with no model in roster[], what its entry recorded still holds
REUSED=0
if [ -z "$W_MODEL" ] && [ "$RESEND" = 1 ] && [ -n "$TASK" ]; then
  E_MODEL="$(python3 "$ST" get "$STATE" "$TASK" model 2>/dev/null || true)"
  E_TIER="$(python3 "$ST" get "$STATE" "$TASK" tier 2>/dev/null || true)"
  if [ -n "$E_MODEL" ] || [ -n "$E_TIER" ]; then
    REUSED=1; W_MODEL="$E_MODEL"; W_EFFORT="$(python3 "$ST" get "$STATE" "$TASK" effort 2>/dev/null || true)"
    W_TIER="${E_TIER:-$(python3 "$ST" model-tier "$W_MODEL")}"
    echo "dispatch.sh: WARNING worker $AGENT_TITLE ($TO) has no model in roster[]; the resend of $TASK reuses model '${W_MODEL:-unknown}' effort '${W_EFFORT:-default}' tier $W_TIER from its entry. Record the worker's model before its next Task (read it from the worker's status line): python3 $ST roster-set $STATE $TO --model <model> [--effort <effort>]" >&2
  fi
fi
ACCEPTED_QUOTE="$FRONTIER_QUOTE"
if [ -z "$ACCEPTED_QUOTE" ] && [ -n "$TASK" ]; then ACCEPTED_QUOTE="$(python3 "$ST" frontier-accepted "$STATE" "$TASK" quote 2>/dev/null || true)"; fi
IS_FRONTIER=0; { [ "$TIER" = frontier ] || [ "$W_TIER" = frontier ]; } && IS_FRONTIER=1
[ "$IS_FRONTIER" = 1 ] || ACCEPTED_QUOTE=""
TIER_OVERRIDE_RAW="$TIER_OVERRIDE"
if [ -z "$W_MODEL" ] && [ "$REUSED" = 0 ]; then
  # no model recorded: the tier is unknown, never a silent "standard"
  if [ -n "$TIER_OVERRIDE" ]; then
    echo "dispatch.sh: tier override accepted ($AGENT_TITLE has no model in roster[]): $TIER_OVERRIDE" >&2
  else
    IN_ROSTER="$(python3 -c 'import json, sys
print(any(isinstance(r, dict) and r.get("handle") == sys.argv[2] for r in json.load(open(sys.argv[1])).get("roster") or []))' "$STATE" "$TO" 2>/dev/null)"
    if [ "$IN_ROSTER" = True ]; then
      echo "dispatch.sh: worker $AGENT_TITLE ($TO) has no model in roster[], so its tier is unknown; nothing created. Record it (read it from the worker's status line): python3 $ST roster-set $STATE $TO --model <model> [--effort <effort>], where --model unknown counts as standard. Or pass --tier-override \"<reason>\"." >&2
    else
      echo "dispatch.sh: worker $TO is not in roster[] of $STATE, so its model and tier are unknown; nothing created. Rerun on.sh (bash $HERE/on.sh) so the roster lists it, then record its model: python3 $ST roster-set $STATE $TO --model <model> [--effort <effort>], where --model unknown counts as standard. Or pass --tier-override \"<reason>\"." >&2
    fi
    exit 5
  fi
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
W_ROLE="$(python3 "$ST" worker-info "$STATE" "$TO" role 2>/dev/null || true)"
EVALUATORS="$(python3 "$ST" role-workers "$STATE" evaluator 2>/dev/null | paste -sd ',' - | sed 's/,/, /g')"
ROLE_MSG=""
P_HANDLE="${PLANNER%%$'\t'*}"; P_TITLE="${PLANNER#*$'\t'}"; P_TITLE="${P_TITLE%%$'\t'*}"
if [ -n "$PLANNER" ] && [ "$P_HANDLE" = "$TO" ] && [ "${PLANNER##*$'\t'}" = locked ] && [ "$IS_PLAN" = 0 ]; then
  ROLE_MSG="worker $AGENT_TITLE is the planner and takes only Tasks titled plan-<title> (got '$TITLE')"
elif [ "$W_ROLE" = evaluator ] && [ "$IS_VERIFY" = 0 ]; then
  ROLE_MSG="worker $AGENT_TITLE is the evaluator and takes only Tasks titled verify-<title> (got '$TITLE')"
elif [ "$W_ROLE" != evaluator ] && [ "$IS_VERIFY" = 1 ] && [ -n "$EVALUATORS" ]; then
  ROLE_MSG="'$TITLE' is a verify Task and worker $AGENT_TITLE is not an evaluator. Evaluators in the roster: $EVALUATORS"
elif [ "$IS_PLAN" = 1 ] && [ -n "$PLANNER" ] && [ "$P_HANDLE" != "$TO" ]; then
  ROLE_MSG="'$TITLE' is a plan Task and the Run's planner is $P_TITLE ($P_HANDLE), not $AGENT_TITLE; send it to the planner"
fi
# a verify Task never goes back to the worker that did the work it checks (its --deps), nor to a worker
# on the same model and effort, which shares that work's blind spots, while another worker could take it
if [ -z "$ROLE_MSG" ] && [ "$IS_VERIFY" = 1 ] && [ -n "$DEPS" ]; then
  for dep in $(python3 -c 'import json,sys
try: print(" ".join(str(x) for x in json.loads(sys.argv[1])))
except Exception: pass' "$DEPS"); do
    if [ "$(python3 "$ST" get "$STATE" "$dep" terminal 2>/dev/null || true)" = "$TO" ]; then
      ROLE_MSG="'$TITLE' checks $dep, which worker $AGENT_TITLE did itself; send it to another worker"; break
    fi
  done
  if [ -z "$ROLE_MSG" ]; then
    SAME_MODEL="$(python3 "$ST" verify-model-check "$STATE" "$TO" --deps "$DEPS" 2>&1)"
    if [ $? = 2 ]; then ROLE_MSG="'$TITLE' $SAME_MODEL"
    elif [ -n "$SAME_MODEL" ]; then echo "dispatch.sh: WARNING '$TITLE' $SAME_MODEL" >&2; fi
  fi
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
  # never send the same brief twice; before the busy probe, since a worker busy on this very Task is the usual case
  if [ -n "$TASK" ] && [ "$RESEND" = 0 ] && [ "$(python3 "$ST" get "$STATE" "$TASK" status 2>/dev/null || true)" = active ]; then
    echo "dispatch.sh: $TASK is already active (brief sent); nothing sent. Use --resend to send the brief again." >&2
    exit 3
  fi
  T_PANE="$("$ORCA" terminal show --terminal "$TO" --json 2>/dev/null | python3 -c 'import json,sys
try: d=json.load(sys.stdin).get("result") or {}
except Exception: d={}
print((d.get("terminal") or d).get("worktreePath") or "")' 2>/dev/null || true)"
  if [ -n "$T_PANE" ] && [ "$(cd "$T_PANE" 2>/dev/null && pwd -P)" != "$(cd "$PANE" && pwd -P)" ]; then
    echo "dispatch.sh: worker $AGENT_TITLE ($TO) is in another pane ($T_PANE), not $PANE; nothing created. Send work only to this pane's terminals." >&2
    exit 11
  fi
  # a busy terminal gets no brief: Orca's tui-idle, for the agents whose state Orca reports
  case "$W_AGENT" in
    claude*|codex*|gemini*|antigravity*|agy*|omp*|pi|pi-*|grok*)
      IDLE_OUT="$("$ORCA" terminal wait --terminal "$TO" --for tui-idle --timeout-ms "$IDLE_MS" --json 2>/dev/null)"
      if [ $? = 0 ]; then
        SEND_BUSY=""  # idle: nothing to override
      else
        IDLE_CODE="$(printf '%s' "$IDLE_OUT" | python3 -c 'import json,sys
try: print((json.load(sys.stdin).get("error") or {}).get("code") or "unknown")
except Exception: print("unknown")' 2>/dev/null)"
        if [ "$IDLE_CODE" != timeout ]; then
          SEND_BUSY=""
          echo "dispatch.sh: WARNING could not check whether $AGENT_TITLE ($TO) is idle (Orca: $IDLE_CODE); sending anyway." >&2
        elif [ -n "$SEND_BUSY" ]; then
          echo "dispatch.sh: sending to the busy terminal $AGENT_TITLE ($TO): $SEND_BUSY" >&2
        else
          echo "dispatch.sh: worker $AGENT_TITLE ($TO) is busy: Orca did not report it idle (tui-idle) within $((IDLE_MS / 1000)) s; nothing created. Wait until it is idle and run this again, send the Task to another idle worker of tier $TIER (python3 $HERE/pane-roster.py --pane \"$PANE\" --self $SELF), or pass --send-busy \"<reason>\" when the brief may queue behind its current turn." >&2
          exit 12
        fi
      fi ;;
    *)
      SEND_BUSY=""
      echo "dispatch.sh: Orca does not report whether ${W_AGENT:-this agent} is idle, so $AGENT_TITLE ($TO) is not checked; make sure it is idle." >&2 ;;
  esac
fi

ITEM_ARGS=(); for it in "${ITEMS[@]}"; do ITEM_ARGS+=(--item "$it"); done

if [ "$DRY" = 1 ]; then
  echo "DRY RUN ($ORCA, state $STATE, pane $PANE, ${#ITEMS[@]} items):"
  echo "  $ORCA terminal wait --terminal $TO --for tui-idle --timeout-ms $IDLE_MS --json   (a timeout refuses with exit 12; agent '${W_AGENT:-unknown}')"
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
CREATED=0
if [ -z "$TASK" ]; then
  CREATED=1  # the entry then records deps, also an empty list, so a retry can be compared with them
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
# a send without the busy override clears the reason an earlier send of this Task stored
CLEAR_BUSY=0
[ -n "$SEND_BUSY" ] || [ -z "$(python3 "$ST" get "$STATE" "$TASK" send_busy 2>/dev/null)" ] || CLEAR_BUSY=1
upsert "$(CLEAR_BUSY="$CLEAR_BUSY" python3 - "$TASK" "$DISPATCH" "$TO" "$AGENT" "$WAVE" "$ATTEMPT" "$SPEC_HASH" "$CHECKLIST" "$REPORT" "$SPEC_COPY" "$PANE" "$AGENT_TITLE" "$(now)" "$GATE_HASH" "$TIER" "$W_MODEL" "$W_EFFORT" "$TIER_OVERRIDE" "$ACCEPTED_QUOTE" "$KEEP_CONTEXT" "$ROLE_OVERRIDE" "$OWN" "$RETRY_OF" "$OVERLAP_OK" "${REQ_IDS[*]:-}" "$SCREEN_ANY" "$NO_REQUEST" "$DEPS" "$HERE" "$CREATED" "$NO_COMMIT" "$SEND_BUSY" ${PROT_ONLY[@]+"${PROT_ONLY[@]}"} <<'PY'
import json, os, sys
t, d, to, ag, wave, att, h, cl, rep, spec, pane, base, now, gate, tier, model, effort, override, quote, keep, role_override, own, retry_of, overlap_ok, requests, screen, no_request, deps, here, created, no_commit, send_busy = sys.argv[1:33]
protected = [sys.argv[i + 1] for i in range(33, len(sys.argv) - 1) if sys.argv[i] == "--protected"]
sys.path.insert(0, here)
import orch_state  # noqa: E402
deps = orch_state.dep_ids(deps) if deps.strip() else []
entry = {"task_id": t, "dispatch_id": d, "terminal": to, "agent": ag, "wave": int(wave),
         "attempt": int(att), "status": "dispatched", "started": now, "settled": None,
         "spec_hash": h, "checklist": cl, "report": rep, "spec_path": spec, "pane": pane,
         "base_title": base, "gate_hash": gate}
# optional keys are written only when known, so a --resend without them keeps the earlier values
for key, val in (("tier", tier), ("model", model), ("effort", effort), ("tier_override", override),
                 ("frontier_quote", quote), ("keep_context", keep), ("role_override", role_override),
                 ("ownership", own), ("protected", protected), ("retry_of", retry_of), ("overlap_override", overlap_ok),
                 ("request", requests.split()), ("screen", screen), ("no_request", no_request),
                 ("no_commit", no_commit == "1"), ("send_busy", send_busy)):
    if val:
        entry[key] = val
if os.environ.get("CLEAR_BUSY") == "1":
    entry["send_busy"] = None  # this send found the worker idle, or could not tell
if created == "1":
    entry["deps"] = deps  # the deps the Task was created with, also none; a resend never changes them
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
Not done or a question: add --not-done "<the part of the spec you did not do>" and --question "<your question>" to that same line, once per item. The gate reads the summary too, so a gap you only name there also stops the Task, without saying exactly what is open.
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
BRANCH="$(git -C "$PANE" branch --show-current 2>/dev/null || true)"
[ -n "$BRANCH" ] || { _head="$(git -C "$PANE" rev-parse --short HEAD 2>/dev/null || true)"; [ -z "$_head" ] || BRANCH="(detached HEAD at $_head)"; }
[ -z "$BRANCH" ] || echo "Branch: $BRANCH" >> "$BRIEF"
if [ "$NO_COMMIT" = 1 ]; then
  echo "Git: do not commit and do not push. Leave your changes uncommitted in the working tree; the coordinator commits them." >> "$BRIEF"
else
  echo "Git: commit your work on the current branch as you go, but do not push. Never git add -A: add only the paths you changed." >> "$BRIEF"
fi
[ "$IS_VERIFY" = 0 ] || echo "Verify: be skeptical. Use the product the way a user does (run it, open the screen, call the endpoint), not only the tests, and pass or fail each Done-when item hard: no partial pass." >> "$BRIEF"
[ "$IS_VERIFY" = 0 ] || echo "Verify the request, not only the checklist: open the running application (the project's verify-<app> skill when it has one), compare what you see with each Request line above, and name every part of the request that is not done with --not-done. Change no product file." >> "$BRIEF"
# pstack skills set disable-model-invocation: Claude Code lets a worker call one only when the message it
# received holds the command as a separate word, so the brief names them. Every name costs the worker
# context: orch_state.py method-lines picks the skills of this Task's kind and tier, none for a light Task.
printf '%s\n' "$METHOD_OUT" | sed '/^$/d' >> "$BRIEF"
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
[ "$METHOD_GIVEN" = 0 ] || upsert "{\"task_id\": $(jstr "$TASK"), \"method\": $(jstr "$METHOD")}"
python3 -c 'import json,sys; print(json.dumps(dict(zip(["ok","taskId","dispatchId","terminal","specHash","checklist","report","brief","state","gateHash","settle"],[True]+sys.argv[1:]))))' \
  "$TASK" "$DISPATCH" "$TO" "$SPEC_HASH" "$CHECKLIST" "$REPORT" "$BRIEF" "$STATE" "$GATE_HASH" "$GATE_SETTLE"
