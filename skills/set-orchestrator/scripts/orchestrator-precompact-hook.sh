#!/usr/bin/env bash
# OPTIONAL, Claude Code orchestrator session only. PreCompact hook (no matcher: manual and automatic).
#
# Claude Code takes the plain text a PreCompact hook prints as instructions for the summary. This
# hook tells the summary what an orchestrator must not lose: the user's decisions in their own
# words, what was removed or refused, the open Tasks and the open questions.
# It acts only while the Run is open (the state file exists, as in orchestrator-resume-hook.sh);
# in every other session it prints nothing. It never fails the session and never blocks a compaction.
ME="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"
[ -n "$ME" ] || exit 0
STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${ME//:/_}.json"
[ -r "$STATE" ] || exit 0
cat >/dev/null 2>&1 || true
cat <<'TXT'
This session is the orchestrator of a set-orchestrator Run. In the summary, keep these word for word, not paraphrased:
1. Every decision the user made in this conversation, with their own words in quotes: what to build, what to remove, hide or leave alone, what they refused, and each "do not".
2. Every question that is still open with the user, and every answer the user already gave, so no question is asked twice.
3. Each Task that is not settled: its id, its worker, what it must deliver, and what you were waiting for.
4. What you verified yourself in this conversation (commands and their results), and what is still unverified.
Leave out worker output that a Task report on disk already holds; name the Task id instead.
TXT
exit 0
