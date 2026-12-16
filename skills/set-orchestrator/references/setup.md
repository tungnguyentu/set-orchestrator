# Setup, status and off (detail)

`ORCA` is the resolved Orca executable (SKILL.md section 0). Each script's header lists its flags and exit codes.

## `on [objective] [--from <handle>] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak|ce|superpowers|pstack|none]`

1. Run `bash scripts/on.sh [--from <handle>] [--objective "<text>"] [--skills <family>]`. `--dry-run` shows the plan first. On exit 3 (no self handle), run `bash scripts/self-handle.sh` and follow its message.
   - Never pick a handle by tab title alone. Tell the user which handle you use.
   - An Orca chat tab prints `orca_session_id:<id>`. Give `--from` and `--terminal` only this exact address, or nothing. `terminal send`, `rename`, `read` and `wait` cannot reach a chat, so ask the user to type those commands.
2. Do the `next` list of the JSON, in order. The steps below add what it does not say.
3. Launch commands. A saved command runs exactly as the user typed it, so it must start the agent without permission prompts. `codex` alone stops at every approval, and no Task finishes. When you ask, say so.
4. Roles. A Run needs a planner, an evaluator and at least one generator. The defaults are planner Codex, evaluator Claude and generator Claude. The evaluator is a Claude worker of its own, so a pane needs two Claude workers: one checks, one builds. An OpenCode worker builds. When the user picks another type in words ("evaluator dùng opencode"), run `python3 scripts/roles.py role-set <role> <agent>` and rerun `on.sh`. The choice is kept per machine, so do not ask again.
   1. In one message, name the agent type of each role and say that the user can change it. Say what you will open, with the command from `roles.py launch-get <agent>` or "default". Wait for one yes. The question of step 3 counts as this yes when it was in the same message. On a no, open nothing, keep the workers that exist, and say which role stays empty.
   2. For an `open-agents.sh` row with `ok: false`, show its error and the command as they are. Never retry the launch blindly.
   3. After the rerun of `on.sh`, `roles.missing` must be empty. When no worker is eligible at all, say so plainly and stop.
   When the user passes `--open` or asks for more agents ("mở thêm 2 claude"), run `bash scripts/open-agents.sh --pane "<pane path>" --open <spec> --next <n> --state <state file>`. Open more than one generator only then. Mid-run, set `--next` past the highest roster number.
5. Evaluator. A worker the user names ("claude-2 làm QA") wins: `orch_state.py roster-set <state> <h> --role evaluator`. `--role worker` removes a role. Rules: `coordinator-loop.md`, "Roles: planner and evaluator".
6. Auto-compact. Every Claude worker gets `/autocompact 400k` once, before its first brief, also one that joins mid-run: `ORCA terminal wait --terminal <h> --for tui-idle --timeout-ms 60000`, then `ORCA terminal send --terminal <h> --text "/autocompact 400k" --enter --wait-submit 15 --json`, then `python3 scripts/orch_state.py note-autocompact <state> <h>`. Queue the same input to yourself and note `$SELF`. In a chat session, ask the user to type it and note `self: user`. Skip Codex, Grok and Gemini terminals, which have no such command.
7. Names. Rename this session to `orchestrator` (not in a chat session) and every worker to `<agent>-<n>` in roster order. Then rerun `on.sh`, so `roster[]` holds the titles. Never put Orca's status glyph in a title.
8. Tell the user. Name the planner and the evaluator, and say that the planner gets no implement Task. For each hook in `hooks_missing`, say once what it costs:
   - `orchestrator-resume-hook.sh`: this session forgets its workers after `/compact`.
   - `orchestrator-ask-hook.sh`: nothing searches the work log before you ask the user, and nothing fills the request ledger. Add each request yourself with `orch_state.py request-add <state> --text "<the user's words>" [--image]`, because `dispatch.sh` still asks for `--request`. Nothing stops you from ending a turn while a Dispatch is open and no background wait runs.
   - `orchestrator-precompact-hook.sh`: a compaction summary may drop the user's decisions.
   - `orchestrator-guard-hook.sh`: nothing stops you from editing product code yourself or from running `check --wait` in the foreground, where it dies at the 10-minute tool limit.
   Do not edit the settings file unless the user asks.

When a `worker_done` body says a skill is not installed, tell the user and suggest `--skills`.

