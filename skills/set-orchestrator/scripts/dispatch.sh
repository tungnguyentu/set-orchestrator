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
#     [--family ak|pstack|none] [--orca <exe>] [--force-checklist] [--resend] [--dry-run] \
#     [--role-override "<reason>"] \
#     [--send-busy "<reason>"] [--no-commit] [--method "<skill>[,<skill>]"|none] (--request <r1>[,<r2>...] | --no-request "<reason>")
#
# Orca executable: --orca, else orch_state.py orca-exe (the lookup every script shares).
# A flag that version 1.0.58 or 1.0.59 (--allow-overlap) removed is exit 2 with one sentence that says to drop it. A skill family other
# than ak, pstack or none (--family, else the state's skill_family) is exit 2 as well, before anything is created.
# Method skills (family pstack): the brief names only the skills of the Task's kind (orch_state.py
# method-lines). A build Task gets the seven build skills. Titles that start with plan-, verify-
# or docs- get their own skills. --method "<a,b>" sets the list for this Task (a /pstack:correct or
# create-verification-skill Task), --method none names no skill and the brief says "Method: work directly";
# an unknown name is exit 2. The names are /pstack:<n> when the worker's agent has pstack as a plugin
# (Claude Code: the orchestrator's config dir;
# Codex: ${CODEX_HOME:-$HOME/.codex}), else /<n> (plain skills: Pi, OpenCode).
# A Task whose Ownership is only under plans/ changes no product file: a note says that your own subagent
# can do it without a worker (coordinator-loop.md, "Own subagent or a worker"). Not for a plan-, verify- or
# docs- Task.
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
# The output JSON's "settle" is the skill's own settle.sh, the script that closes the Task later.
# Next step: after the send, stderr gets "dispatch.sh: NEXT ..." with the background check --wait command and the
# settle.sh line of this Task. Exit 8 prints "dispatch.sh: NEXT ..." with the fresh-worker.sh command.
# Model: the entry records the model and effort that roster[] holds for the --to worker (orch_state.py
# roster-set writes them). Any worker takes any build Task: the model decides nothing here. A worker with no
# model in roster[] gets an entry without one, and a --resend keeps what the entry already holds.
# Retry: one only. --attempt 2 needs --retry-of <task id of the failed attempt>. --attempt 3 or more is
# exit 2. The entry records retry_of, and deps only when the Task is created: a --resend with --deps never
# changes them.
# Open-dispatch guard (before anything is created, after the input checks): one open Dispatch per
# terminal. Any other Task of the state file with this --to terminal and status dispatched or active
# exits 7, naming the worker and each open Task (id, title, start time). Settle each with
# settle.sh. A Task the user gave up is marked with "orch_state.py abandon ... --user-said". There is no
# override flag.
# Context guard (next): a Claude worker (agent from the roster entry, else --agent; its name starts
# with "claude") that already took 6 Tasks since its last context reset (orch_state.py tasks-since-reset;
# context_resets in the state file) exits 8 and the message gives the fresh-worker.sh command to run. No flag
# lifts this cap. Other agents (codex, grok, antigravity) are not checked. A --resend of a Task already in the
# state is not blocked by, nor counted with, its own entry.
# Exit: 0 dispatched and sent; 2 bad input (also a flag with no value, a removed flag, a removed skill family);
# 3 already active (nothing sent; tested before 11 and 12, so a worker busy on that Task gets no probe); 1 an Orca step failed;
# 7 the terminal has another open Dispatch (nothing created); 8 the Claude worker's context is full (nothing created);
# 12 the terminal is busy (nothing created, see below);
# 9 role mismatch (nothing created): a roster worker with role "evaluator" (orch_state.py roster-set --role evaluator)
# takes only Tasks whose title starts with "verify-", and while the roster has an evaluator a "verify-" Task goes
# to one. The planner (orch_state.py planner: the first Codex worker that is not the evaluator) takes only Tasks whose
# title starts with "plan-", as long as another worker that is not the evaluator can build. While the Run has a
# planner, a plan- Task goes to it.
# A verify- Task whose --deps name a Task this terminal did is also a role mismatch.
# --role-override "<reason>" lets a mismatch through and stores role_override. No evaluator and no planner: no check.
# Path overlap is a warning, not a refusal: when the Ownership meets the Ownership or Protected paths of an open
# Task of another terminal, or the Protected paths meet its Ownership (orch_state.py overlap), a WARNING on stderr
# names each such Task and the entry records the same text as overlap. Chain the Tasks with --deps when the order
# matters. The entry records ownership and protected.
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
ROLE_OVERRIDE=""; ROLE_GIVEN=0
HARD_CTX=6  # Tasks one Claude context may take since its last reset; no flag lifts it
RETRY_OF=""; SEND_BUSY=""; SEND_BUSY_GIVEN=0; METHOD=""; METHOD_GIVEN=0; METHOD_OUT=""
IDLE_MS=10000  # how long a terminal gets to report tui-idle before the Task is refused (exit 12)
REQ_IDS=(); REQ_RAW=""; REQ_GIVEN=0; NO_REQUEST=""; NO_REQ_GIVEN=0
WAVE=1; ATTEMPT=1; ATTEMPT_GIVEN=0; FAMILY=""; ORCA=""; FORCE_CL=0; DRY=0; RESEND=0; NO_COMMIT=0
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
    --request) REQ_RAW="$REQ_RAW
