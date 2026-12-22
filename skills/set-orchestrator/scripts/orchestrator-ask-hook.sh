#!/usr/bin/env bash
# OPTIONAL, Claude Code orchestrator session only. One script for two hook events:
# UserPromptSubmit and Stop (neither takes a matcher).
#
# A rule that says "search the work log before you ask" is forgotten between compactions. This hook
# runs the search itself and puts the result in front of the model at the two moments it matters.
# It acts only while the Run is open: the state file
# ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self-handle>.json exists (self handle:
# $ORCA_TERMINAL_HANDLE, else orca_session_id:$ORCA_AGENT_SESSION_ID). In every other session
# (workers included) it prints nothing and exits 0 before it starts Python. It never fails a session.
#
# UserPromptSubmit: searches the user's prompt (worklog.py search --brief -n 3: Tasks, commits, and
#   what was removed or hidden before) and prints the hits; Claude Code adds them to the context next
#   to the prompt. Lines the user quoted ("> ...") are left out when their own words are 3 or more.
#   Skipped for a prompt that starts with "/" or "<" or has fewer than 3 words.
#   When the roster has a planner (a Codex worker whose role is not evaluator), it also prints one
#   line that names it: requirement analysis, plans and the outcome go to that worker, not to you.
#   It also records the prompt as one open request (orch_state.py request-add; "image" is true only
#   for an image marker or an image path outside a URL and outside code). Its first line names that
#   request and the request-restate command for it. Then it prints the open requests, this one first
#   and the oldest after it, 5 in all with the count of the rest, and the open questions, with the
#   command that closes one. So the session cannot report a request as done while the ledger still
#   holds it open, cannot lose the id of the request it just took, and cannot forget a question the
#   user never answered.
#   It also prints one line (orch_state.py slow-acceptance) while one of the last 5 settled Tasks that is
#   not verify-* ran an acceptance command for more than 60 seconds: which Task, which command, how long,
#   and what to put in an implement Task's acceptance instead.
#   It also prints one line that names the worktrees whose branch is merged and unused
#   (clean-worktrees.py --brief), until they are removed.
#   It also appends the prompt (not one that starts with "/" or "<") to
#   <state dir>/user-said/<state file name>l, one JSON line {at, text}; the last 200 are kept. The
#   resume hook prints the last ones back after a compaction, word for word.
# Stop: records every question paragraph of the last message as an open question of the ledger (at
#   most 10; an open question asked again under its own id costs no entry), whether or not it blocks
#   the stop and whether or not another Stop hook continued the turn (stop_hook_active). Then, when
#   the last message asks the user a question (a sentence that ends in "?", outside code), it
#   searches the text of the question's paragraph and blocks the stop once with {"decision":"block","reason":...}: the
#   reason is one line that names <state dir>/ask-hook/<state file name>.txt (Claude Code shows the reason to the
#   user, so the detail goes into that file): at most 2 hits per group, then what to do (withdraw the question when an entry answers it, confirm that the thing
#   still exists where a user can reach it, else ask again and say what was checked).
#   It does not block when: stop_hook_active is true; the turn already ran worklog.py; or the same
#   question was blocked last time (its hash is in <state dir>/ask-hook/<state file name>.last).
#   So one question costs at most one more turn, and a question asked after a search costs none.
#   When the last message asks the user nothing, the same Stop checks the open Dispatches instead: a
#   dispatch with status dispatched or active, no open questions[] entry, and no background wait among
#   the session's background_tasks blocks the stop once with a one-line reason that holds the exact
#   wait command to start with run_in_background: true. A background wait is an unfinished task whose
#   command runs "orchestration check ... --wait" (orch_state.is_check_wait), or whose command or
#   description holds both "orchestration check" and "--wait" (a wrapper script stays unseen otherwise,
#   and a false pass costs nothing here). A task is a string (its command) or an object with the
#   command under command, cmd or shell.command. A live background wait lets the turn end, because
#   the harness wakes the session when it returns. Not when stop_hook_active is true, not when the
#   input has no background_tasks list or holds an unfinished task of another shape (the hook cannot
#   tell, so it lets the turn end), and not in a Claude session other than the state's (see
#   orchestrator-guard-hook.sh, "Session"; every Stop binds a pending session, also one that asks or
#   that a hook continued). The same block is not repeated for the same set of open Dispatches: its
#   hash is in <state dir>/ask-hook/<state file name>.wait until a Stop (any Stop) sees a live wait or
#   no open Dispatch. Both checks live in this one script, because Claude Code runs the hooks
#   of one event in parallel: two scripts could both block the same stop. The question comes first.
#   An answer needs a lookup: when the last message asks nothing, is 200 characters or longer and holds a
#   number of two or more digits or a code span, and the turn made no tool call but ledger writes
#   (orch_state.py request-*, question-*), the stop is blocked once per message with a note that says
#   to look each fact up (code, file, database) and to write what was confirmed and what is corrected.
#   This check comes before the wait check, so one stop gets one block. The note of a blocked question
#   also says to look up the numbers the question rests on.
#   SessionEnd (no matcher): when the reason is "clear" and the session that ends is the one the state
#   is bound to, it sets bind_pending, so the session /clear starts in this terminal is bound by the
#   next hook call. Any other end, and a clear of another session, changes nothing.
#   Python reads the hook input from stdin, so its size has no limit of the environment.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ME="${ORCA_TERMINAL_HANDLE:-${ORCA_AGENT_SESSION_ID:+orca_session_id:$ORCA_AGENT_SESSION_ID}}"
[ -n "$ME" ] || exit 0
STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/${ME//:/_}.json"
[ -r "$STATE" ] || exit 0
IFS= read -r -d '' SRC <<'PY'
import hashlib, json, os, re, shlex, subprocess, sys

state, here, me = sys.argv[1], sys.argv[2], sys.argv[3]
CODEX = os.environ.get("ORCH_HOST") == "codex"  # set by the hook command that install-codex.sh writes
try:
    d = json.loads(sys.stdin.read() or "{}")
    if not isinstance(d, dict):
        sys.exit(0)
    with open(state, encoding="utf-8") as f:
        if not (json.load(f) or {}).get("run_id"):
            sys.exit(0)
except Exception:
    sys.exit(0)


def lookup(text, n):
    """Output of worklog.py search, or '' when no Task, commit or removal matched."""
    try:
        out = subprocess.run([sys.executable, os.path.join(here, "worklog.py"), "search", text[:1500], "-n", str(n),
                              "--brief", "--state", state], capture_output=True, timeout=12).stdout.decode("utf-8", "replace")
    except Exception:
        return ""
    return out.strip() if any(l.startswith("- ") for l in out.splitlines()) else ""


def words(text):
    return re.findall(r"\w+", text)


def turn_tools(transcript):
    """The tool calls of the current turn (everything after the last user prompt) as (name, input JSON)
    pairs, newest first. None when the transcript cannot be read."""
    try:
        with open(transcript, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 600_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except Exception:
        return None
    out = []
    for raw in reversed(lines):
        try:
            e = json.loads(raw)
        except Exception:
            continue
        if isinstance(e, dict) and isinstance(e.get("payload"), dict):  # a Codex session file
            kind = e["payload"].get("type")
            if e.get("type") == "event_msg" and kind == "task_started":
                break  # start of the turn
            if e.get("type") == "response_item" and kind in ("custom_tool_call", "function_call", "local_shell_call"):
                call = e["payload"]
                out.append((str(call.get("name")), json.dumps(call.get("input") or call.get("arguments") or call.get("action"),
                                                              ensure_ascii=False)))
            continue
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "user":
            if isinstance(content, str) or any(isinstance(b, dict) and b.get("type") == "text" for b in content or []):
                break  # start of the turn
        elif e.get("type") == "assistant":
            for b in content or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    out.append((str(b.get("name")), json.dumps(b.get("input"), ensure_ascii=False)))
    return out


def ran_worklog(transcript):
    """True when the current turn already called worklog.py."""
    return any("worklog.py" in inp for _, inp in turn_tools(transcript) or [])


# a tool call that only writes the ledger, or reads this hook's own note: it looks nothing up
LEDGER_WRITE = re.compile(r"orch_state\.py\s+(?:request-(?:restate|close|add|link|reopen)|question-(?:add|close)|"
                          r"bind-pending|local-task|allow-edit|roster-set)\b")


def unread_answer(raw, transcript, session_id):
    """The block reason when the message states facts about the product and its turn looked nothing up, else ''.

    Facts: a message of 200 characters or more that holds a number of two or more digits or a code span.
    A lookup is any tool call but a ledger write (orch_state.py request-*, question-*), a Poll and a
    read of this hook's note. An answer taken from a plan or from memory says what was intended, not
    what the code, the file or the database holds. Once per message, and only in the bound session."""
    if len(raw) < 200 or not (re.search(r"\d{2,}", raw) or "`" in raw):
        return ""
    tools = turn_tools(transcript)
    if tools is None or any(name not in ("Poll", "wait") and "/ask-hook/" not in inp and not LEDGER_WRITE.search(inp)
                            for name, inp in tools):
        return ""
    try:
        sys.path.insert(0, here)
        import orch_state
        with open(state, encoding="utf-8") as f:
            if not orch_state.session_bound(state, json.load(f) or {}, session_id):
                return ""
        mark = os.path.join(os.path.dirname(state), "ask-hook", os.path.basename(state) + ".facts")
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        try:
            with open(mark, encoding="utf-8") as f:
                if f.read().strip() == digest:
                    return ""
        except OSError:
            pass
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w", encoding="utf-8") as f:
            f.write(digest)
        note = mark + ".txt"
        with open(note, "w", encoding="utf-8") as f:
            f.write(
                "Your last message states facts about the product (numbers, sizes, limits, column types, what the "
                "code does), and this turn read nothing: no code, no file, no database, no Task report.\n"
                "A plan and your memory say what was intended. They do not say what the product holds now.\n"
                "For each fact the user will act on, look it up now: read the code on the branch that runs, "
                "measure the real file, query the database, or send your own subagent to do it.\n"
                "Then write at most 5 sentences: what you confirmed and where you read it, and what you must "
                "correct. Say 'not checked' with the reason for a fact you could not look up, and call an "
                "estimate an estimate. Do not repeat the rest of your message: the user already has it.\n")
        return (f"Before this answer stands, read {note} with the Read tool and do what it says. The user already "
                "has your last message: do not repeat it, write only what you confirmed and what you correct.")
    except Exception:
        return ""


def said(prompt):
    """Append the user's own words to <state dir>/user-said/<state file name>.jsonl (the last 200 are kept).
    A compaction summary rewrites them; orchestrator-resume-hook.sh prints the last ones back verbatim."""
    try:
        import time
        folder = os.path.join(os.path.dirname(state), "user-said")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, os.path.basename(state) + "l")
        rows = []
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                rows = [l for l in f.read().splitlines() if l.strip()]
        rows.append(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "text": prompt[:4000]}, ensure_ascii=False))
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(rows[-200:]) + "\n")
        os.replace(tmp, path)
    except Exception:
        pass


