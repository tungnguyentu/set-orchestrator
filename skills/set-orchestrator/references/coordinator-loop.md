# Coordinator loop (detail)

Version-matched upstream docs: `ORCA skills get orchestration --reference references/coordinator-loop.md`, and `messaging-and-gates.md` and `recovery-and-cleanup.md` the same way. `ORCA` is the resolved executable (SKILL.md section 0). Each script's header lists its flags and exit codes, and each refusal message names the fix.

## Orca messages

- For Orca results, read `state`, `stage`, `failedStage` and `lastError`. Exit code 1 is a failure even when the JSON says `ok:true`.
- A `question` comes from `dispatch:<id>` with the payload `{taskId, dispatchId, question, options}`. Answer it with `reply --id <msg.id>`.
- A `worker_done` payload is `{taskId, dispatchId, outcome}`. Act only on the `dispatchId` you await. The frozen `settle.sh` decides whether it passed.
- An empty or timed-out `check --wait` is a checkpoint, not an error.

## Completion accounting

A context-only Dispatch (the `dispatch.sh` path) needs no cleanup: `worker-release` returns `retained/no_owned_resource`. A worker that Orca started with `--agent`, only on the user's request, becomes `reclaimable` after `worker_done`. `worker-release` closes it and keeps an archive, and `worker-retain` keeps it live. Do not finish your turn while `ORCA orchestration worker-list --run <id> --terminal-state reclaimable --json` is non-empty.

## Reused worker context

Every Claude worker gets `/autocompact 400k` once (`setup.md`, step 6).

When the status line in `terminal read` shows `Context ... NN%` above 70, run `fresh-worker.sh` before the next brief, without waiting for exit 8. If you know the reset command of an agent that is not Claude, use it. Otherwise skip the reset and note it in the report.

## Failed Task retry

Title the retry `<title> (retry)` and keep its acceptance. Start its spec with the reason: "Previous attempt failed: <reason>" or "Previous attempt missed Done-when: <items>". Dispatch it with `--attempt 2 --retry-of <failed task>` to a worker one rung up (`model-routing.md`, "Verify first, escalate after").

A verification failure counts as the first failure, even when `worker_done` said `succeeded`. A second failure stops the Task. Its dependents stay blocked, independent Tasks continue, and the final report lists it.

## Orca error codes seen

| code / state | When | Response |
|---|---|---|
| `no_active_sender_terminal` | `reply`, `send` or `run-*` outside a terminal without `--from` | Add `--from $SELF` |
| `runtime_error` "already has an active dispatch" | `dispatch` to a terminal with an active Dispatch | Wait for its `worker_done` or choose another terminal. Do not retry as is |
| `task_not_startable` | The Task is already `completed` (see `data.status`, `data.nextSteps`) | Create a new Task |
| `task_not_found` | Wrong Task id | `task-list` |
| `release_unknown` (exit 1) | Uncertain release | Follow its recovery receipt. Never `terminal close` |

## The brief

`dispatch.sh` writes each brief to `<state dir>/briefs/<task>.txt` and sends it. Put into `--change`, in a few words, what the brief does not carry: the retry reason, a domain skill ("also load `<skill>` first"), or the performance line.

## Performance checklist

Put this list in the Constraints of every Task that touches UI, API, data access or static assets. Read every diff against it in step 5.

1. Unnecessary re-renders: no new render on unchanged props or state. Memoize or split components where the change would re-render a subtree on every update.
2. Bundle size: new routes, heavy components and rarely used libraries are lazy-loaded. No new import pulls a large dependency into the initial bundle.
3. Requests and caching: no duplicate or waterfall requests for the same data. Responses that can be cached carry cache headers or go through the app's query cache.
4. Slow queries and N+1: a batched or joined query replaces every loop that queries per item. New queries use an existing index or add one.
5. Images, fonts and scripts: images sized and compressed with explicit dimensions, fonts subset or preloaded, third-party scripts deferred or async.

Performance line for `--change`: "Performance: do not regress re-renders, bundle size, requests and caching, query count, or asset loading." The worker contract tells the worker to mark each of the five in its report as ok, fixed or n/a.

A regression, or a report that does not say what it checked, is a verification issue. Note it with file:line and name the item in the retry spec.

