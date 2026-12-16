# Coordinator loop (detail)

Upstream docs: `ORCA skills get orchestration --reference references/coordinator-loop.md`, also `messaging-and-gates.md` and `recovery-and-cleanup.md`. Each script's `--help` lists its flags, each refusal names the fix, and each `NEXT` line names the next step.
## Orca messages

- Read `state`, `stage`, `failedStage` and `lastError` of an Orca result. Exit code 1 is a failure even when the JSON says `ok:true`.
- Answer a `question` with `reply --id <msg.id>`. Act only on a `worker_done` whose `dispatchId` you await.
- An empty or timed-out `check --wait` is a checkpoint, not an error.
- A worker that Orca started with `--agent` becomes `reclaimable` after `worker_done`. Decide `worker-release` or `worker-retain` before your turn ends. A `dispatch.sh` Dispatch needs no cleanup.

## Roles: planner and evaluator

The pane's workers fill three roles. `dispatch.sh` refuses a Task that does not fit the worker's role.

- Evaluator: takes every `verify-` Task and only those. It checks work and never writes it. Verify Tasks wait in line for it. Use `--role-override "<reason>"` for one that cannot wait.
- Planner: takes every `plan-<title>` Task. It writes each analysis, plan, design, comparison and outcome the user asks for, also when the user asks only for the analysis. The user decided this, so that a second model reads the request without your assumptions. It never verifies and never builds, because the user's Codex usage is limited. Use `--role-override` only when the user sends a Task to Codex by name.
- Generator: every other worker. Implement Tasks go to any of them that is idle.

You may read the code and the work log to brief the planner and to check its file. You do not write the analysis, and neither does your own subagent. A direct question that one lookup answers is still yours. With no planner, or for a request that fits one or two Tasks, write the outcome yourself.

A `plan-` Task has the user's words as `Goal:` and what your search found in its spec. Its Done-when has five items:

1. The file lists what a user can do at the end, one feature per line.
2. It lists what stays out.
3. It lists the technical decisions every Task shares, with the file or interface each one touches.
4. It changes no product file.
5. It names every question only the user can answer.

Read the file when the Task settles. Correct what contradicts the user's words or the work log.

## Outcome before Tasks

A short request that needs several Tasks is not split at once. A worker that gets only a slice builds less than the user meant, and an error in the first spec repeats in every Task.

1. The outcome is about ten lines in the user's language. It says what a user can do at the end (one line per feature), what stays out, and the few technical decisions every Task shares. It says what and why, and leaves how to the worker.
2. It lives in `plans/<slug>/outcome.md`, so it survives a compact.
3. Show it to the user with the first wave. Wait for a yes only when it holds a choice only the user can make. With the `ak-preview` skill, run `/ak-preview --html --plan-review <file>` yourself, also when the file changes, and give the path of the page.
4. Each feature line becomes one Task or a chain. `Goal:` stays the user's own words.
5. At the final report, compare the result with the outcome line by line. Name every line that was not delivered.

## Writing a spec

A spec is self-contained: Target, Change, the user's words as the goal, In scope, Out of scope, Constraints, Ownership, Protected paths, Observable acceptance and Done-when.

- Protected paths: tests, fixtures, snapshots, CI config, lockfiles, and the Ownership of settled Tasks. Never the Ownership of a Task in the same wave.
- For a request with an image, name the exact tab and control the screenshot shows. Never guess a tab name from the words alone.
- `--change` carries what the brief does not: the retry reason, a domain skill ("also load `<skill>` first"), or the performance line.
- Title a Task that only writes documentation `docs-<title>`.
- When the user asked for no commit, pass `--no-commit`.

Done-when items are observable: a file path, a command, or a UI check you can rerun.

- Good: `Add failing test in path/to/file.test.ts for <behavior>`. `Implement until that test passes: <command>`. `Run <acceptance command>, paste exit code`. `Commit with message <pattern>, do not push`.
- Bad: `Implement the feature`. `Make sure everything works`. `Follow best practices`.

Split a longer list into Tasks chained with `--deps`.

## Performance checklist