FINISHED = ("completed", "failed", "killed", "stopped", "cancelled", "canceled", "error", "done", "exited")


def waits(tasks, orch_state):
    """True when an unfinished background task is a wait, False when none is, None when a task of an
    unknown shape runs (the hook cannot tell). A task in a status it does not know counts as running."""
    for t in tasks:
        if isinstance(t, dict) and str(t.get("status") or "").lower() in FINISHED:
            continue
        if isinstance(t, str):
            cmd, desc = t, ""
        elif isinstance(t, dict):
            shell = t.get("shell") if isinstance(t.get("shell"), dict) else {}
            cmd = next((c for c in (t.get("command"), t.get("cmd"), shell.get("command")) if isinstance(c, str)), None)
            if cmd is None:
                return None
            desc = t.get("description") if isinstance(t.get("description"), str) else ""
        else:
            return None
        text = cmd + "\n" + desc
        if orch_state.is_check_wait(cmd) or ("orchestration check" in text and "--wait" in text):
            return True
    return False


def wait_missing(tasks, session_id, block=True):
    """The one-line block reason when a Dispatch is open and no background wait runs for it, else ''.

    tasks is the Stop input's background_tasks. Without that list (an older Claude Code) the hook cannot
    tell whether a wait runs, so it returns ''. Only in the Claude session the state is bound to. With
    block=False it only clears the marker when a wait runs or nothing is open, and never blocks."""
    if not isinstance(tasks, list):
        if not CODEX:
            return ""
        tasks = []  # Codex runs the wait in the foreground, so a turn that ends has no wait
    try:
        sys.path.insert(0, here)
        import orch_state
        with open(state, encoding="utf-8") as f:
            st = json.load(f) or {}
        if not orch_state.session_bound(state, st, session_id):
            return ""
        if any(isinstance(q, dict) and q.get("status") == "open" for q in st.get("questions") or []):
            return ""  # the user owes an answer: the turn ends on the question
        rows = [x for x in st.get("dispatches") or [] if isinstance(x, dict) and x.get("status") in orch_state.OPEN_STATUSES]
        mark = os.path.join(os.path.dirname(state), "ask-hook", os.path.basename(state) + ".wait")
        live = waits(tasks, orch_state) if rows else True
        if live is None:
            return ""
        if live:  # a wait runs, or nothing is open: the next lapse is a new one
            try:
                os.remove(mark)
            except OSError:
                pass
            return ""
        if not block:
            return ""
        digest = hashlib.sha256(json.dumps(sorted(str(x.get("task_id")) for x in rows)).encode("utf-8")).hexdigest()
        try:
            with open(mark, encoding="utf-8") as f:
                if f.read().strip() == digest:
                    return ""  # blocked once already for these open Dispatches
        except OSError:
            pass
        try:
            os.makedirs(os.path.dirname(mark), exist_ok=True)
            with open(mark, "w", encoding="utf-8") as f:
                f.write(digest)
        except OSError:
            return ""  # no marker, no block: never risk a loop
        names = ", ".join(f"{x.get('task_id')} ({x.get('base_title') or x.get('terminal') or 'no worker'})" for x in rows[:4])
        more = f" and {len(rows) - 4} more" if len(rows) > 4 else ""
        how = ("Run the wait now as a normal command and end the turn only after it returns: " if CODEX else
               "Start the wait as a background command (run_in_background: true), then end the turn: ")
        return (f"Open Dispatch: {names}{more}. Nothing waits for its worker_done, so this session would stop and miss "
                f"it. {how}"
                f"{shlex.quote(orch_state.orca_exe())} orchestration check --wait --types \"worker_done,escalation,question\" "
                f"--timeout-ms 540000 --terminal {me}")
    except Exception:
        return ""


