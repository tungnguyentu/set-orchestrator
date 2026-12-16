#!/usr/bin/env bash
# Run every step of `on` that needs no decision from the user, and print what is left.
#
# Usage:
#   on.sh [--from <handle>] [--objective "<text>"] [--skills ak|pstack|none]
#         [--orca <exe>] [--dry-run]
#
# It confirms Orca is up, finds this session's handle and pane, binds or creates the Run, lists the
# roster, plans the roles, detects the skill family, writes the state file with bind_pending (the
# guard hooks bind this Claude session on their next call), marks the planner and
# the evaluator, installs the worker contract, and reads the verify-skill reminder. Every step is
# one of the existing scripts: self-handle.sh, pane-roster.py, roles.py, orch_state.py,
# install-worker-contract.sh, verify_skill.py.
#
# Idempotent: on an existing state file it keeps dispatches[], requests[], questions[], opened[],
# autocompact[], the context resets and the start time, merges
# roster[] by handle so a worker's model, effort and role survive, and reports "resumed": true.
# A resume trusts the state file over a thin answer from Orca: when run-current names no Run the
# stored run_id is kept and none is created, a listing with no worker keeps the stored roster, and
# skill_family stays as it was unless --skills says otherwise. Each of those adds a "next" step.
# --dry-run writes nothing: no Run is created, no state file, no worker contract, no role mark.
#
# Prints one JSON object: self_handle, pane, run_id, run_created, roster, roles, skill_family,
# state, resumed, worker_contract, verify_skill_reminder, hooks_missing, dry_run, next[].
# "next" holds the steps that still need the model or the user: ask for a launch command, open the
# missing roles after one yes, record the model of each roster worker that has none (one line with the
# roster-set command per worker), set auto-compact, rename the tabs, tell the user.
#
# Exit: 0 done; 2 bad arguments, Orca is not up, or no Run could be found or created (nothing is
# written then); 3 the self handle could not be found.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
ST="$HERE/orch_state.py"
FROM=""; OBJECTIVE=""; SKILLS=""; DRY=0
ORCA=""
die() { echo "on.sh: $*" >&2; exit 2; }
SKILLS_GIVEN=0
need() { [ "$1" -ge 2 ] || die "$2 needs a value"; }   # an option without its value must not hang
while [ $# -gt 0 ]; do
  case "$1" in
    --from) need $# --from; FROM="$2"; shift 2 ;;
    --objective) need $# --objective; OBJECTIVE="$2"; shift 2 ;;
    --skills) need $# --skills; SKILLS="$2"; SKILLS_GIVEN=1; shift 2 ;;
    --orca) need $# --orca; ORCA="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
done
case "$SKILLS" in ''|ak|pstack|none) ;; *) die "--skills must be ak, pstack or none (got '$SKILLS')" ;; esac
[ -n "$ORCA" ] || ORCA="$(python3 "$ST" orca-exe)"  # the lookup every script shares

# ---- 1. Orca is up ----
"$ORCA" status --json >/dev/null 2>&1 || die "'$ORCA status' failed: start Orca, or pass --orca <exe>"

# ---- 2. self handle ----
SELF="$(bash "$HERE/self-handle.sh" ${FROM:+--from "$FROM"} 2>/dev/null)" || true
SELF="$(printf '%s' "$SELF" | head -1)"
[ -n "$SELF" ] || { echo "on.sh: no self handle. Run 'bash $HERE/self-handle.sh' and follow its message, then pass --from <handle>." >&2; exit 3; }

STATE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator"
STATE="$STATE_DIR/${SELF//:/_}.json"
RESUMED=0; [ -f "$STATE" ] && RESUMED=1
stored() { [ "$RESUMED" = 1 ] && python3 "$ST" field "$STATE" "$1" 2>/dev/null || true; }

