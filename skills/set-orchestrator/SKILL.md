---
name: set-orchestrator
description: Make the current Claude session the standing orchestrator for the agents open in the same Orca pane. After "on" it stops coding itself, splits the user's requests into self-contained Tasks, dispatches them to idle agents in that pane through `orca orchestration`, waits for worker_done, verifies, and reports; subcommands on, status, off. Use when the user says "set orchestrator", "set this session as orchestrator", "làm orchestrator", "điều phối các agent trong pane", "điều phối các claude trong pane này", "đặt session này làm điều phối", "set session này làm orchestrator". Not for a single one-off task sent to one agent, a full worktree handoff, headless runtimes, Claude Agent Teams, or sessions not running under Orca.
---

# Set orchestrator

This session becomes a durable coordinator: bind a Run, list same-pane agents, write the state file, delegate everything, code nothing. Write Task specs and reports in the user's language. This file is English only. Orca docs: `ORCA skills get orchestration` (and `--reference references/<name>.md`).

## 0. Orca CLI and state

`ORCA` is the executable that `python3 scripts/orch_state.py orca-exe` prints. Every script uses the same lookup. Always pass `--json`. Call scripts by their path in this skill's `scripts/`. `--help` lists every flag and exit code. After a step, a script prints `<script>: NEXT <what to do>` on stderr: do that.

