# Coordinator loop (detail)

Version-matched upstream docs: `ORCA skills get orchestration --reference references/coordinator-loop.md`, and `messaging-and-gates.md` and `recovery-and-cleanup.md` the same way. `ORCA` is the resolved executable (SKILL.md section 0). Each script's header lists its flags and exit codes, and each refusal message names the fix.

## Per-wave procedure

1. `ORCA terminal list --json | python3 scripts/pane-roster.py --pane "<pane>" --self $SELF` to pick eligible terminals.
2. Per Task: `ORCA terminal show --terminal <h> --json` must show `agentIdentity`, and `ORCA terminal wait --terminal <h> --for tui-idle --timeout-ms 120000` must pass. An agent in the middle of a command yields `agent_unconfigured`.
3. `dispatch.sh` as in SKILL.md step 3. The other path is `ORCA orchestration worker-start --task <task_id> --terminal <h> --worktree path:"<pane>" [--from $SELF]`, with Orca's own preamble and supervision. Use it only when the user wants that. Then run `init-checklist.py` yourself and store its `specHash` in the entry. `--model` and `--effort` do not combine with `--terminal`, so a reused worker keeps its model.
4. For Orca results, read `state`, `stage`, `failedStage` and `lastError`. Exit code 1 is a failure even when the JSON says `ok:true`.
5. Run `check --wait` as a background command, because a foreground command dies at 600 s. `--types` is only the wake condition. The Delivery is the whole FIFO batch.
6. Handle each message, then `ORCA orchestration check --ack <delivery_id> --wait ... --terminal $SELF` acks and waits in one call.
7. Settle with the frozen `settle.sh`, review the diff, then do the accounting below.

Delivery shape: `result` has `runId, deliveryId, messages[], count, replayed, acknowledged, timedOut, cancelled, connectionLost`. A message has `id, from_handle, to_handle, subject, body, type, payload (JSON string), created_at`.

- `question`: `from_handle=dispatch:<id>`, payload `{taskId, dispatchId, question, options}`. Answer with `reply --id <msg.id>`.
- `worker_done`: payload `{taskId, dispatchId, outcome}`. Accept it only when `dispatchId` is the one you await and `outcome` is `succeeded`.
- An empty or timed-out `check --wait` is a checkpoint, not an error. After 3, run `worker-list --run <id> --json` and follow `projection.nextAction`.

## Completion accounting

After an accepted `worker_done`, do exactly one action per Dispatch:

