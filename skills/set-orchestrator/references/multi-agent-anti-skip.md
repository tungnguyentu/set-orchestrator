# Multi-agent anti-skip contract

Workers in one pane can be any mix of `claude`, `grok`, `codex`, `agy` (Antigravity), `pi` and `opencode`. The gate uses only shell scripts, JSON files, the brief and your own verification, so it works the same for every agent. Agent hooks are optional extras, and nothing depends on them. `SKILL` is the absolute path of this skill directory.

## 1. Shared contract

1. `dispatch.sh` writes the Done-when list into `<pane>/.orca/tasks/<taskId>/checklist.json` before dispatch and keeps the trusted `specHash` in the state file.
2. The worker marks each item with real evidence (`mark-item.py`). It puts long output in the report (`write-report.py`), not in the `worker_done` body.
3. The worker finishes only with `orca-done.sh`, which sends `worker_done` only when the gate passes. It uses `--outcome failed` when it cannot finish. `orca-done.sh --skip-gate` sends without the gate and writes `gate: SKIPPED` in the body. The frozen `settle.sh` still gates that Task.
4. A raw `worker_done` is allowed only when `orca-done.sh` is missing in that terminal and you answered the worker's `ask` saying so.
5. You verify anyway (section 6). The gate makes skipping visible. It does not replace review.

The worker's side lives in `<pane>/.orca/worker-contract.md` (template `references/worker-contract.md`). Each dispatch sends only the short brief. The checklist carries the items, the protected paths and the acceptance commands, so a short brief does not weaken the gate.

## 2. Checklist and specHash

`init-checklist.py` writes the checklist. Its fields that need your judgment:

- `items`: 3 to 8 observable steps. Workers change only `passes` and `evidence`.
- `protectedPaths`: what the worker must not change. List the tests it must make pass, fixtures, snapshots, CI config, lockfiles, and the Ownership of settled Tasks. Never list the Ownership of a Task in the same wave.
- `acceptanceCommands`: the gate reruns each one in the repo root, and each must exit 0.
- `protectedBaseline`: protected files the user already had uncommitted at dispatch. The gate skips such a file while its content is unchanged, so the user's own work in progress does not fail every Task.

`.orca/` is worker-writable, so the checklist's own `specHash` field proves nothing. `checklist_spec.py` defines the hash: it covers the task id, `baseRef`, the item steps, the protected paths, the acceptance commands, and `protectedBaseline` when present. The value that counts is the one `dispatch.sh` stored in `dispatches[].spec_hash`. Never run `verify-checklist.py` without `--expect-spec-hash`. `settle.sh` passes it for you. The evidence classes (commit, file:line, command exit, plain text) are in the docstring of `verify-checklist.py`. Plain text passes but lands in `unverifiedItems`, so check those items yourself.

## 3. Frozen gate

Workers run as your OS user, often in bypass mode, so a worker can edit the gate scripts and make its own gate pass. `dispatch.sh` therefore freezes the gate files (`GATE_FILES` in `orch_state.py`, with `scope-check.py`, `worklog.py` and `report_flags.py`) into `<state dir>/gate/<hash>/`. It exits 4 when the skill's scripts changed later. Pass `--accept-gate-change` only when you changed them yourself. Always settle with the frozen `settle.sh`, which fails the Task when either copy was changed.

Limit: this stops a worker that edits the gate it is told to run. It does not stop a same-user attacker that rewrites the frozen copy, the state file and their hashes together. For that, run workers as another OS user, or in a sandbox that cannot write `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/`.

## 4. Protected paths, no test tampering

The worker must not edit, delete, skip or weaken tests, snapshots, fixtures or CI config to make acceptance pass. Examples: `.skip`, `xit`, `@Ignore`, a lowered threshold, a deleted assertion. When a protected file really must change, the worker asks. After your yes it passes `--allow-protected <path>` to `orca-done.sh` and names it in the summary.