# ---- 3. pane and roster, from one terminal list ----
LIST="$("$ORCA" terminal list --json 2>/dev/null)" || die "'$ORCA terminal list' failed"
PANE="$(printf '%s' "$LIST" | python3 -I -c '
import json, sys
want = sys.argv[1]
d = json.load(sys.stdin)
res = d.get("result", d)
for t in (res.get("terminals", res) if isinstance(res, dict) else res) or []:
    if t.get("handle") == want and t.get("worktreePath"):
        print(t["worktreePath"]); break
' "$SELF" 2>/dev/null)"
# an Orca chat tab is not a terminal, so its pane is the Run's own pane, else this repository
if [ -z "$PANE" ]; then
  OLD_PANE="$(stored pane_path)"
  [ -z "$OLD_PANE" ] || case "$PWD/" in "$OLD_PANE"/*) PANE="$OLD_PANE" ;; esac
  if [ -z "$PANE" ]; then
    PANE="$(git -C "$PWD" rev-parse --show-toplevel 2>/dev/null || true)"
    [ -n "$PANE" ] || PANE="$PWD"
  fi
fi
ROSTER_JSON="$(printf '%s' "$LIST" | python3 "$HERE/pane-roster.py" --pane "$PANE" --self "$SELF" --json)" \
  || die "pane-roster.py failed for pane $PANE"

# ---- 4. the Run ----
RUN="$("$ORCA" orchestration run-current --from "$SELF" --json 2>/dev/null | python3 "$ST" extract-id run 2>/dev/null || true)"
RUN_CREATED=0; RUN_KEPT=0
if [ -z "$RUN" ] && [ "$RESUMED" = 1 ]; then
  # Orca answered with no Run. A resumed Run already has one, so keep it and create nothing: a
  # second Run would split this session's Tasks over two of them.
  RUN="$(stored run_id)"
  [ -n "$RUN" ] && RUN_KEPT=1
fi
if [ -z "$RUN" ] && [ "$DRY" = 0 ]; then
  [ -n "$OBJECTIVE" ] || OBJECTIVE="orchestrate $PANE"
  RUN="$("$ORCA" orchestration run-create --objective "$OBJECTIVE" --from "$SELF" --json 2>/dev/null | python3 "$ST" extract-id run 2>/dev/null || true)"
  [ -n "$RUN" ] && RUN_CREATED=1
fi
if [ -z "$RUN" ] && [ "$DRY" = 0 ]; then
  echo "on.sh: no Run: '$ORCA orchestration run-current' named none and run-create did not answer with one." >&2
  echo "  This run wrote nothing. Check Orca, then run it again." >&2
  exit 2
fi

# ---- 5. roles ----
PLAN="$(printf '%s' "$ROSTER_JSON" | python3 "$HERE/roles.py" plan --roster - --state "$STATE" 2>/dev/null)"
[ -n "$PLAN" ] || PLAN='{}'

# ---- 6. skill family ----
CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
OLD_FAMILY=""; [ "$SKILLS_GIVEN" = 1 ] || OLD_FAMILY="$(stored skill_family)"
# a Run set up with a family that no longer exists gets the family this machine has
case "$OLD_FAMILY" in ''|ak|pstack|none) ;; *) echo "on.sh: skill family '$OLD_FAMILY' is no longer supported; detecting the family again" >&2; OLD_FAMILY="" ;; esac
if [ -n "$SKILLS" ]; then FAMILY="$SKILLS"
elif [ -n "$OLD_FAMILY" ]; then FAMILY="$OLD_FAMILY"   # a resumed Run keeps the family it was set up with
elif compgen -G "$CFG/plugins/cache/*/pstack" >/dev/null 2>&1 || [ -d "$CFG/skills/poteto-mode" ]; then FAMILY=pstack
elif [ -d "$CFG/skills/ak-cook" ]; then FAMILY=ak
else FAMILY=none
fi

# ---- 7. write the state file (merging, never overwriting the ledger) ----
OLD_ROSTER=0
[ "$RESUMED" = 0 ] || OLD_ROSTER="$(python3 -I -c '
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        print(len(json.load(f).get("roster") or []))
except Exception:
    print(0)
