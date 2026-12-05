# Fallbacks and pitfalls

Read this when a worker sends no `worker_done`, an agent may ignore the Orca preamble, or an Orca command misbehaves.

## Fallback (two separate branches)

**Branch A: an agent type known to ignore the Orca preamble.**
Skip Task and Dispatch, so there is nothing to abandon. Use the feedback block.

1. Generate a nonce (`openssl rand -hex 3`). Send the spec with `ORCA terminal send --terminal <h> --text "$(cat <brief>)" --enter --wait-submit 15 --json`.
2. End the brief with: "MANDATORY when done: print a block between two lines. The first line is `FB-START`. The last line joins `FB-` + `<nonce>` + `-END` (no spaces). Inside: files and lines changed, summary, verification results, commit hash, and what is not done and why." The agent builds the closing line, so the brief echoed on screen cannot match it.
3. The completion line of the brief is `bash SKILL/scripts/orca-done.sh --task <label> --checklist <path> --fb-nonce <nonce> --summary "..."`. It runs the gate and then prints the block itself.
4. Poll in the background for about 20 minutes at most. Every 20 s, run `ORCA terminal read --terminal <h> --limit 400 --json`, join `result.terminal.tail`, and stop when it contains `FB-<nonce>-END`. Then verify as in loop step 5.
5. On a timeout, read the screen and tell the user where the agent is. Send no more input unless the user asks.

Nobody has verified yet which agents other than Claude and Codex ignore the preamble. Treat Grok or Gemini as Branch A only after the user agrees, or after a first attempt that sent no `worker_done`.

**Branch B: an agent that can follow the preamble but finished without `worker_done`.** Absence never allows an abandon. Run `worker-abandon --dispatch <id>` only on positive proof:

- `exited` liveness,
- `ORCA orchestration worker-read --dispatch <id> --source transcript` shows a final agent turn with no `worker_done`, or
- an `FB-<nonce>-END` block has appeared.

An empty wait, a timeout, an unchanged tail or `unverifiable` liveness is only a checkpoint. Keep `check --wait`, or follow `worker-list` `projection.nextAction`. After an abandon, retry with `worker-start --retry-of <dispatch_id>` on the `worker-start` path. On the default path, retry as a new Task with `dispatch.sh --attempt 2 --retry-of <task>`. Or switch that terminal to Branch A.

## Pitfalls

- A build, test run, deploy or script fails for no reason in the diff: suspect state before code. Check in this order and stop at the first cause. (1) The Run's own state: the state file, an open Dispatch on the terminal, a changed gate hash. (2) The environment: tool and runtime versions, PATH, a stale cache, a server left running. (3) Configuration. (4) Leftover files: locks, temp files, half-written output. (5) Only then the code. Put that order into the spec of the fix Task. Have the worker reproduce the failure with the exact command before it changes anything.
- A terminal whose `worktreePath` differs from the pane is not eligible, even with the same agent type. The parent repo counts, but a submodule path does not.
- `ORCA status --json` has no caller handle outside a terminal. Do not infer your own handle from it.
- `--worktree current` outside a terminal resolves to the coordinator's worktree without a warning. Pass `path:"<pane>"`.
- `worker-start` can exit 1 with `ok:true` and `state:failed`. It still creates a Task and a Dispatch. `worker-release` it, and `task-update --status failed` when you drop it.
- An agent stuck on a dialog (a usage-credits prompt, for example) still returns `input_accepted`. Send Enter only to terminals you own.
- `tui-idle` is not completion. Wait for `worker_done`, or the nonce in Branch A.
- Never `terminal close` an owned worker (use `worker-release`). Never close a user's terminal.
- Ack a Delivery only after you handled every message in it. A bound Run replays it otherwise.
- `worker_done` settles the Orca Task by itself. Do not also run `task-update --status completed`.
- Several agents share one worktree. Tell each one its branch and forbid `git add -A`. A Codex sandbox may not write `.git`, so verify the tree and commit for it.
- Workers send a heartbeat about every 5 minutes. A quiet worker inside `ask` or `check --wait` is alive.