IMAGE_MARK = re.compile(r"\[Image\s*#\d+\]", re.I)
IMAGE_PATH = re.compile(r"(?<![\w.:-])/?(?:[\w.~-]+/)*[\w.~-]+\.(?:png|jpe?g|webp|gif)\b", re.I)


def has_image(text):
    """True only for an [Image #N] marker or an image path. A .png inside a URL, a fenced block or
    inline code is a file the user writes about, not an image they attached."""
    t = re.sub(r"```.*?```|`[^`\n]*`", " ", str(text or ""), flags=re.S)
    t = re.sub(r"(?:[a-z][a-z0-9+.-]*)://\S+|\bwww\.\S+", " ", t, flags=re.I)
    return bool(IMAGE_MARK.search(t) or IMAGE_PATH.search(t))


def ledger(state, here, text=None, image=False):
    """Record the prompt as an open request, then return the lines about every open request and question."""
    sys.path.insert(0, here)
    import orch_state
    focus = None
    if text is not None:
        focus = (orch_state.request_add(state, text, image) or {}).get("id")
    with open(state, encoding="utf-8") as f:
        return orch_state.ledger_lines(json.load(f), state, here, focus=focus, recorded=focus is not None)


event = d.get("hook_event_name")
if event == "UserPromptSubmit":
    prompt = raw = str(d.get("prompt") or "").strip()
    COMMAND = ("/", "<", "$") if CODEX else ("/", "<")  # Codex calls a skill with "$"
    if prompt and prompt[:1] not in COMMAND:
        said(prompt)
    own = "\n".join(l for l in prompt.splitlines() if not l.lstrip().startswith(">")).strip()
    if len(set(words(own))) >= 3:
        prompt = own  # the user's own words, without the lines they quoted
    if prompt[:1] in COMMAND or len(set(words(prompt))) < 3:
        sys.exit(0)
    try:  # the ledger must never cost the planner line or the work-log lookup below
        # the request holds the user's own words (no quoted lines); an image anywhere in the prompt counts
        for line in ledger(state, here, prompt, has_image(raw)):
            print(line)
    except Exception:
        pass
    try:
        with open(state, encoding="utf-8") as f:
            st = json.load(f) or {}
        sys.path.insert(0, here)
        import orch_state
        planner, locked = orch_state.planner(st)
    except Exception:
        planner, locked, st = None, False, {}
    if planner:
        print(f"Planner of this Run: {planner.get('title') or 'codex'} ({planner['handle']}). When this prompt asks you "
              "to analyze the requirements, to plan, to design, or it is a short request for work of several Tasks, "
              "do not write the analysis or the plan yourself: dispatch it to the planner as a Task titled "
              "plan-<title> (coordinator-loop.md, \"Roles: planner and evaluator\"). Give it the user's words and "
              "what you already found; read its file, correct it against the user's words, then show it."
              + (" It takes only plan- Tasks (dispatch.sh exit 9): send implement Tasks to the other workers."
                 if locked else ""))
    try:
        sys.path.insert(0, here)
        import verify_skill
        line = verify_skill.reminder(st, state)
    except Exception:
        line = ""
    if line:
        print(line)
    try:  # an acceptance that runs for minutes costs every Task three times over: say so until it is fixed
        slow = subprocess.run([sys.executable, os.path.join(here, "orch_state.py"), "slow-acceptance", state],
                              capture_output=True, timeout=8).stdout.decode("utf-8", "replace").strip()
        if slow:
            print(slow)
    except Exception:
        pass
    try:  # worktrees whose branch is merged are litter: name them until they are removed
        pane = str(st.get("pane_path") or "")
        if pane:
            merged = subprocess.run([sys.executable, os.path.join(here, "clean-worktrees.py"), "--pane", pane,
                                     "--state", state, "--brief"], capture_output=True, timeout=8).stdout.decode("utf-8", "replace").strip()
            if merged:
                print(merged)
    except Exception:
        pass
    hits = lookup(prompt, 3)
    if hits:
        print("Work log lookup for this prompt (automatic, from the pane's Tasks and commits; some lines can be "
              "unrelated). Read it before you say that something exists, write a spec, or ask the user:\n" + hits)
