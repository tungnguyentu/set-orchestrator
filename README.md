# set-orchestrator

A [Claude Code](https://docs.claude.com/en/docs/claude-code) skill that turns the current Claude session into the standing orchestrator for the agents open in the same [Orca](https://www.onorca.dev) pane. After `on`, the session stops writing code itself. It splits your requests into self-contained tasks, dispatches them to idle agents in that pane through `orca orchestration`, waits for `worker_done`, verifies the result, and reports.

Workers can be any TUI agent that Orca recognizes in the pane: Claude Code, Codex, Grok, Antigravity (`agy`), Pi (`pi`), OpenCode (`opencode`), and others.

## Requirements

- Claude Code 2.1 or newer, running inside an Orca terminal tab or an Orca chat tab. A terminal identifies itself by `ORCA_TERMINAL_HANDLE`; a chat tab by `ORCA_AGENT_SESSION_ID`, which Orca injects into the chat's shell (its mailbox address is `orca_session_id:<id>`). Workers are always terminal tabs.
- Orca 1.4.227 or newer, with the `orca` CLI on `PATH`. The skill uses `orca orchestration`, `orca terminal` and `orca status`.
- Python 3 and bash for the helper scripts.
- Optional: the agent CLIs you want the orchestrator to open for you (`claude`, `grok`, `codex`, `agy`, `pi`, `opencode`).
- Optional: one workflow skill family for the workers: AgentKit (`ak-*` skills) or [pstack](https://github.com/backnotprop/pstack). See `--skills` below. Without one, workers work directly.
- Optional: a `cc-launch` wrapper at `~/.local/bin/cc-launch`. When present, Claude workers opened with `--open` use it. When absent, they start with plain `claude`.

## Install

The repository is a Claude Code plugin and its own marketplace. Install it as a plugin (Claude Code 2.1.275 or later):

```text
/plugin install set-orchestrator --marketplace tungnguyentu/set-orchestrator
```

Or in two steps, from a session or from your shell with `claude plugin ...`:

```text
/plugin marketplace add tungnguyentu/set-orchestrator
/plugin install set-orchestrator@set-orchestrator
```

The skill is then available as `/set-orchestrator` (full name `/set-orchestrator:set-orchestrator`). To update later, run `/plugin update set-orchestrator@set-orchestrator`; a new version is published whenever `version` in `.claude-plugin/plugin.json` changes.

Without the plugin system, clone the repository into your skills directory. Claude Code loads a plugin directory placed under `~/.claude/skills` in every session. If you use `CLAUDE_CONFIG_DIR`, clone into `$CLAUDE_CONFIG_DIR/skills` instead.

```bash
git clone https://github.com/tungnguyentu/set-orchestrator.git ~/.claude/skills/set-orchestrator
```

To update a clone, run `git -C ~/.claude/skills/set-orchestrator pull`.

## Usage

Open the agents you want as workers in the same Orca pane as the Claude session, or let the skill open them. Then, in that Claude session:

```text
/set-orchestrator on ["<objective>"] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak|pstack|none]
/set-orchestrator status
/set-orchestrator off
```

The objective is optional. A bare `/set-orchestrator on` works: the Run is named `orchestrate <pane path>` and you give the goal in your next message. When you pass one, `<objective>` is one sentence that says what this orchestration run is for. It is stored on the Orca Run and in the state file, and it is the frame for every task the orchestrator writes. Keep it specific: the goal, not the tasks. Examples:

```text
/set-orchestrator on
/set-orchestrator on "Ship the v4 redesign of the mail list: parity with the old list, then export to CSV"
/set-orchestrator on "Fix every failing test in the CI run for PR #412 without changing public APIs"
/set-orchestrator on "Add TOTP two-factor login: enrollment, verification, recovery codes" --open claude:2,grok
/set-orchestrator on "Migrate the billing service from Express to Fastify" --open codex,agy --skills ak
/set-orchestrator on "Fix every bug listed in plans/bugs.md" --open claude:3
```

After `on`, you talk to the orchestrator in plain language and it dispatches:

```text
Implement the enrollment screen first, then the verification endpoint; the recovery codes can wait.
Give claude-2 the API and claude-1 the UI.
Open one more codex and have it run the e2e tests.
```

A list becomes one task per item, dispatched in parallel to the idle workers (items that depend on each other wait for their predecessor). For example, after `/set-orchestrator on "Make the web app fast" --open claude:3`:

```text
1) Find and remove unnecessary re-renders.
2) Cut the bundle size with lazy loading.
3) Optimize requests and caching.
4) Find slow queries and N+1 problems.
5) Optimize images, fonts and scripts.
```

Each line turns into a spec with its own target files, acceptance commands and skill (for example `/ak-frontend-development` for items 1, 2 and 5, `/ak-databases` for item 4); the orchestrator verifies each commit and sends one final report.

Say `/set-orchestrator status` to see the Run, the workers, the active dispatches and who owes a decision. Say `/set-orchestrator off` to drop the role.

You can also start it in words, in English or your own language: "set this session as orchestrator", "orchestrate the agents in this pane", "open two more claude and one grok".

### `--open`

Opens agent terminals in the same pane, one per entry, each started in a non-prompting permission mode. Agents: `claude`, `grok`, `codex`, `agy` (Antigravity), `pi` ([Pi](https://pi.dev/)), `opencode` ([OpenCode](https://opencode.ai/)). OpenCode starts with `--auto`; its model is written `opencode@<provider>/<model>` (list them with `opencode models`) and it has no effort. It loads skills from `~/.config/opencode/skills`, not from a Claude Code plugin, so copy the plugin's skills there first. If `opencode` is not on `PATH`, the script uses `~/.opencode/bin/opencode`, or the command in `ORCH_OPENCODE_CMD`. Pi has no permission prompts, so it gets no flag; `pi@sonnet/high` starts `pi --model sonnet --thinking high`. A model id with a slash (`provider/id`) cannot be written in `--open`; use the short pattern. If `pi` fails because the default `node` is older than 22.19, set `ORCH_PI_CMD`, for example `ORCH_PI_CMD="/opt/homebrew/bin/node /opt/homebrew/bin/pi"`. Pi loads skills from its own folders (`~/.pi/agent/skills`, `~/.agents/skills`), not from `~/.claude/skills`. `claude:2` opens two. Each new tab is named `<agent>-<n>`. Claude workers start with `cc-launch --permission-mode auto` when that wrapper exists, otherwise `claude --permission-mode auto`, and inherit the orchestrator's `CLAUDE_CONFIG_DIR`.

Add `@<model>` and optionally `/<effort>` to pick what each worker runs on:

```text
/set-orchestrator on "Migrate the billing service" --open claude:2@sonnet,claude@opus/high,codex
```

Without `@<model>` the agent starts on its own default.

### Agents verify, the user does not

If you run the application yourself and paste each error back, you are the verifier and the workers wait for you. A project-local verification skill (`.claude/skills/verify-<app>/`, with a feature map in `features/`) tells an agent how to start the real application, reach a feature the way a user does, and capture proof. `install-worker-contract.sh` finds that skill and names it in the worker contract, so workers test their own change before `worker_done`. When the project has none, the orchestrator creates it as the first Task of the Run, without asking (with pstack: `/pstack:create-verification-skill`). The orchestrator does not forward "please test" to you: it sends a `verify-<title>` Task to another worker. It also does not ask for more workers while the current ones still need rework. Detail: `references/coordinator-loop.md`, section "Agents verify, the user does not".

### Proof instead of diffs, and mistakes that come back

The final report names the proof each visible Task produced (screenshot, recording or output), so you review the result and not every line. `scope-check.py` adds a `human review:` block for the files where a person stays in the loop: migrations, SQL, deploy, infrastructure, CI and `.env` files. When the same worker mistake appears a second time, the orchestrator stops repeating the correction in briefs and dispatches a Task that encodes it in the highest layer that can hold it: the code structure first, then a lint rule, a type, a test or a CI check, then one line in `AGENTS.md`, and human review last. Detail: `references/coordinator-loop.md`, sections "Final report" and "When a mistake comes back".

### Outcome first, a skeptical verifier, and a harness that is reviewed

These rules follow Anthropic's article [Harness design for long-running application development](https://www.anthropic.com/research/harness-design-long-running-apps).

- When you give one or two sentences for work that needs several Tasks, the orchestrator first writes the outcome in about ten lines (what a user can do at the end, what stays out, the technical decisions every Task shares) saves it as `plans/<slug>/outcome.md`, and shows it with the first wave; when the `ak-preview` skill is installed it also opens the plan as an HTML page (`/ak-preview --html --plan-review <file>`). It does not wait for a yes unless the outcome holds a choice only you can make. The final report compares the result with that outcome line by line.
- Roles. With three or more workers, `on` marks one as the evaluator (`orch_state.py roster-set <state> <handle> --role evaluator`): it takes only `verify-<title>` Tasks and never writes product code, which `dispatch.sh` enforces (exit 9, `--role-override "<reason>"`). When a Codex worker is open and is not the evaluator, it writes the outcome as a `plan-<title>` Task (this rule is the maintainer's, not the article's); otherwise the orchestrator writes it. That Codex worker is locked to the planner role: `dispatch.sh` refuses every Task that is not `plan-<title>` for it (exit 9). By default the evaluator is a Claude worker of its own, so a pane needs two Claude workers, and `on` opens a Claude worker for a missing evaluator. A `verify-` Task never goes to the worker that did the Task it checks (exit 9). The other workers build, a second Codex worker included. Each role has a default agent type (planner Codex, evaluator Claude, generator Claude) that the user changes with `roles.py role-set <role> <agent>`; the choice is kept per machine. `on` fills the three roles from the workers that are open and opens a terminal only for a role nobody can take, after one yes; it asks once per machine how to start each agent type (for example `cc2` or `codex --yolo`) and keeps the answer in `~/.config/set-orchestrator/launch.json` (`scripts/roles.py`). With the pstack skill family, `dispatch.sh` names the skills that fit the Task in its brief: `plan-` Tasks get `in-your-own-words`, `sharpen` and `figure-it-out`; `verify-` Tasks get `statechart` and `benchmark-checklist`; `docs-` Tasks get `technical-writing` and `unslop`. Every other Task gets the seven build skills, and `--method none` names none. After a Run with a retry the orchestrator runs `reflect` and shows the proposed skill edits to the user. When the project has no `verify-<app>` skill, the hooks tell the orchestrator on every prompt to dispatch the Task that creates it (`scripts/verify_skill.py`), so it does not only report that the skill is missing.
- Every Task that changed code is verified before its request is reported done. `settle.sh` records `changes_code` for a Task that changed a file outside `plans/` and `.orca/` that is not a `.md` file, and prints the command that dispatches `verify-<title>` with `--deps` on it. When that verify Task passes, `settle.sh` writes `verified_by` into the Task. `orch_state.py request-close --done` refuses a request while one of its Tasks changed code and has no `verified_by`. Only the user's words lift this: `orch_state.py verify-waive <state> <task> --user-said "<words>"`. `orch_state.py report` lists who verified each Task, and `request-stats` counts the verify work.
- A `verify-<title>` Task for something a user can see uses the feature in the running application, names every stub, and reports every doubt as a finding. One failed item fails the verification. When a defect passes a verify Task, the orchestrator writes that case into the verification skill's feature map.
- Old features still work, and the gate does not fight itself. One repository runs one acceptance at a time. `verify-checklist.py --rerun-acceptance` takes an exclusive lock per repository before the commands and holds it until they end. The worker's `orca-done.sh` and the orchestrator's `settle.sh` then never overlap on one database or one port. The lock is keyed by the git common directory, so every worktree of a repository shares it. Waiting is bounded (`--lock-timeout SEC`, 30 minutes by default, `0` means do not wait). A timeout never fails a Task: the run goes ahead and adds a warning, and the JSON records `acceptanceLockWaitSec`.
- An acceptance that is slow is reported, not guessed at. `verify-checklist.py` records `durationSec` per command. `settle.sh` stores it and warns when a command of a Task that is not `verify-` ran longer than 60 seconds (`ORCH_SLOW_ACCEPTANCE_SEC` changes the limit). The prompt hook repeats that line (`orch_state.py slow-acceptance <state>`) while one of the last five settled Tasks is over it. The line names the Task, the command and the duration.
- Old features still work. An implement Task's acceptance holds only fast tests (the new test and the tests of the touched modules), because it runs three times per Task. A change to shared code carries a Done-when item for its callers (`/pstack:blast-radius` with pstack). Every Run ends with one `verify-regression-<run>` Task that runs the whole test suite once and, when the Run changed something a user can see, uses every other feature in the feature map. Detail: `references/coordinator-loop.md`, section "Old features still work".
- Merged worktrees are removed. `scripts/clean-worktrees.py --pane <pane> --state <state file>` removes each worktree whose branch is merged into the base branch, with its branch. It keeps a worktree that is dirty, unmerged, named by an open Task, or the target of a symbolic link from another worktree. The prompt hook names the merged worktrees until they are gone. A detached worktree, such as an old deploy checkout, is kept unless you pass `--detached`. With that flag it is removed when every one of these holds. Its HEAD is an ancestor of a base. It is clean. No bisect, rebase, merge, cherry-pick or revert is in progress in it. No open Task names it. Nothing links into it. No running process works inside it. The last check needs a process listing it can trust. A sandbox hands `lsof` only the caller's own family, and reports no error. So the listing counts only when it also holds a process of this user outside that family. Without that proof the worktree stays and the reason says to rerun outside the sandbox. The `--brief` line never counts detached worktrees.
- Each part of the harness holds an assumption about what a model cannot do alone. When a worker model changes, the orchestrator checks each part against the recorded numbers and proposes to remove one part at a time. Detail: `references/model-routing.md`, section "Review the harness when a model changes".

### Own subagent or a worker

Every change to the product goes to a worker in another terminal, through the checklist gate. Read-only side work (a search across many files, a long log, a review of a settled diff, a comparison of two options) can go to the orchestrator's own subagent instead: it is faster and needs no brief, no checklist and no settlement. A small Task that changes no product file (an operation on a test server, a backup, a report under `plans/`) can go to a subagent too. The orchestrator checks the result itself and records it with `orch_state.py local-task`, and the final report lists it under "Local Tasks". A subagent never edits product files and never closes a worker's task. The cases and the rules are in `references/coordinator-loop.md`, section "Own subagent or a worker".

### Model routing

The orchestrator keeps the cost of a finished task low, not the price of a token. `dispatch.sh` does not route by model: any idle worker whose role fits takes the task. The checklist gate decides whether it passed. Work is split across several workers only when it is large, the parts are independent, and each part has its own check.

- The state entry records the worker's `model` and `effort` from the state file's `roster[]`. A worker with no model there gets an entry without one.
- One retry only. The retry is a new Task with `--attempt 2 --retry-of <failed task>` and the failed Task's Ownership and deps. Any worker may take it. A third attempt exits 2.
- A flag that version 1.0.58 or 1.0.59 removed exits 2 with one sentence that says to drop it. Version 1.0.59 removed `--allow-overlap` from `dispatch.sh`, and `--accept-scope` and `--rename-back` from `settle.sh`.

The final report lists model, effort, any override reason and attempts per task, and one line `First-attempt passes: N/M`. Details: `skills/set-orchestrator/references/model-routing.md`.

### Fresh context and one open dispatch per terminal

Workers get worse as their context fills, and a Task is cheap next to a worker that has taken dozens of them on one context (many auto-compacts, briefs arriving at 150k to 265k tokens). Both rules are enforced by `dispatch.sh`, not left to the model's memory:

- One open dispatch per terminal. While a terminal has another Task in status `dispatched` or `active`, `dispatch.sh` exits 7 and creates nothing; it lists the open Tasks. Settle each with `settle.sh`. There is no override flag. A Task you gave up is marked with `python3 skills/set-orchestrator/scripts/orch_state.py abandon <state file> --reason "<why>" --user-said "<your words>" (--task <id> | --terminal <handle> | --all)` (status `abandoned`; only entries that are `dispatched` or `active` change; no Orca call). `abandon` skips the gate, so it exits 2 without `--user-said` and is never the way to close finished work.
- A fresh context after 6 Tasks. A Claude worker that already took 6 Tasks since its last reset is refused with exit 8, and no flag lifts that cap. Run `bash skills/set-orchestrator/scripts/fresh-worker.sh --terminal <handle>`: the worker writes `plans/handoffs/session-handoff-<handle>.md`, the script checks that the file is new, sends `/clear` and records the reset in the state file (`context_resets`). It never clears without that file (exit 5). Codex, Grok and Antigravity workers are not checked. Every fresh context costs one handoff, so group related work into one Task rather than many small ones.
- Your own uncommitted work does not fail the gate. Protected files that were already modified or untracked when a Task was dispatched are recorded in the checklist (`protectedBaseline`, part of the specHash) and are skipped while their content is unchanged.
- `fresh-worker.sh --model <name> [--effort <level>]` also switches the worker's model after the `/clear` and updates its `roster[]` entry.
- Parallel Tasks belong on disjoint paths. When a new Task's Ownership meets the Ownership or Protected paths of an open Task, `dispatch.sh` prints a warning that names the other Task and records it in the entry as `overlap`. The Task is still dispatched. Chain the Tasks with `--deps` when the order matters.
- Scope. `settle.sh` runs `scope-check.py` and warns about the files a Task committed outside its Ownership. For a `--no-commit` Task it reads the uncommitted files of the working tree as well. The warning does not fail the Task. The files are stored as `verify.scope_outside`. The orchestrator judges each file and sends a follow-up Task to revert the ones that do not belong.
- Two checks of `settle.sh` stop a Task until a flag says the orchestrator judged them: protected paths (`--allow-protected <path>`) and the worker's open items (`--accept-partial "<reason>"` or `--follow-up <task id>`). Python byte-code caches (a `__pycache__` directory, a `*.pyc` file) never count as a protected-path change.
- Done-when lists hold 3 to 8 items. `dispatch.sh` exits 2 otherwise.

### The request ledger: what you asked for, and what it still owes you

Three things used to fall out of a long run. The spec did not repeat the detail your screenshot showed. A worker wrote "I did not do part two" in its report and the orchestrator settled anyway. A question to you got no answer and the work was reported as done. Each of those is now code with tests, not a rule in prose.

- Every prompt you send becomes one open request in the state file (`requests[]`, written by the ask hook). The hook prints the open ones before each of your prompts, and the `SessionStart` hook prints them again after a compaction.
- Before a request is dispatched, the orchestrator must restate it in one sentence with `orch_state.py request-restate`: which screen, which control, what changes. It shows you that sentence in the same turn, so a wrong reading costs one line and not a Task. When your prompt carried an image, the restatement also needs `--screen "<tab> / <control>"`. `dispatch.sh` refuses a request without a restatement, and an image request without a screen.
- Every dispatch names the requests it serves (`--request r1,r2`) or says why it serves none (`--no-request "<reason>"`). The worker's brief then carries that restatement as `Request <id>:`, and the screen as `Screen:`. A `verify-` Task of a request with a screen is told to open that screen and compare.
- A request is closed only with `request-close --done "<evidence>"`, `--partial "<what is missing>"` or `--no-work "<reason>"`. `--done` is refused while an attempt at one of its Tasks still runs or left open items. So "done" cannot be a figure of speech. With no settled Task it needs `--evidence "<what a reader can check>"`. Closing a closed request is refused. `request-reopen <id> --reason "<why>"` opens it again and keeps the old note in its `history`. Open and partial requests go into the final report.
- A worker that did not do part of the spec, or still has a question, says so with `orca-done.sh --not-done "<text>"` or `--question "<text>"`. That goes into its report. `settle.sh` then fails the Task until the orchestrator judges each item. It reruns with `--accept-partial "<reason>"` or `--follow-up <task id>`, and the follow-up must be a later Task of the Run that can still deliver. Both are recorded and reported. The worker's last `orca-done.sh` call states every item it still leaves open. So the worker clears an item by finishing the part and running that line again without it.
- Every question the orchestrator asks you is recorded as open (`questions[]`) and closed only with `question-close --answer` or `--withdrawn`. An unanswered question is repeated at the end of the next report.
- A gap hidden in prose is a warning. `settle.sh` reads the report's summary, its `doneSummary` and each step's notes for phrases that say work was left out. They are listed in English and Vietnamese ("not done", "skipped", "TODO", "chưa làm", "bỏ qua" and others). A hit is a warning with the sentence that matched, stored as `verify.summary_flags`. It does not fail the Task and does not keep the request open. Only a `--not-done` item or a question does that. A negation directly in front of the phrase does not hit ("nothing was skipped", "no TODO left", "không bỏ qua"). A test count does not either ("41 passed, 2 skipped", "skipped: 0"). A number that names an item of the work still hits, so "Step 3 skipped" is a gap. The phrase list lives in `scripts/report_flags.py` alone, so it can grow.
- `doneSummary` is the worker's last statement. `orca-done.sh --summary` writes it, and every call that gives one writes it over, so a gap the worker has since closed is no longer warned about. A sentence written with `write-report.py --summary` stays in `summary` until the worker rewrites it there. A report that exists but cannot be read as an object warns that the prose was not scanned. A read that dies outright fails the Task.
- The ask hook fills the ledger. Without it, and in Pi, the orchestrator adds each request itself with `orch_state.py request-add <state> --text "<your words>" [--image]`, because `dispatch.sh` still asks which request a Task serves. The refusal message says so.
- What the ledger costs is measured, not guessed. `orch_state.py request-stats <state>` prints the counts per status and the share closed as `no_work`. It also prints the median word count of `no_work` requests against the others. It then prints how many requests were opened while a question was open and then closed as `no_work`, and the median minutes a request stays open. It reads the ledger and changes nothing in it.

### Optional hook: keep the role after `/compact`

After `/compact` or a resumed session the model can forget it is the orchestrator. `skills/set-orchestrator/scripts/orchestrator-resume-hook.sh` is a Claude Code `SessionStart` hook (matcher `compact|resume|clear`) that, while the Run's state file exists, prints a short reminder: you are the orchestrator for Run X in pane Y, the state file path, how many dispatches are unsettled, do not edit code, run `/set-orchestrator status`. With no state file (after `off`), no handle, or any error it prints nothing and exits 0. It is not installed automatically: merge the `hooks` object of `skills/set-orchestrator/references/orchestrator-hook.example.json` into the orchestrator session's `settings.json` and replace `<SKILL_DIR>`.

### Pi as the orchestrator

A [Pi](https://pi.dev/) session in an Orca terminal can be the orchestrator too. Run `bash skills/set-orchestrator/scripts/install-pi.sh` once. It links the skill into Pi's skill folder (`~/.pi/agent/skills/set-orchestrator`) and installs a small Pi extension, because Pi does not run Claude Code hooks. The extension keeps the orchestrator role in the system prompt while a Run is open, so the role survives Pi's automatic compaction, and it looks up the work log for each prompt you send. In Pi the commands are `/skill:set-orchestrator on`, `status` and `off`. Differences from Claude Code: no check before a question reaches you, and the wait for workers runs as a normal blocking command. `install-pi.sh --uninstall` removes both. Detail: `references/setup.md`, section "Pi as the orchestrator".

### Codex as the orchestrator

A Codex session in an Orca terminal can be the orchestrator too. Run `bash skills/set-orchestrator/scripts/install-codex.sh` once. It links the skill into Codex's skill folder (`~/.codex/skills/set-orchestrator`) and adds four entries to `~/.codex/hooks.json`. Each entry runs one of the Claude Code hook scripts with `ORCH_HOST=codex`.

| Event | Script | What it does in Codex |
| --- | --- | --- |
| `SessionStart` (`compact\|resume`) | `orchestrator-resume-hook.sh` | Prints the role reminder, so the role survives Codex's compaction. |
| `UserPromptSubmit` | `orchestrator-ask-hook.sh` | Records the request, saves your words and looks up the work log. |
| `Stop` | `orchestrator-ask-hook.sh` | Looks up the work log before a question reaches you. Blocks the end of a turn once while a Dispatch is open. |
| `PreToolUse` (`Bash\|apply_patch`) | `orchestrator-guard-hook.sh` | Denies a patch or a shell write of product code inside the pane. |

Each entry goes after the entries already there, because Codex keeps its trust of a hook by the hook's position. The first change saves a copy as `hooks.json.bak-set-orchestrator`. Codex skips a new hook until you trust it: run `/hooks` in a Codex session once. In Codex the commands are `$set-orchestrator on`, `status` and `off`.

Differences from Claude Code. Codex has no background command, so the wait for workers runs as a normal blocking command and the guard allows it. The hooks read the tool calls of a turn from Codex's session file, and Codex does not promise to keep that format. When a later Codex changes it, the check that an answer with numbers looked something up stops, and the lookup before a question runs even after the turn read the work log. `/clear` does not carry the session binding over, so run `$set-orchestrator status` after it. `install-codex.sh --uninstall` removes the link and the entries.

### Optional hook: search before the orchestrator asks you

A rule that says "search the work log before you ask the user" is forgotten between compactions. `skills/set-orchestrator/scripts/orchestrator-ask-hook.sh` runs the search itself. It is one script for two Claude Code hook events, and it acts only in the orchestrator session while the Run's state file exists. In a worker or any other session it prints nothing.

The same hooks keep the user's own words. A compaction summary paraphrases what the user said, and a paraphrase can drop a "do not". On every `UserPromptSubmit` the ask hook appends the prompt to `<state dir>/user-said/<state file name>l` (the last 200 are kept; prompts that start with `/` or `<` are left out). After a compaction or a resume, the `SessionStart` hook prints the last 10 back word for word, each cut at 400 characters. `skills/set-orchestrator/scripts/orchestrator-precompact-hook.sh` is a `PreCompact` hook: Claude Code takes the text it prints as instructions for the summary, and the text asks the summary to keep the user's decisions in their own words, the open questions, the answers already given and the Tasks that are not settled. An answer given through a question dialog is not a prompt and is not saved.

- `UserPromptSubmit`: searches the pane's Tasks and commits with the words of your prompt and adds the hits to the context. The hits include the Tasks and commits that removed or hid something. Prompts of fewer than 3 words and slash commands are skipped. The same event records your prompt as an open request and prints the open requests and questions (see "The request ledger").
- `Stop`: every question it finds in the orchestrator's message is recorded as an open question of the ledger, once per text. When the message asks you a question, the hook also searches with the text of that question and blocks the stop once. The message you see in the tab is one line that names a file. The hits and the steps are in that file, which the orchestrator reads. It withdraws the question when an entry answers it. Else it confirms that the feature still exists where a user can reach it, asks again, and says what it checked. A question costs at most one more turn. A question asked after the orchestrator ran `worklog.py` in the same turn is not blocked.

The search matches words, not meaning. It finds an earlier Task or commit only when it shares words with the question, and some hits are unrelated. The same example file holds the two entries. You can install the `SessionStart` entry alone.

The same `Stop` entry blocks an end of turn once while a Dispatch is open and no background `check --wait` runs, and its reason holds the wait command. It also blocks an answer once when the message states facts (a number, a code span) and the turn read nothing but the ledger: the orchestrator must look each fact up in the code, the file or the database, then say what it confirmed and what it corrects. `skills/set-orchestrator/scripts/orchestrator-guard-hook.sh` is a `PreToolUse` hook from the same example file: it denies an orchestrator's edit of a file inside the pane outside `plans/` and `.orca/` (unless `orch_state.py allow-edit` recorded your words), and a `check --wait` that is not a background command. A Bash command that writes such a file is denied too: a redirection, `tee`, `sed -i`, `perl -i`, `cp`, `mv`, `git apply` and `patch`. A write made by a script, or to a path that holds a variable, is not seen. The guard hook and this `Stop` check act only in the Claude session that last ran `on.sh`, `dispatch.sh` or `settle.sh`, so a stale state file of an earlier Run in the same terminal changes nothing. Compaction and a resume keep that session. After `/clear`, the `SessionEnd` entry of the same example file carries the binding over to the new session.

### `--skills`: which workflow skills the workers use

Every task brief tells the worker which skill to run first, so the worker follows a real workflow (plan, test, review) instead of editing files straight away. The skill family is detected from the orchestrator's config dir and can be forced with `--skills`:

| Family | Detected when | Implementation | Bug | Review before done | Install |
|--------|---------------|----------------|-----|--------------------|---------|
| `pstack` | plugin `pstack` is cached, or `skills/poteto-mode` exists | `/pstack:poteto-mode`; `/pstack:how` and `/pstack:why` to understand code first, `/pstack:architect` for a new interface between modules | `/pstack:poteto-mode` with the symptom, `/pstack:tdd` | `/pstack:blast-radius` for shared code, then `/pstack:interrogate`; falls back to the `ak` skills when a pstack skill cannot run | `/plugin marketplace add cursor/plugins` then `/plugin install pstack@cursor-plugins`, or `npx skills add backnotprop/pstack` |
| `ak` | `skills/ak-cook` exists | `/ak-cook` | `/ak-debug` then `/ak-fix` | `/ak-code-review` | AgentKit (`ak-*` skills) |
| `none` | nothing above | work directly, run the acceptance commands | same | review own diff | nothing |

Detection order is `pstack`, then `ak`. pstack skills cannot be called by a model on its own (`disable-model-invocation`), so with the `pstack` family the brief ends with a line that names the commands. Claude Code allows the call when the message holds the command. Each name costs the worker context, so the line holds only the skills of the Task's kind, in one spelling: seven for a build Task, three to five for a `plan-`, `verify-` or `docs-` Task. `dispatch.sh --method "<a,b>"` sets the list for one Task, and `--method none` names none and says `Method: work directly`. To let Claude pick pstack skills by itself in ordinary sessions too, run `bash skills/set-orchestrator/scripts/pstack-allow-model.sh`: it removes that flag from the installed plugin's skill files. A plugin update restores the flag, so run it again after an update. Workers that run from another config dir or another machine may have a different set installed; a worker that lacks the named skill says so in its `worker_done` report and works without it, and the orchestrator tells you so you can rerun `on` with `--skills`.

### What `on` does

Most of it is one script, `skills/set-orchestrator/scripts/on.sh`, so the steps cannot be skipped by hand. It prints one JSON object with the self handle, the pane, the Run, the roster, the role plan and the skill family. The same object carries the state file path, the worker contract result, the missing hooks, and a `next` list of what still needs the model or you. It is idempotent: a second run keeps the dispatches, the request ledger, the opened terminals and each worker's model and role, and reports `resumed: true`. A resume also trusts the state file over a thin answer from Orca. A `run-current` that names no Run keeps the stored one instead of creating a second. A listing with no worker keeps the stored roster. The skill family stays unless `--skills` says otherwise. Each of those adds a `next` step. On a fresh start with no Run at all it exits 2 and writes nothing. `--dry-run` writes nothing.

1. Confirms Orca is up and finds this session's own terminal handle and pane (`on.sh`).
2. Binds or creates an Orca orchestration Run with your objective (`on.sh`).
3. Lists the eligible workers, plans the three roles, picks the skill family, writes the state file and installs the worker contract (`on.sh`).
4. With `--open`, or for a role nobody can take, creates the requested terminals in the same pane after one yes. Claude starts with `--permission-mode auto`, Grok with `--permission-mode bypassPermissions`, Codex with `--dangerously-bypass-approvals-and-sandbox`, Antigravity with `--dangerously-skip-permissions`, and Pi with no flag.
5. Sets a 400k auto-compact window on every Claude worker and on itself.
6. Renames the tabs: the orchestrator becomes `orchestrator`, workers become `<agent>-<n>`. While a worker is busy, its tab shows the task title.

From then on, every implementation request goes through the dispatch loop: write a spec, dispatch to an idle worker with a short brief, wait for `worker_done`, verify the commit or diff, retry a failed task once, and send one final report. Every task that touches UI, API, data access or assets carries a five-item performance checklist (re-renders, bundle size and lazy loading, requests and caching, slow queries and N+1, images, fonts and scripts); the orchestrator reads each diff against it and reports the result per task. Questions from workers are forwarded to you one at a time.

`off` asks what to do with the terminals it opened, deletes the state file, and removes the role. It never resets the Orca Run.

## Files

| Path | Purpose |
|------|---------|
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Plugin manifest and the one-entry marketplace that points at this repository. |
| `skills/set-orchestrator/SKILL.md` | The skill itself, kept short: role rules, the subcommand table, the dispatch loop outline and a pointer to each reference. |
| `skills/set-orchestrator/references/setup.md` | The full `on`, `status` and `off` procedures. |
| `skills/set-orchestrator/references/fallbacks-and-pitfalls.md` | What to do when a worker never sends `worker_done`, and Orca pitfalls. |
| `skills/set-orchestrator/references/model-routing.md` | What the state file records about a worker's model, how to change a worker's model, when to split work, and what to measure. |
| `skills/set-orchestrator/references/coordinator-loop.md` | What a script cannot say: the roles, the outcome, how to write a spec and a verify Task, the regression checks, how to judge a settled Task, and the final report. |
| `skills/set-orchestrator/references/skill-families.md` | The Method and Context lines per skill family, as data that `install-worker-contract.sh` parses. |
| `skills/set-orchestrator/scripts/on.sh` | Runs every step of `on` that needs no decision from you, and prints one JSON object with the result and a `next` list of what is left. Idempotent, with `--dry-run`. |
| `skills/set-orchestrator/scripts/self-handle.sh` | Prints this session's Orca terminal handle. |
| `skills/set-orchestrator/scripts/pane-roster.py` | Lists the terminals in a pane and marks which ones are eligible workers. Resolves a worker by tab title. |
| `skills/set-orchestrator/scripts/open-agents.sh` | Opens agent terminals in a pane with permission prompts disabled and waits until Orca reports the agent identity. |
| `skills/set-orchestrator/scripts/dispatch.sh` | One-line dispatch of a Task with guards that create nothing on refusal: the user request it serves (`--request`, `--no-request`, exit 2), retry (`--attempt 2 --retry-of`), open dispatch (exit 7), the cap of 6 Tasks per Claude context (exit 8), role (`--role-override`, exit 9), another pane (exit 11), a busy terminal (`--send-busy`, exit 12). Then the checklist with a trusted specHash, worker contract, short brief with the request and its screen, send, tab title, state entry. A path overlap with an open Task is a warning, recorded as `overlap`. After the send it prints the background wait command and the Task's `settle.sh` line on stderr as `dispatch.sh: NEXT ...`. |
| `skills/set-orchestrator/scripts/orch_state.py` | State file helpers: entries, `abandon`, `tasks-since-reset`, `context-reset`, `roster-set`, `planner`, `overlap`, `note-autocompact`, `follow-up-check`, and the ledger (`request-add`, `request-restate`, `request-close`, `request-reopen`, `request-list`, `request-check`, `request-link`, `question-add`, `question-close`, `question-list`, `ledger`), plus `on-write` for `on.sh`, `slow-acceptance` for the prompt hook, and `request-stats` for the ledger measurement. |
| `skills/set-orchestrator/scripts/worklog.py` | Read-only work log of a pane: `recent`, `search <words>`, `show <task id>` over the stored briefs, state entries and worker reports, so the orchestrator can look up what it already did after a compact. `search` also lists the matching commits of the pane and the Tasks and commits that removed or hid something. |
| `skills/set-orchestrator/scripts/install-pi.sh`, `scripts/pi-orchestrator-extension.ts` | Optional: make the skill usable from a Pi session (skill link plus an extension that does the hooks' work). |
| `skills/set-orchestrator/scripts/install-codex.sh` | Optional: make the skill usable from a Codex session (skill link plus four hook entries in `~/.codex/hooks.json`). |
| `skills/set-orchestrator/scripts/pstack-allow-model.sh` | Optional: removes `disable-model-invocation` from the installed pstack plugin's skills so Claude can invoke them without the command in the message. |
| `skills/set-orchestrator/scripts/orchestrator-ask-hook.sh` | Optional `UserPromptSubmit` and `Stop` hook for the orchestrator session: runs `worklog.py search` on the user's prompt, and once before a question reaches the user. It also writes the ledger: one open request per prompt, one open question per question asked, and it prints both lists. |
| `skills/set-orchestrator/scripts/report_flags.py` | The phrases that say a worker left work out, in English and Vietnamese, in one place. Also the scan `settle.sh` runs over a report's summary, its `doneSummary` and its step notes. |
| `skills/set-orchestrator/scripts/tests/run-parallel.sh` | Runs the test modules in parallel, one process each, and prints each module's result, the failures in full, the total and the wall time. |
| `skills/set-orchestrator/scripts/scope-check.py` | Lists the files a Task committed outside its Ownership. `settle.sh` runs it and turns them into one warning. |
| `skills/set-orchestrator/scripts/fresh-worker.sh` | Gives an idle Claude worker a fresh context: handoff file first, then `/clear`, optionally a new model and effort; records `context_resets`. |
| `skills/set-orchestrator/scripts/orchestrator-guard-hook.sh` | Optional `PreToolUse` hook for the orchestrator session: denies an edit of product code inside the pane and a foreground `check --wait`. It does not see writes made through Bash. |
| `skills/set-orchestrator/scripts/orchestrator-precompact-hook.sh` | Optional `PreCompact` hook for the orchestrator session: tells the compaction summary to keep the user's decisions, the open questions and the open Tasks. |
| `skills/set-orchestrator/scripts/orchestrator-resume-hook.sh`, `references/orchestrator-hook.example.json` | Optional `SessionStart` hook that restores the orchestrator role after `/compact` or a resume: role, workers, open dispatches, the open requests and questions, the closing rules, the work-log search command, the rule to save the user's product decisions in the project's memory, and the last 6 Tasks with their results. |
| `skills/set-orchestrator/scripts/settle.sh` | Verifies a finished Task against the specHash stored in the state file and records the result. Files outside Ownership and gaps named only in prose are warnings. A protected-path change fails it until `--allow-protected <path>`. The worker's `--not-done` items and questions fail it until `--accept-partial "<reason>"` or `--follow-up <task id>`. It always renames the worker tab back. `dispatch.sh` prints its path as `settle`. After each run it prints the next step on stderr as `settle.sh: NEXT ...`: the verify Task, the one retry, the rerun for open items, the `request-close` command, the regression Task, or `fresh-worker.sh`. |

State file: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<terminal-handle>.json`.

## Develop and test

Validate the manifests and the skill files:

```bash
claude plugin validate --strict .
```

Run the eval suite in `evals/` (four cases: two natural-language triggers, a status question, and one request that must not trigger the skill). Each run is a real model call on your account:

```bash
claude plugin eval . --runs 1 --ablation none
```

The suite runs without Orca and without Bash, so it checks that the skill is selected and that the reply stays on the orchestrator role; it does not exercise dispatching.

Regression tests for the checklist gate, `dispatch.sh` and `settle.sh` (no Orca needed; a fake CLI stands in):

```bash
python3 -m unittest discover -s skills/set-orchestrator/scripts/tests   # or: python3 -m pytest skills/set-orchestrator/scripts/tests -q
bash skills/set-orchestrator/scripts/tests/run-parallel.sh [N]          # the same tests, one process per module
```

`run-parallel.sh` runs each test module in its own process, `N` at a time (default: the CPU count, at most 8). It prints one result line per module, then the whole output of every module that failed. It ends with the test total and the wall time, and exits non-zero when a module failed. The modules share no temporary path, so a new module must build its own with `tempfile.mkdtemp` and point `CLAUDE_CONFIG_DIR`, `ORCH_LAUNCH_FILE` and `ORCH_LOCK_DIR` inside it.

Scripts need bash and Python 3 (macOS and Linux). Windows is not supported.

## Safety notes

- The orchestrator only sends work to terminals whose worktree path equals its own pane. Orca does not enforce this. `dispatch.sh` does, with exit 11.
- `dispatch.sh` refuses a terminal that Orca does not report idle within 10 seconds (exit 12) and creates nothing. `--send-busy "<reason>"` sends anyway, and the final report lists the reason. Orca reports idle for Claude Code, Codex, Gemini, Antigravity, OMP, Pi and Grok only, so an OpenCode terminal is not checked.
- It never opens a terminal unless you ask, and never runs `orca orchestration reset`.
- Agents opened with `--open` run in auto or bypass permission modes (Claude `--permission-mode auto`, the others bypass prompts). Use this only in a checkout you are willing to let an agent change without confirmation.
- Workers are told to commit but never push or deploy.
- The gate scripts are not frozen. A worker runs as the same OS user, so it can edit the skill's scripts or the state file. The `specHash` in the state file stops a changed checklist, not a changed script. To close that gap, run workers as another OS user, or in a sandbox that cannot write the skill directory and `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/`.

## License

MIT, see `LICENSE`.