Outside an Orca terminal, `run-create`, `run-current`, `send`, `reply`, `task-create`, `task-update`, `dispatch` and `worker-start` need `--from $SELF`. `check` needs `--terminal $SELF` and rejects `--from`. The `worker-*` read and release commands need neither.

## `status`

Read the state file of this self handle. A fresh session outside Orca does not know the handle: `ls "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/"`. One file means that handle. Several files mean you ask the user. Then run `python3 scripts/orch_state.py bind-pending <state>`. Compaction and a resume keep the Claude session id, so the guard hook and the Stop wait check stay on. After `/clear` the `SessionEnd` entry of the ask hook carries the binding over. Without that entry they are off until `status`, `on` or the next dispatch runs. When `<pane path>/plans/handoffs/session-handoff.md` is newer than the state file's `started`, read it first. Then run `run-current [--from $SELF]`, `ORCA orchestration worker-list --run <run_id> --json` and the roster. Print the Run, the pane, active and settled dispatches, and who owes a decision. Settle old open dispatches with the frozen `settle.sh` before you dispatch. Use `orch_state.py abandon` only for a Task the user gave up. When the state file is missing, say that the role is not active.

## `off`

1. `ORCA orchestration worker-list --run <run_id> --terminal-state reclaimable --json`. For each row that owes a decision, ask the user or `worker-retain`. Run `worker-release` only when told to, or for an owned worker you created. Terminals the user opened come back `retained/external_terminal` and stay open.
2. Active Dispatches: tell the user. Do not abandon or stop them without their word.
3. Reflect before the state file is gone. Read `python3 scripts/worklog.py recent -n 20`. Write two kinds of lines to the project's memory. (a) Each product decision of the user that is not there yet. (b) A mistake that workers made more than once in this Run, as one rule for the next spec. Skip it when nothing is new. Do not write a summary of the Run.
4. Idle terminals in `opened[]`: ask the user once whether to close them, then `ORCA terminal close --terminal <h> --json` for each one they agree to. No `reset`. Delete the state file. Tell the user the role is removed.

## Pi as the orchestrator

A Pi session (https://pi.dev/) in an Orca terminal can be the orchestrator after `bash scripts/install-pi.sh`. The commands are `/skill:set-orchestrator on`, `status` and `off`. The differences:

- No hooks. The Pi extension adds the role and the work-log lookup to each prompt. Nothing checks a question before it reaches the user, so run `worklog.py search` yourself first. Nothing fills the request ledger: run `orch_state.py request-add` for each request. In step 8, check that `extensions/set-orchestrator.ts` exists instead of the hooks.
- State file. `CLAUDE_CONFIG_DIR` is usually not set in a Pi terminal, so the file is under `~/.claude/orchestrator/`. A Run that a Claude session started with another config directory has another state file.
- Waiting. Pi's `bash` tool has no background mode. Run `check --wait` as a normal call and allow it at least 560 seconds. When your tool timeout is shorter, lower `--timeout-ms` to fit and call it again.
- Your own context. Pi compacts by itself and shows no percentage. The extension restores the role after a compaction. Run `status` when you are not sure of the open dispatches.
- The skill family comes from `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`, not from Pi's folders. Pass `--skills` when the workers have another family.

## Pi and OpenCode workers

- Pi runs every tool call without asking. It reads `AGENTS.md` and `CLAUDE.md`. It loads skills from `~/.pi/agent/skills`, `~/.agents/skills` and the project's `.pi/skills` or `.agents/skills`, not from `~/.claude/skills`. A skill the Method line names is missing there unless you copied it into one of those folders. A plugin's skills are under `plugins/cache/<marketplace>/<plugin>/<version>/skills`.
- OpenCode does not ask for permissions that its configuration does not deny. It reads `AGENTS.md`. It loads skills from `~/.config/opencode/skills`, `.opencode/skills`, `.claude/skills` and `.agents/skills`, but not from a Claude Code plugin. pstack skills reach it only after `opencode-sync-pstack` copied them. `opencode debug skill` lists what it sees. Its model is `provider/model`, with no effort setting.
- Both compact by themselves, and a new context is `/new`. Only a Claude worker has an optional Stop hook (`claude-stop-hook.example.json`). Never make a Task depend on a worker hook.
