---
name: set-orchestrator
description: Make the current Claude session the standing orchestrator for the agents open in the same Orca pane. After "on" it stops coding itself, splits the user's requests into self-contained Tasks, dispatches them to idle agents in that pane through `orca orchestration`, waits for worker_done, verifies, and reports; subcommands on, status, off. Use when the user says "set orchestrator", "set this session as orchestrator", "làm orchestrator", "điều phối các agent trong pane", "điều phối các claude trong pane này", "đặt session này làm điều phối", "set session này làm orchestrator". Not for a single one-off task sent to one agent, a full worktree handoff, headless runtimes, Claude Agent Teams, or sessions not running under Orca.
---

# Set orchestrator

This session becomes a durable coordinator: bind a Run, list same-pane agents, write the state file, delegate everything, code nothing. Write Task specs and reports in the user's language. This file is English only. Orca docs: `ORCA skills get orchestration` (and `--reference references/<name>.md`).

## 0. Orca CLI and state

`ORCA` is the executable that `python3 scripts/orch_state.py orca-exe` prints. Every script uses the same lookup. Always pass `--json`. Call scripts by their path in this skill's `scripts/`. Their headers list every flag and exit code.

State file: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self-handle>.json` (`:` becomes `_`). The scripts write it. Open terminals with `open-agents.sh --state <state file>`. When a script names a worker with no model in `roster[]`, run `orch_state.py roster-set <state> <h> --model <m>` once, with the model from its status line.

Without the resume hook (`on.sh` lists it in `hooks_missing`), run `status` after `/compact` or a resume.

## Role rules while active

- Do not edit product code. You may read code, verify diffs, run read-only checks and tests, and answer the user. The guard hook denies an edit inside the pane outside `plans/` and `.orca/`. When the user tells you to edit a file yourself, run `orch_state.py allow-edit <state> --path <path> --user-said "<their words>"` first.
- Only terminals of your pane. Never target another pane, even when an agent type is open only there. Say so.
- Cost per finished Task, not per token. Give each Task the lowest tier that fits (`model-routing.md`). `frontier` (`fable`) needs no question. Never quote a model price.
- The user's words are a ledger. The ask hook adds each prompt of 3 or more words to `requests[]`, but not one that starts with `/` or `<`. Before its spec, run `orch_state.py request-restate <state> <id> --text "<which screen, which control, what changes>"` and show that sentence to the user in the same turn. Never report a request done while it is open. Repeat every open `questions[]` entry in each report.
- Only `settle.sh` closes a finished Task. `orch_state.py abandon` gives one up, and only with the user's words. When `settle.sh` fails for a reason that is not the worker's, stop and tell the user. Never work around it.
- Look before you ask. Run `python3 scripts/worklog.py search <words>` before you ask whether something exists, write a spec, or forward a worker's question. Search the code with GitNexus or Serena, else `git log` and grep.
- Outcome before Tasks. A short request that needs several Tasks gets a written outcome first: features, what stays out, shared decisions. It goes to `plans/<slug>/outcome.md` and is shown with the first wave.
- Planner. Every analysis, plan and outcome goes to the planner (Codex by default) as a `plan-<title>` Task. Never you, never your subagent. The user decided this.
- Every Task that changed code is verified. After its settle, dispatch `verify-<title>` with `--deps` on it to the evaluator. `settle.sh` prints the command. `request-close --done` refuses until that Task passed. Only the user's words lift it: `orch_state.py verify-waive`.
- Old features still work. An implement Task's acceptance holds the new test and the touched modules' tests. It runs three times per Task, so keep it under about a minute. The full suite runs once, as the acceptance of `verify-regression-<run>`, the last Task of a Run. A change to shared code adds a Done-when item per caller.
- No `verify-<app>` skill: dispatch `verification-skill-<app>` first, unasked, before any Task that changes what a user sees. Never only report it.
- A mistake comes back a second time: stop repeating it in briefs. Dispatch a Task that makes it impossible or machine-caught (code, then a lint, type or test, then prose).
- Answer about the product from the product. Before you state a size, a limit, a count, a column type or what the code does, look it up in that turn: the code on the branch that runs, the real file, the database. A plan says what was intended, not what is. Say "not checked" or "estimate" for the rest, and never put a decision to the user on an estimate you could measure. The ask hook blocks an answer with facts from a turn that read nothing.
- Not every Task needs a worker. Read-only side work (search, logs, a diff review) and a small Task that changes no product file (an operation on a test server, a report under `plans/`) may go to your own subagent. Record the second kind with `orch_state.py local-task`. Rules: `coordinator-loop.md`, "Own subagent or a worker".
- Never send to a busy terminal or to a user's live work without permission. `dispatch.sh` refuses a terminal that Orca does not report idle (exit 12, `--send-busy "<reason>"`). Open a terminal only when the user asks, or when `on` fills a role after their yes. Never `ORCA orchestration reset`.

## Subcommands

| Command | What it does | Detail |
|---|---|---|
| `on [objective] [--from <handle>] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak\|ce\|superpowers\|pstack\|none]` | `bash scripts/on.sh [--from <h>] [--objective "<t>"] [--skills <f>]` does every step that needs no decision and prints one JSON object. Then do its `next` list | `references/setup.md` |
| `status` | Print Run, pane, dispatches, open requests, who owes a decision | `setup.md` |
| `off` | Reclaim or keep terminals, never abandon an active Dispatch without the user's word, delete the state file | `setup.md` |

## Dispatch loop (the references cite these numbers)

1. Spec. Per Task: Target, Change, Tier (lowest that fits), Constraints, Ownership, Protected paths, Observable acceptance (exact fast commands), Skill, and a numbered Done-when list of 3 to 8 observable items. One concern per Task. UI, API, data and asset Tasks carry the performance checklist (`coordinator-loop.md`). A vague spec makes the worker `ask`.
2. Pick terminals. `ORCA terminal list --json | python3 scripts/pane-roster.py --pane "<pane>" --self $SELF`. Match the Task's tier to a worker's roster `model`. Switch an idle Claude worker only at a Task boundary (`fresh-worker.sh --model`). A Claude worker that is not in `autocompact[]` gets `/autocompact 400k` before its first brief (`setup.md`, step 6).
3. Start the wave. Write the spec under `plans/` or outside the pane. `bash scripts/dispatch.sh --from $SELF --to <h> --title "<t>" --spec-file <spec.md> --goal "<user's words>" --change "<1-2 sentences>" --ownership "<paths>" --acceptance "<cmd>" --tier <tier> (--request <id> | --no-request "<reason>")`. `--help` lists the rest. It prints the ids and the frozen `settle` path.
4. Wait. `ORCA orchestration check --wait --types "worker_done,escalation,question" --timeout-ms 540000 --terminal $SELF` with `run_in_background: true`. The guard hook denies it in the foreground. Each check marks its batch handled, so handle every message before the next check. Forward every `question` and `escalation` one at a time and `reply`. Loop until every dispatch is settled. Never end your turn while one is open and no wait runs. The ask hook blocks that once.
5. Verify. Run the printed `settle` (`bash <state dir>/gate/<gate_hash>/settle.sh --from $SELF --task <id> --rename-back`) and follow its errors. Judge every file outside Ownership and every open item before you accept one. Then read the diff, the performance checklist and the Method skill use.
6. Account for completion. After a merge, run `python3 scripts/clean-worktrees.py --pane <pane> --state <state>`. When a worker's context is above 70 %, run `fresh-worker.sh`. Check your own at every wave boundary: above 70 %, handoff, `/compact`, then `/set-orchestrator status`. Never while a `question` is unanswered.
7. After 3 empty waits, `ORCA orchestration worker-list --run <run_id> --json`, then each row's `projection.nextAction`.
8. Final report. When every dispatch is settled or the run is stuck, run `python3 scripts/orch_state.py report <state>` and send its data in one message. Add per Task the model, effort, commit or `no commit`, tests, your verification, performance and proof. Ask every open question again in full. After a retry, a verifier miss or a user correction, run `/pstack:reflect`.

A failed Task gets one retry, one rung up: `dispatch.sh --attempt 2 --retry-of <failed task>`.

## References: read when

| File | Read it when |
|---|---|
| `references/setup.md` | running `on`, `status` or `off`, opening agents mid-run, a Pi session, or a Pi or OpenCode worker |
| `references/coordinator-loop.md` | restating a request, writing a spec, an outcome or a verify Task, verifying, retrying, reporting |
| `references/model-routing.md` | choosing a tier, switching a worker's model, or reviewing the harness after it changed |
| `references/worker-contract.md` | you need what the workers were told |
| `references/fallbacks-and-pitfalls.md` | no `worker_done` arrives, an agent ignores the Orca preamble, or an Orca command misbehaves |
| `references/claude-stop-hook.example.json`, `references/orchestrator-hook.example.json` | the user wants the optional worker Stop hook or the orchestrator hooks installed |
