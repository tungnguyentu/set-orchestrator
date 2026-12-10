# Fallbacks and pitfalls

## Fallback (two separate branches)

Branch A: an agent type known to ignore the Orca preamble. Create no Task and no Dispatch, so there is nothing to abandon. The agent finishes through the gate and prints a feedback block.

1. Make a nonce (`openssl rand -hex 3`). `orca-done.sh` needs a checklist, and on this path no `dispatch.sh` writes one. So write it in the pane: `python3 scripts/init-checklist.py --task <label> --item "<step>"... --acceptance "<cmd>"`, with 3 to 8 items. Keep the `specHash` it prints.
2. Send the brief with `ORCA terminal send --terminal <h> --text "$(cat <brief>)" --enter --wait-submit 15 --json`. Its completion line is `bash SKILL/scripts/orca-done.sh --task <label> --checklist <path> --expect-spec-hash <specHash> --fb-nonce <nonce> --summary "..."`. After the gate passes, it prints the block that ends with `FB-<nonce>-END`.
3. Poll in the background for about 20 minutes at most. Every 20 s, run `ORCA terminal read --terminal <h> --limit 400 --json`, join `result.terminal.tail`, and stop when it contains `FB-<nonce>-END`.
4. Verify. `settle.sh` needs a `dispatch.sh` entry, so run `python3 scripts/verify-checklist.py --checklist <path> --expect-spec-hash <specHash> --protected-diff --rerun-acceptance --cwd <pane>`, then read the diff as in loop step 5.
5. On a timeout, read the screen and tell the user where the agent is. Send no more input unless the user asks.

Nobody has verified yet which agents other than Claude and Codex ignore the preamble. Treat Grok or Gemini as Branch A only after the user agrees, or after a first attempt that sent no `worker_done`.

Branch B: an agent that can follow the preamble but finished without `worker_done`. Absence never allows an abandon. Run `worker-abandon --dispatch <id>` only on positive proof:

- `exited` liveness,
- `ORCA orchestration worker-read --dispatch <id> --source transcript` shows a final agent turn with no `worker_done`, or
- an `FB-<nonce>-END` block has appeared.

An empty wait, a timeout, an unchanged tail or `unverifiable` liveness is only a checkpoint. Keep `check --wait`, or follow `worker-list` `projection.nextAction`. After an abandon, retry as in SKILL.md, or switch that terminal to Branch A.

## Pitfalls

- A build, test run, deploy or script fails for no reason in the diff: suspect state before code. Check in this order and stop at the first cause. (1) The Run's own state: the state file, an open Dispatch on the terminal, a changed gate hash. (2) The environment: tool and runtime versions, PATH, a stale cache, a server left running. (3) Configuration. (4) Leftover files: locks, temp files, half-written output. (5) Only then the code. Put that order into the spec of the fix Task. Have the worker reproduce the failure with the exact command before it changes anything.
- `--worktree current` outside a terminal resolves to the coordinator's worktree without a warning. Pass `path:"<pane>"`.
- An agent stuck on a dialog (a usage-credits prompt, for example) still returns `input_accepted`. Send Enter only to terminals you own.
- Never `terminal close` a worker that Orca owns (one that `--agent` created): `worker-release` it. The `opened[]` terminals are plain terminals, which `off` closes after the user's yes. Never close a user's terminal.
- `worker_done` settles the Orca Task by itself. Do not also run `task-update --status completed`.
- A Codex sandbox may not write `.git`. Verify the tree and commit for it.
- A worker that asked a question ends its turn and waits for the answer. A quiet worker is not a finished one.
