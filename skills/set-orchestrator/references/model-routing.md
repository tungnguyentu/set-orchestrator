# Model routing: cost per finished Task

Keep low what it costs to get a Task through the gate, not the price of a token. A cheap worker that needs two retries and a manual fix costs more than a stronger worker that passes once. A strong worker on a mechanical Task wastes money the other way. Route by the Task, verify with the gate, and raise the rung only after a failure.

Prices and model names change. Never quote a price from memory. When the user asks what a run costs, read the current price list.

## Tiers

Pick the lowest tier whose description fits the Task. `Tier` goes in the Task spec.

| Tier | Task shape | Claude worker | Other agents |
|---|---|---|---|
| `light` | Extraction, classification, log or file reading, search across many files, mechanical renames with a test that proves them | `haiku` | their small or fast model |
| `standard` | Clearly specified change with exact acceptance commands, a routine bug fix with a known cause, or tests for existing code | `sonnet` | their default model |
| `heavy` | Design decision inside the Task, debugging with an unknown cause, cross-module change, anything the user called risky | `opus` | their strongest model |
| `frontier` | Large migration or a research-grade problem that `heavy` already failed, or the user asked for it | `fable` | none, use `heavy` |

`dispatch.sh --tier` is required. It reads the worker's tier from its `roster[]` model (`orch_state.py model-tier <model>`) and exits 5 on a mismatch. `--tier-override "<reason>"` lets one through. Use it only where this file allows it, such as the nearest idle tier for an agent that cannot switch. Name it in the report. You choose the Task's tier. The script never classifies a Task.

The orchestrator session plans, writes specs and verifies. That is `heavy` work, so never run the orchestrator on a `light` model.

## Frontier without a question

The user allows `fable` without a question. `frontier` is an ordinary tier. Without asking, you may send a `frontier` Task to a `fable` worker or switch a worker to `fable`. The same holds for a retry rung or a subagent. The cost rule still holds: do not start above the tier the Task needs, and move up only after a gate failure. When the user asked for `fable` by name, pass `--frontier-accepted "<their words>"` so the final report shows it.

## Opening workers with a model

`--open` takes `<agent>[:<count>][@<model>[/<effort>]]`, for example `claude:2@sonnet,claude@opus/high,codex`. Store each row's `model` and `effort` in its `roster[]` entry. A terminal the user opened by hand has no row. Read its status line with `terminal read`, or record `unknown`, which `dispatch.sh` treats as `standard`. Without `@model` the agent starts on its default. Say in the report which model each worker used.

## Verify first, escalate after

1. Write the Task with observable Done-when items and exact acceptance commands. A Task that nobody can check cannot be routed cheaply.
2. Send it to an idle worker of the Task's tier. When none is idle, switch an idle Claude worker to that tier's model (next section). When no Claude worker can switch, use the nearest idle tier and say so in the report. Opening a new terminal still needs the user's request.
3. Let the gate decide (`settle.sh`). A pass on the first attempt is the cheap path and the normal one.
4. On a gate failure, the one retry goes up exactly one rung. First choice: the same model with a higher effort, when such a worker is idle. Else the next tier's worker, `frontier` included. `dispatch.sh --attempt 2 --retry-of <failed task>` refuses the same model and effort (exit 5). When no higher rung is open, tell the user what to open (for example `--open claude@opus/high`) and wait.
5. A second failure stops the Task. Report it with both rungs tried.

Do not start a Task above its tier "to be safe". The retry protects the result, and the tier protects the bill.

## Changing a model on a running worker

Avoid it in the middle of a Task. A session that changes model rebuilds its prompt cache, and the stronger model's reasoning does not carry over cleanly to a weaker one. Change only at a Task boundary, on an idle Claude terminal whose Dispatch is settled. Prefer the worker with the least context to lose, and one whose model is nearest the target. Run `bash scripts/fresh-worker.sh --terminal <h> --model <name> [--effort <level>]`. Other agents cannot switch in place: open a new terminal with the model, which needs the user's request.

## Handoff, then clear

A `/clear` throws away what the worker knows. So every `/clear` to a worker comes after a handoff file on disk. `fresh-worker.sh` asks for the handoff, checks the file, sends `/clear` (and `/model`, `/effort`), and records the reset. It never clears without a fresh handoff file. When it exits 5 for that reason, leave the worker as it is, use another worker or the nearest tier, and tell the user. When the next Task continues that worker's earlier work, name the handoff file in the brief's `Change:` line so the worker reads it first.

Record each model switch in the final report: worker, from, to, and the Task that needed it.

Why the limit of 3 Tasks per context: a worker's answers get worse as its context fills. A measured Run showed workers with dozens of Tasks on one context and briefs that arrived at 150k to 265k tokens. One handoff per three Tasks costs less than a bloated context.

## One worker or several

Parallel workers pay off only for large work whose parts are independent and have their own checks.

- Steps that depend on each other go to one worker as one Task chain. A split adds a context per worker and loses detail in every handoff.
- Wide, shallow work fans out to several `light` or `standard` workers, with one `heavy` Task to combine and verify. Examples: read many logs, search many files, apply one checked change in many places.
- A Task under about ten minutes of work is not worth a second worker.

## Subagents inside a worker

A worker that starts its own subagents sets their model explicitly. Defaults differ between versions and can be the session's own expensive model. Search and log reading go to a small model, and the worker keeps the decision.

## Context is not free

A large context window is a limit, not a target. Keep briefs short, keep the `/clear` rule for reused workers, and keep the 400k auto-compact window. Cheap cached input does not repair the quality loss of a bloated context.

## What to measure

Per Task, in the state file and the final report: tier, worker model and effort, any `tier_override` reason, any frontier quote, attempts, gate result. Per run: Tasks passed on the first attempt, Tasks that needed the retry rung, Tasks stopped. When first-attempt passes on a tier drop, raise that tier's default for this repository and tell the user. When they stay near total, try one tier lower on the next similar Task.

## Review the harness when a model changes

Every rule in this skill exists because a model once failed without it. A newer model can make a rule dead weight: it still costs tokens and time on every Task and catches nothing. Check each part against the state file and the work log when a roster model changes to a new version. Do the same when the user asks why a Run is slow or costly. Tell the user what you found.

| Part | The assumption it holds | It still pays when |
|------|-------------------------|--------------------|
| `verify-<title>` Task | the implement worker overstates or leaves stubs | verify Tasks returned findings that the gate and your step 5 did not |
| Evaluator role and Codex planner | a model judges its own work too kindly, and plans with its own assumptions | findings and corrections came from them that you did not have |
| Retry one rung up | a failure on a tier is a limit of that model | retried Tasks passed on the higher rung |
| 3 Tasks per context, then handoff and `/clear` | answers get worse as a context fills | Tasks dispatched with `--keep-context` needed more attempts than Tasks on a fresh context |
| 3 to 8 Done-when items per Task | a worker loses items in a long Task | workers still miss items (gate failures that name a missed item) |
| Tier below the strongest model | the cheaper model passes on the first attempt | first-attempt passes on that tier stay near total |

Rules for a change:

- Remove or relax one part at a time, for one kind of Task, and compare the next Tasks with the numbers before. A cut of several parts at once does not show which part held the result.
- A part that the user decided (handoff before every `/clear`, the verification skill, the human review list) changes only with the user's yes. Show the numbers and ask.
- The gate (`orca-done.sh`, the frozen `settle.sh`, `specHash`) is not a candidate. It costs seconds and no model call.
- Look for what a new model makes possible, not only what it makes unnecessary. An example is a longer Task chain on one worker in place of many small Tasks.