' "$STATE")"
BUILT="$(python3 -I -c '
import json, sys
self_handle, pane, run, family, objective, roster_json, old_roster = sys.argv[1:8]
rows = json.loads(roster_json).get("terminals") or []
# the tab of a worker on a Task is "<worker> · <task>": keep the worker name, not the Task
roster = [{"handle": r["handle"], "title": str(r.get("title") or "").split(" · ")[0],
           "agent": r.get("agent") or ""}
          for r in rows if r.get("handle") and r.get("agent") and r.get("samePane") and not r.get("self")]
# A listing with no worker in it is usually Orca being slow, not a pane that lost its agents. null
# leaves the stored roster alone, with the models, efforts and roles it carries.
kept = 0 if roster else int(old_roster or 0)
print(json.dumps({"run_id": run, "self_handle": self_handle, "pane_path": pane,
                  "skill_family": family, "objective": objective,
                  "roster": None if kept else roster}, ensure_ascii=False))
print(kept)
' "$SELF" "$PANE" "$RUN" "$FAMILY" "$OBJECTIVE" "$ROSTER_JSON" "$OLD_ROSTER")" \
  || die "could not build the state patch"
PATCH="$(printf '%s\n' "$BUILT" | sed -n '1p')"
ROSTER_KEPT="$(printf '%s\n' "$BUILT" | sed -n '2p')"
WROTE='null'
if [ "$DRY" = 0 ]; then
  mkdir -p "$STATE_DIR"
  WROTE="$(python3 "$ST" on-write "$STATE" "$PATCH")" || die "could not write $STATE"
  python3 "$ST" bind-pending "$STATE" >/dev/null 2>&1 || true  # the hooks bind this Claude session next
  for ROLE in planner evaluator; do
    H="$(printf '%s' "$PLAN" | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("set_"+sys.argv[1]) or "")' "$ROLE" 2>/dev/null)"
    [ -n "$H" ] && python3 "$ST" roster-set "$STATE" "$H" --role "$ROLE" >/dev/null 2>&1
  done
fi

# ---- 8. worker contract and the verify-skill reminder ----
CONTRACT='{"skipped": "--dry-run"}'
if [ "$DRY" = 0 ]; then
  CONTRACT="$(bash "$HERE/install-worker-contract.sh" --pane "$PANE" --skill "$SKILL" --family "$FAMILY" --orca "$ORCA" 2>&1)" \
    || CONTRACT="$(python3 -I -c 'import json,sys; print(json.dumps({"ok": False, "error": sys.argv[1][:300]}))' "$CONTRACT")"
fi
VERIFY=""
[ "$DRY" = 0 ] && VERIFY="$(python3 "$HERE/verify_skill.py" "$STATE" 2>/dev/null || true)"

# ---- 9. hooks the user may still be missing ----
SETTINGS="$CFG/settings.json"
HOOKS_MISSING=""
for H in orchestrator-resume-hook.sh orchestrator-ask-hook.sh orchestrator-precompact-hook.sh orchestrator-guard-hook.sh; do
  grep -qF "$H" "$SETTINGS" 2>/dev/null || HOOKS_MISSING="$HOOKS_MISSING $H"
done

# ---- 10. one JSON object, with what still needs a person ----
python3 -I - "$SELF" "$PANE" "$RUN" "$RUN_CREATED" "$ROSTER_JSON" "$PLAN" "$FAMILY" "$STATE" "$WROTE" \
  "$CONTRACT" "$VERIFY" "$HOOKS_MISSING" "$DRY" "$RESUMED" "$HERE" "$RUN_KEPT" "$ROSTER_KEPT" <<'PY'
import json, sys
(self_handle, pane, run, run_created, roster_json, plan_json, family, state, wrote,
 contract, verify, hooks, dry, resumed, here, run_kept, roster_kept) = sys.argv[1:18]


def j(text, fallback):
    try:
        return json.loads(text)
    except Exception:
        return fallback