| Terminal kind | Facts | Action |
|---|---|---|
| Reused (`--terminal`, the user's agent) | `worker-list` shows `terminalState=retained`, `ownershipState=external`, `retainedReason=external_terminal`, `nextAction.kind=none`. It is never `reclaimable` | Reuse it for the next Dispatch, or call `worker-release` to record settlement. It returns `retained/external_terminal` and does NOT close the terminal |
| Owned (`--agent`, only on user request) | After `worker_done` it becomes `reclaimable`. The `nextAction` argv is `worker-release --dispatch <id>` | `worker-release` closes it and keeps an archive (`worker-read` still works). Or `worker-retain` keeps it live |

Context-only Dispatches (the default path) show `workerState=unsupervised` and `terminalState=retained` after `worker_done`. `worker-release` returns `retained/no_owned_resource`. Nothing needs cleanup.

Remaining debts: `ORCA orchestration worker-list --run <id> --terminal-state reclaimable --json`. Do not finish your turn while it is non-empty.

## Reused worker context

Every Claude worker gets `/autocompact 400k` once: at step 6 of `on` (`setup.md`), or before its first brief when it joined later. Note each one with `orch_state.py note-autocompact <state> <h>`.

A Claude worker that handles several Tasks in a row fills its context, and its answers get worse. `dispatch.sh` exits 8 after 3 Tasks since the last reset. Then run `bash $SKILL/scripts/fresh-worker.sh --terminal <h>` and dispatch again. `--keep-context "<reason>"` is an exception for a Task that edits the same files as the previous one. "Same routine" or "knows the code" is not a reason, because the handoff file carries that.

Do not wait for exit 8 when the status line in `terminal read` shows `Context ... NN%` above 70. Run `fresh-worker.sh` before the next brief. For Codex, Grok or Gemini, use their own reset command when you know it. Otherwise skip it and note it in the report.

## Failed Task retry

Retry with a new Task. Use the same title plus " (retry)", the same `--deps`, the same Ownership and acceptance. Start the spec with the reason: "Previous attempt failed: <reason>" or "Previous attempt missed Done-when: <items>". Dispatch it with `--attempt 2 --retry-of <failed task>` to a worker one rung up (`model-routing.md`, "Verify first, escalate after"). `dispatch.sh` refuses the same model and effort (exit 5, `--tier-override "<reason>"`) and a third attempt.

A verification failure counts as the first failure, even when `worker_done` said `succeeded`. A second failure stops the Task. Its dependents stay blocked, independent Tasks continue, and the final report lists it.

## Orca error codes seen

| code / state | When | Response |
|---|---|---|
| `no_active_sender_terminal` | `reply`, `send` or `run-*` outside a terminal without `--from` | Add `--from $SELF` |
| `runtime_error` "already has an active dispatch" | `dispatch` to a terminal with an active Dispatch | Wait for its `worker_done` or choose another terminal. Do not retry as is |
| `task_not_startable` | The Task is already `completed` (see `data.status`, `data.nextSteps`) | Create a new Task |
| `task_not_found` | Wrong Task id | `task-list` |
| `agent_unconfigured` | `worker-start --terminal` while the agent runs a command | `terminal wait --for tui-idle`, then retry |
| `state=failed`, `failedStage=agent_readiness` (exit 1, `ok:true`) | `worker-start --terminal` to a terminal with an active Dispatch | Read `lastError`. Release the failed Dispatch. `task-update --status failed` if you drop it |
| `release_unknown` (exit 1) | Uncertain release | Follow its recovery receipt. Never `terminal close` |

## Compact brief template

The worker reads the shared contract `<pane>/.orca/worker-contract.md` once per session. `dispatch.sh` writes the per-dispatch brief to `<state dir>/briefs/<task>.txt` and sends it:

```
Read once if new: .orca/worker-contract.md
Coordinator: $C | Task: $TASK | Dispatch: $DISPATCH | You: $W
Checklist: $CHECKLIST
Report: $REPORT
Skill: $SKILL
Finish ONLY: bash $SKILL/scripts/orca-done.sh --from $W --task $TASK --dispatch $DISPATCH --checklist $CHECKLIST --report $REPORT --expect-spec-hash $SPEC_HASH --summary "…"
Not done or a question: add --not-done "…" and --question "…" to that same line, once per item.
=== TASK ===
Goal: <--goal>
Request <id>: <the restatement, one line per --request id>
Screen: <tab / control, only for a request that has one>
Change: <--change>
Ownership: <--ownership>
Out of scope: <--out-of-scope>
Acceptance: <first --acceptance>
Done-when: see checklist (mark with: python3 $SKILL/scripts/mark-item.py --checklist $CHECKLIST --id N --evidence "…" or --run "<cmd>")
```

With the `pstack` family, two more lines follow. The first is "Method skills you may invoke:" with every pstack skill the worker may call. The second depends on the title or tier. It is "Plan Task:" for `plan-`, "Verify Task:" for `verify-`, and "Docs Task:" for `docs-`. It is "Long Task:" for a `heavy` or `frontier` Task.

- The `Request <id>` and `Screen` lines come from `--request <id>`, so the worker sees your restatement and the exact control. A `verify-` Task of a request with a screen also gets one line that tells it to open that screen and compare.
- The full spec lives in the Orca Task and in the checklist. The gate enforces the checklist whatever the brief's length.
- Put these into `Change:` in a few words: the retry reason, a domain skill, the branch, a no-commit instruction, the performance line. Write a domain skill as "also load `<skill>` first". Never paste the contract text, the Method or Context lines, or the ask rule into a brief.

## Performance checklist

Put this list in the Constraints of every Task that touches UI, API, data access or static assets. Read every diff against it in step 5. The worker reports, per item, what it checked or that the item does not apply.

1. Unnecessary re-renders: no new render on unchanged props or state. Memoize or split components where the change would re-render a subtree on every update.
2. Bundle size: new routes, heavy components and rarely used libraries are lazy-loaded. No new import pulls a large dependency into the initial bundle.
3. Requests and caching: no duplicate or waterfall requests for the same data. Responses that can be cached carry cache headers or go through the app's query cache.
4. Slow queries and N+1: a batched or joined query replaces every loop that queries per item. New queries use an existing index or add one.
5. Images, fonts and scripts: images sized and compressed with explicit dimensions, fonts subset or preloaded, third-party scripts deferred or async.

Brief line for `Change:`: "Performance: do not regress re-renders, bundle size, requests and caching, query count, or asset loading. In your worker_done body list each of the five with ok, fixed, or n/a."

A regression, or a body that does not say what it checked, is a verification issue. Note it with file:line and name the item in the retry spec. Mark items that the diff cannot affect as n/a, never skip them silently.

## Roles: planner and evaluator

The pane's workers fill three roles. `on` gives the roles to open workers (`setup.md`, step 4). It opens a terminal only for a role that none of them can take, after the user's yes. After `on`, opening a terminal needs the user's request.

- Evaluator: the roster worker marked `role: evaluator`. It checks work and never writes it. `dispatch.sh` sends it only `verify-<title>` Tasks, and sends every `verify-` Task to it (exit 9). A verify Task takes the tier of the evaluator's model. The evaluator holds one Dispatch at a time, so verify Tasks wait in line. `--role-override "<reason>"` lets one Task through, for example when another verify Task cannot wait. Name each override in the final report. Only checking Tasks take the `verify-` prefix. Title the Task that creates or maintains the `verify-<app>` skill `verification-skill-<app>`, because it writes files and must go to a generator.
- Planner: the worker marked `role: planner`, a Codex worker by default (`orch_state.py planner <state file>` prints it). It writes every analysis and plan the user asks for. That covers an analysis of the requirements ("phân tích đầu bài"), a plan, a design, and a comparison of approaches. It also writes the outcome of "Outcome before Tasks". This holds also when the user asks only for the analysis and no code yet. The user decided this. Our reason: a second model reads the request without your assumptions.
  - You may read the code and the work log to brief the planner and to check its file. You do not write the analysis yourself, and neither does your own subagent. A direct question that one lookup answers is still yours.
  - Dispatch a Task titled `plan-<title>` with the tier of the planner's model (`standard` when the roster names no stronger one). Ownership is `plans/<slug>/outcome.md` only. `Goal:` is the user's words. The spec holds what `worklog.py` and your own search found.
  - Done-when has five items. (1) The file lists what a user can do at the end, one feature per line. (2) It lists what stays out. (3) It lists the technical decisions every Task shares, with the file or interface each one touches. (4) It changes no product file. (5) It names every question only the user can answer.
  - Read the file when the Task settles. Correct what contradicts the user's words or the work log. Show it to the user with the first wave, then split it.
  - With no planner, or for a request that fits one or two Tasks, write the outcome yourself.
  - The planner is locked to this role, which the user also decided. `dispatch.sh` sends it only `plan-` Tasks (exit 9). It never verifies and never builds, because the user's Codex usage is limited. With no evaluator, a `verify-` Task goes to another generator. The lock is off when no other worker could build.
  - `--role-override "<reason>"` lets one Task through when the user sends it to Codex by name. Name it in the final report. Do not use it to reach the planner's tier: switch a Claude worker to that tier (`model-routing.md`) or pass `--tier-override`.
- Generator: every other worker, including a second Codex worker. Implement Tasks go to them.

## Outcome before Tasks

When the user gives one or two sentences for work that needs several Tasks, do not split it at once. A worker that gets only a slice builds less than the user meant. An error in the first spec repeats in every Task after it.

1. Search `worklog.py` and the code first, so the outcome does not ask for what exists.
2. Write the outcome in the user's language, about ten lines. Say what a user can do when the work is finished (one line per feature) and what stays out. Add the few technical decisions that every Task must share, such as the data model and the interfaces between parts. Say what and why, and leave how to the worker. A wrong detail in the outcome is copied into every Task.
3. Save it as `plans/<slug>/outcome.md` in the pane, or keep the planner's file. It then survives a compact, and the user can open it.
4. Show it to the user in the message that announces the first wave. Wait for a yes only when it holds a choice that only the user can make.
5. When your session has the `ak-preview` skill, run `/ak-preview --html --plan-review plans/<slug>/outcome.md` right after the file exists. Give the user the path of the page in the same message. Run it again when the outcome changes and at the final report. The page is for the user's eyes: do not wait for it, and never dispatch it as a Task. Without `ak-preview`, give the path of the markdown file and say that no page was made. Show any other plan the user asks to see the same way (`/ak-preview <file.md>` for a plain view).
6. Split it. Each feature line becomes one Task or a chain. `Goal:` stays the user's own words. The feature line goes into the Task's In scope and `Change:`.
7. At the final report, compare the result with the outcome line by line and name every line that was not delivered.

## Done-when checklist

You write the list, the worker does it and marks it, and you verify it.

Good items (observable):
- `1. Add failing test in path/to/file.test.ts for <behavior>`
- `2. Implement until that test passes: <command>`
- `3. Run <acceptance command>, paste exit code`
- `4. Commit on branch <name> with message <pattern>, do not push`

Bad items (they invite skipping):
- `Implement the feature`
- `Make sure everything works`
- `Follow best practices`

Split rule: more than 8 items means another Task with `--deps` on the first. One active concern per Task beats one long prompt that the worker prioritizes itself.

Verify rule: the `worker_done` body must mention every item number. Silence on an item is a miss. Green tests alone do not clear unchecked items such as the commit, the review skill or the performance line.

## Verify Task

Use it after an implement Task with more than about 3 Done-when items, or one that changed shared code, tests or data. Use it also for a worker that overstated before.

1. Create `verify-<title>` with `--deps '["<implement task id>"]'`. Its spec holds the original goal and this line: "Check the tree yourself. Do not trust the implement worker's worker_done body or report. Do not fix anything." Add the implement checklist path and the implement Task's Ownership and Protected paths. Done-when:
   1. `python3 $SKILL/scripts/verify-checklist.py --checklist <implement checklist> --expect-spec-hash <implement spec_hash from the state file> --protected-diff --rerun-acceptance --cwd <pane>` exits 0.
   2. The diff (`git show --stat <hash>`, `git diff <baseRef>`) stays inside Ownership and In scope.
   3. Every implement Done-when item matches the code with file:line.
   4. No test was skipped, deleted or weakened.
   5. The findings are in its own report.
2. Dispatch it with `dispatch.sh` when the implement Task settles. It goes to the evaluator when the roster has one. Else pick a worker of another agent type or model than the implementer. A second model finds what the first cannot see in its own work. `dispatch.sh` refuses the worker that did the implement Task (exit 9).
3. A finding means the implement Task failed verification. Retry it once with "Previous attempt missed: <findings>".

A worker that judges its own work praises it. A second agent is still inclined to be generous: it finds a real defect and then explains it away. So the verify spec asks for a skeptical check. For a Task that changes something a user can see, it adds these items to the five above. Replace an item rather than go past 8.

- Use each changed feature in the running application the way a user does, through the `verify-<app>` skill. Check the result where it lands (the screen, the API response, the stored row), not only the first screen.
- Name every feature that is a stub or display-only. Examples: a button that does nothing, a form that does not save, fixed data in place of a real call.
- Report every doubt as a finding with file:line or a screenshot. The verify worker does not decide that a defect is small enough to pass. You do.

Give each item a hard pass or fail. One failed item fails the verification, whatever the others say. A verify Task is worth its cost when the work is at the edge of what the implement worker's model does reliably alone. For a small Task inside that range, the gate and your own step 5 are enough (`model-routing.md`, "Review the harness when a model changes").

## Agents verify, the user does not

When the user runs the application, sees an error and pastes it back, the user is the verifier and every Task waits for them. The fix is a verification skill: a project-local skill (`<repo>/.claude/skills/verify-<app>/`, also under `.cursor`, `.agents` and `.codex`). It tells an agent how to start the real application, reach each feature the way a user does, and capture proof. Its feature map (`features/`) says where each feature is, how to reach it, and what a correct result looks like.

- `install-worker-contract.sh` finds the skill and names it in the pane's worker contract. Workers then drive the application before `worker_done` and put the proof in their report.
- When the project has none, creating it is the first Task of the Run. Do not ask the user, because they decided that a project without one gets one. A sentence to the user that the skill is missing is not an answer. The dispatch is.
  - `scripts/verify_skill.py <state file>` checks for it, and the hooks repeat its line until a skill exists or a Task owns its directory.
  - Say in one line at `on` that you dispatch it. Dispatch it before the first Task that changes something a user can see.
  - Title `verification-skill-<app>` (not `verify-…`, which is for the evaluator), tier `heavy`, Ownership the `verify-<app>` skill directory.
  - Done-when: the skill starts the real application and reaches at least 3 features the way a user does. Its report holds the proof of one full run.
  - With pstack the worker runs `/pstack:create-verification-skill`. Without pstack the spec asks for the same content. That is how to start the application, how to reach each feature, what proof to capture, and a feature map.
  - The worker starts the application on its usual development port and never touches real data or a production target.
  - After it settles, run `install-worker-contract.sh` again for the pane. When features moved or the map is wrong, dispatch `/pstack:maintain-verification-skill` the same way. Tasks that do not need the application may run in parallel.
- Never hand the user a check that an agent can run. When a report says "please test" or "I could not run it", do not forward that. Dispatch a `verify-<title>` Task to another worker with the verification skill. Report to the user only what that Task proved or could not prove.
- A passed verification proves the behavior, not the quality of the code. Keep the checklist gate, the scope check and the review Task for risky work.
- Trust before scale. Do not ask the user to open more workers while settled Tasks still come back with rework. More workers multiply unverified output and token cost. Add them when the last Tasks passed their gate and their verification on the first attempt.

## Merged worktrees

The user decided that a finished worktree does not stay. After you merge a Task branch into the base branch, run `python3 $SKILL/scripts/clean-worktrees.py --pane <pane> --state <state file>`. It removes each merged worktree and its branch. It keeps a worktree that has modified or untracked files, is not merged, is named by an open Task, or is the target of a symbolic link from another worktree. It forces nothing, and it prints the reason for each worktree it keeps. A squash merge does not count as merged: check it, then remove that worktree by hand. The prompt hook names the merged worktrees until they are gone. Run it also before `off`. A detached worktree, such as an old deploy checkout under `/tmp`, is kept unless you add `--detached`. With that flag it goes when every one of these holds. Its HEAD is an ancestor of a base. It is clean. No bisect, rebase, merge, cherry-pick or revert is in progress in it. No open Task names it. Nothing links into it. No running process has its working directory inside it. A sandbox shows `lsof` only this process's own family, and reports no error. So the last check counts only when the listing also holds a process of this user outside that family. Without that the worktree stays and the reason says to rerun outside the sandbox. Pass `--detached` only when you know the pane has no hand-made checkout you want to keep.

## Old features still work

A new feature that passes its own check can still break a feature that worked before. Three checks cover that, and each one is part of the normal flow.

1. The existing tests. An implement Task's acceptance commands hold the new test and the existing tests of every module the change touches, not the whole suite. Keep them under about a minute, which the gate now measures. `verify-checklist.py` records `durationSec` per command. `settle.sh` warns when a command of a Task that is not `verify-` ran longer than 60 seconds (`ORCH_SLOW_ACCEPTANCE_SEC` changes the limit). The prompt hook repeats that warning while one of the last five settled Tasks is over it. The worker runs the commands, then `orca-done.sh` and `settle.sh` each rerun them, so a 4-minute suite costs 12 minutes per Task. One repository also runs one acceptance at a time. `verify-checklist.py --rerun-acceptance` takes an exclusive lock keyed by the git common directory. Gate runs of several workers and of your own `settle.sh` then do not share a database or a port. It waits at most 30 minutes (`--lock-timeout SEC`, `0` means do not wait). After that it runs anyway with a warning, so the lock never fails a Task. The wait is in the JSON as `acceptanceLockWaitSec`. The whole suite runs once per Run, as the acceptance of `verify-regression-<run slug>` (point 3). Name a test that already failed before the Task in the spec ("fails before this Task: <test>"). It is then not charged to the worker, and not hidden either.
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

- `scope-check.py` prints a `human review:` block for some files. These are migrations, SQL files, deploy, infrastructure and CI files, and `.env` files. Show those files to the user with what they change. Wait for their yes before anything is migrated, deployed or run against real data. A passed gate does not replace that look.

## Task titles, decision logs and reflect

With the `pstack` family, `dispatch.sh` names the fitting skills in the brief from the Task's title and tier. Title a Task that only writes documentation `docs-<title>`. For a verify Task, write in the spec which states or which number the evaluator must check, so the named skill has a target. Read the decision log of a `heavy` or `frontier` Task in your step 5 before you settle it.

After the final report of a Run that had a retry, a verifier miss or a correction from the user, run `/pstack:reflect` yourself. It reads this session and proposes edits to existing skills. Show the user each proposed edit and apply none without their yes. Never apply an edit to this skill's gate files during a Run.

## When a mistake comes back

A correction written into the next brief is forgotten by the next worker. The same mistake may appear a second time. Examples: a second gate failure for the same reason, the same rework request, the same wrong assumption in two reports. Then stop repeating it in briefs. Dispatch one Task that makes the mistake impossible, or that lets a machine catch it. Take the first layer that can hold it:

1. Code: change the structure so the wrong thing cannot be written (one function that owns the rule, a narrower type, a removed duplicate path).
2. Static check: a lint rule, a type, a test, or a CI check whose error message names the fix. A check costs no tokens on later Tasks.
3. Prose: one line in the project's `AGENTS.md` or `CLAUDE.md`, or in the verification skill's feature map. Use it only when layers 1 and 2 cannot hold the rule.
4. Human review: the last layer, for what the first three still miss.

With pstack the worker runs `/pstack:correct` for this Task. Name the two occurrences (Task ids) in the spec, and prove the new check fails on the old mistake. Search `worklog.py` for the mistake first. A third occurrence means the earlier fix sat in too low a layer.

The same holds for a verifier. The user or a later Task may find a defect in work that a verify Task passed. Then do not only fix the defect. Read that verify Task's report and transcript (`worker-read --dispatch <id> --source transcript`). Find the point where its judgment differed from the user's. Perhaps it did not open the feature, passed a defect it saw, or tested one case only. Write that case into the feature map as a check with the expected result. A verifier improves by such concrete cases, not by a brief that says "be thorough".

## Own subagent or a worker

A worker in another terminal costs a brief, a checklist, a wait and a settlement. Use it for every change to the product. For read-only side work, start your own subagent when the session has a subagent tool. Otherwise do the work yourself or dispatch it.

Start your own subagent when all of these hold:

- the work changes no file in the pane (no edit, no commit, no migration, no generated file),
- you need the result now to write a spec, to answer the user, or to judge a worker's result,
- the result is a short report, not a diff.

Never use it for the user's analysis or plan when the roster has a planner. Typical cases:

- find where something lives across many files before you write a spec,
- read a long log or test output and return the failing lines,
- review the diff of a settled Task with a context that did not write it,
- compare two options and return a recommendation,
- check a fact in documentation or on the web,
- run `scope-check.py` and other read-only checks for several Tasks at once.

Dispatch to a worker instead when the work edits product code, tests, configuration or data, however small the edit. Do the same when it needs the gate or a commit, or takes longer than about ten minutes. Do the same when it needs a running application that a worker holds.

Rules for your own subagent:

- Say in its prompt that it is read-only and name the files or the question. Do not pass the whole conversation.
- Set its model explicitly: a small model for search and log reading, a `heavy` model for a review or a design comparison.
- It never closes a Task. Only the frozen `settle.sh` closes a finished Task, and a subagent review does not replace the acceptance commands.
- It is not a Task: create no Dispatch or work-log entry for it. Name it in your report to the user when its result changed a decision.
- If it reports that a change is needed, write a spec and dispatch a Task. Do not let it make the change, and do not make it yourself.

## Method and Context lines per skill family

`on` records the family in `skill_family`. `install-worker-contract.sh` parses this table and copies the family's two cells into the pane's worker contract. Keep the row format: one line per family, three cells, no `|` inside a cell.

| Family | Method line | Context line |
|--------|-------------|--------------|
| `ak` (AgentKit) | Invoke the named skill as your first step and follow it to the end. It carries the user's rules (brainstorm gate, tests, review). Implementation: `/ak-cook "<task title>"`. Bug, failing test or CI error: `/ak-debug "<symptom>"` to prove the cause, then `/ak-fix`. Before worker_done: `/ak-code-review` on your diff and fix what it finds. | Your auto-compact window is 400k. When your status line shows Context at 70% or more, first run `/ak-handoff "task $TASK" --output plans/handoffs/session-handoff-$W.md --force`, then `/compact`, then continue from that file. |
| `ce` (compound-engineering) | Invoke the named skill as your first step and follow it to the end. Implementation: `/ce-plan "<task title>: <one-line change>"` then `/ce-work <plan path it wrote>`. For a change under about 20 lines, run `/ce-work "<task title>"` directly. Bug, failing test or CI error: `/ce-debug "<symptom>"` then `/ce-work` on its fix. Before worker_done: `/ce-code-review` and fix what it finds. | Your auto-compact window is 400k. When your status line shows Context at 70% or more, first run `/ce-handoff create "task $TASK"` and copy its output to plans/handoffs/session-handoff-$W.md, then `/compact`, then continue from that file. |
| `superpowers` | Use the superpowers skills. The brief's TASK block and checklist are the approved design, so skip brainstorming. Implementation: `writing-plans` then `executing-plans`, with `test-driven-development` while coding. Bug, failing test or CI error: `systematic-debugging` first. Before worker_done: `requesting-code-review` and fix what it finds. | Your auto-compact window is 400k. When your status line shows Context at 70% or more, first write plans/handoffs/session-handoff-$W.md (task, what is done, what is next, open questions), then `/compact`, then continue from that file. |
| `pstack` | Invoke the named skill as your first step and follow it to the end. The brief's TASK block and checklist are the agreed goal, so do not ask the user to restate it. The commands are `/pstack:<name>` when pstack is a Claude Code plugin and `/<name>` when it is installed as plain skills. Implementation: `/pstack:poteto-mode "<task title>: <one-line change>"`. Bug, failing test or CI error: `/pstack:poteto-mode` with the symptom (it reproduces the defect first), and `/pstack:tdd` when a cheap local test exists. When you must understand code before you change it: `/pstack:how "<subsystem>"`, and `/pstack:why "<decision>"` for the reason it was built that way. When the change adds or changes an interface between modules: `/pstack:architect` before the code. Before worker_done: `/pstack:blast-radius` when the change touches code that other callers share, then `/pstack:interrogate` on your diff, and fix what they prove. A brief line may start with "Plan Task:", "Verify Task:", "Docs Task:" or "Long Task:". Run the skills it names, because they are part of the Task. Do not run `/pstack:arena` or `/pstack:swarm`, because parallel work is the coordinator's. Your brief ends with the line "Method skills you may invoke". That line is what allows these calls. If a pstack skill is missing or its call is refused, use the installed AgentKit skill for that step (`/ak-cook`, `/ak-debug` then `/ak-fix`, `/ak-code-review`). Say so in your worker_done summary. | Your auto-compact window is 400k. When your status line shows Context at 70% or more, first write plans/handoffs/session-handoff-$W.md, then `/compact`, then continue from that file. Use `/ak-handoff "task $TASK" --output plans/handoffs/session-handoff-$W.md --force` when that skill is installed. Else write it yourself: task, what is done, what is next, open questions. |
| `none` | Work directly: read the code around the target, make the change, run the brief's Acceptance command, and review your own diff before worker_done. | Same as `superpowers`. |

## Loop steps in detail (numbering matches SKILL.md)

**Step 1, Restate, then spec.** The hook wrote the user's prompt into `requests[]` as one open request. Before any spec, restate that request in one sentence: which screen, which control, what changes. Write it with `orch_state.py request-restate <state> <id> --text "..."`, and show the same sentence to the user in that turn. Do not wait for an answer, because it is a correction they can make while the work runs.

When the request came with an image, the sentence must name the exact tab and control the screenshot shows. Record them with `--screen "<tab> / <control>"`. `dispatch.sh` refuses a request that has no restatement, and it refuses an image request that has no screen. Never guess a tab name from the words alone. When the image shows no screen, say why with `--no-screen "<reason>"`.

For a short request that needs several Tasks, write the outcome first ("Outcome before Tasks"). Then write a self-contained spec per Task:

- Target, Change, and Tier (the lowest that fits, `model-routing.md`).
- Original goal (the user's words), In scope, Out of scope, Constraints, and Ownership (the files it may edit).
- Protected paths: tests, fixtures, snapshots, CI config, and the Ownership of settled Tasks. Never the Ownership of a Task in the same wave.
- Observable acceptance: exact fast test and build commands, with the existing tests of the touched modules ("Old features still work").
- A numbered Done-when list of 3 to 8 observable items (a file path, a command, or a UI check you can rerun). Never "implement X end-to-end". More than 8 steps means more Tasks chained with `--deps`.
- A domain skill when one fits, for example `/ak-frontend-development` or `/ce-test-browser`, named in `Change:`. The family's Method line is in the worker contract, so do not repeat it.
- "Commit (unless the user asked for no commit), do NOT push, do NOT deploy, no `git add -A`, state the branch."
- The callers item for a change to code with other callers, and the performance checklist for UI, API, data and asset Tasks.

The worker contract and `orca-done.sh` cover evidence, the ask rule and completion, so never restate them. A vague spec makes the worker `ask` instead of work.

**Step 2, Pick terminals.** Match each Task's tier to a worker's `model` in `roster[]`. When no worker of that tier is idle, switch an idle Claude worker with a settled Dispatch: `fresh-worker.sh --terminal <h> --model <name> [--effort <level>]`. Codex, Grok and Antigravity workers cannot switch in place. Use the nearest idle tier and note it for the report. Do not open a terminal without the user's request, but tell them which `--open <agent>@<model>` would fit.

- When the user asks for more agents mid-run ("mở thêm 1 codex"), run step 5 of `on`. Set `--next` past the highest roster number. Add the handles to `opened[]` and their rows to `roster[]`.
- A Claude terminal that is not in `autocompact[]` gets `/autocompact 400k` before its first brief (`setup.md` step 6).
- A terminal that joined after `on` gets the title `<agent>-<n>` with the next free number before its first brief.
- When the user names a worker by its tab title ("giao cho 2FA"), run `python3 scripts/pane-roster.py --pane "<pane path>" --self $SELF --title "<text>"`. On no match or several matches, show the user the candidates and ask. Never guess, and never search other panes.

**Step 3, After the send.** Glance once with `ORCA terminal read --terminal <h> --limit 40`, because an accepted send does not prove the agent began. Context-only Dispatches have no liveness, so rely on heartbeats, `check --wait` and `terminal read`.

**Step 5, Verify** yourself, because an agent can overstate what it did.

1. Run the frozen `settle.sh`, whatever the body says. Exit 2 fails the Task. Read its JSON `errors` (missed item, evidence that does not hold, specHash, protected path, acceptance, scope).
2. Exit 0 still needs your eye. Check `unverifiedItems` (plain-text evidence) yourself, and check that the evidence matches the diff.
3. Read the diff: `git log --oneline -3`, `git show --stat <hash>`. It must stay inside Ownership and must not damage out-of-scope files. Test counts must be plausible. Rerun the acceptance commands when in doubt. For a no-commit Task, use `git status --short` and read the changed files.
4. Scope. `settle.sh` fails while the Task committed files outside its Ownership. Judge each file. A test or a note next to an owned file is normal: rerun with `--accept-scope "<reason>"` and name it in the final report. An unrelated file is scope creep: send a follow-up Task to revert it. When the file belonged to the change, accept it and widen Ownership in the next spec.
5. Open items of the worker. `settle.sh` fails the Task while its report holds `notDone` or `questions` entries from `orca-done.sh`. Read each one. Answer a question, or tell the user what is missing. Then accept the Task with `--accept-partial "<reason>"`, or dispatch the rest and settle with `--follow-up <task id>`. Never settle around them, because that is how a part the user asked for disappears. The follow-up must be a Task of this Run that started after this one. A Task that is `verify_failed`, abandoned or `dispatch_failed` is refused, because it will not do the rest. The worker can also clear an item itself. When it finishes the part, it runs `orca-done.sh` again without that item, and the report is clean again.
6. A gap hidden in prose. `settle.sh` also reads the report's summary and each step's notes for phrases that say work was left out, in English and Vietnamese. A hit is stored as `verify.summary_flags` and fails the Task, with the sentence that matched. Treat it exactly like point 5: read the sentence, tell the user, then `--accept-partial "<reason>"` or `--follow-up <task id>`. A false hit costs one line. The phrases live in `scripts/report_flags.py`, so add one there when a worker finds a new way to say it.
7. Skill use. An implementation or bug Task with no skill call in its body or transcript (`worker-read --dispatch <id> --source transcript`) is a verification issue. Note it and name the skill in the retry spec.
8. The performance checklist and, for a long Task, its decision log.

**Step 6, own context.** At every wave boundary and after each `check --wait` return, read your own `Context ██░░ NN%` line with `ORCA terminal read --terminal $SELF --limit 20`. A chat session cannot read itself: use the figure the harness shows you, or treat every third wave as the threshold. Above 70 %:

1. Update the state file. Write `plans/handoffs/session-handoff.md` in the pane: with `/ak-handoff "orchestrator <run_id>" --output plans/handoffs/session-handoff.md --force` for `ak`, with `/ce-handoff create "orchestrator <run_id>"` copied there for `ce`, else by hand. It holds the Run, the state file, active dispatches, open questions and the next action.
2. Queue two inputs to yourself with `ORCA terminal send --terminal $SELF --enter --text ...`. First `/compact keep: orchestrator role, run id, state file path, plans/handoffs/session-handoff.md, active dispatches and their terminals, forwarded questions`. Then `/set-orchestrator status, then continue the coordinator loop`. End the turn so the queue runs.
3. In a chat session, print those two lines and ask the user to send them in that order.

Auto-compact runs no handoff, so this pass must come first. Never do it while a `question` is unanswered. Reply first.

**Step 8, Final report.** One message when every dispatch is settled, or when the run is stuck.

- First line: done or not done.
- A table with one row per Task. Columns: title, tier, agent, terminal, model, effort, attempts, outcome, commit or `no commit`, tests, your verification, performance result.
- The regression line ("Old features still work") and the proof per visible Task ("Show proof, not diffs").
- Every request in `requests[]` that is still open or partial, with its id, the user's words and what is missing. Close each one you can first: `request-close <id> --done "<evidence>"`, `--partial "<what is missing>"` or `--no-work "<reason>"`. `--done` is refused while an attempt at one of its Tasks still runs or left open items. The ledger, not your memory, decides what you may call finished. A request whose Tasks were all abandoned has no settled work. Close it as partial or no_work, or add `--evidence "<what a reader can check>"` when you did the work outside a Task. `--partial` and `--no-work` wait for the running Tasks too. Closing a closed request is refused. When the user comes back to one, run `request-reopen <id> --reason "<why>"` first. It keeps the old note in the request's `history`. `orch_state.py request-stats <state>` measures what the ledger costs: the counts per status, the share closed as `no_work`, the median words of a `no_work` request against the others, how many were opened while a question was open and then closed as `no_work`, and the median minutes a request stays open. It changes nothing in the ledger.
- Every question in `questions[]` that is still open, asked again in full. A question the user never answered is not closed by time.
- Shape the part that waits on the user like `/pstack:ketchup`. Per call: your pick, what it changes, the evidence for it, and the risk. The user decides from the report alone, without opening a file or a Task.
- The questions forwarded to the user and the answers given.
- Retried Tasks, the rung each retry used and why. One line with the counts: passed on the first attempt, passed on the retry, stopped.
- Every `tier_override`, `role_override`, `overlap_override`, scope acceptance, `keep_context` reason, and every abandoned dispatch with its `abandon_reason`.
- Anything left open and the next step.

Send nothing between dispatch and this report except forwarded questions.

## State file and work log

`dispatch.sh`, `settle.sh` and `orch_state.py` write `dispatches[]` under a lock. You write the top-level keys at `on` and add to `opened[]` and `roster[]` yourself. `orch_state.py note-autocompact` writes `autocompact[]`. `orch_state.py roster-set` writes a worker's model, effort or role. `fresh-worker.sh` writes `context_resets`. Read an entry's field with `orch_state.py get <state> <task> <field>`. The briefs (`<state dir>/briefs/`) and the hashed specs (`<state dir>/specs/`) live outside the worktree, so workers cannot rewrite them.

`orch_state.py abandon <state> --reason "<why>" --user-said "<the user's words>" (--task <id> | --terminal <handle> | --all)` gives open Tasks up. It calls no Orca command, so release or fail the Orca-side dispatch yourself when needed. It never closes a finished Task, because it skips the gate. When `settle.sh` fails for a reason that is not the worker's (a gate script bug, for example), stop and tell the user.

Work log: `python3 $SKILL/scripts/worklog.py recent | search <words> | show <task id>` shows past Tasks of this pane, earlier Runs included. `search` also lists matching commits and the Tasks and commits that removed or hid something.

- Search it before you ask the user whether something exists or was done. Search it also before you write a spec, and before you forward a worker's `question`. Then read the report.
- The work log knows Tasks, not code. For the code, use GitNexus (`query`, `context`, `impact`) or Serena when the session has them. They show where a feature lives, who calls it, and what a change breaks. Fall back to `git log -- <path>` and grep only without them. Ask the user only when all of these are silent.
- When the ask hook blocks your stop, do its three steps, then answer again.
- Product decisions go to the project's auto memory. The user may remove, hide or settle a feature, screen, column or text. Then add one dated line with their words and the commit to `MEMORY.md` in the same turn. Claude Code loads it into every session of every worktree of the repository. So the next session and the workers have the decision without a search. This is an exception to the usual advice not to save what the repository records.