State file: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self-handle>.json` (`:` becomes `_`). The scripts write it. Open terminals with `open-agents.sh --state <state file>`. When a script names a worker with no model in `roster[]`, run `orch_state.py roster-set <state> <h> --model <m>` once, with the model from its status line.

Without the resume hook (`on.sh` lists it in `hooks_missing`), run `status` after `/compact` or a resume.

## Role rules while active

- Do not edit product code. You may read code, verify diffs, run read-only checks and tests, and answer the user. The guard hook denies an edit inside the pane outside `plans/` and `.orca/`. When the user tells you to edit a file yourself, run `orch_state.py allow-edit <state> --path <path> --user-said "<their words>"` first.
- Only terminals of your pane. Never target another pane, even when an agent type is open only there. Say so.
- Cost per finished Task, not per token. Any idle worker whose role fits takes a Task (`model-routing.md`). Never quote a model price.
- The user's words are a ledger. The ask hook records each prompt in `requests[]`. Before its spec, run `orch_state.py request-restate <state> <id> --text "<which screen, which control, what changes>"` and show that sentence to the user in the same turn. Never report a request done while it is open. Repeat every open `questions[]` entry in each report.
- Only `settle.sh` closes a finished Task. `orch_state.py abandon` gives one up, and only with the user's words. It calls no Orca command, so release or fail a Dispatch that still runs yourself. When `settle.sh` fails for a reason that is not the worker's, stop and tell the user. Never work around it.
- Look before you ask. Run `python3 scripts/worklog.py search <words>` before you ask whether something exists, write a spec, or forward a worker's question. Search the code with GitNexus or Serena, else `git log` and grep.
- Outcome before Tasks. A short request that needs several Tasks gets a written outcome first: features, what stays out, shared decisions.
- Planner. Every analysis, plan and outcome goes to the planner (Codex by default) as a `plan-<title>` Task. Never you, never your subagent. The user decided this.
- Every Task that changed code is verified by the evaluator. Only the user's words lift that: `orch_state.py verify-waive`.
- Old features still work. An implement Task's acceptance holds the new test and the touched modules' tests, under about a minute. The full suite runs once, in `verify-regression-<run>`, the last Task of a Run. A change to shared code adds a Done-when item per caller.
- No `verify-<app>` skill: dispatch `verification-skill-<app>` first, unasked, before any Task that changes what a user sees. Never only report it.
- A mistake comes back a second time: stop repeating it in briefs. Dispatch a Task that makes it impossible or machine-caught.
- Answer about the product from the product. Before you state a size, a limit, a count, a column type or what the code does, look it up in that turn: the code on the branch that runs, the real file, the database. A plan says what was intended, not what is. Say "not checked" or "estimate" for the rest, and never put a decision to the user on an estimate you could measure.
- Not every Task needs a worker. Read-only side work and a small operation that changes no product file may go to your own subagent (`coordinator-loop.md`, "Own subagent or a worker").
- Never send to a busy terminal or to a user's live work without permission. Open a terminal only when the user asks, or when `on` fills a role after their yes. Tell them which `--open <agent>@<model>` would fit. Never `ORCA orchestration reset`.

## Subcommands

| Command | What it does | Detail |
|---|---|---|
| `on [objective] [--from <handle>] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak\|pstack\|none]` | `bash scripts/on.sh [--from <h>] [--objective "<t>"] [--skills <f>]` does every step that needs no decision and prints one JSON object. Then do its `next` list | `references/setup.md` |
| `status` | Print Run, pane, dispatches, open requests, who owes a decision | `setup.md` |
| `off` | Reclaim or keep terminals, never abandon an active Dispatch without the user's word, delete the state file | `setup.md` |

## Dispatch loop (the references cite these numbers)

1. Spec. Per Task: Target, Change, Constraints, Ownership, Protected paths, Observable acceptance (exact fast commands), Skill, and a numbered Done-when list of 3 to 8 observable items. One concern per Task. UI, API, data and asset Tasks carry the performance checklist. A vague spec makes the worker `ask`.
2. Pick terminals. `ORCA terminal list --json | python3 scripts/pane-roster.py --pane "<pane>" --self $SELF`. Pick an idle worker whose role fits the Task. When the user names a worker by its tab title, add `--title "<text>"`. On no match or several, show the candidates and ask. Switch an idle Claude worker's model only at a Task boundary (`fresh-worker.sh --model`).
3. Start the wave. Write the spec under `plans/` or outside the pane. `bash scripts/dispatch.sh --from $SELF --to <h> --title "<t>" --spec-file <spec.md> --goal "<user's words>" --change "<1-2 sentences>" --ownership "<paths>" --acceptance "<cmd>" (--request <id> | --no-request "<reason>")`.
4. Wait. `ORCA orchestration check --wait --types "worker_done,escalation,question" --timeout-ms 540000 --terminal $SELF` with `run_in_background: true`. Each check marks its batch handled, so handle every message before the next check. Forward every `question` and `escalation` one at a time and `reply`. Never end your turn while a dispatch is open and no wait runs.
5. Verify. Run the printed `settle.sh` line. Follow its errors and its NEXT lines. Read its `warnings`, the diff, the performance checklist and the Method skill use. Judge every open item before you accept one (`coordinator-loop.md`, "Judging a settled Task").
6. Account for completion. After a merge, run `python3 scripts/clean-worktrees.py --pane <pane> --state <state>`. When a worker's status line shows its context above 70 %, run `fresh-worker.sh`. Check your own context at every wave boundary (`coordinator-loop.md`, "Your own context").
7. After 3 empty waits, `ORCA orchestration worker-list --run <run_id> --json`, then each row's `projection.nextAction`.
8. Final report. When every dispatch is settled or the run is stuck, close each request you can. Then run `python3 scripts/orch_state.py report <state>` and send its data in one message (`coordinator-loop.md`, "Final report"). After a retry, a verifier miss or a user correction, run `/pstack:reflect`.

## References: read when

| File | Read it when |
|---|---|
| `references/setup.md` | running `on`, `status` or `off`, opening agents mid-run, a Pi session, or a Pi or OpenCode worker |
| `references/coordinator-loop.md` | writing a spec, an outcome or a verify Task, judging a settled Task, reporting |
| `references/model-routing.md` | switching a worker's model, or reviewing the harness after it changed |
| `references/worker-contract.md` | you need what the workers were told |
| `references/fallbacks-and-pitfalls.md` | no `worker_done` arrives, an agent ignores the Orca preamble, or an Orca command misbehaves |
| `references/claude-stop-hook.example.json`, `references/orchestrator-hook.example.json` | the user wants the optional worker Stop hook or the orchestrator hooks installed |