plan = j(plan_json, {})
wrote = j(wrote, None)
roster = j(roster_json, {}).get("terminals") or []
missing = plan.get("missing") or []
need = plan.get("need_command") or []
nxt = []
if run_kept == "1":
    nxt.append(f"Orca did not answer with a Run: 'orchestration run-current' named none. The stored Run "
               f"{run} was kept and no new one was created. Check it before you dispatch: "
               f"orca orchestration run-current --from {self_handle} --json")
if roster_kept not in ("", "0"):
    nxt.append(f"Orca listed no worker agent in this pane, so the stored roster of {roster_kept} worker(s) "
               "was kept untouched. Check the pane yourself: if the agents really are gone, say so and "
               "open them again; if they are there, run this again.")
if need:
    nxt.append("Ask the user, in one question, how to start each of: " + ", ".join(need) +
               " (examples: cc, cc2, codex --yolo, or 'default'). Save each answer with "
               f"python3 '{here}/roles.py' launch-set <agent> <what they typed>. Never guess one.")
if missing:
    nxt.append("Roles with no worker: " + ", ".join(missing) + ". Name the agent type of each role and the "
               "command you will run, wait for one yes, then: bash "
               f"'{here}/open-agents.sh' --pane '{pane}' --open {plan.get('open_spec') or ''} --next <n> "
               f"--state '{state}'. It records each new handle in opened[] and roster[]; rerun on.sh.")
# the entry of a Task records the worker's model and effort only when roster[] holds them
try:
    with open(state, encoding="utf-8") as f:
        rows = json.load(f).get("roster")
except Exception:
    rows = None
if not isinstance(rows, list):  # no state file yet (--dry-run): the listing
    rows = [r for r in roster if r.get("handle") and r.get("agent") and r.get("samePane") and not r.get("self")]
no_model = [r for r in rows if isinstance(r, dict) and r.get("handle") and not str(r.get("model") or "").strip()]
if no_model:
    nxt.append("Workers with no model in roster[]: "
               + ", ".join(f"{r.get('title') or r['handle']} ({r['handle']})" for r in no_model)
               + ". The report names the model of a Task only when it is recorded. Read each worker's model and effort from its "
               "status line, then run: " + "; ".join(
                   f"python3 '{here}/orch_state.py' roster-set '{state}' {r['handle']} --model <model> "
                   "[--effort <effort>]" for r in no_model)
               + ". Use --model unknown for an agent whose status line shows no model.")
nxt.append("Auto-compact: for every Claude worker, terminal wait --for tui-idle, then send /autocompact 400k, "
           f"then python3 '{here}/orch_state.py' note-autocompact '{state}' <handle>. Queue the same input to "
           "yourself. In a chat tab, ask the user to type it and note 'self: user'.")
nxt.append("Rename the tabs: this session to 'orchestrator', every worker to <agent>-<n> in roster order, and "
           "store each title in its roster[] entry.")
if plan.get("evaluator"):
    nxt.append("Check the evaluator yourself: is it the only worker on a model that implement Tasks need (the only "
               "opus worker, say)? Then mark another worker with roster-set --role evaluator and say so.")
if hooks.split():
    nxt.append("Name these missing hooks to the user once: " + ", ".join(hooks.split()) +
               " (references/orchestrator-hook.example.json). Do not edit settings.json unless they ask.")
if verify:
    nxt.append("Dispatch the Task that creates the verify-<app> skill, without asking.")
nxt.append(f"Tell the user: this session is now orchestrator for pane {pane}, Run {run or 'none'}, "
           f"{len([r for r in roster if r.get('agent') and not r.get('self')])} agents, and that implementation "
           "requests now go through the dispatch loop.")

print(json.dumps({
    "ok": True, "dry_run": dry == "1", "self_handle": self_handle, "pane": pane,
    "run_id": run or None, "run_created": run_created == "1",
    "resumed": bool((wrote or {}).get("resumed")) if wrote else resumed == "1",
    "roster": roster, "roles": plan, "skill_family": family, "state": state,
    "state_written": wrote, "worker_contract": j(contract, {"raw": contract[:300]}),
    "verify_skill_reminder": verify or "", "hooks_missing": hooks.split(), "next": nxt,
}, ensure_ascii=False, indent=1))
PY