Put this list in the Constraints of every Task that touches UI, API, data access or static assets. Read the diff against it when the Task settles.

1. Re-renders: no new render on unchanged props or state.
2. Bundle size: new routes, heavy components and rarely used libraries are lazy-loaded.
3. Requests and caching: no duplicate or waterfall requests for the same data. Cacheable responses carry cache headers or use the app's query cache.
4. Queries: a batched or joined query replaces every loop that queries per item. New queries use an index.
5. Assets: images sized and compressed with explicit dimensions, fonts subset or preloaded, third-party scripts deferred.

Line for `--change`: "Performance: do not regress re-renders, bundle size, requests and caching, query count, or asset loading." A regression, or a report that does not say what it checked, is a verification issue.

## Old features still work

1. Acceptance. An implement Task's acceptance holds the new test and the existing tests of the touched modules, not the whole suite. The gate runs it three times. Name a test that failed before the Task in the spec ("fails before this Task: <test>").
2. Callers. Before you write the spec, find what else uses the code the Task changes. Name the callers and add one Done-when item: "For each caller of <the changed code>: run its test or use its feature. Write the result per caller in the report". When a report names a caller you did not list, widen the next spec.
3. Regression. The acceptance of `verify-regression-<run>` is the whole suite. Its Done-when: start the real application with the `verify-<app>` skill. Use every feature of the map that this Run did not mean to change. Report per feature whether it works as the map says, with the proof. Change no file. When the Run changed nothing a user can see, the suite run and its failures with their cause are enough. A feature that differs is a finding against the Task that touched it.

The final report has one line for this: tests run, callers checked, features rerun and how many differ.

## Verify Task

`settle.sh` names the `verify-<title>` Task that each code change needs. Its spec holds the original goal, the implement checklist path, the implement Task's Ownership and Protected paths, and this line: "Check the tree yourself. Do not trust the implement worker's worker_done body or report. Do not fix anything." Write which states or which number the evaluator must check. Done-when:

1. `python3 $SKILL/scripts/verify-checklist.py --checklist <implement checklist> --expect-spec-hash <implement spec_hash> --protected-diff --rerun-acceptance --cwd <pane>` exits 0.
2. The diff stays inside Ownership and In scope.
3. Every implement Done-when item matches the code with file:line.
4. No test was skipped, deleted or weakened.
5. The findings are in its own report.

A second agent is still inclined to be generous. For a change a user can see, add these items:

- Name every feature that is a stub or display-only: a button that does nothing, a form that does not save, fixed data in place of a real call.
- Report every doubt as a finding with file:line or a screenshot. The evaluator does not decide that a defect is small enough to pass. You do.

A finding means the implement Task failed verification: retry it.

## Failed Task retry

`settle.sh` prints the retry command after a failed gate, and says when a second failure stops the Task. A verification failure counts as the first failure, even when `worker_done` said `succeeded`. A stopped Task's dependents stay blocked, and independent Tasks continue.

## Agents verify, the user does not

When the user runs the application and pastes an error back, the user is the verifier and every Task waits for them. The fix is the project's `verify-<app>` skill, which drives the real application the way a user does.

- A project without one gets one as the first Task of the Run. The user decided this, so do not ask. Title it `verification-skill-<app>`, with the skill directory as Ownership and `--method create-verification-skill` under pstack. Done-when: the skill starts the real application and reaches at least 3 features the way a user does, and its report holds the proof of one full run. The worker never touches real data or a production target.
- When features moved or the map is wrong, dispatch `--method maintain-verification-skill` the same way.
- Never hand the user a check that an agent can run. When a report says "please test" or "I could not run it", dispatch a verify Task. Report only what that Task proved or could not prove.
- Trust before scale. Do not ask the user for more workers while settled Tasks still come back with rework.

## Judging a settled Task

An agent can overstate what it did, so a passed gate still needs your eye.

