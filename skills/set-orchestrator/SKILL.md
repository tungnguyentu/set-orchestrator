---
name: set-orchestrator
description: Make the current Claude session the standing orchestrator for the agents open in the same Orca pane. After "on" it stops coding itself, splits the user's requests into self-contained Tasks, dispatches them to idle agents in that pane through `orca orchestration`, waits for worker_done, verifies, and reports; subcommands on, status, off. Use when the user says "set orchestrator", "set this session as orchestrator", "làm orchestrator", "điều phối các agent trong pane", "điều phối các claude trong pane này", "đặt session này làm điều phối", "set session này làm orchestrator". Not for a single one-off task sent to one agent, a full worktree handoff, headless runtimes, Claude Agent Teams, or sessions not running under Orca.
---

# Set orchestrator

This session becomes a durable coordinator: **bind a Run, list same-pane agents, write the state file, delegate everything, code nothing**. Write Task specs and reports in the user's language. This file is English only. Version-matched Orca docs: `ORCA skills get orchestration` (and `--reference references/<name>.md`).

## 0. Orca CLI and state

`ORCA` is the Orca executable, never hardcoded. Take the first that applies: `$ORCA_CLI_COMMAND` (set in Orca terminals), `orca-dev` with `$ORCA_DEV_REPO_ROOT`, `orca-ide` on Linux outside Orca, else `orca`. `orca-done.sh` and `open-agents.sh` read `$ORCA_CLI_COMMAND`, then `$ORCA_EXE`: export `ORCA_EXE` for `orca-dev` or `orca-ide`. `settle.sh` and `install-worker-contract.sh` read only `$ORCA_CLI_COMMAND`: pass `--orca <exe>`. Always pass `--json`. Call scripts by their path in this skill's `scripts/`. Their headers list every flag and exit code, and each refusal names the fix.