## Roles: planner and evaluator

The pane's workers fill three roles. `on` gives them to open workers (`setup.md`, step 4).

- Evaluator: the worker marked `role: evaluator`, a Claude worker of its own by default. It checks work and never writes it, so it takes every `verify-` Task and only those. Every Task that changed code gets one (`settle.sh` prints the command). A verify Task takes the tier of the evaluator's model, and verify Tasks wait in line for it. Use `--role-override "<reason>"` for one that cannot wait. Title the Task that creates or maintains the `verify-<app>` skill `verification-skill-<app>`, because it writes files and must go to a generator.
- Planner: the worker marked `role: planner`, a Codex worker by default. It writes every analysis and plan the user asks for: an analysis of the requirements ("phân tích đầu bài"), a plan, a design, a comparison of approaches, and the outcome of "Outcome before Tasks". This holds also when the user asks only for the analysis. The user decided this, so that a second model reads the request without your assumptions.
  - You may read the code and the work log to brief the planner and to check its file. You do not write the analysis yourself, and neither does your own subagent. A direct question that one lookup answers is still yours.
  - Dispatch a `plan-<title>` Task with the tier of the planner's model (`standard` when the roster names no stronger one). `Goal:` is the user's words. The spec holds what `worklog.py` and your own search found.
  - Done-when has five items. (1) The file lists what a user can do at the end, one feature per line. (2) It lists what stays out. (3) It lists the technical decisions every Task shares, with the file or interface each one touches. (4) It changes no product file. (5) It names every question only the user can answer.
  - Read the file when the Task settles. Correct what contradicts the user's words or the work log. Show it to the user with the first wave, then split it.
  - With no planner, or for a request that fits one or two Tasks, write the outcome yourself.
  - The planner never verifies and never builds, because the user's Codex usage is limited. Use `--role-override "<reason>"` only when the user sends a Task to Codex by name. To reach the planner's tier, switch a Claude worker (`model-routing.md`) or pass `--tier-override`.
- Generator: every other worker: the other Claude workers, an OpenCode worker, a second Codex worker. Implement Tasks go to any of them that has no open Dispatch.

## Outcome before Tasks

When the user gives one or two sentences for work that needs several Tasks, do not split it at once. A worker that gets only a slice builds less than the user meant. An error in the first spec repeats in every Task after it.

1. Search `worklog.py` and the code first, so the outcome does not ask for what exists.
2. Write the outcome in the user's language, about ten lines. Say what a user can do when the work is finished (one line per feature) and what stays out. Add the few technical decisions that every Task must share, such as the data model and the interfaces between parts. Say what and why, and leave how to the worker. A wrong detail in the outcome is copied into every Task.
3. Save it as `plans/<slug>/outcome.md` in the pane, or keep the planner's file. It then survives a compact, and the user can open it.
4. Show it to the user in the message that announces the first wave. Wait for a yes only when it holds a choice that only the user can make.
5. When your session has the `ak-preview` skill, run `/ak-preview --html --plan-review plans/<slug>/outcome.md` right after the file exists, and again when it changes. Give the user the path of the page. Never dispatch it as a Task. Without `ak-preview`, give the path of the markdown file.
6. Split it. Each feature line becomes one Task or a chain. `Goal:` stays the user's own words. The feature line goes into the Task's In scope and `Change:`.
7. At the final report, compare the result with the outcome line by line and name every line that was not delivered.

## Done-when checklist

You write the list, the worker does it and marks it, and you verify it.

Good items (observable):
- `1. Add failing test in path/to/file.test.ts for <behavior>`
- `2. Implement until that test passes: <command>`
- `3. Run <acceptance command>, paste exit code`
- `4. Commit with message <pattern>, do not push`

Bad items (they invite skipping):
- `Implement the feature`
- `Make sure everything works`
- `Follow best practices`

One active concern per Task beats one long prompt that the worker prioritizes itself. Split a longer list into Tasks chained with `--deps`. Green tests alone do not clear unchecked items such as the commit, the review skill or the performance line.

## Verify Task

Use it after an implement Task with more than about 3 Done-when items, or one that changed shared code, tests or data. Use it also for a worker that overstated before.

