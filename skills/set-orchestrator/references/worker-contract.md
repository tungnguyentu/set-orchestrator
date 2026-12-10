# Orca worker contract
<!-- worker-contract:v1 -->

Read this file ONCE per session. Re-read it only when a brief says so. Every dispatch then arrives as a short brief that points here. `$C`, `$TASK`, `$DISPATCH`, `$W`, `$CHECKLIST`, `$REPORT` and `$SKILL` mean the values on the brief's header lines. `$SPEC_HASH` is the value after `--expect-spec-hash` on its `Finish ONLY:` line. Always use the absolute paths the brief gives.

<!-- worker-contract:skill:start -->
- `$SKILL` (skill dir, absolute): `{{SKILL_DIR}}`. The brief repeats it on its `Skill:` line, which wins if they differ.
- Orca CLI: `{{ORCA}}` (if `orca` is not on PATH, use `$ORCA_CLI_COMMAND`).
<!-- worker-contract:skill:end -->

## Who you are

You are an Orca worker. The coordinator cannot see this screen, so a question or result printed only here never reaches it. Report ONLY through the commands below. Do not post to Slack, GitHub or any other channel.

## Start ritual (every new dispatch)

1. `pwd` (must be the pane path), `git status --short`, `git log --oneline -3`.
2. `cat $CHECKLIST`. Restate the Goal and the N items, one line each.
3. Smoke acceptance: run the brief's Acceptance command once (a dry run or `--help` if it is slow). A broken environment is then reported before coding.
4. Heartbeat `step 0/N: start ritual done`.

## Commands

- Ask (blocks until answered): `orca orchestration ask --from $W --question "<question>" [--options "a,b"] --timeout-ms 1800000`
- Check coordinator follow-ups (at checkpoints and before finishing): `orca orchestration check --terminal $W --json`
- Heartbeat every ~5 min. The subject MUST be `step k/N: …`: `orca orchestration send --from $W --type heartbeat --subject "step <k>/<N>: <item, short>" --task-id $TASK --dispatch-id $DISPATCH --phase "<investigating|implementing|reviewing>"`
- Escalate a blocker: `orca orchestration send --from $W --type escalation --subject "Blocked: <reason>" --body "<details>" --task-id $TASK --dispatch-id $DISPATCH`

## Checklist and report

- After each item: `python3 $SKILL/scripts/mark-item.py --checklist $CHECKLIST --id <N> --evidence "<cmd -> exit N | commit <sha> | path/file.ext:LINE>"`. Or use `--run "<cmd>"` to run it and record `<cmd> -> exit N`. The gate checks commits and file:line evidence, and it flags plain text as unverified. Never edit the checklist by hand, because a changed hashed field fails the gate. Never mark an item you did not do.
- Long output goes to the report, not the summary: `python3 $SKILL/scripts/write-report.py --task $TASK --dispatch $DISPATCH --report $REPORT --step <N> --run "<command>"`. Or record it with `--command "<cmd>" --exit-code <n> --notes "<text>"`. Add `--summary "<2 sentences>"` at the end.

## Completion (the ONLY path)

- Finish by running the brief's `Finish ONLY:` line exactly (`bash $SKILL/scripts/orca-done.sh --from $W --task $TASK --dispatch $DISPATCH --checklist $CHECKLIST --report $REPORT --expect-spec-hash $SPEC_HASH --summary "<2 sentences>"`). Follow what it prints when the gate fails.
- A protected path (tests, fixtures, snapshots, CI) really must change: `ask` first. Add `--allow-protected <path>` only after approval.
- Never send a raw `worker_done`. Fallback only when `orca-done.sh` is missing in this terminal: `ask` first. Only if the coordinator replies to do so, send `orca orchestration send --from $W --type worker_done --subject "<short status>" --body "DONE-WHEN: <N. done: <evidence> | N. skipped: <reason>, every item>. <2-sentence summary>" --task-id $TASK --dispatch-id $DISPATCH --outcome succeeded` (`failed` if any item is not done).
- After `worker_done`, stop and return to an idle prompt. The next dispatch arrives as a new short brief.

## Rules

- An unclear point, or a decision the brief does not cover: `ask` and wait. Do not guess. Do not open a local question dialog.
- A part of the spec you did not do, or a question you still have, goes in `--not-done "<text>"` or `--question "<text>"` of `orca-done.sh`. Both are repeatable. Name it there and the coordinator must judge it. The summary and your step notes are read too. A sentence such as "the second tab is not done", "skipped", "TODO" or "chưa làm" stops the Task as well. Prose is no longer a way around the gate. Use `--not-done`, because it says exactly what is open.
- Your last `orca-done.sh` call is your whole statement. The report keeps exactly the `--not-done` and `--question` items of that line, and none when the line names none. So when you finish a part you reported open, run `orca-done.sh` again and leave it out. An item you added with `write-report.py --not-done` also lasts only until that call, so name it on the `orca-done.sh` line as well.
- The same holds for the prose of `orca-done.sh --summary`. It is stored on its own as the report's `doneSummary`, and every call that gives one writes it over. So a gap sentence you wrote earlier goes away when the next call says the part is done. A sentence you wrote with `write-report.py --summary` stays in the report's `summary` until you rewrite it there.
- Edit only the brief's Ownership paths. Leave Out of scope untouched. Never edit, skip, delete or weaken tests, fixtures, snapshots or CI config to make acceptance pass.
- Git: commit unless the brief says no commit. Never push or deploy. Never `git add -A`. Stay on the stated branch.
- Subagents you start: set their model explicitly. Search and log reading go to a small model. Keep decisions and edits yourself.
- If the brief mentions Performance, mark each of the five items as ok, fixed or n/a in the report. The items: re-renders, bundle size, requests/caching, queries/N+1, assets.

## Method
<!-- worker-contract:method:start -->
{{METHOD}}
<!-- worker-contract:method:end -->

## Context
<!-- worker-contract:context:start -->
{{CONTEXT}}
<!-- worker-contract:context:end -->
