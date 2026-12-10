# Model routing: cost per finished Task

Keep low what it costs to get a Task through the gate, not the price of a token. A cheap worker that needs two retries and a manual fix costs more than a stronger worker that passes once. A strong worker on a mechanical Task wastes money the other way. Route by the Task, verify with the gate, and raise the rung only after a failure.

When the user asks what a run costs, read the current price list. Never quote a price from memory.

## Tiers

Pick the lowest tier whose description fits the Task. `Tier` goes in the Task spec.

| Tier | Task shape | Claude worker | Other agents |
|---|---|---|---|
| `light` | Extraction, classification, log or file reading, search across many files, mechanical renames with a test that proves them | `haiku` | none, the guard counts their models as `standard` |
| `standard` | Clearly specified change with exact acceptance commands, a routine bug fix with a known cause, or tests for existing code | `sonnet` | any model that is not Claude |
| `heavy` | Design decision inside the Task, debugging with an unknown cause, cross-module change, anything the user called risky | `opus` | none, the guard counts their models as `standard` |
| `frontier` | Large migration or a research-grade problem that `heavy` already failed, or the user asked for it | `fable` | none |

The tier guard reads the tier from the worker's model id in `roster[]`. An id that holds `haiku`, `sonnet`, `opus` or `fable` gets that tier, whatever the agent. Every other model counts as `standard`. Use `--tier-override "<reason>"` only where this skill allows it. One case: when no worker of the Task's tier is idle, it sends the Task to the nearest idle tier.

The orchestrator session plans, writes specs and verifies. That is `heavy` work, so never run the orchestrator on a `light` model.

## Frontier without a question

`frontier` is an ordinary tier. The user allows `fable` without a question, for a Task, a retry rung or a subagent. The cost rule still holds: do not start above the tier the Task needs. When the user asked for `fable` by name, pass `--frontier-accepted "<their words>"` so that the final report shows it.

## Verify first, escalate after

1. Write the Task with observable Done-when items and exact acceptance commands. A Task that nobody can verify cannot be routed cheaply.
2. Send it to an idle worker of the Task's tier. When none is idle, switch an idle Claude worker to that tier's model (next section). When none can switch, use the nearest idle tier and say so in the report. Opening a new terminal still needs the user's request.
3. Let the gate decide (`settle.sh`). A pass on the first attempt is the cheap path and the normal one.
4. On a gate failure, the one retry goes up exactly one rung. If a worker on the same model with a higher effort is idle, it is the first choice. Else the next tier's worker, `frontier` included. When no higher rung is open, tell the user what to open (for example `--open claude@opus/high`) and wait.
5. A second failure stops the Task. Report it with both rungs tried.

Do not start a Task above its tier "to be safe". The retry protects the result, and the tier protects the bill.

## Changing a model on a running worker

Avoid it in the middle of a Task. A session that changes model rebuilds its prompt cache, and the stronger model's reasoning does not carry over cleanly to a weaker one. Change only at a Task boundary. Prefer the worker with the least context to lose, and one whose model is nearest the target: `bash scripts/fresh-worker.sh --terminal <h> --model <name> [--effort <level>]`.

## Handoff, then clear

`fresh-worker.sh` sends `/clear` only after a fresh handoff file. When the next Task continues that worker's earlier work, name the handoff file in the brief's `Change:` line, so that the worker reads it first. Name each model switch in the final report: worker, from, to, and the Task that needed it.

## One worker or several

Parallel workers pay off only for large work whose parts are independent and have their own checks.

- Steps that depend on each other go to one worker as one Task chain. A split adds a context per worker and loses detail in every handoff.
- Wide, shallow work fans out to several `light` or `standard` workers, with one `heavy` Task to combine and verify. Examples: read many logs, search many files, apply one checked change in many places.
- A Task under about ten minutes of work is not worth a second worker.

## What to measure

`orch_state.py report` prints the first-attempt passes per tier. When they drop on a tier, raise that tier's default for this repository and tell the user. When they stay near total, try one tier lower on the next similar Task.

## Review the harness when a model changes

Every rule in this skill exists because a model once failed without it. A newer model can make a rule dead weight: it still costs tokens and time on every Task and catches nothing. When a roster model changes to a new version, check each part against the state file and the work log. When the user asks why a Run is slow or costly, do the same. Tell the user what you found.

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