1. When the implement Task settles, create `verify-<title>` with `--deps '["<implement task id>"]'`. Its spec holds the original goal and this line: "Check the tree yourself. Do not trust the implement worker's worker_done body or report. Do not fix anything." Add the implement checklist path and the implement Task's Ownership and Protected paths. Done-when:
   1. `python3 $SKILL/scripts/verify-checklist.py --checklist <implement checklist> --expect-spec-hash <implement spec_hash from the state file> --protected-diff --rerun-acceptance --cwd <pane>` exits 0.
   2. The diff (`git show --stat <hash>`, `git diff <baseRef>`) stays inside Ownership and In scope.
   3. Every implement Done-when item matches the code with file:line.
   4. No test was skipped, deleted or weakened.
   5. The findings are in its own report.
2. A finding means the implement Task failed verification. Retry it with "Previous attempt missed: <findings>".

A second agent is still inclined to be generous: it finds a real defect and then explains it away. For a Task that changes something a user can see, add these items to the five above. Replace an item rather than go past 8.

- Use each changed feature in the running application the way a user does, through the `verify-<app>` skill. Check the result where it lands (the screen, the API response, the stored row), not only the first screen.
- Name every feature that is a stub or display-only. Examples: a button that does nothing, a form that does not save, fixed data in place of a real call.
- Report every doubt as a finding with file:line or a screenshot. The verify worker does not decide that a defect is small enough to pass. You do.

A verify Task is worth its cost when the work is at the edge of what the implement worker's model does reliably alone. For a small Task inside that range, the gate and your own step 5 are enough (`model-routing.md`, "Review the harness when a model changes").

## Agents verify, the user does not

When the user runs the application, sees an error and pastes it back, the user is the verifier and every Task waits for them. The fix is a verification skill: a project-local skill (`<repo>/.claude/skills/verify-<app>/`, also under `.cursor`, `.agents` and `.codex`). It tells an agent how to start the real application, reach each feature the way a user does, and capture proof. Its feature map (`features/`) says where each feature is, how to reach it, and what a correct result looks like.

- When the project has none, creating it is the first Task of the Run. Do not ask the user, because they decided that a project without one gets one. A sentence to the user that the skill is missing is not an answer. The dispatch is.
  - Say in one line at `on` that you dispatch it. Dispatch it before the first Task that changes something a user can see.
  - Title `verification-skill-<app>` (not `verify-…`, which is for the evaluator), tier `heavy`, Ownership the `verify-<app>` skill directory.
  - Done-when: the skill starts the real application and reaches at least 3 features the way a user does. Its report holds the proof of one full run.
  - With pstack the worker runs `/pstack:create-verification-skill`: dispatch with `--method create-verification-skill`. Without pstack the spec asks for the same content: how to start the application, how to reach each feature, what proof to capture, and a feature map.
  - The worker starts the application on its usual development port and never touches real data or a production target.
  - When features moved or the map is wrong, dispatch `/pstack:maintain-verification-skill` the same way. Tasks that do not need the application may run in parallel.
- Never hand the user a check that an agent can run. When a report says "please test" or "I could not run it", do not forward that. Dispatch a `verify-<title>` Task to another worker with the verification skill. Report to the user only what that Task proved or could not prove.
- A passed verification proves the behavior, not the quality of the code. Keep the checklist gate, the scope check and the review Task for risky work.
- Trust before scale. Do not ask the user to open more workers while settled Tasks still come back with rework. More workers multiply unverified output and token cost. Add them when the last Tasks passed their gate and their verification on the first attempt.

## Merged worktrees

The user decided that a finished worktree does not stay. After you merge a Task branch, and before `off`, run `python3 $SKILL/scripts/clean-worktrees.py --pane <pane> --state <state file>`. It names the reason for each worktree it keeps. A squash merge does not count as merged: check it, then remove that worktree by hand. Pass `--detached` only when you know the pane has no hand-made checkout you want to keep.

## Old features still work

A new feature that passes its own check can still break a feature that worked before. Three checks cover that.