${2:-}"; REQ_GIVEN=1; shift; [ $# -eq 0 ] || shift ;;
    --no-request) NO_REQUEST="${2:-}"; NO_REQ_GIVEN=1; shift 2 ;;
    --family) FAMILY="${2:-}"; shift 2 ;;
    --orca) ORCA="${2:-}"; shift 2 ;;
    --force-checklist) FORCE_CL=1; shift ;;
    --resend) RESEND=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --role-override) ROLE_OVERRIDE="${2:-}"; ROLE_GIVEN=1; shift 2 ;;
    --no-commit) NO_COMMIT=1; shift ;;
    --send-busy) SEND_BUSY="${2:-}"; SEND_BUSY_GIVEN=1; shift 2 ;;
    --method) METHOD="${2:-}"; METHOD_GIVEN=1; shift 2 ;;
    -h|--help) sed -n '2,111p' "$0"; exit 0 ;;
    --tier|--tier-override|--frontier-accepted|--accept-gate-change|--keep-context|--max-per-context)
      die "$1 was removed in 1.0.58: drop the flag" ;;
    --allow-overlap)
      die "$1 was removed in 1.0.59: drop the flag" ;;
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
case "$FAMILY" in ak|pstack|none) ;; *) die "skill family '$FAMILY' is not ak, pstack or none; nothing created. Pass --family, or set the Run's family again with: bash $HERE/on.sh --skills ak|pstack|none" ;; esac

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

# ---- guards (nothing is created before they pass): input, open dispatch, context, role ----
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
[ "$ROLE_GIVEN" = 0 ] || [ -n "$ROLE_OVERRIDE" ] || die "--role-override needs a non-empty reason"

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
  echo "Settle each with: bash $HERE/settle.sh --from $SELF --task <id>. Only a Task the user gave up is marked with: python3 $ST abandon $STATE --task <id> --reason \"<why>\" --user-said \"<the user's words>\"" >&2
  exit 7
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
METHOD_OUT="$(python3 "$ST" method-lines --family "$FAMILY" --title "$TITLE" --agent "$W_AGENT" --plugin "$PS_PLUGIN" ${METHOD_ARGS[@]+"${METHOD_ARGS[@]}"})" || exit 2
case "$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]')" in
  plan-*|verify-*|docs-*) ;;
  *)
    if python3 -c 'import re,sys
t = [x for x in re.split(r"[\s,]+", sys.argv[1]) if x]
sys.exit(0 if t and all(x.startswith("plans/") for x in t) else 1)' "$OWN" 2>/dev/null; then
      echo "dispatch.sh: note: this Task owns only files under plans/, so it changes no product file. Your own subagent can do such work without a worker; record it with: python3 $ST local-task $STATE --title \"<t>\" --result \"<what was done and how you checked it>\" --request <id> (coordinator-loop.md, Own subagent or a worker)." >&2
    fi ;;
esac
case "$W_AGENT" in
  claude*)
    CTX_N="$(python3 "$ST" tasks-since-reset "$STATE" "$TO" ${EXCLUDE[@]+"${EXCLUDE[@]}"})"
    if [ "${CTX_N:-0}" -ge "$HARD_CTX" ]; then
      echo "dispatch.sh: worker $AGENT_TITLE ($TO) already took $CTX_N Tasks since its last context reset (hard cap $HARD_CTX); nothing created. No flag lifts the cap." >&2
      echo "dispatch.sh: NEXT give $AGENT_TITLE a fresh context, then dispatch again: bash $HERE/fresh-worker.sh --terminal $TO --state $STATE" >&2
      exit 8
    fi ;;
esac

W_MODEL="$(python3 "$ST" worker-info "$STATE" "$TO" model 2>/dev/null || true)"
W_EFFORT="$(python3 "$ST" worker-info "$STATE" "$TO" effort 2>/dev/null || true)"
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