- `unverifiedItems` are plain-text evidence. Check them against the diff.
- A file outside Ownership: a test or a note next to an owned file is normal. An unrelated file is scope creep, so send a follow-up Task to revert it. A file that belonged to the change widens Ownership in the next spec.
- Open items: answer a question or tell the user what is missing. Then accept the Task as partial or dispatch the rest. Never settle around them, because that is how a part the user asked for disappears. When a worker finds a new way to say that work was left out, add the phrase to `scripts/report_flags.py`.
- Skill use: an implement or bug Task with no skill call in its transcript (`worker-read --dispatch <id> --source transcript`) is a verification issue.
- `human review:` files: show them to the user with what they change. Wait for their yes before anything is migrated, deployed or run against real data.

## When a mistake comes back

A correction written into the next brief is forgotten by the next worker. On the second occurrence (the same gate failure, rework request or wrong assumption), dispatch one Task that makes the mistake impossible or machine-caught. Take the first layer that can hold it:

1. Code: one function that owns the rule, a narrower type, a removed duplicate path.
2. Static check: a lint rule, a type, a test or a CI check whose error names the fix.
3. Prose: one line in the project's `AGENTS.md` or `CLAUDE.md`, or in the feature map.
4. Human review, for what the first three miss.

Under pstack, dispatch with `--method correct`. Name the two occurrences in the spec, and prove the new check fails on the old mistake.

The same holds for a verifier. When a defect is found in work that a verify Task passed, read that Task's transcript and find where its judgment differed from the user's. Write that case into the feature map as a check with the expected result.

## Own subagent or a worker

Every change to the product goes to a worker. Your own subagent does two kinds of work.

- Read-only side work: a search before a spec, a long log, a diff review, a comparison, a fact check. It changes no file and returns a short report. Say in its prompt that it is read-only. It is not a Task.
- A small operation that changes no product file: data on a test server, a backup, a query, a report under `plans/`. It takes under about ten minutes and needs no application that a worker holds. Give the subagent the user's words, the exact target and what must stay untouched. Check its result yourself, because no gate does. Then record it with `orch_state.py local-task`.

Never use a subagent for an analysis or plan (the planner's) or a `verify-` Task (the evaluator's). An operation on production, or one that deletes data without a backup, needs the user's words. Set the subagent's model explicitly. When it reports that a change is needed, dispatch a Task.

## Your own context

At every wave boundary, read your `Context NN%` line with `ORCA terminal read --terminal $SELF --limit 20`. In a chat session, use the figure the harness shows, or treat every third wave as the threshold. Above 70 %:

1. Write `plans/handoffs/session-handoff.md` in the pane (`/ak-handoff "orchestrator <run_id>" --output <that path> --force` under `ak`). It holds the Run, the state file, active dispatches, open questions and the next action.
2. Queue two inputs to yourself with `ORCA terminal send --terminal $SELF --enter --text ...`: first `/compact keep: orchestrator role, run id, state file path, plans/handoffs/session-handoff.md, active dispatches and their terminals, forwarded questions`, then `/set-orchestrator status, then continue the coordinator loop`. End the turn so the queue runs. In a chat session, ask the user to send the two lines.

Never do this while a `question` is unanswered. Reply first.

## Final report

One message, after `orch_state.py report <state>`:

- First line: done or not done.
- Per Task: model, effort, commit or `no commit`, tests, your verification and the performance result.
- The proof of each visible Task next to its commit: the path of the screenshot, recording or output, and one line on what it shows. Offer a diff only when the user asks.
- The regression line. Until the project has a `verify-<app>` skill, say that the feature rerun did not happen.
- For each request still open or partial, what is missing.
- Every open question, asked again in full. Time does not close a question.
- The questions forwarded to the user and their answers.
- The part that waits on the user, shaped like `/pstack:ketchup`: your pick, what it changes, the evidence and the risk. The user decides from the report alone.
- For each retry and each model switch: the worker, the model and why.

Send nothing between dispatch and this report except forwarded questions. `/pstack:reflect` proposes edits to skills. Apply none without the user's yes.

## Product decisions

When the user removes, hides or settles a feature, screen, column or text, add one dated line with their words and the commit to the project's `MEMORY.md` in the same turn. Every later session and worker then has the decision without a search.
