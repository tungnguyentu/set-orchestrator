#!/usr/bin/env bash
# OPTIONAL, Claude Code orchestrator session only. SessionStart hook (matchers: compact, resume, clear).
# After /clear (source "clear" in the hook input) it prints only when the state holds bind_pending, which
# orchestrator-ask-hook.sh sets at the SessionEnd of the bound session: a /clear in another session of
# this terminal gets no reminder.
#
# After /compact or a resumed session the model forgets it is the orchestrator. This hook prints a
# short reminder to stdout, which Claude Code adds to the session context, but only while the Run
# is open: the state file ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self-handle>.json
# exists (`/set-orchestrator off` deletes it). Self handle: $ORCA_TERMINAL_HANDLE, else
# orca_session_id:$ORCA_AGENT_SESSION_ID (':' becomes '_' in the file name).
# Prints nothing and exits 0 when there is no handle, no readable state file, or no run_id.
# It never fails the session. Read from the state file: run_id, pane_path, the roster (title,
# agent, model, effort, handle of each worker, so the session still knows its workers) and the
# dispatches still awaiting settlement (status dispatched or active: task id, worker).
# Then the open requests of the user and the questions they have not answered (requests[] and
# questions[], written by orchestrator-ask-hook.sh), which a compaction summary turns into "done".
# The newest open request comes first, then the oldest ones, 5 in all with the count of the rest.
# Then the closing rules a compaction summary tends to lose, the exact worklog.py search command
# (absolute path, so it survives without the skill text) and the last Tasks of the pane with their
# results (worklog.py recent), so the session still knows what it already did. Before those, the
# user's last 10 messages word for word (<state dir>/user-said/, written by orchestrator-ask-hook.sh).
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ME="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"
[ -n "$ME" ] || exit 0
STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${ME//:/_}.json"
[ -r "$STATE" ] || exit 0
SOURCE="$(python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("source") or "")
except Exception: pass' 2>/dev/null)"
if [ "$SOURCE" = clear ] && [ "$(python3 "$HERE/orch_state.py" field "$STATE" bind_pending 2>/dev/null)" != True ]; then
  exit 0  # a /clear of a session this state was not bound to
fi
python3 - "$STATE" "$HERE" 2>/dev/null <<'PY' || true
import json, re, sys

path, here = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as f:
        st = json.load(f)
    if not isinstance(st, dict):
        sys.exit(0)

    def clean(v):  # one line, no control characters, bounded
        return re.sub(r"[\x00-\x1f\x7f]+", " ", str(v or "")).strip()[:200]

    run, pane = clean(st.get("run_id")), clean(st.get("pane_path"))
    if not run:
        sys.exit(0)
    def short(v, n=80):
        return clean(v)[:n]

    open_d = [d for d in st.get("dispatches") or []
              if isinstance(d, dict) and d.get("status") in ("dispatched", "active")]
    lines = [f"ORCHESTRATOR ROLE ACTIVE. This session is the ORCHESTRATOR for Run {run} in pane {pane}. "
             f"State file: {clean(path)}. Dispatches not yet settled: {len(open_d)}. "
             "Do not edit code yourself; delegate every Task to the pane's workers. "
             "Next: run `/set-orchestrator status`, then continue the coordinator loop."]
    roster = [r for r in st.get("roster") or [] if isinstance(r, dict) and r.get("handle")]
    if roster:
        lines.append(f"Your workers in this pane ({len(roster)}); they are still open, do not open new ones:")
        try:
            sys.path.insert(0, here)
            import orch_state
            planner, locked = orch_state.planner(st)
        except Exception:
            planner, locked = None, False
        for r in roster[:12]:
            model = "/".join(x for x in (short(r.get("model"), 30), short(r.get("effort"), 12))
                             if x and x != "unknown") or "model unknown"
            role = ("evaluator: verify Tasks only" if r.get("role") == "evaluator" else
                    ("planner: analysis and plans go to it" + (", plan- Tasks only" if locked else ""))
                    if planner is not None and r.get("handle") == planner.get("handle") else "")
            lines.append(f"- {short(r.get('title'), 30) or '?'} ({short(r.get('agent'), 20) or '?'}, {model}): "
                         f"{short(r.get('handle'))}" + (f" [{role}]" if role else ""))
        if len(roster) > 12:
            lines.append(f"- and {len(roster) - 12} more in the state file")
    try:
        sys.path.insert(0, here)
        import verify_skill
        if verify_skill.reminder(st, path):
            lines.append(verify_skill.reminder(st, path))
    except Exception:
        pass
    if open_d:
        lines.append("Dispatches still open (wait for worker_done, then settle):")
        for d in open_d[:8]:
            lines.append(f"- {short(d.get('task_id'), 40)} on {short(d.get('base_title'), 30) or short(d.get('terminal'))}")
        if len(open_d) > 8:
            lines.append(f"- and {len(open_d) - 8} more in the state file")
    lines.append("Closing rules: close a finished Task only with settle.sh (it runs the gate). "
                 "`orch_state.py abandon` gives a Task up and needs --user-said with the user's words; never "
                 "use it to close finished work. If settle.sh fails for a reason that is not the worker's, "
                 "stop and tell the user. A Claude worker takes 6 Tasks per context; then run "
                 "fresh-worker.sh.")
    lines.append("Work log: what you already asked for and what came of it is on disk. Before you ask the "
                 "user whether something exists or was done, before you write a spec, and before you forward "
                 "a worker's question, run: "
                 f"python3 '{here}/worklog.py' search <words> --state '{clean(path)}'  "
                 "(then `show <task id>` and the report). Search the code with the GitNexus or Serena tools "
                 "when this session has them, else `git log` and grep. Ask the user only when those are silent.")
    try:  # the requests the user is still owed, and the questions they never answered
        sys.path.insert(0, here)
        import orch_state
        newest = [r.get("id") for r in st.get("requests") or []
                  if isinstance(r, dict) and r.get("status") in orch_state.OPEN_REQUEST_STATUSES]
        lines += orch_state.ledger_lines(st, path, here, focus=newest[-1] if newest else None)
    except Exception:
        pass
    lines.append("Decisions: when the user removes, hides or settles a feature, screen, column or text, add one dated "
                 "line with their words to this project's memory (MEMORY.md and its files) in the same turn, even "
                 "though a commit holds the change. That file is in your context in every session; your history is not.")
    try:  # the user's own words, saved by orchestrator-ask-hook.sh; a compaction summary only paraphrases them
        import os
        with open(os.path.join(os.path.dirname(path), "user-said", os.path.basename(path) + "l"), encoding="utf-8") as f:
            rows = [json.loads(l) for l in f.read().splitlines() if l.strip()][-10:]
        rows = [r for r in rows if isinstance(r, dict) and str(r.get("text") or "").strip()]
        if rows:
            lines.append(f"The user's last {len(rows)} message(s) to you, word for word, oldest first (the summary above "
                         "only paraphrases them; when the two differ, these win):")
            for r in rows:
                text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(r["text"])).strip()
                lines.append(f"- [{str(r.get('at') or '')[:16]}] {text[:400]}{' ...' if len(text) > 400 else ''}")
    except Exception:
        pass
    text = "\n".join(lines)
    import os
    if os.environ.get("ORCH_HOST") == "codex":  # Codex calls a skill with "$", not "/"
        text = text.replace("/set-orchestrator ", "$set-orchestrator ")
    print(text)
except Exception:
    pass
PY
if [ -n "$(python3 "$HERE/orch_state.py" field "$STATE" run_id 2>/dev/null)" ]; then
  python3 "$HERE/worklog.py" recent -n 6 --state "$STATE" 2>/dev/null || true
fi
exit 0