# parallel Tasks belong on disjoint Ownership and Protected paths: an overlap is a warning, and the entry records it
PROT_ONLY=(); for ((i=1; i<${#PROT[@]}; i+=2)); do PROT_ONLY+=(--protected "${PROT[$i]}"); done
OVERLAPS="$(python3 "$ST" overlap "$STATE" --own "$OWN" ${PROT_ONLY[@]+"${PROT_ONLY[@]}"} --task "${TASK:-none}" 2>/dev/null || true)"
[ -z "$OVERLAPS" ] || printf 'dispatch.sh: WARNING path overlap with open Tasks. The workers may change the same files: chain the Tasks with --deps when the order matters.\n%s\n' "$OVERLAPS" >&2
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
          echo "dispatch.sh: worker $AGENT_TITLE ($TO) is busy: Orca did not report it idle (tui-idle) within $((IDLE_MS / 1000)) s; nothing created. Wait until it is idle and run this again, send the Task to another idle worker (python3 $HERE/pane-roster.py --pane \"$PANE\" --self $SELF), or pass --send-busy \"<reason>\" when the brief may queue behind its current turn." >&2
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

# ---- 1. Task ----
CREATED=0
if [ -z "$TASK" ]; then
  CREATED=1  # the entry then records deps, also an empty list, so a retry can be compared with them
  DEP_ARGS=(); [ -n "$DEPS" ] && DEP_ARGS=(--deps "$DEPS")
  out="$(orca_json orchestration task-create --spec "$(cat "$SPEC_FILE")" --task-title "$TITLE" ${DEP_ARGS[@]+"${DEP_ARGS[@]}"} ${FROM[@]+"${FROM[@]}"} --json)" || exit 1
  TASK="$(printf '%s' "$out" | python3 "$ST" extract-id task)" || { echo "dispatch.sh: no task id in task-create output: $out" >&2; exit 1; }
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
upsert "$(CLEAR_BUSY="$CLEAR_BUSY" python3 - "$TASK" "$DISPATCH" "$TO" "$AGENT" "$WAVE" "$ATTEMPT" "$SPEC_HASH" "$CHECKLIST" "$REPORT" "$SPEC_COPY" "$PANE" "$AGENT_TITLE" "$(now)" "$W_MODEL" "$W_EFFORT" "$ROLE_OVERRIDE" "$OWN" "$RETRY_OF" "$OVERLAPS" "${REQ_IDS[*]:-}" "$SCREEN_ANY" "$NO_REQUEST" "$DEPS" "$HERE" "$CREATED" "$NO_COMMIT" "$SEND_BUSY" ${PROT_ONLY[@]+"${PROT_ONLY[@]}"} <<'PY'
import json, os, sys
t, d, to, ag, wave, att, h, cl, rep, spec, pane, base, now, model, effort, role_override, own, retry_of, overlap, requests, screen, no_request, deps, here, created, no_commit, send_busy = sys.argv[1:28]
protected = [sys.argv[i + 1] for i in range(28, len(sys.argv) - 1) if sys.argv[i] == "--protected"]
sys.path.insert(0, here)
import orch_state  # noqa: E402
deps = orch_state.dep_ids(deps) if deps.strip() else []
entry = {"task_id": t, "dispatch_id": d, "terminal": to, "agent": ag, "wave": int(wave),
         "attempt": int(att), "status": "dispatched", "started": now, "settled": None,
         "spec_hash": h, "checklist": cl, "report": rep, "spec_path": spec, "pane": pane,
         "base_title": base}
# optional keys are written only when known, so a --resend without them keeps the earlier values
for key, val in (("model", model), ("effort", effort), ("role_override", role_override),
                 ("ownership", own), ("protected", protected), ("retry_of", retry_of), ("overlap", overlap),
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
Not done or a question: add --not-done "<the part of the spec you did not do>" and --question "<your question>" to that same line, once per item. Only these two flags stop the Task and reach the user: a gap you name only in the summary is a warning the coordinator may miss.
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
# context: orch_state.py method-lines picks the skills of this Task's kind.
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
python3 -c 'import json,sys; print(json.dumps(dict(zip(["ok","taskId","dispatchId","terminal","specHash","checklist","report","brief","state","settle"],[True]+sys.argv[1:]))))' \
  "$TASK" "$DISPATCH" "$TO" "$SPEC_HASH" "$CHECKLIST" "$REPORT" "$BRIEF" "$STATE" "$HERE/settle.sh"
echo "dispatch.sh: NEXT wait for worker_done, in Claude Code as a background command (run_in_background): $ORCA orchestration check --wait --types \"worker_done,escalation,question\" --timeout-ms 540000 --terminal $SELF. On worker_done for $DISPATCH: bash $HERE/settle.sh --from $SELF --task $TASK" >&2