Workers share one worktree, and `--protected-diff` sees all of it. So one worker's change can fail another worker's gate. `dispatch.sh` refuses overlapping Ownership and Protected paths of open Tasks with exit 10. Chain such Tasks with `--deps`, or pass `--allow-overlap "<reason>"`. When a false hit still happens, judge it from `git log` before a retry. Never filter by a list of files the worker reports, because you cannot trust that list.

## 5. Spec, body and heartbeats

- Every spec carries the Original goal (the user's words), In scope, Out of scope, the numbered Done-when list and the Protected paths. Out of scope is explicit, so "I also refactored X" is a verification issue, not a bonus.
- `orca-done.sh` builds the `worker_done` body from the checklist: the DONE-WHEN lines, progress, the `gate:` line and the report path. The worker cannot add a `done` that the file does not have.
- Every heartbeat names its item: `step k/N: <item>`. Read the worker's terminal when a heartbeat stays on one step for three beats. Do the same when it jumps to N/N with no evidence in the checklist.

## 6. Your verify, always

After every `worker_done`, even with `gate: passed`:

1. Run the frozen `settle.sh` (SKILL.md step 5).
2. A body with no `DONE-WHEN:` and `gate:` lines was sent raw. `gate: SKIPPED` is the same. `settle.sh` decides, and a failure counts as the first failed attempt.
3. Read the diff against Ownership, In and Out of scope and Protected paths. Compare the evidence with the real commits and test output.
4. For multi-step or risky work, dispatch a `verify-<title>` Task (`coordinator-loop.md`, "Verify Task").

## 7. Agent notes

| Agent | Hook gate | What enforces completion |
|---|---|---|
| claude | Optional Stop hook (`references/claude-stop-hook.example.json` + `scripts/claude-stop-hook.sh`) | orca-done.sh + coordinator verify. The hook only adds a nudge |
| grok | none | orca-done.sh + coordinator verify |
| codex | none | orca-done.sh + coordinator verify. A sandboxed Codex may not write `.git`, but it still writes `.orca/` in the worktree. If it cannot run `orca` at all, it falls back to the FB block (`--fb-nonce`) |
| agy | none | orca-done.sh + coordinator verify |
| pi | none | orca-done.sh + coordinator verify. Pi runs every tool call without asking. It reads `AGENTS.md` and `CLAUDE.md`, and loads skills from `~/.pi/agent/skills`, `~/.agents/skills` and the project's `.pi/skills` or `.agents/skills`, not from `~/.claude/skills`. It calls a skill as `/skill:<name>`. A skill the Method line names is missing there unless you copied it into one of those folders. A plugin's skills are under `plugins/cache/<marketplace>/<plugin>/<version>/skills`. Without the skill the worker says so and works without it. A new context is `/new`. `fresh-worker.sh` does not handle Pi, which compacts by itself |
| opencode | none | orca-done.sh + coordinator verify. `open-agents.sh` starts it with `--auto`, so it does not ask for permissions that its configuration does not deny. It reads `AGENTS.md`. It loads skills from `~/.config/opencode/skills`, `.opencode/skills`, `.claude/skills` and `.agents/skills`, but not from a Claude Code plugin. pstack skills reach it only after `opencode-sync-pstack` copied them. `opencode debug skill` lists what it sees. A skill is loaded by its name with the skill tool, with no `/` command and no plugin prefix. Its model is `provider/model` and it has no effort setting. A new context is `/new`. `fresh-worker.sh` does not handle OpenCode, which compacts by itself |

The optional Claude Stop hook keeps a Claude worker working while its checklist is open. Settings fragment:

```json
{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "bash <SKILL_DIR>/scripts/claude-stop-hook.sh", "timeout": 120}]}]}}
```

Grok, Codex, agy, Pi and OpenCode have no such hook. Never make a Task depend on a hook.

## 8. Branch A and the FB nonce

An agent that ignores `worker_done` (Branch A in `fallbacks-and-pitfalls.md`) still finishes through the gate: `bash SKILL/scripts/orca-done.sh --task <label> --checklist <path> --fb-nonce <nonce> --summary "<2 sentences>"`. After the gate passes, the script prints the `FB-START ... FB-<nonce>-END` block instead of calling `orca`.