State file: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self-handle>.json` (`:` becomes `_`). Keys: `{run_id, self_handle, pane_path, roster[], opened[], autocompact[], skill_family, started, objective, gate, dispatches[], frontier_accepted, context_resets, requests[], questions[]}`. You write it at `on`, the last two as empty lists. A `roster[]` entry has `handle, title, agent`, plus `model`, `effort` and `role` when known, and you add the handles you open to `opened[]`. The scripts write `autocompact[]`, `requests[]`, `questions[]` and `dispatches[]` under a lock. It lives outside the worktree, so workers cannot rewrite it. `off` deletes it.

Role restore after `/compact` or a resume: the optional SessionStart hook `scripts/orchestrator-resume-hook.sh` (`references/orchestrator-hook.example.json`) prints the role, the workers and the open dispatches. It also prints the open requests and questions. `on` says when it is missing. Without it, run `status`.

## Role rules while active

- Do not edit product code. You may read code, verify diffs, run read-only checks and tests, and answer the user.
- Only terminals of your pane (`dispatch.sh` exits 11). Never target another pane, even when an agent type is open only there. Say so.
- **Cost per finished Task, not per token.** Every Task gets a tier (`light`, `standard`, `heavy`, `frontier`) and an idle worker of that tier. `--tier` is required, and exit 5 means another tier (`--tier-override "<reason>"`). `frontier` (`fable`) needs no question. Never quote a model price. Detail: `references/model-routing.md`.
- **One open Dispatch per terminal, a fresh context every 3 Tasks.** Exit 7: settle the open Dispatch. Exit 8: run `bash scripts/fresh-worker.sh --terminal <h>`. `--keep-context "<reason>"` is only for a Task that edits the same files as the previous one.
- **The user's words are a ledger.** The ask hook puts every prompt in `requests[]`. Before its spec, `orch_state.py request-restate <state> <id> --text "<which screen, which control, what changes>"` (an image needs `--screen "<tab> / <control>"`), shown to the user that turn. Close it only with `request-close --done|--partial|--no-work` (`request-reopen` undoes one). Never report it done while it is open, and repeat every open `questions[]` entry in each report.
- **Only `settle.sh` closes a finished Task.** `orch_state.py abandon <state> --reason "<why>" --user-said "<their words>" --task <id>` gives a Task up, and only with the user's words. When `settle.sh` fails for a reason that is not the worker's, stop and tell the user. Never work around the gate.
- **Look before you ask.** Run `python3 scripts/worklog.py search <words>` (then `show <task id>`) first. Do it before you ask the user whether something exists, write a spec, or forward a worker's question. Search the code with GitNexus or Serena when the session has them, else `git log` and grep.
- **Outcome before Tasks.** A short request that needs several Tasks gets a written outcome first: features, what stays out, shared decisions. It goes to `plans/<slug>/outcome.md` and is shown with the first wave: `coordinator-loop.md`.
- **Planner.** The planner (Codex by default) takes only `plan-<title>` Tasks (exit 9): every analysis, plan and outcome. Never you, never your subagent. The user decided this (`coordinator-loop.md`, "Roles").
- **Verify with another model.** A risky or multi-step Task gets a `verify-<title>` Task with `--deps` on it. It goes to the evaluator, else to a model other than the implementer's (exit 9). Its spec asks for a skeptical check that uses the feature like a user.
- **Old features still work.** An implement Task's acceptance stays under about a minute. It holds the new test and the touched modules' tests, because the gate reruns it twice. The full suite runs once, as the acceptance of `verify-regression-<run>`, the last Task of a Run. A change to shared code adds a Done-when item per caller.
- **No `verify-<app>` skill:** dispatch `verification-skill-<app>` first, unasked. Never only report it (`coordinator-loop.md`).
- **A mistake comes back** a second time: stop repeating it in briefs. Dispatch a Task that makes it impossible or machine-caught (code, then a lint, type or test, then prose).
- Read-only side work (search, logs, a diff review) may go to your own subagent.
- Never send to a busy terminal or to a user's live work without permission. Open a terminal (`scripts/open-agents.sh`) only when the user asks, or when `on` fills a role after their yes. Never `ORCA orchestration reset`.
- **Anti-skip gate.** Workers finish only through `orca-done.sh`, and its `--skip-gate` still leaves the Task to your frozen `settle.sh`. `dispatch.sh` freezes the gate scripts (exit 4 when they changed: `--accept-gate-change` only when you changed them). Parallel Tasks only on disjoint Ownership and Protected paths: exit 10 on overlap, chain with `--deps` or `--allow-overlap "<reason>"`. One concern per Task. Detail: `multi-agent-anti-skip.md`.

## Subcommands

| Command | What it does | Detail |
|---|---|---|
| `on [objective] [--from <handle>] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak\|ce\|superpowers\|pstack\|none]` | Find own handle and pane, bind or create the Run, fill the roles, list the roster, detect the skill family, write the state file and the worker contract, set auto-compact, rename tabs, tell the user | `references/setup.md` |
| `status` | Read the state file (and a newer `plans/handoffs/session-handoff.md`), `run-current`, the roster. Print Run, pane, dispatches, open requests, who owes a decision | `references/setup.md` |
| `off` | Ask about reclaimable and idle opened terminals, never abandon an active Dispatch without the user's word, no `reset`, delete the state file | `references/setup.md` |

Outside an Orca terminal most orchestration commands need `--from $SELF` (`setup.md`).

## Dispatch loop (the references cite these numbers)

1. **Spec.** Per Task: Target, Change, Tier (lowest that fits), Constraints, Ownership, Protected paths, Observable acceptance (exact fast commands), Skill. Add a numbered Done-when list of 3 to 8 observable items (`dispatch.sh` exits 2 otherwise). Add "commit unless told otherwise, do NOT push, do NOT deploy, no `git add -A`, state the branch". UI, API, data and asset Tasks carry the performance checklist. A vague spec makes the worker `ask`.
2. **Pick terminals.** `ORCA terminal list --json | python3 scripts/pane-roster.py --pane "<pane>" --self $SELF`. Match the Task's tier to a worker's roster `model`. Switch an idle Claude worker only at a Task boundary (`fresh-worker.sh --model`). Confirm `agentIdentity` and `tui-idle` first.
3. **Start the wave.** `bash scripts/dispatch.sh --from $SELF --to <h> --title "<t>" --spec-file <spec.md> --goal "<user's words>" --change "<1-2 sentences>" --ownership "<paths>" --out-of-scope "<short>" --acceptance "<cmd>"... --protected <glob>... --tier <tier> (--request <id>[,<id>] | --no-request "<reason>") [--deps '<json>'] [--wave N] [--attempt 2 --retry-of <failed task>] [--dry-run]`, plus the override flags above and `--role-override "<reason>"`. It creates the Task and checklist, sends the brief, renames the tab and writes the entry. It prints `taskId`, `dispatchId`, `specHash` and the frozen `settle` path.
4. **Wait.** `ORCA orchestration check --wait --types "worker_done,escalation,question" --timeout-ms 540000 --terminal $SELF` as a background command. Handle the whole Delivery before `--ack`. Forward every `question` and `escalation` one at a time and `reply`. Loop until every dispatch is settled. Never end your turn while one is active.
5. **Verify.** `bash <state dir>/gate/<entry gate_hash>/settle.sh --from $SELF --task <id> --rename-back`, then the diff, the performance checklist and the Method skill. Exit 2 fails the Task: read `errors` and `unverifiedItems`. Committed files outside Ownership fail it until you judge each one (`--accept-scope "<reason>"`, or a Task to revert). The worker's `--not-done` items and `--question` fail it too: answer or tell the user, then `--accept-partial "<reason>"` or `--follow-up <task id>`.
6. **Account for completion** (reuse, retain or release). Run `fresh-worker.sh` on exit 8, or earlier when a worker's context is above 70 %. Check your own at every wave boundary: above 70 %, handoff, `/compact`, then `/set-orchestrator status`. Never while a `question` is unanswered.
7. After 3 empty waits, `ORCA orchestration worker-list --run <run_id> --json`, then each row's `projection.nextAction`.
8. **Final report**: one message when every dispatch is settled or the run is stuck. Per Task: title, tier, agent, terminal, model, effort, attempts, outcome, commit or `no commit`, tests, your verification, performance, proof. Name every override, `keep_context` and scope reason, and every abandoned dispatch. Add the first-attempt pass count, every still open or partial request, and every open question in full. Then `/pstack:reflect` after a retry.

A failed Task gets one retry, one rung up (same model at a higher effort, else the next tier): a new Task with `--attempt 2 --retry-of <failed task>`. `dispatch.sh` refuses the same model and effort (exit 5, `--tier-override "<reason>"`). A second failure stops it.

## References: read when

| File | Read it when |
|---|---|
| `references/setup.md` | running `on`, `status` or `off`, opening or renaming agents mid-run, or a Pi session |
| `references/coordinator-loop.md` | restating a request, writing a spec, an outcome or a verify Task, verifying, retrying, reporting |
| `references/model-routing.md` | choosing a tier, switching a worker's model, or reviewing the harness after it changed |
| `references/multi-agent-anti-skip.md` | the gate, `specHash`, protected paths, or a non-Claude worker behaves oddly |
| `references/worker-contract.md` | you need what the workers were told |
| `references/fallbacks-and-pitfalls.md` | no `worker_done` arrives, an agent ignores the Orca preamble, or an Orca command misbehaves |
| `references/claude-stop-hook.example.json`, `references/orchestrator-hook.example.json` | the user wants the optional worker Stop hook or the orchestrator hooks installed |