elif event == "SessionEnd":
    # /clear ends the bound session and starts one with a new id in the same terminal: carry the binding over
    try:
        if d.get("reason") == "clear":
            sys.path.insert(0, here)
            import orch_state
            with open(state, encoding="utf-8") as f:
                st = json.load(f) or {}
            sid = d.get("session_id")
            if st.get("run_id") and isinstance(sid, str) and sid and st.get("session_id") == sid:
                orch_state.bind_pending(state)
    except Exception:
        pass
elif event == "Stop":
    msg = re.sub(r"```.*?```|`[^`\n]*`", " ", str(d.get("last_assistant_message") or ""), flags=re.S)
    def asks(par):  # a sentence of 3 or more words that ends in a question mark
        return any(s.strip().endswith(("?", "？")) and len(words(s)) >= 3 for s in re.split(r"(?<=[.!?？])\s+|\n+", par))

    # the whole paragraph of each question: "Is this intended?" alone has no words to search with
    asked = [" ".join(par.split()) for par in re.split(r"\n\s*\n", msg) if asks(par)]
    try:  # the ledger keeps every question until it is answered or withdrawn, blocked or not
        sys.path.insert(0, here)
        import orch_state
        for par in asked[-10:]:
            orch_state.question_add(state, par)
    except Exception:
        pass
    # every Stop binds a pending session, whatever the turn ends on: a flag left set would bind the next
    # Claude session of this terminal. A wait that runs, or nothing open, resets the wait marker.
    try:
        sys.path.insert(0, here)
        import orch_state
        with open(state, encoding="utf-8") as f:
            orch_state.session_bound(state, json.load(f) or {}, d.get("session_id"))
    except Exception:
        pass
    wait_missing(d.get("background_tasks"), d.get("session_id"), block=False)
    # recorded first: a question asked in a turn that a Stop hook continued reaches the user as well
    if d.get("stop_hook_active"):
        sys.exit(0)
    if not asked:  # nothing for the user to answer: the facts must be looked up, and a Dispatch waited for
        reason = (unread_answer(str(d.get("last_assistant_message") or ""), str(d.get("transcript_path") or ""),
                                d.get("session_id"))
                  or wait_missing(d.get("background_tasks"), d.get("session_id")))
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
        sys.exit(0)
    if ran_worklog(str(d.get("transcript_path") or "")):
        sys.exit(0)
    question = " ".join(asked[-2:])[:900]
    mark = os.path.join(os.path.dirname(state), "ask-hook", os.path.basename(state) + ".last")
    digest = hashlib.sha256(question.encode("utf-8")).hexdigest()
    try:
        with open(mark, encoding="utf-8") as f:
            if f.read().strip() == digest:
                sys.exit(0)
    except OSError:
        pass
    try:
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w", encoding="utf-8") as f:
            f.write(digest)
    except OSError:
        sys.exit(0)  # no marker, no block: never risk a loop
    hits = lookup(question, 2) or "(no Task, commit or removal matched)"
    detail = (
        "Related Tasks and commits of this pane, found by the words of your question (some can be unrelated):\n"
        f"{hits}\n"
        "If an entry answers the question or shows that the thing was removed or changed, read it "
        f"(python3 '{here}/worklog.py' show <task id> --state '{state}', or git show <commit>) and tell the user "
        "what you found in place of the question. Else confirm that the feature still exists where a user can reach "
        "it (GitNexus or Serena, else git log and grep), then ask again and say in one sentence what you checked.\n"
        "Your question rests on facts. Look up each number and each statement about the code in your last message "
        "that you did not read or measure in this turn, and call an estimate an estimate: the user decides on them.\n"
        "The user already has your last message on screen. Do not repeat any of it: your next message is only the "
        "finding, or only the question with what you checked, in at most 3 sentences.\n")
    # Claude Code shows the reason of a Stop hook to the user, so the reason is one line and the detail is a file
    note = mark[:-len(".last")] + ".txt"
    try:
        with open(note, "w", encoding="utf-8") as f:
            f.write(detail)
        reason = f"Before this question reaches the user, read {note} with the Read tool and do what it says. The user already has your last message: do not repeat it, write only the finding or the question (at most 3 sentences)."
    except OSError:
        reason = detail
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
PY
python3 -c "$SRC" "$STATE" "$HERE" "$ME" 2>/dev/null
exit 0