1. The existing tests. An implement Task's acceptance holds the new test and the existing tests of every module the change touches, not the whole suite. Keep it under about a minute: it runs three times per Task, so a 4-minute suite costs 12 minutes. Name a test that already failed before the Task in the spec ("fails before this Task: <test>"). It is then not charged to the worker, and not hidden either.
2. The callers. Before you write the spec, find what else uses the code the Task will change. Use GitNexus `impact` or Serena references when the session has them, else grep. Name the callers in the spec and add one Done-when item: "For each caller of <the changed code>: run its test or use its feature. Write the result per caller in the report". With pstack the worker runs `/pstack:blast-radius` for this item. When a report names a caller you did not list, widen the next spec.
3. The whole suite and the feature map. After the last implement Task of a Run and before the final report, dispatch `verify-regression-<run slug>`. Its acceptance is the whole test suite. A failure there names the Task to retry. When the Run changed nothing a user can see, its Done-when is the suite run, the failures with their cause, and "Change no file". Else its Done-when:
   1. Start the real application with the `verify-<app>` skill.
   2. Use every feature in the map that this Run did not mean to change, the way a user does.
   3. Report per feature: works as the map says, or differs, with the proof.
   4. Change no file.

   For a long map, take first the features that share a screen, a table or a module with this Run's changes. The report names the ones it did not run. A feature that differs is a finding against the Task that touched it (find it with `git log` on the shared file). Retry that Task, or ask the user when the difference may be intended.

The final report has one line for this: tests run and their result, callers checked, features rerun and how many differ. Until the project has a `verify-<app>` skill, say in the report that check 3 did not run.

## Show proof, not diffs

The user should not have to read every line a worker wrote. In the final report, name the proof of each visible Task next to its commit. Give the path of the screenshot, recording or output, and one line on what it shows. Offer the diff only when the user asks, with one exception:

- Show the files of each `human review:` warning from `settle.sh` to the user, with what they change. Wait for their yes before anything is migrated, deployed or run against real data. A passed gate does not replace that look.

## Task titles, decision logs and reflect

With the `pstack` family, `dispatch.sh` names the fitting skills in the brief from the Task's title and tier. Title a Task that only writes documentation `docs-<title>`. For a verify Task, write in the spec which states or which number the evaluator must check, so the named skill has a target. Read the decision log of a `heavy` or `frontier` Task in your step 5 before you settle it.

`/pstack:reflect` reads this session and proposes edits to existing skills. Show the user each proposed edit and apply none without their yes.

## When a mistake comes back

A correction written into the next brief is forgotten by the next worker. The same mistake may appear a second time. Examples: a second gate failure for the same reason, the same rework request, the same wrong assumption in two reports. Then stop repeating it in briefs. Dispatch one Task that makes the mistake impossible, or that lets a machine catch it. Take the first layer that can hold it:

1. Code: change the structure so the wrong thing cannot be written (one function that owns the rule, a narrower type, a removed duplicate path).
2. Static check: a lint rule, a type, a test, or a CI check whose error message names the fix. A check costs no tokens on later Tasks.
3. Prose: one line in the project's `AGENTS.md` or `CLAUDE.md`, or in the verification skill's feature map. Use it only when layers 1 and 2 cannot hold the rule.
4. Human review: the last layer, for what the first three still miss.

With pstack the worker runs `/pstack:correct` for this Task: dispatch with `--method correct`. Name the two occurrences (Task ids) in the spec, and prove the new check fails on the old mistake. Search `worklog.py` for the mistake first. A third occurrence means the earlier fix sat in too low a layer.

The same holds for a verifier. The user or a later Task may find a defect in work that a verify Task passed. Then do not only fix the defect. Read that verify Task's report and transcript (`worker-read --dispatch <id> --source transcript`). Find the point where its judgment differed from the user's. Perhaps it did not open the feature, passed a defect it saw, or tested one case only. Write that case into the feature map as a check with the expected result. A verifier improves by such concrete cases, not by a brief that says "be thorough".

## Own subagent or a worker

A worker in another terminal costs a brief, a checklist, a wait and a settlement. Use it for every change to the product. Your own subagent does two kinds of work, when the session has a subagent tool. Otherwise do the work yourself or dispatch it.

Read-only side work. Start your own subagent when all of these hold:

