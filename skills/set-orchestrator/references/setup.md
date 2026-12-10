# Setup, status and off (detail)

The `on`, `status` and `off` procedures of `/set-orchestrator`. `ORCA` is the resolved Orca executable (SKILL.md section 0). Call scripts by their path in the skill directory. Each script's header lists its flags and exit codes.

## `on [objective] [--from <handle>] [--open <agent>[:<count>][@<model>[/<effort>]],...] [--skills ak|ce|superpowers|pstack|none]`

1. Run the script. `bash scripts/on.sh [--from <handle>] [--objective "<text>"] [--skills ak|ce|superpowers|pstack|none] [--orca <exe>] [--dry-run]`. It does every step that needs no decision from the user, and prints one JSON object. Its header lists the keys.
   - What it does, part one: confirms Orca is up, finds the self handle and the pane, and binds or creates the Run.
   - What it does, part two: lists the roster, plans the roles, detects the skill family and writes the state file.
   - What it does, part three: marks the planner and the evaluator, installs the worker contract, reads the verify-skill reminder and checks the hooks.
   - It is idempotent. A second run on an existing state file keeps `dispatches`, `requests`, `questions`, `opened` and `autocompact`, keeps each worker's `model`, `effort` and `role`, and reports `resumed: true`. So an `on` after a compact, or in the same pane again, is safe.
   - A resume trusts the state file over a thin answer from Orca. When `run-current` names no Run, the stored `run_id` is kept and no second Run is created. When the listing holds no worker, the stored roster is kept. `skill_family` stays as it was unless you pass `--skills`. Each adds a `next` step that tells you to check the pane yourself.
   - `--dry-run` writes nothing and creates no Run. Use it to see the plan first.
   - Exit 2 on a fresh start means no Run could be found or created. Nothing was written. Check Orca and run it again.
   - Exit 3 means no self handle. Run `bash scripts/self-handle.sh` and follow its message. For a shell that lost its handle, use `--nonce` and then `--probe <nonce> --pane "$PWD"` in two separate Bash calls. Then rerun `on.sh --from <handle>`.
   - Never pick a handle by tab title alone. Tell the user which handle you use.
   - An Orca chat tab prints `orca_session_id:<id>`. Give `--from` and `--terminal` only this exact address, or nothing. `terminal send`, `rename`, `read` and `wait` cannot reach a chat, so ask the user to type those commands.
