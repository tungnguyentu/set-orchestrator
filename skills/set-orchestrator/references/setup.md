# Setup, status and off (detail)

`ORCA` is the resolved Orca executable (SKILL.md section 0). Each script's `--help` lists its flags and exit codes.

## `on [objective] [--from <handle>] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak|pstack|none]`

Run `bash scripts/on.sh [--from <handle>] [--objective "<text>"] [--skills <family>]`. `--dry-run` shows the plan first. Then do the `next` list of its JSON, in order. The notes below add what the list does not say.

1. Self handle. On exit 3, run `bash scripts/self-handle.sh` and follow its message. Never pick a handle by tab title alone. Tell the user which handle you use. An Orca chat tab prints `orca_session_id:<id>`. Give `--from` and `--terminal` only this exact address. `terminal send`, `rename`, `read` and `wait` cannot reach a chat, so ask the user to type those commands.
2. Launch commands. A saved command runs exactly as the user typed it, so it must start the agent without permission prompts. `codex` alone stops at every approval, and no Task finishes. Say so when you ask.
3. Roles. A Run needs a planner, an evaluator and at least one generator. The defaults are planner Codex, evaluator Claude and generator Claude. The evaluator is a Claude worker of its own, so a pane needs two Claude workers.
   - When the user picks another type in words ("evaluator dùng opencode"), run `python3 scripts/roles.py role-set <role> <agent>` and rerun `on.sh`. The choice is kept per machine, so do not ask again.
   - A worker the user names ("claude-2 làm QA") wins: `orch_state.py roster-set <state> <h> --role evaluator`. `--role worker` removes a role.
   - Before you open anything, name the agent type of each role and the command in one message. Wait for one yes. On a no, open nothing and say which role stays empty.
   - For an `open-agents.sh` row with `ok: false`, show its error and the command as they are. Never retry the launch blindly.
   - When the user asks for more agents ("mở thêm 2 claude"), run `bash scripts/open-agents.sh --pane "<pane path>" --open <spec> --next <n> --state <state file>`, with `--next` past the highest roster number. Open more than one generator only then.
4. Auto-compact and names. A Claude worker that joins mid-run also gets `/autocompact 400k` (then `orch_state.py note-autocompact <state> <h>`) and the title `<agent>-<n>` before its first brief. Codex, Grok and Gemini terminals have no such command. Never put Orca's status glyph in a title.
5. Tell the user. Name the planner and the evaluator, and say that the planner gets no implement Task. For each hook in `hooks_missing`, say once what it costs:
   - `orchestrator-resume-hook.sh`: this session forgets its workers after `/compact`.
   - `orchestrator-ask-hook.sh`: nothing searches the work log before you ask the user, nothing fills the request ledger, and nothing stops a turn that ends while a Dispatch is open and no wait runs. Add each request yourself with `orch_state.py request-add <state> --text "<the user's words>" [--image]`.
   - `orchestrator-precompact-hook.sh`: a compaction summary may drop the user's decisions.
   - `orchestrator-guard-hook.sh`: nothing stops you from editing product code or from running `check --wait` in the foreground, where it dies at the 10-minute tool limit.
   Do not edit the settings file unless the user asks.

When a `worker_done` body says a skill is not installed, tell the user and suggest `--skills`.

Outside an Orca terminal, `run-create`, `run-current`, `send`, `reply`, `task-create`, `task-update`, `dispatch` and `worker-start` need `--from $SELF`. `check` needs `--terminal $SELF` and rejects `--from`. The `worker-*` read and release commands need neither.

## `status`

Read the state file of this self handle. A fresh session outside Orca does not know the handle: `ls "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/"`. One file means that handle. Several files mean you ask the user. When the state file is missing, say that the role is not active.

1. Run `python3 scripts/orch_state.py bind-pending <state>`, so the hooks bind this session again.
2. When `<pane path>/plans/handoffs/session-handoff.md` is newer than the state file's `started`, read it first.
3. Run `run-current [--from $SELF]`, `ORCA orchestration worker-list --run <run_id> --json` and the roster.
4. Print the Run, the pane, active and settled dispatches, and who owes a decision.
5. Settle old open dispatches with `settle.sh` before you dispatch.

## `off`

1. `ORCA orchestration worker-list --run <run_id> --terminal-state reclaimable --json`. For each row that owes a decision, ask the user or `worker-retain`. Run `worker-release` only when told to, or for an owned worker you created. Terminals the user opened come back `retained/external_terminal` and stay open.
2. Active Dispatches: tell the user. Do not abandon or stop them without their word.
3. Reflect before the state file is gone. Read `python3 scripts/worklog.py recent -n 20`. Write two kinds of lines to the project's memory: each product decision of the user that is not there yet, and a mistake that workers made more than once in this Run, as one rule for the next spec. Do not write a summary of the Run.
4. Run `clean-worktrees.py` for merged worktrees. Ask the user once whether to close the idle terminals in `opened[]`, then `ORCA terminal close --terminal <h> --json` for each one they agree to. Delete the state file. Tell the user the role is removed.

## Pi as the orchestrator

A Pi session (https://pi.dev/) in an Orca terminal can be the orchestrator after `bash scripts/install-pi.sh`. The commands are `/skill:set-orchestrator on`, `status` and `off`. The differences:

- No hooks. The Pi extension adds the role and the work-log lookup to each prompt. Run `worklog.py search` yourself before a question reaches the user, and `orch_state.py request-add` for each request. At `on`, check that `extensions/set-orchestrator.ts` exists instead of the hooks.
- State file. `CLAUDE_CONFIG_DIR` is usually not set in a Pi terminal, so the file is under `~/.claude/orchestrator/`. A Run that a Claude session started with another config directory has another state file.
- Waiting. Pi's `bash` tool has no background mode. Run `check --wait` as a normal call and allow it at least 560 seconds. When your tool timeout is shorter, lower `--timeout-ms` to fit and call it again.
- Your own context. Pi compacts by itself and shows no percentage. The extension restores the role after a compaction. Run `status` when you are not sure of the open dispatches.
- The skill family comes from `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`, not from Pi's folders. Pass `--skills` when the workers have another family.

## Pi and OpenCode workers

- Pi runs every tool call without asking. It reads `AGENTS.md` and `CLAUDE.md`. It loads skills from `~/.pi/agent/skills`, `~/.agents/skills` and the project's `.pi/skills` or `.agents/skills`, not from `~/.claude/skills`. A skill the Method line names is missing there unless you copied it into one of those folders. A plugin's skills are under `plugins/cache/<marketplace>/<plugin>/<version>/skills`.
- OpenCode does not ask for permissions that its configuration does not deny. It reads `AGENTS.md`. It loads skills from `~/.config/opencode/skills`, `.opencode/skills`, `.claude/skills` and `.agents/skills`, but not from a Claude Code plugin. pstack skills reach it only after `opencode-sync-pstack` copied them. `opencode debug skill` lists what it sees. Its model is `provider/model`, with no effort setting.
- Both compact by themselves, and a new context is `/new`. Only a Claude worker has an optional Stop hook (`claude-stop-hook.example.json`). Never make a Task depend on a worker hook.
