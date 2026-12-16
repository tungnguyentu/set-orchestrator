# Model routing: cost per finished Task

Keep low what it costs to get a Task through the gate, not the price of a token. A cheap worker that needs a retry and a manual fix costs more than a stronger worker that passes once. A strong worker on a mechanical Task wastes money the other way.

When the user asks what a run costs, read the current price list. Never quote a price from memory.

`dispatch.sh` does not route by model. Any idle worker whose role allows the Task takes it (`coordinator-loop.md`, "Roles"). The state entry records the worker's `model` and `effort` from `roster[]`, and `orch_state.py report` prints them per Task. Record a model with `orch_state.py roster-set <state> <handle> --model <m> [--effort <e>]`.

The orchestrator session plans, writes specs and verifies. Never run the orchestrator on a small model such as `haiku`.

A failed Task gets one retry: `dispatch.sh --attempt 2 --retry-of <failed task>`, with the failed Task's Ownership and deps. Any worker may take it. A second failure stops the Task. Report it with both attempts.

## Changing a model on a running worker

Avoid it in the middle of a Task. A session that changes model rebuilds its prompt cache, and the stronger model's reasoning does not carry over cleanly to a weaker one. Change only at a Task boundary. Prefer the worker with the least context to lose, and one whose model is nearest the target: `bash scripts/fresh-worker.sh --terminal <h> --model <name> [--effort <level>]`.

## Handoff, then clear

`fresh-worker.sh` sends `/clear` only after a fresh handoff file. When the next Task continues that worker's earlier work, name the handoff file in the brief's `Change:` line, so that the worker reads it first. Name each model switch in the final report: worker, from, to, and the Task that needed it.

## One worker or several

Parallel workers pay off only for large work whose parts are independent and have their own checks.

- Steps that depend on each other go to one worker as one Task chain. A split adds a context per worker and loses detail in every handoff.
- Wide, shallow work fans out to several workers, with one Task to combine and verify. Examples: read many logs, search many files, apply one checked change in many places.
- A Task under about ten minutes of work is not worth a second worker.

## What to measure

`orch_state.py report` prints one line `First-attempt passes: N/M`, and the model and effort of each Task. When Tasks on one model fail their first attempt more often than the others, tell the user and propose another model for that worker.

## Review the harness when a model changes

Every rule in this skill exists because a model once failed without it. A newer model can make a rule dead weight: it still costs tokens and time on every Task and catches nothing. When a roster model changes to a new version, check each part against the state file and the work log. When the user asks why a Run is slow or costly, do the same. Tell the user what you found.

| Part | The assumption it holds | It still pays when |
|------|-------------------------|--------------------|
| `verify-<title>` Task | the implement worker overstates or leaves stubs | verify Tasks returned findings that the gate and your step 5 did not |
| Evaluator role and Codex planner | a model judges its own work too kindly, and plans with its own assumptions | findings and corrections came from them that you did not have |
| 6 Tasks per Claude context, then handoff and `/clear` | answers get worse as a context fills | the later Tasks of a context needed more attempts than the first ones |
| 3 to 8 Done-when items per Task | a worker loses items in a long Task | workers still miss items (gate failures that name a missed item) |

Rules for a change:

- Remove or relax one part at a time, for one kind of Task, and compare the next Tasks with the numbers before. A cut of several parts at once does not show which part held the result.
- A part that the user decided (handoff before every `/clear`, the verification skill, the human review list) changes only with the user's yes. Show the numbers and ask.
- The gate (`orca-done.sh`, `settle.sh`, `specHash`) is not a candidate. It costs seconds and no model call.
- Look for what a new model makes possible, not only what it makes unnecessary. An example is a longer Task chain on one worker in place of many small Tasks.