2. Do the `next` list of the JSON. The steps below are its items, in order. Nothing else is left.
3. `roles.need_command` names the agent types with no saved launch command. Ask the user for all of them in one question. Give examples: `cc`, `cc2`, `codex --yolo`, or "default" for the built-in command (`open-agents.sh` header). Say that the command runs exactly as typed, so it must start the agent without permission prompts. `codex` alone stops at every approval, and no Task finishes. Save each answer with `python3 scripts/roles.py launch-set <agent> <what the user typed>`. Never guess a command, and never save one the user did not give.
4. `roles.missing` names the roles no open worker can take. A Run needs a planner, an evaluator and at least one generator. The default agent types are planner Codex, evaluator Antigravity (`agy`, the user's Gemini) and generator Claude. When the user picks another type in words ("evaluator dùng opencode"), run `python3 scripts/roles.py role-set <role> <agent>` and rerun `on.sh`. The choice is kept per machine, so do not ask again.
   1. In one message, name the agent type of each role and say that the user can change it. Say what you will open, with the command from `roles.py launch-get <agent>` or "default". Wait for one yes. The question of step 3 counts as this yes when it was in the same message. On a no, open nothing, keep the workers that exist, and say which role stays empty.
   2. `bash scripts/open-agents.sh --pane "<pane path>" --open <roles.open_spec> --next <n>`. `<n>` is the next free roster number. Copy each row's `model` and `effort` into its `roster[]` entry and add its handle to `opened[]` yourself, because no script writes `opened[]`. For a row with `ok: false`, show its error and the command as they are. Never retry the launch blindly.
   3. Rerun `on.sh`. `roles.missing` must now be empty. When no worker is eligible at all, say so plainly and stop.
   Use the same `open-agents.sh` line for the user's own `--open`, or when they ask for more ("mở thêm 2 claude"). Open more than one generator only then. `<spec>` looks like `claude:2@sonnet,claude@opus/high,codex`.
5. Evaluator check. `on.sh` marked the picked worker. A worker the user names ("agy-2 làm QA") wins. `roles.py` does not see models, so check one case yourself. Is the picked evaluator the only worker of a tier that implement Tasks need, such as the only `opus` worker? Then mark another worker with `roster-set --role evaluator` and say so. `--role worker` removes a role. Keep the role whenever you rewrite the roster. Rules: `coordinator-loop.md`, "Roles: planner and evaluator".
6. Auto-compact window. For every eligible Claude terminal: `ORCA terminal wait --terminal <h> --for tui-idle --timeout-ms 60000`, then `ORCA terminal send --terminal <h> --text "/autocompact 400k" --enter --wait-submit 15 --json`, then `python3 scripts/orch_state.py note-autocompact <state file> <h>`. Queue the same input to yourself with `ORCA terminal send --terminal $SELF --text "/autocompact 400k" --enter` and note `$SELF`. In a chat session, ask the user to type `/autocompact 400k` in this tab and note `self: user`. The window is 400k. The command is cheap to repeat. Skip Codex, Grok and Gemini terminals, which have no such command.
7. Names. `ORCA terminal rename --terminal $SELF --title "orchestrator"`, skipped in a chat session. Rename every eligible worker to `<agent>-<n>`, its agent type and its position in roster order. Terminals from step 4 already have such a title. Store each title in its `roster[]` entry. Never put Orca's status glyph in a title.
8. Tell the user: "This session is now orchestrator for pane X, Run R, N agents: ...". Name the planner and the evaluator, and say that the planner gets no implement Task. Say that implementation requests now go through the dispatch loop. Name each hook in `hooks_missing` once:
   - `orchestrator-resume-hook.sh`: without it this session forgets its workers after `/compact`.
   - `orchestrator-ask-hook.sh` (`UserPromptSubmit` and `Stop`): without it nothing searches the work log before you ask the user. It also fills the request ledger. Without it, add each request yourself with `orch_state.py request-add <state> --text "<the user's words>" [--image]`, because `dispatch.sh` still asks for `--request`.
   - `orchestrator-precompact-hook.sh` (`PreCompact`): without it a compaction summary may drop the user's decisions.
   `references/orchestrator-hook.example.json` shows what to merge. Do not edit the settings file unless the user asks. When `verify_skill_reminder` is not empty, say in one line that the first Task creates that skill. Then dispatch that Task without asking (`coordinator-loop.md`, "Agents verify, the user does not").

Notes on what `on.sh` wrote. The state file holds the keys of SKILL.md section 0, with `requests` and `questions` as empty lists. Once the `requests` key exists, `dispatch.sh` requires `--request` or `--no-request`. The worker contract is installed once per pane. Rerun `install-worker-contract.sh --force` after a skill update that changed the contract's fixed text. When a `worker_done` body says a skill is not installed, tell the user and suggest `--skills`.

Outside an Orca terminal, `run-create`, `run-current`, `send`, `reply`, `task-create`, `task-update`, `dispatch` and `worker-start` need `--from $SELF`. `check` needs `--terminal $SELF` and rejects `--from`. The `worker-*` read and release commands need neither.

## `status`

Read the state file of this self handle. A fresh session outside Orca does not know the handle: `ls "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/"`. One file means that handle. Several files mean you ask the user. When `<pane path>/plans/handoffs/session-handoff.md` is newer than the state file's `started`, read it first. Then run `run-current [--from $SELF]`, `ORCA orchestration worker-list --run <run_id> --json` and the roster. Print the Run, the pane, active and settled dispatches, and who owes a decision. Settle old open dispatches with the frozen `settle.sh` before you dispatch. Use `orch_state.py abandon` only for a Task the user gave up. When the state file is missing, say that the role is not active.

## `off`

1. `ORCA orchestration worker-list --run <run_id> --terminal-state reclaimable --json`. For each row that owes a decision, ask the user or `worker-retain`. Run `worker-release` only when told to, or for an owned worker you created. Terminals the user opened come back `retained/external_terminal` and stay open.
2. Active Dispatches: tell the user. Do not abandon or stop them without their word.
3. Reflect before the state file is gone. Read `python3 scripts/worklog.py recent -n 20`. Write two kinds of lines to the project's memory. (a) Each product decision of the user that is not there yet. (b) A mistake that workers made more than once in this Run, as one rule for the next spec. Skip it when nothing is new. Do not write a summary of the Run.
4. Idle terminals in `opened[]`: ask the user once whether to close them, then `ORCA terminal close --terminal <h> --json` for each one they agree to. No `reset`. Delete the state file. Tell the user the role is removed.

## Pi as the orchestrator

A Pi session (https://pi.dev/) in an Orca terminal can be the orchestrator. Install it once with `bash scripts/install-pi.sh`. In Pi the commands are `/skill:set-orchestrator on`, `status` and `off`. Everything in this skill applies, with these differences:

- No hooks. The Pi extension adds the role text and the work-log lookup before each run of the agent. Nothing checks a question before it reaches the user, so run `worklog.py search` yourself first. Nothing fills the request ledger either. Run `orch_state.py request-add <state> --text "<the user's words>" [--image]` for each request, then restate it and dispatch it with `--request <id>`. In step 8, check that `extensions/set-orchestrator.ts` exists instead of the hooks.
- State file. The path is the same. `CLAUDE_CONFIG_DIR` is usually not set in a Pi terminal, so the file is under `~/.claude/orchestrator/`. A Run that a Claude session started with another config directory has a different state file.
- Waiting. Pi's `bash` tool has no background mode. Run `check --wait` as a normal call and allow it at least 560 seconds. When your tool timeout is shorter, lower `--timeout-ms` to fit and call it again.
- Your own context. Pi compacts by itself and shows no percentage. The extension restores the role after a compaction. Run `status` when you are not sure of the open dispatches.
- Tiers work as in Claude Code, because `dispatch.sh` reads the workers' models from `roster[]`. Nothing checks the model of the Pi session itself.
- The skill family comes from `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`, not from Pi's folders. Pass `--skills` when the workers have another family.