- the work changes no file in the pane (no edit, no commit, no migration, no generated file),
- you need the result now to write a spec, to answer the user, or to judge a worker's result,
- the result is a short report, not a diff.

A small Task that changes no product file. The user decided that such work does not need a worker. Start your own subagent when all of these hold:

- the work is an operation, not a change to the product: data on a test server, a backup, a query, a script run, a report,
- every file it writes is under `plans/` or outside the pane, and it makes no commit of product code (the guard hook denies the rest),
- it takes less than about ten minutes and needs no running application that a worker holds,
- it is no analysis or plan (that is the planner's) and no `verify-` Task (that is the evaluator's).

Give that subagent the user's words, the exact target (host, database, path) and what must stay untouched. An operation on production, or one that deletes data without a backup step, still needs the user's words. Check its result yourself, because no gate does: run the command that proves it. Then record it: `python3 scripts/orch_state.py local-task <state> --title "<t>" --result "<what was done and how you checked it>" (--request <id> | --no-request "<reason>") [--report <path>]`. It prints the `request-close` command, and `orch_state.py report` lists the work under "Local Tasks".

Never use it for the user's analysis or plan when the roster has a planner. Typical cases:

- find where something lives across many files before you write a spec,
- read a long log or test output and return the failing lines,
- review the diff of a settled Task with a context that did not write it,
- compare two options and return a recommendation,
- check a fact in documentation or on the web,
- run `scope-check.py` and other read-only checks for several Tasks at once.

Dispatch to a worker instead when the work edits product code, tests, configuration or data, however small the edit. Do the same when it needs the gate or a commit, or takes longer than about ten minutes. Do the same when it needs a running application that a worker holds.

Rules for your own subagent:

- For side work, say in its prompt that it is read-only and name the files or the question. Do not pass the whole conversation.
- Set its model explicitly: a small model for search and log reading, a `heavy` model for a review or a design comparison.
- It never closes a Task. Only the frozen `settle.sh` closes a finished Task, and a subagent review does not replace the acceptance commands.
- Side work is not a Task: create no Dispatch or work-log entry for it. Name it in your report to the user when its result changed a decision. A small Task gets its `local-task` record.
- If it reports that a change is needed, write a spec and dispatch a Task. Do not let it make the change, and do not make it yourself.

## Loop steps in detail (numbering matches SKILL.md)

Step 1, restate, then spec. Restate the request in one sentence: which screen, which control, what changes. Show it to the user in that turn. Do not wait for an answer, because it is a correction they can make while the work runs. For a request with an image, name the exact tab and control the screenshot shows (`--screen`). Never guess a tab name from the words alone. When the image shows no screen, say why with `--no-screen "<reason>"`.

For a short request that needs several Tasks, write the outcome first ("Outcome before Tasks"). Then write a self-contained spec per Task:

- Target, Change, and Tier (the lowest that fits, `model-routing.md`).
- Original goal (the user's words), In scope, Out of scope, Constraints, and Ownership (the files it may edit).
- Protected paths: tests, fixtures, snapshots, CI config, lockfiles, and the Ownership of settled Tasks. Never the Ownership of a Task in the same wave.
- Observable acceptance: exact fast test and build commands, with the existing tests of the touched modules ("Old features still work").
- A numbered Done-when list of observable items (a file path, a command, or a UI check you can rerun). Never "implement X end-to-end".
- A domain skill when one fits, for example `/ak-frontend-development` or `/ce-test-browser`, named in `Change:`.
- The callers item for a change to code with other callers, and the performance checklist for UI, API, data and asset Tasks.
- If the user asked for no commit, `--no-commit`. The scope check then reads the working tree.

Step 2, pick terminals. When no worker of the Task's tier is idle, switch an idle Claude worker: `fresh-worker.sh --terminal <h> --model <name> [--effort <level>]`. Otherwise use the nearest idle tier and note it for the report. Do not open a terminal without the user's request, but tell them which `--open <agent>@<model>` would fit (`setup.md`, step 4).

- A terminal that joined after `on` gets the title `<agent>-<n>` with the next free number before its first brief.
- When the user names a worker by its tab title ("giao cho 2FA"), run `python3 scripts/pane-roster.py --pane "<pane path>" --self $SELF --title "<text>"`. On no match or several matches, show the user the candidates and ask. Never guess, and never search other panes.

Step 3, after the send. Glance once with `ORCA terminal read --terminal <h> --limit 40`, because an accepted send does not prove the agent began. Context-only Dispatches have no liveness, so rely on progress notes, `check --wait` and `terminal read`.

Step 5, verify yourself, because an agent can overstate what it did.

1. Run the frozen `settle.sh`, whatever the body says, and read its JSON `errors`.
2. Exit 0 still needs your eye. Check `unverifiedItems` (plain-text evidence) yourself, and check that the evidence matches the diff.
3. Read the diff: `git log --oneline -3`, `git show --stat <hash>`. It must stay inside Ownership and must not damage out-of-scope files. Test counts must be plausible. Rerun the acceptance commands when in doubt. For a no-commit Task, use `git status --short` and read the changed files.
4. Scope. Judge each file outside Ownership. A test or a note next to an owned file is normal: accept it and name it in the final report. An unrelated file is scope creep: send a follow-up Task to revert it. When the file belonged to the change, accept it and widen Ownership in the next spec.
5. Open items of the worker: `notDone`, `questions`, or a gap named in the report's prose. Read each one. Answer a question, or tell the user what is missing. Then accept the Task as partial, or dispatch the rest as a follow-up. Never settle around them, because that is how a part the user asked for disappears. When a worker finds a new way to say that work was left out, add the phrase to `scripts/report_flags.py`.
6. Skill use. An implementation or bug Task with no skill call in its body or transcript (`worker-read --dispatch <id> --source transcript`) is a verification issue. Note it and name the skill in the retry spec.

Step 6, own context. At every wave boundary and after each `check --wait` return, read your own `Context ██░░ NN%` line with `ORCA terminal read --terminal $SELF --limit 20`. A chat session cannot read itself: use the figure the harness shows you, or treat every third wave as the threshold. Above 70 %:

1. Update the state file. Write `plans/handoffs/session-handoff.md` in the pane: with `/ak-handoff "orchestrator <run_id>" --output plans/handoffs/session-handoff.md --force` for `ak`, with `/ce-handoff create "orchestrator <run_id>"` copied there for `ce`, else by hand. It holds the Run, the state file, active dispatches, open questions and the next action.
2. Queue two inputs to yourself with `ORCA terminal send --terminal $SELF --enter --text ...`. First `/compact keep: orchestrator role, run id, state file path, plans/handoffs/session-handoff.md, active dispatches and their terminals, forwarded questions`. Then `/set-orchestrator status, then continue the coordinator loop`. End the turn so the queue runs.
3. In a chat session, print those two lines and ask the user to send them in that order.

Auto-compact runs no handoff, so this pass must come first. Never do it while a `question` is unanswered. Reply first.

Step 8, final report. When every dispatch is settled, or the run is stuck, send one message. Close each request you can first (`orch_state.py request-close`). Then run `python3 scripts/orch_state.py report <state>`, give its data, and add:

- First line: done or not done.
- Per Task: model, effort, commit or `no commit`, tests, your verification and the performance result.
- The regression line ("Old features still work") and the proof per visible Task ("Show proof, not diffs").
- For each request still open or partial, what is missing.
- Every open question, asked again in full. A question the user never answered is not closed by time.
- Shape the part that waits on the user like `/pstack:ketchup`. Per call: your pick, what it changes, the evidence for it, and the risk. The user decides from the report alone, without opening a file or a Task.
- The questions forwarded to the user and the answers given.
- For each retry, the rung it used and why.
- Anything left open and the next step.

Send nothing between dispatch and this report except forwarded questions.

## State file and work log

The scripts write the state file under a lock. Read an entry's field with `orch_state.py get <state> <task> <field>`. `orch_state.py abandon` calls no Orca command. If the Orca-side dispatch still runs, release or fail it yourself.

Product decisions go to the project's auto memory. The user may remove, hide or settle a feature, screen, column or text. Then add one dated line with their words and the commit to `MEMORY.md` in the same turn. Claude Code loads it into every session of every worktree of the repository. So the next session and the workers have the decision without a search. This is an exception to the usual advice not to save what the repository records.
