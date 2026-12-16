#!/usr/bin/env python3
"""Small helpers for dispatch.sh / settle.sh: the coordinator state file and Orca JSON.

  orch_state.py get STATE TASK_ID [FIELD]        print the dispatches[] entry (JSON) or one field
  orch_state.py field STATE FIELD                print a top-level field (pane_path, skill_family, ...)
  orch_state.py roster-title STATE HANDLE        print roster[].title for a terminal handle
  orch_state.py upsert STATE JSON                merge JSON into dispatches[] entry with the same task_id
  orch_state.py model-tier MODEL                 print the tier (light|standard|heavy|frontier) of a model name
  orch_state.py worker-info STATE HANDLE FIELD   print a roster[] field (title, model, effort) or tier for a handle
  orch_state.py tier-workers STATE TIER          print "title (model)" of each roster worker whose tier is TIER
  orch_state.py accept-frontier STATE TASK --quote "<user's words>"
                                                 record the user's yes for a frontier Task (frontier_accepted[TASK])
  orch_state.py frontier-accepted STATE TASK [FIELD]
                                                 print the acceptance record (JSON) or one field; exit 4 when none
  orch_state.py open-dispatches STATE HANDLE [--exclude TASK]
                                                 print one line per dispatch of the terminal still dispatched or
                                                 active (other than TASK); nothing when there is none
  orch_state.py abandon STATE --reason "<why>" --user-said "<the user's words>" (--task TASK | --terminal HANDLE | --all)
                                                 give up matching dispatched/active entries (abandoned_at,
                                                 abandon_reason, abandon_user_said). Not a way to close a finished
                                                 Task: that is settle.sh; prints {"abandoned": N, "tasks": [...]}; exit 2 on
                                                 an empty reason or not exactly one selector. Never calls Orca and
                                                 never touches an entry in any other status
  orch_state.py verify-waive STATE TASK --user-said "<the user's words>"
                                                 record that the user said this Task needs no verify Task
                                                 (verify_waived). Without it a Task that changed code holds its
                                                 request open until a verify-<title> Task with --deps on it passed
                                                 (settle.sh writes changes_code and verified_by). Exit 2 on empty
                                                 words or an unknown Task. There is no other way around the verify
  orch_state.py allow-edit STATE --path "<path or glob>" --user-said "<the user's words>"
                                                 record that the user told the orchestrator to edit this file
                                                 itself: allow_edits[] = {path, user_said, at}, the path relative
                                                 to the pane in its normal form (plans/../src/a.py is src/a.py).
                                                 orchestrator-guard-hook.sh then lets an edit of it through.
                                                 Exit 2 on an empty path or empty words, a missing state file,
                                                 the whole pane (".", the pane itself: use --path '*'), and a
                                                 path outside the pane (never denied, so nothing to record)
  orch_state.py method-lines --family F --title "<t>" --tier T --agent A --plugin 0|1 [--method "<a,b>"|none]
                                                 print the brief lines that name the method skills of one Task
                                                 (pstack only; another family prints nothing). A light Task gets
                                                 "Method: work directly" and no skill. plan-, verify- and docs-
                                                 Tasks get their own skills. --method sets the list for this
                                                 Task. Names are /pstack:<n> when the worker's agent has pstack
                                                 as a plugin (--plugin 1), else /<n>. Exit 2 on an unknown name
  orch_state.py local-task STATE --title "<t>" --result "<what was done and how you checked it>"
                           (--request <r1>[,<r2>] | --no-request "<reason>") [--report <path>]
                                                 record work that your own subagent did without a worker
                                                 (it changed no product file): local_tasks[] = {id, title,
                                                 result, request, no_request, report, at}. Never a Dispatch.
                                                 Prints the id and the request-close command. Exit 2 on a
                                                 missing title or result, or a request that is not open
  orch_state.py bind-pending STATE               set bind_pending: the next guard hook or Stop check binds the
                                                 Claude session of its input as session_id. on.sh, dispatch.sh
                                                 and settle.sh run it; after /clear or a resume, run it yourself
  orch_state.py tasks-since-reset STATE HANDLE [--exclude TASK]
                                                 print how many dispatches the terminal started after its
                                                 context_resets time (all when none), failed sends not counted
  orch_state.py context-reset STATE HANDLE [--handoff PATH]
                                                 record context_resets[HANDLE] = {at, handoff}
  orch_state.py roster-set STATE HANDLE [--model M [--effort E]] [--role evaluator|planner|worker]
                                                 write the worker's new model (and effort) or its role into its
                                                 roster[] entry; an evaluator takes verify-* Tasks only
  orch_state.py opened-add STATE HANDLE [--agent A] [--title T] [--model M] [--effort E] [--failed]
                                                 record a terminal open-agents.sh opened: HANDLE in opened[] once
                                                 and, unless --failed, its roster[] row (created when missing)
  orch_state.py role-workers STATE ROLE          print "title (model)" of each roster worker whose role is ROLE
  orch_state.py planner STATE                    print "handle<TAB>title<TAB>locked|open" of the planner (the worker marked planner, else the first Codex
                                                 worker that is not the evaluator); nothing when there is none.
                                                 "locked": it takes only plan- Tasks (dispatch.sh exit 9)
  orch_state.py overlap STATE --own "<Ownership>" [--protected P]... [--task TASK]
                                                 print one line per open dispatch of another Task whose
                                                 Ownership or Protected paths meet these; nothing when none
  orch_state.py note-autocompact STATE HANDLE    add HANDLE (or "self: user") to autocompact[] once
  orch_state.py request-add STATE --text "<the user's words>" [--image]
                                                 add one open request to requests[]; prints its JSON. A text longer
                                                 than 600 characters is cut and the cut names the user-said file
  orch_state.py request-restate STATE ID --text "<one sentence: which screen, which control, what changes>"
                                                 [--screen "<tab> / <control>"] [--no-screen "<reason>"]
                                                 a request with image true needs --screen or --no-screen (exit 2);
                                                 a blank screen or blank reason is refused
  orch_state.py request-close STATE ID... (--done TEXT | --partial TEXT | --no-work TEXT) [--evidence TEXT]
                                                 all ids are written or none (exit 2). --done is refused while a
                                                 Task of the request, or a Task one of them retries, is dispatched
                                                 or active, and while a settled Task left not-done items, open
                                                 questions or prose gaps that nothing resolved.
                                                 Abandoned and dispatch_failed Tasks are not open
                                                 work: they neither block nor count. With no settled Task, --done
                                                 needs --evidence "<what a reader can check>". --partial and
                                                 --no-work are refused while a Task of the request is still running.
                                                 Closing a closed request is refused: reopen it first
  orch_state.py request-reopen STATE ID... --reason "<why it is open again>"
                                                 put a closed request back to open; its close goes to history[]
  orch_state.py follow-up-check STATE TASK FOLLOW
                                                 exit 2 when FOLLOW cannot be the follow-up of TASK (unknown,
                                                 verify_failed, abandoned, dispatch_failed, or started earlier)
  orch_state.py request-list STATE [--open]      one line per request (only open and partial with --open)
  orch_state.py request-check STATE ID...        exit 2 when an id is unknown, closed or not restated; else print
                                                 {"requests": [{id, restated, screen}]} for the brief
  orch_state.py request-link STATE TASK ID...    add the Task id to each request's tasks[] (idempotent)
  orch_state.py question-add STATE --text "<the question>"
                                                 record one open question. A text that repeats an open question,
                                                 word for word or under its id ("q1: ..."), adds nothing
  orch_state.py question-close STATE ID... (--answer TEXT | --withdrawn TEXT)
  orch_state.py question-list STATE [--open]     one line per question
  orch_state.py ledger STATE [--scripts DIR]     the open requests and questions as the hooks print them
  orch_state.py on-write STATE JSON             merge on.sh's top-level keys into the state file and print
                                                {"resumed", "path", "roster"}. dispatches[], requests[],
                                                questions[], opened[], autocompact[], gate, frontier_accepted,
                                                context_resets and started are never overwritten, and roster[]
                                                is merged by handle so model, effort and role survive. A
                                                missing file is created
  orch_state.py slow-acceptance STATE           print one line when one of the last 5 settled Tasks that is not
                                                verify-* ran an acceptance command for more than 60 seconds
                                                (ORCH_SLOW_ACCEPTANCE_SEC changes the limit); else nothing
  orch_state.py request-stats STATE             print JSON: counts per status, the share closed as no_work,
                                                median words of no_work requests against the others, how many
                                                requests were opened while a question was open and then closed
                                                as no_work, and the median minutes a request stays open. It
                                                reads the ledger and changes nothing in it
  orch_state.py retry-check STATE --title T --attempt N [--retry-of ID] --own "<Ownership>" [--deps JSON] [--task ID]
                                                 exit 2 with the reason when a retry's Ownership or deps differ
                                                 from the failed Task's, or when an --attempt 1 Task takes the
                                                 title of a verify_failed Task (not once a retry of it settled,
                                                 and never for a verify- title). Paths compare in one spelling:
                                                 ./src/app.py, 'src/app.py' and src/lib/** are src/app.py and
                                                 src/lib/, a note such as "(new file)" is dropped
  orch_state.py keep-context-check STATE HANDLE --own "<Ownership>" [--exclude TASK]
                                                 exit 2 with the reason when the Ownership shares no path with
                                                 the last Task the terminal took (nothing to compare, or a context
                                                 reset after that Task started: exit 0). A glob meets a path
                                                 under its fixed part (src/**/*.py meets src/app.py)
  orch_state.py change-check TEXT [--template PATH]
                                                 exit 2 with the reason when a --change text holds the Method
                                                 line ("Method skills you may invoke: /..."), a contract marker,
                                                 or a line or sentence of 40 characters or more of the worker
                                                 contract (PATH) or of a Method or Context cell of the
                                                 skill-families.md next to it
  orch_state.py verify-model-check STATE HANDLE --deps JSON
                                                 a verify Task for HANDLE whose deps ran on the worker's model
                                                 and effort (sonnet = claude-sonnet-4-5): exit 2 with the reason
                                                 while another roster worker (not the planner, not a terminal of
                                                 the deps) runs another known model or effort; else a warning
                                                 on stdout and exit 0. Never for the evaluator
  orch_state.py report STATE                     print the final-report data: one row per Task, first-attempt
                                                 passes per tier, overrides and accepted reasons (a brief sent
                                                 to a busy terminal included), the edits the user allowed, abandons,
                                                 open and partial requests, open questions, a line when no
                                                 verify-regression-* Task is settled, and a "reflect" line
                                                 when a Task was retried
  orch_state.py orca-exe                         print the Orca executable: $ORCA_CLI_COMMAND, else orca-dev
                                                 with $ORCA_DEV_REPO_ROOT, else orca-ide on Linux outside an
                                                 Orca terminal when it is installed, else orca. Every script
                                                 that calls Orca uses it unless its --orca flag names one
  orch_state.py extract-id KIND < orca.json     print result.<KIND>.id (KIND = task | dispatch | run)
  orch_state.py parse-done-when SPEC_FILE        print the numbered Done-when items, one per line
  orch_state.py gate-snapshot STATE SCRIPTS_DIR [--accept-gate-change]
                                                 freeze the gate scripts into <state dir>/gate/<hash>/
                                                 (exit 5: skill scripts changed since the last snapshot)
  orch_state.py gate-check STATE HASH [--allow-gate-change]
                                                 exit 5 when the frozen copy or the skill dir changed

The state file is ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/orchestrator/<self>.json (outside the
worktree, so workers do not write it). Updates take an exclusive lock and replace atomically,
so parallel dispatch.sh calls in one wave do not lose entries.
"""
import datetime, hashlib, json, os, posixpath, re, shlex, shutil, sys, time, fnmatch

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def find_entry(state, task_id):
    for d in state.get("dispatches") or []:
        if str(d.get("task_id")) == str(task_id):
            return d
    return None


def locked_update(path, mutate):
    """Load the state file under an exclusive lock, apply mutate(state), replace it atomically."""
    lock = open(path + ".lock", "w")
    try:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        state = load(path)
        mutate(state)
        tmp = f"{path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        lock.close()


def upsert(path, patch):
    def mutate(state):
        disp = state.setdefault("dispatches", [])
        cur = find_entry(state, patch["task_id"])
        if cur is None:
            disp.append(dict(patch))
        else:
            cur.update(patch)
    locked_update(path, mutate)


def set_top(path, key, value):
    """Set one top-level state field under the same lock as upsert."""
    locked_update(path, lambda state: state.__setitem__(key, value))


# ---- tiers and frontier acceptance -----------------------------------------------------------
# Tier of a worker, from the model recorded in roster[]. Tier meanings and the routing rules are in
# references/model-routing.md; keep this table in step with its "Tiers" table. First match wins.
# A missing, empty, "unknown" or unrecognized model (other agents such as codex or grok) is
# "standard".
MODEL_TIERS = (("haiku", "light"), ("sonnet", "standard"), ("opus", "heavy"), ("fable", "frontier"))


def model_tier(model):
    m = (model or "").lower()
    for needle, tier in MODEL_TIERS:
        if needle in m:
            return tier
    return "standard"


def model_family(model):
    """The model, for comparing two workers: the MODEL_TIERS name in it (sonnet and claude-sonnet-4-5 are
    both "sonnet"), else the lower-case name itself; "" when it is missing or "unknown"."""
    m = str(model or "").strip().lower()
    if m in ("", "unknown"):
        return ""
    return next((needle for needle, _ in MODEL_TIERS if needle in m), m)


def roster_rows(state):
    """The roster[] rows that are objects. A row of another shape is skipped wherever the roster is read."""
    rows = state.get("roster")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def roster_entry(state, handle):
    for r in roster_rows(state):
        if r.get("handle") == handle:
            return r
    return {}


def planner(state):
    """(entry, locked) of the planner: the worker marked role "planner", else the first Codex worker of
    the roster that is not the evaluator (Runs that were started before the mark existed).

    locked is False when no other worker could build (every other worker is the evaluator, or there
    is none): then the planner also takes implement Tasks. (None, False) when the roster has no such worker.
    """
    roster = [r for r in roster_rows(state) if r.get("handle")]
    marked = [r for r in roster if r.get("role") == "planner"]
    for r in marked[:1] or roster:
        kind = str(r.get("agent") or r.get("title") or "").lower()
        if r.get("role") == "planner" or (kind.startswith("codex") and r.get("role") != "evaluator"):
            return r, any(o is not r and o.get("role") != "evaluator" for o in roster)
    return None, False


PATH_NOTE = re.compile(r"(^|\s)\([^()]*\)")  # "(new file)" after a path; app/(group)/page.tsx is a path


def path_tokens(text):
    """Paths in an Ownership or Protected value, separated by commas or spaces, each in one spelling:
    quotes, a leading ./, a trailing / or /** and a note in parentheses such as "(new file)" are dropped,
    and plans/../src/app.py is src/app.py. Every comparison of Ownership paths reads them through here."""
    out = []
    for p in re.split(r"[,\s]+", PATH_NOTE.sub(" ", str(text or ""))):
        p = p.strip("'\"`")
        if p:
            p = posixpath.normpath(p)
            out.append(re.sub(r"(?:/\*\*)+$", "", p) or p)
    return out


def glob_prefix(path):
    """The fixed part of a glob, the segments before the first one with * or ?: src/**/*.py gives src.
    A path that is no glob is its own fixed part."""
    parts = path.split("/")
    i = next((i for i, s in enumerate(parts) if "*" in s or "?" in s), len(parts))
    return "/".join(parts[:i])


def paths_meet(a, b):
    """True when one path is the other, lies under it, or one of them is a glob that matches the other.
    A glob also compares by its fixed part, so src/**/*.py meets src/app.py and src/lib/. A glob with no
    fixed part (*.md) compares by matching only."""
    if a == b or fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a):
        return True
    a, b = glob_prefix(a), glob_prefix(b)
    return bool(a and b) and (a == b or a.startswith(b + "/") or b.startswith(a + "/"))


def overlaps(state, task_id, own, protected):
    """Open dispatches of other Tasks whose Ownership or Protected paths meet this Task's.

    Pairs checked: our Ownership with their Ownership and their Protected paths, and our Protected
    paths with their Ownership. Two Tasks that only protect the same path do not conflict.
    """
    mine_own, mine_prot = path_tokens(own), [p for x in protected for p in path_tokens(x)]
    out = []
    for d in state.get("dispatches") or []:
        if not isinstance(d, dict) or d.get("status") not in OPEN_STATUSES or d.get("task_id") == task_id:
            continue
        their_own = path_tokens(d.get("ownership"))
        their_prot = [p for x in d.get("protected") or [] for p in path_tokens(x)]
        hits = sorted({f"{a} / {b}" for a in mine_own for b in their_own + their_prot if paths_meet(a, b)}
                      | {f"{a} / {b}" for a in mine_prot for b in their_own if paths_meet(a, b)})
        if hits:
            out.append(f"{d.get('task_id')} on {d.get('base_title') or d.get('terminal')}: {', '.join(hits[:4])}")
    return out


def accept_frontier(path, task_id, quote):
    """Store the user's yes for one frontier Task: frontier_accepted[task_id] = {quote, at}."""
    if not str(quote or "").strip():
        raise ValueError("--quote must hold the user's words; an empty quote is not an acceptance")
    rec = {"quote": quote, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    locked_update(path, lambda state: state.setdefault("frontier_accepted", {}).__setitem__(str(task_id), rec))


# ---- open dispatches, abandon, context resets -------------------------------------------------
OPEN_STATUSES = ("dispatched", "active")
NOT_STARTED_STATUSES = ("dispatch_failed", "send_failed")  # the brief never reached the worker


def now_ts():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def parse_ts(value):
    """Parse a timestamp of the state file into an aware datetime, or None.

    Both "+0700" and "+07:00" offsets occur in real state files; "Z" and fractional seconds are
    tolerated, a timestamp without an offset is read as local time."""
    s = str(value or "").strip()
    if not s:
        return None
    s = re.sub(r"Z$", "+0000", s)
    s = re.sub(r"([+-]\d\d):(\d\d)$", r"\1\2", s)
    s = re.sub(r"(\d\d:\d\d:\d\d)\.\d+", r"\1", s)
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            t = datetime.datetime.strptime(s, fmt)
        except ValueError:
            continue
        return t if t.tzinfo else t.astimezone()
    return None


def open_dispatches(state, handle, exclude=None):
    """Entries of the terminal that still await settlement, other than the Task `exclude`."""
    return [d for d in state.get("dispatches") or []
            if d.get("terminal") == handle and d.get("status") in OPEN_STATUSES
            and (exclude is None or str(d.get("task_id")) != str(exclude))]


def abandon(path, reason, task=None, terminal=None, every=False, user_said=None):
    """Mark open entries (dispatched or active) matching the selector as abandoned; return their Task ids.

    Abandon gives a Task up. It is not a way to close a finished one (that is settle.sh, which runs
    the gate), so it needs the user's own words for it."""
    if not str(reason or "").strip():
        raise ValueError("--reason must say why; an empty reason is not accepted")
    if not str(user_said or "").strip():
        raise ValueError("--user-said \"<the user's words>\" is required: abandon gives a Task up and needs "
                         "the user's word. A finished Task is closed with the frozen settle.sh, never with "
                         "abandon. When settle.sh fails for a reason that is not the worker's, stop and tell "
                         "the user")
    if sum((task is not None, terminal is not None, bool(every))) != 1:
        raise ValueError("give exactly one of --task, --terminal, --all")
    hit = []

    def mutate(state):
        for d in state.get("dispatches") or []:
            if d.get("status") not in OPEN_STATUSES:
                continue
            if task is not None and str(d.get("task_id")) != str(task):
                continue
            if terminal is not None and d.get("terminal") != terminal:
                continue
            d.update({"status": "abandoned", "abandoned_at": now_ts(), "abandon_reason": reason,
                      "abandon_user_said": user_said})
            hit.append(d.get("task_id"))
    locked_update(path, mutate)
    return hit


# a here-document: its operator, its header line, its body and its end line
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
# the line before a here-document that feeds it to a shell (bash <<EOF): its body is commands
HEREDOC_TO_SHELL = re.compile(r"(?:^|[\s;&|(])(?:ba|z|da|k)?sh\b[^\n;&|]*$")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
LINE_END = "\x00"  # stands for a newline among the words: a comment ends there
UNQUOTED = {ord(c): None for c in "'\"\\"}  # what a word keeps of the text: quotes and escapes go


def strip_heredocs(text):
    """The command without the bodies of its here-documents, which are data (a spec written with cat).
    A body fed to a shell stays, because the shell runs it."""
    out, pos = [], 0
    for m in HEREDOC.finditer(text):
        head = text[pos:m.start()]
        out.append(head)
        # the rest of the header line stays: it can hold the redirection (cat <<EOF > file)
        out.append(m.group(0) if HEREDOC_TO_SHELL.search(head.rsplit("\n", 1)[-1]) else f" {m.group(3)} ")
        pos = m.end()
    return "".join(out) + text[pos:]


def is_check_wait(command, depth=0):
    """True when a shell command runs `<orca> orchestration check ... --wait` as one simple command.

    The words are split the way a shell splits them, so text that only mentions the wait (grep
    "orchestration check --wait" SKILL.md, a --change "..." argument) is one word and does not count,
    and neither does a --wait of the next command (check; echo --wait). Here-document bodies are data
    unless a shell reads them. A backslash before a newline joins the two lines. A word that starts
    with "#" opens a comment to the end of its line; a "#" inside a word (a URL fragment) does not.
    The string of `bash -c`, `sh -c` and `zsh -c` is checked as a command of its own. A command that
    cannot be split (an open quote) does not count: the hooks that use this fail open. Known gap: a
    quoted word that starts with "#" ("#12 fix") also opens a comment, so a wait later on that line
    is missed. A text without both words, once quotes and backslashes are out, is not parsed at all:
    the parse is slow on a large command (20 s to 80 s for a word of 1.2 MB)."""
    text = str(command or "").replace("\\\n", "")
    plain = text.translate(UNQUOTED)
    if "orchestration" not in plain or "--wait" not in plain:
        return False
    return any(runs_check_wait(simple, depth) for simple in simple_commands(text))


def simple_commands(text):
    """The simple commands of a shell text, each a list of words, in order. Here-document bodies that
    no shell reads are left out, a comment ends at its line, and ; & | ( ) and a newline end a command.
    A redirection stays among the words (">", "file"). A text that cannot be split yields nothing."""
    text = strip_heredocs(str(text or "").replace("\\\n", ""))
    try:
        lex = shlex.shlex(text.replace("\n", f" ; {LINE_END} ; "), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        words = list(lex)
    except ValueError:
        return []
    out, simple, comment = [], [], False
    for word in words + [";"]:
        if word == LINE_END:
            comment = False
        elif comment:
            continue
        elif word.startswith("#"):
            comment = True
        elif word and set(word) <= set(";&|()"):  # a command separator; a redirection (2>&1) holds < or >
            if simple:
                out.append(simple)
            simple = []
        else:
            simple.append(word)
    return out


def runs_check_wait(words, depth):
    """True when one simple command's words run the wait, directly or through `<shell> -c "<command>"`."""
    for i in range(len(words) - 1):
        if words[i] == "orchestration" and words[i + 1] == "check" and "--wait" in words[i + 2:]:
            return True
    if depth >= 3:
        return False
    for i, word in enumerate(words):
        if posixpath.basename(word) in SHELLS:
            rest = words[i + 1:]
            for k, opt in enumerate(rest[:-1]):
                if opt.startswith("-") and not opt.startswith("--") and "c" in opt[1:]:  # -c, -lc, -ec
                    if is_check_wait(rest[k + 1], depth + 1):
                        return True
                    break
    return False


WRITE_REDIRECTS = (">", ">>", ">|", "&>", "&>>")
COPY_TOOLS = ("cp", "mv", "install", "ln")
PREFIXES = ("sudo", "command", "env", "nohup", "time", "exec")


def bash_write_targets(command, cwd, depth=0):
    """The files a shell command writes in the forms a model uses to edit a file, as absolute paths.

    Seen: a redirection to a file (>, >>, >|, &>), tee, sed -i, perl -i, the destination of cp, mv,
    install and ln, `git apply` and `patch` (the directory they run in), and the same inside
    `<shell> -c "<command>"`. `cd <dir>` moves the directory for the commands after it. Not seen: a
    path that holds a variable, a command substitution or a glob, a write made by a script or by an
    interpreter (python3 -c, node -e), and rm. The guard hook that uses this fails open."""
    out, cwd = [], str(cwd or os.getcwd())

    def add(word):
        if word and not any(c in word for c in "$`*?[{") and not word.startswith(("&", "-")):
            out.append(os.path.normpath(os.path.join(cwd, os.path.expanduser(word))))

    for words in simple_commands(command):
        args, skip = [], False
        for i, word in enumerate(words):
            if skip:
                skip = False
            elif word in WRITE_REDIRECTS:
                add(words[i + 1] if i + 1 < len(words) else "")
                skip = True
            elif set(word) <= set("<>&|") or (word.isdigit() and i + 1 < len(words) and set(words[i + 1]) <= set("<>&|")):
                skip = "<" in word or word == ">&"  # an input file, or a file descriptor (2>&1)
            else:
                args.append(word)
        while args and (args[0] in PREFIXES or re.match(r"^\w+=", args[0])):
            args = args[1:]
        if not args:
            continue
        tool, rest = posixpath.basename(args[0]), args[1:]
        plain = [a for a in rest if not a.startswith("-")]
        if tool == "cd" and plain:
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(plain[0])))
        elif tool == "tee":
            for a in plain:
                add(a)
        elif tool == "sed" and any(a.startswith(("-i", "--in-place")) for a in rest):
            for a in plain:
                if os.path.isfile(os.path.join(cwd, os.path.expanduser(a))):
                    add(a)  # the script (s/a/b/) names no file
        elif tool == "perl" and any(re.match(r"^-[a-zA-Z]*i", a) for a in rest):
            for a in plain:
                if os.path.isfile(os.path.join(cwd, os.path.expanduser(a))):
                    add(a)
        elif tool in COPY_TOOLS and len(plain) >= 2:
            add(plain[-1])
        elif tool == "patch" or (tool == "git" and plain[:1] in (["apply"], ["am"])):
            out.append(os.path.join(cwd, "."))  # the files a patch names are in this directory
        elif tool in SHELLS and depth < 3:
            for k, opt in enumerate(rest[:-1]):
                if opt.startswith("-") and not opt.startswith("--") and "c" in opt[1:]:
                    out += bash_write_targets(rest[k + 1], cwd, depth + 1)
                    break
    return out


# the pstack skills a worker may be told to run, and the ones each kind of Task needs
METHOD_SKILLS = ("poteto-mode", "architect", "how", "why", "tdd", "blast-radius", "interrogate", "sharpen",
                 "in-your-own-words", "figure-it-out", "statechart", "benchmark-checklist", "show-me-your-work",
                 "technical-writing", "unslop", "create-verification-skill", "maintain-verification-skill", "correct")
BUILD_SKILLS = ("poteto-mode", "tdd", "how", "why", "architect", "blast-radius", "interrogate")
KIND_SKILLS = {  # title prefix -> (skills, the line that says when to run them; {p} is the command prefix)
    "plan-": (("in-your-own-words", "sharpen", "figure-it-out", "how", "why"),
              "Plan Task: first {p}in-your-own-words (restate the goal), then {p}sharpen on the request; for a "
              "large migration {p}figure-it-out. Write no product code."),
    "verify-": (("interrogate", "statechart", "benchmark-checklist", "how"),
                "Verify Task: {p}statechart when the change moves something between states (approval, payment, "
                "retry); {p}benchmark-checklist when a Done-when item is a measured number."),
    "docs-": (("technical-writing", "unslop", "how"),
              "Docs Task: {p}technical-writing, then {p}unslop on the text you wrote."),
}
WORK_DIRECTLY = ("Method: work directly. Read the code around the target, make the change, run the Acceptance command "
                 "and review your own diff before you finish. Invoke no method skill for this Task.")


def method_lines(family, title, tier, agent, plugin, method=None):
    """The brief lines that name the method skills of one Task. Raises ValueError on a bad --method.

    A pstack skill runs only when the message the worker received holds its command, so the brief must
    name each one, and every name costs the worker context. Hence only the skills of the Task's kind
    and tier, in one spelling: /pstack:<name> when the worker's agent has pstack as a plugin (Claude
    Code, Codex), /<name> for plain skills (Pi, OpenCode). A light Task names none."""
    if family != "pstack":
        return []
    p = "/pstack:" if plugin else "/"  # the caller knows how this worker's agent has pstack installed
    kind = next((k for k in KIND_SKILLS if str(title or "").lower().startswith(k)), None)
    long_task = kind is None and tier in ("heavy", "frontier")
    extra = []
    if method is not None:
        chosen = [n.strip() for n in str(method).split(",")]
        if chosen == ["none"]:
            return [WORK_DIRECTLY]
        bad = [n for n in chosen if n not in METHOD_SKILLS]
        if bad or not chosen:
            raise ValueError(f"--method takes names from this list, separated by commas, or none: "
                             f"{', '.join(METHOD_SKILLS)} (got '{method}')")
        skills = tuple(dict.fromkeys(chosen))
    elif kind:
        skills, line = KIND_SKILLS[kind]
        extra = [line.format(p=p)]
    elif tier == "light":
        return [WORK_DIRECTLY]
    else:
        skills = BUILD_SKILLS + (("show-me-your-work", "figure-it-out") if long_task else ())
    if long_task and "show-me-your-work" in skills:
        extra = [f"Long Task: keep a decision log with {p}show-me-your-work and name its path in your report."]
    return ["Method skills you may invoke: " + " ".join(p + n for n in skills)] + extra


def local_task(path, title, result, requests=None, no_request=None, report=None):
    """Record work the orchestrator's own subagent did without a worker. Returns the new record.

    Such work changes no product file (an operation on a test server, a report under plans/), so it has
    no Dispatch, no checklist and no gate. The record keeps it in the final report and gives the request
    its evidence. Raises ValueError with the fix, before anything is written."""
    title, result = " ".join(str(title or "").split()), " ".join(str(result or "").split())
    ids = [i for i in re.split(r"[\s,]+", str(requests or "")) if i]
    why = " ".join(str(no_request or "").split())
    if not title:
        raise ValueError('--title "<what the subagent did>" is required')
    if not result:
        raise ValueError('--result "<what was done and how you checked it>" is required: you verify a '
                         "subagent's work yourself, since no gate does")
    if bool(ids) == bool(why):
        raise ValueError('give exactly one of --request <id>[,<id>] and --no-request "<reason>"')
    made = []

    def mutate(state):
        if ids:
            _, err = request_check(state, ids)
            if err:
                raise ValueError(err)
        rows = [r for r in state.get("local_tasks") or [] if isinstance(r, dict)]
        rec = {"id": f"local_{len(rows) + 1}", "title": title, "result": result, "at": now_ts()}
        for key, val in (("request", ids), ("no_request", why), ("report", str(report or "").strip())):
            if val:
                rec[key] = val
        state["local_tasks"] = rows + [rec]
        made.append(rec)
    locked_update(path, mutate)
    return made[0]


def session_bound(path, state, session_id):
    """True when the hook input's Claude session (session_id) is the one this state file belongs to.

    on.sh, dispatch.sh and settle.sh set bind_pending; they run only in the live orchestrator. The first
    hook call after that stores its session_id as the state's session_id and clears the flag (under the
    state lock). A state with neither (written by 1.0.50 or older, or left by an earlier Run of the same
    terminal) belongs to no session, and an input without a session_id cannot be matched: both False.
    A subagent's tool call carries its parent's session_id."""
    sid = session_id if isinstance(session_id, str) else ""
    if not sid:
        return False
    if not state.get("bind_pending"):
        return state.get("session_id") == sid
    bound = []

    def mutate(st):
        if st.get("bind_pending"):
            st["session_id"] = sid
            st.pop("bind_pending", None)
        bound.append(st.get("session_id") == sid)
    locked_update(path, mutate)
    return bool(bound and bound[0])


def bind_pending(path):
    """Ask the hooks to bind the next Claude session that calls them (see session_bound)."""
    set_top(path, "bind_pending", True)


def allowed_edits(state):
    """The allow_edits[] rows that are records; a value of another type counts as none."""
    rows = state.get("allow_edits")
    return [e for e in rows if isinstance(e, dict)] if isinstance(rows, list) else []


def allow_edit(path, target, user_said):
    """Record that the user told the orchestrator to edit `target` (a path or glob) itself.

    The target is stored relative to the pane in its normal form, so the guard hook compares one
    spelling. Returns the stored path. orchestrator-guard-hook.sh reads allow_edits[] and lets a
    matching edit through."""
    words, target = str(user_said or "").strip(), str(target or "").strip()
    if not target:
        raise ValueError("--path \"<path or glob>\" is required: the file the user told you to edit yourself")
    if not words:
        raise ValueError("--user-said \"<the user's words>\" is required: only the user lets the orchestrator edit "
                         "a file of the pane. Without their words, dispatch a Task for the change (dispatch.sh)")
    try:
        state = load(path)
    except (OSError, ValueError):
        raise ValueError(f"cannot read the state file {path}: run '/set-orchestrator on' first, or pass the state "
                         "path that on.sh printed") from None
    pane = str(state.get("pane_path") or "") if isinstance(state, dict) else ""
    whole = ("--path names the whole pane, which is no file: give a file or folder inside it, or --path '*' when "
             "the user gave you every file of the pane")
    outside = (f"{target} is outside the pane: the guard hook never denies it, so there is nothing to record. "
               "Edit it without allow-edit")
    rel = target
    if os.path.isabs(target):
        if not pane:
            raise ValueError("the state file names no pane_path: give --path relative to the pane")
        root = os.path.realpath(pane)
        real = os.path.realpath(target)
        if real == root:
            raise ValueError(whole)
        if not real.startswith(root.rstrip(os.sep) + os.sep):
            raise ValueError(outside)
        rel = os.path.relpath(real, root)
    norm = posixpath.normpath(rel.replace(os.sep, "/"))
    if norm == ".":
        raise ValueError(whole)
    if norm == ".." or norm.startswith("../"):
        raise ValueError(outside)
    target = norm + ("/" if target.endswith("/") else "")
    rec = {"path": target, "user_said": words, "at": now_ts()}

    def mutate(st):
        st["allow_edits"] = [e for e in allowed_edits(st) if e.get("path") != target] + [rec]
    locked_update(path, mutate)
    return target


def tasks_since_reset(state, handle, exclude=None):
    """Number of dispatches that reached (or may have reached) the terminal since its last context reset.

    Entries whose brief was never sent are not counted. After a reset only entries that provably
    started later are counted (the times are compared as times, not strings)."""
    rec = (state.get("context_resets") or {}).get(handle) or {}
    reset = parse_ts(rec.get("at"))
    n = 0
    for d in state.get("dispatches") or []:
        if d.get("terminal") != handle or d.get("status") in NOT_STARTED_STATUSES:
            continue
        if exclude is not None and str(d.get("task_id")) == str(exclude):
            continue
        if reset is not None:
            t = parse_ts(d.get("started"))
            if t is None or t <= reset:
                continue
        n += 1
    return n


def context_reset(path, handle, handoff=None):
    """Record that the worker's context was cleared now: context_resets[handle] = {at, handoff}."""
    rec = {"at": now_ts(), "handoff": handoff or None}
    locked_update(path, lambda state: state.setdefault("context_resets", {}).__setitem__(handle, rec))


def orca_exe(env=None):
    """The Orca executable to run when a script's --orca flag names none. The one lookup for every script."""
    env = os.environ if env is None else env
    if env.get("ORCA_CLI_COMMAND"):
        return env["ORCA_CLI_COMMAND"]
    if env.get("ORCA_DEV_REPO_ROOT"):
        return "orca-dev"
    if sys.platform.startswith("linux") and not env.get("ORCA_TERMINAL_HANDLE") and shutil.which("orca-ide"):
        return "orca-ide"
    return "orca"


def opened_add(path, handle, agent="", title="", model="", effort="", failed=False):
    """Record a terminal open-agents.sh opened: HANDLE in opened[] once, so `off` closes it, and unless it
    failed to come up, its roster[] row with the agent, title, model and effort it was started with."""
    def mutate(state):
        for key in ("opened", "roster"):  # null or another shape: start the list
            if not isinstance(state.get(key), list):
                state[key] = []
        if handle not in state["opened"]:
            state["opened"].append(handle)
        if failed:
            return
        row = roster_entry(state, handle)
        if not row:
            row = {"handle": handle}
            state["roster"].append(row)
        for key, val in (("agent", agent), ("title", title), ("model", model), ("effort", effort)):
            if val:
                row[key] = val
    locked_update(path, mutate)


def dep_ids(value):
    """The Task ids of a --deps JSON array (or of a list), sorted; [] for nothing."""
    items = value
    if not isinstance(value, list):
        try:
            items = json.loads(value) if str(value or "").strip() else []
        except ValueError:
            items = [value]
    return sorted({str(x) for x in items}) if isinstance(items, list) else [str(items)]


def retry_error(state, title, attempt, retry_of, own, deps, task=None):
    """Why this dispatch is not a clean retry, or "" when it is.

    A retry does the failed Task again, so its Ownership and deps are the failed Task's. A new attempt-1
    Task with the title of a verify_failed Task is that same Task again without the retry limit, unless
    a retry of that Task settled (the title is free again) or the title is a verify- title (a check of new
    work may carry the name of a check that failed)."""
    if str(attempt) == "2" and retry_of:
        prev = find_entry(state, retry_of) or {}
        mine = find_entry(state, task) if task else None
        if mine is not None and not str(deps or "").strip():
            # a resend of a Task that exists: its deps were fixed when it was created
            deps = mine["deps"] if "deps" in mine else prev.get("deps")
        diffs = []
        if prev.get("ownership") and set(path_tokens(own)) != set(path_tokens(prev["ownership"])):
            diffs.append(f"Ownership '{own}' is not {retry_of}'s '{prev['ownership']}'")
        if "deps" in prev and dep_ids(deps) != dep_ids(prev["deps"]):
            diffs.append(f"deps {json.dumps(dep_ids(deps))} are not {retry_of}'s {json.dumps(dep_ids(prev['deps']))}")
        if diffs:
            return ("a retry does the failed Task again with the same Ownership and deps: " + "; ".join(diffs) +
                    f". Rerun with --ownership \"{prev.get('ownership') or own}\"" +
                    (f" --deps '{json.dumps(dep_ids(prev['deps']))}'" if prev.get("deps") else " and no --deps") +
                    ". Work outside that Ownership is a new Task with its own title")
    if str(attempt) == "1" and not is_verify_title(title):
        want = " ".join(str(title or "").split()).casefold()
        rows = state.get("dispatches") or []
        failed = [d for d in rows if isinstance(d, dict) and d.get("status") == "verify_failed"
                  and str(d.get("task_id")) != str(task or "")
                  and " ".join(task_title(d).split()).casefold() == want
                  and (last_attempt(state, d.get("task_id"))[1] or {}).get("status") != "settled"]
        if failed:
            first = failed[0]["task_id"]
            return (f"'{title}' is the title of {first}, which failed its gate. Another attempt at it is a retry: "
                    f"use --attempt 2 --retry-of {first} on another model or effort, or give a different Task its own "
                    "title")
    return ""


def previous_task(state, handle, exclude=None):
    """The last dispatch that reached the terminal (latest start, then latest entry), other than exclude."""
    epoch = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    rows = [(parse_ts(d.get("started")) or epoch, i, d) for i, d in enumerate(state.get("dispatches") or [])
            if isinstance(d, dict) and d.get("terminal") == handle and d.get("status") not in NOT_STARTED_STATUSES
            and str(d.get("task_id")) != str(exclude)]
    return max(rows, key=lambda r: (r[0], r[1]))[2] if rows else None


def keep_context_error(state, handle, own, exclude=None):
    """Why --keep-context does not fit, or "": the Task continues the previous one only on the same files.
    A context reset after the previous Task started leaves nothing to continue, so nothing to refuse."""
    prev = previous_task(state, handle, exclude)
    theirs = path_tokens((prev or {}).get("ownership"))
    if not theirs or any(paths_meet(a, b) for a in path_tokens(own) for b in theirs):
        return ""
    resets = state.get("context_resets") if isinstance(state.get("context_resets"), dict) else {}
    reset = parse_ts((resets.get(handle) or {}).get("at"))
    started = parse_ts(prev.get("started"))
    if reset is not None and (started is None or started <= reset):
        return ""
    return (f"--keep-context says this Task continues the worker's previous one, but its Ownership '{own}' shares "
            f"no path with {prev.get('task_id')} ('{prev.get('ownership')}'), the last Task this worker took")


CONTRACT_TEXT_MIN = 40  # a sentence or line of the worker contract this long is never written by chance
METHOD_LINE = re.compile(r"method skills you may invoke:\s*/")  # the line itself, not a Task that names it


def contract_texts(template):
    """The lines and sentences of the worker contract (TEMPLATE) and of the Method and Context cells of
    skill-families.md next to it, each CONTRACT_TEXT_MIN characters or longer, in the form change_error
    compares: whitespace collapsed, backticks dropped, case folded."""
    lines = []
    if template and os.path.isfile(template):
        with open(template, encoding="utf-8") as f:
            lines += [ln for ln in f if not ln.lstrip().startswith(("#", "<!--"))]
        families = os.path.join(os.path.dirname(template), "skill-families.md")
        if os.path.isfile(families):
            with open(families, encoding="utf-8") as f:
                lines += [c for row in f if row.startswith("| `") for c in row.strip().strip("|").split("|")[1:3]]
    out = []
    for line in lines:
        s = " ".join(re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).replace("`", "").split()).casefold()
        out += [p for p in [s] + re.split(r"(?<=[.!?])\s+", s) if len(p) >= CONTRACT_TEXT_MIN and "{{" not in p]
    return out


def change_error(change, template=None):
    """What a --change text repeats of the worker contract, or "". The pane's contract and the brief
    already carry it, so a pasted copy only makes the brief long and lets the two drift apart."""
    low = " ".join(str(change or "").replace("`", "").split()).casefold()
    if METHOD_LINE.search(low):
        return "the Method line ('Method skills you may invoke: /...')"
    if "<!-- worker-contract" in low:
        return "a marker of the worker contract ('<!-- worker-contract')"
    for s in contract_texts(template):
        if s in low:
            return f"text of the worker contract or of skill-families.md ('{s[:60]}...')"
    return ""


def verify_model_check(state, handle, deps):
    """(refusal, warning) for a verify Task sent to HANDLE whose deps ran on the worker's own model and
    effort, a worker that shares that work's blind spots. ("", "") when the models differ, a model is not
    known, or HANDLE is the evaluator (the user chose that worker for the checks).

    Refused only while another roster worker could take it on another known model and effort: not
    HANDLE, not the planner, not a terminal of the deps, not on the model and effort of any dep. With
    none, a warning: the check goes ahead on the same model."""
    me = roster_entry(state, handle)
    pair = lambda r: (model_family(r.get("model")), str(r.get("effort") or "").strip().lower())  # noqa: E731
    if me.get("role") == "evaluator" or not pair(me)[0]:
        return "", ""
    rows = [(t, find_entry(state, t) or {}) for t in dep_ids(deps)]
    same = [(t, d) for t, d in rows if pair(d) == pair(me)]
    if not same:
        return "", ""
    planner_row, _ = planner(state)
    busy = {handle, (planner_row or {}).get("handle")} | {d.get("terminal") for _, d in rows}
    taken = {pair(d) for _, d in rows}
    others = [r for r in roster_rows(state)
              if r.get("handle") not in busy and pair(r)[0] and pair(r) not in taken]
    t, d = same[0]
    what = (f"checks {t}, which ran on model '{d.get('model')}' effort '{d.get('effort') or 'default'}', and "
            f"{me.get('title') or handle} runs the same model and effort")
    if others:
        names = ", ".join(f"{r.get('title') or r.get('handle')} ({r.get('handle')}, {r.get('model')}"
                          + (f" {r['effort']}" if r.get("effort") else "") + ")" for r in others)
        return f"{what}; send it to a worker on another model or effort: {names}", ""
    return "", (f"{what}, and no other roster worker runs another model or effort, so the check goes ahead on "
                "the same one. For a second view next time, open a worker on another model with open-agents.sh")


def roster_set(path, handle, model=None, effort=None, role=None):
    """Write the model (and effort) a worker now runs on, or its role, into its roster[] entry."""
    found = []

    def mutate(state):
        r = roster_entry(state, handle)
        if r:
            if model:
                r["model"] = model
            if effort:
                r["effort"] = effort
            if role == "planner":  # one planner per Run
                for o in roster_rows(state):
                    if o.get("role") == "planner":
                        o.pop("role", None)
            if role in ("evaluator", "planner"):
                r["role"] = role
            elif role == "worker":
                r.pop("role", None)
            found.append(True)
    locked_update(path, mutate)
    return bool(found)


# ---- request and question ledger --------------------------------------------------------------
# What the user asked for, and what we asked the user, survive a compaction only on disk. Every
# prompt of 3 or more words becomes one open request (orchestrator-ask-hook.sh). A request is
# dispatched only after it is restated, and it is closed only as done, partial or no_work.
OPEN_REQUEST_STATUSES = ("open", "partial")
REQUEST_STATUSES = ("open", "done", "partial", "no_work")
QUESTION_STATUSES = ("open", "answered", "withdrawn")
# a Task in one of these was given up: it is not open work, and it is not work that was done either
GAVE_UP_STATUSES = ("abandoned", "dispatch_failed")
# a Task in one of these will not do the rest of another Task, so it is no follow-up
BAD_FOLLOW_UP_STATUSES = ("verify_failed", "abandoned", "dispatch_failed")
REQUEST_TEXT_LIMIT = 600  # the user's full words live in the user-said file, which the cut names
# closed requests and questions kept per state file, pruned when one is added or closed. An open or
# partial entry is never dropped, because it is work the user is still owed.
CLOSED_KEPT = 100


def next_id(items, prefix):
    n = 0
    for it in items:
        m = re.fullmatch(prefix + r"(\d+)", str((it or {}).get("id") or ""))
        if m:
            n = max(n, int(m.group(1)))
    return f"{prefix}{n + 1}"


def find_by_id(items, ident):
    for it in items or []:
        if isinstance(it, dict) and str(it.get("id")) == str(ident):
            return it
    return None


def user_said_path(state_path):
    """The file orchestrator-ask-hook.sh appends the user's own words to, one JSON line per prompt."""
    return os.path.join(os.path.dirname(os.path.abspath(state_path)), "user-said",
                        os.path.basename(state_path) + "l")


def cut_text(text, said=None, limit=REQUEST_TEXT_LIMIT):
    """The request text, with a marker when it was cut: how long the whole was and where it is kept."""
    t = str(text or "")
    if len(t) <= limit:
        return t
    where = f"the last line of {said}" if said else "the last line of the user-said file of this state file"
    return (t[:limit] + f"\n[cut after {limit} of {len(t)} characters. The user's full words are {where}, "
            "up to 4000 characters.]")


def prune_closed(items, open_statuses):
    """Every open entry, and the last CLOSED_KEPT closed ones, in the order they were added."""
    closed = [i for i, it in enumerate(items)
              if not (isinstance(it, dict) and it.get("status") in open_statuses)]
    drop = set(closed[:-CLOSED_KEPT]) if len(closed) > CLOSED_KEPT else set()
    return [it for i, it in enumerate(items) if i not in drop]


def request_add(path, text, image=False):
    """Append one open request. Returns the new record."""
    rec = {}
    said = user_said_path(path)
    body = cut_text(text, said if os.path.isfile(said) else None)

    def mutate(state):
        reqs = state.setdefault("requests", [])
        reqs[:] = prune_closed(reqs, OPEN_REQUEST_STATUSES)
        rec.update({"id": next_id(reqs, "r"), "at": now_ts(), "text": body,
                    "image": bool(image), "restated": None, "screen": None, "no_screen": None,
                    "status": "open", "note": None, "tasks": []})
        reqs.append(dict(rec))
    locked_update(path, mutate)
    return rec


def question_add(path, text):
    """Record one open question we asked the user.

    A paragraph repeats an open question only when it starts with that question's id and a colon
    ("q1: ..."), or when its text is that question's text. Merely naming q1, or holding a word like
    "Q3", is a new question. So asking an open question again costs no entry, and a second question
    in the same breath is never swallowed."""
    out = {}
    t = " ".join(str(text or "").split())[:REQUEST_TEXT_LIMIT]
    m = re.match(r"(q\d+)\s*:", t, re.I)
    cited = m.group(1).lower() if m else None

    def mutate(state):
        qs = state.setdefault("questions", [])
        for q in qs:
            if not isinstance(q, dict) or q.get("status") != "open":
                continue
            if str(q.get("text") or "") == t or (cited and str(q.get("id") or "").lower() == cited):
                return
        if not t:
            return
        qs[:] = prune_closed(qs, ("open",))
        rec = {"id": next_id(qs, "q"), "at": now_ts(), "text": t, "status": "open", "note": None}
        qs.append(rec)
        out.update(rec)
    locked_update(path, mutate)
    return out or None


def request_restate(path, rid, text, screen=None, no_screen=None):
    """Write the one-sentence restatement (and the screen) of a request. Raises ValueError with the fix."""
    if not str(text or "").strip():
        raise ValueError('--text "<one sentence: which screen, which control, what changes>" is required')
    if screen is not None and not str(screen).strip():
        raise ValueError('--screen needs the exact tab and control the screenshot shows ("<tab> / <control>"); '
                         'a blank screen names nothing. Use --no-screen "<why the image shows no screen>" when '
                         'the image is not a screen')
    if no_screen is not None and not str(no_screen).strip():
        raise ValueError('--no-screen needs the reason why the image shows no screen; a blank reason says nothing')
    err = []

    def mutate(state):
        r = find_by_id(state.get("requests"), rid)
        if r is None:
            err.append(f"no request {rid} (see: orch_state.py request-list {path})")
            return
        if r.get("image") and not (screen or no_screen or str(r.get("screen") or "").strip()
                                   or str(r.get("no_screen") or "").strip()):
            err.append(f'request {rid} came with an image, so the restatement must name the screen: add '
                       f'--screen "<tab> / <control>" (the exact tab and control the screenshot shows) or '
                       f'--no-screen "<why the image shows no screen>"')
            return
        r["restated"] = " ".join(str(text).split())
        if screen:
            r["screen"] = " ".join(str(screen).split())
        if no_screen:
            r["no_screen"] = " ".join(str(no_screen).split())
    locked_update(path, mutate)
    if err:
        raise ValueError(err[0])


def attempt_chain(state, task_id):
    """Every attempt at this Task, oldest first: what it retries, itself, and what retries it.

    A Task the user is owed is finished only when no attempt at it is still running, so the chain
    runs in both directions from the Task the request names."""
    retries = {}
    for d in state.get("dispatches") or []:
        if isinstance(d, dict) and d.get("retry_of") and d.get("task_id"):
            retries.setdefault(str(d["retry_of"]), d)
    start = find_entry(state, task_id)
    cur, d, seen, back = str(task_id), start, {str(task_id)}, []
    while d is not None and d.get("retry_of") and str(d["retry_of"]) not in seen:
        cur = str(d["retry_of"])
        seen.add(cur)
        d = find_entry(state, cur)
        back.append((cur, d))
    chain = list(reversed(back)) + [(str(task_id), start)]
    cur = str(task_id)
    while cur in retries:
        nxt = retries[cur]
        cur = str(nxt.get("task_id"))
        if cur in seen:
            break
        seen.add(cur)
        chain.append((cur, nxt))
    return chain


def last_attempt(state, task_id):
    """(id, entry) of the last attempt at this Task; the entry is None when no attempt is recorded."""
    return attempt_chain(state, task_id)[-1]


def unresolved_items(state, task_id, entry, seen=None):
    """Not-done items, worker questions or prose gaps of a settled Task that nothing resolved yet.

    A gap the worker wrote only in prose (verify.summary_flags) counts exactly like a not-done item,
    or a request could be closed as done while the Task that does the rest is still running.
    An accepted partial resolves them. A follow-up Task resolves them only once that Task is itself
    settled and clean, because an active follow-up is still work the user was promised. A follow-up
    that failed and was retried is judged by its last attempt, so a settled retry resolves them too."""
    seen = seen if seen is not None else set()
    v = entry.get("verify") or {}
    flags = [str(f.get("sentence") or f) if isinstance(f, dict) else str(f)
             for f in (v.get("summary_flags") or []) if f]
    items = list(v.get("not_done") or []) + list(v.get("worker_questions") or []) + flags
    if not items or v.get("partial_accepted"):
        return []
    follow = v.get("follow_up")
    if not follow:
        return [f"{task_id}: {len(items)} item(s) the worker left not done or open"]
    if str(follow) in seen:
        return [f"{task_id}: the follow-up chain loops at {follow}"]
    seen.add(str(follow))
    fid, f = last_attempt(state, follow)
    if f is None:
        return [f"{task_id}: follow-up Task {follow} is not in the state file"]
    if f.get("status") != "settled":
        return [f"{task_id}: follow-up Task {fid} is {f.get('status') or 'unknown'}, not settled"]
    seen.add(str(fid))
    return unresolved_items(state, fid, f, seen)


def is_product_file(path):
    """True for a file whose change must be verified: not a plan, not a note, not the pane's own records."""
    p = str(path or "").strip().lstrip("./")
    return bool(p) and not p.startswith(("plans/", ".orca/")) and not p.lower().endswith(".md")


def needs_verify(entry):
    """True while a settled Task changed code and nothing answers for it: no verify Task passed and the
    user did not waive it. A verify Task is never verified itself. An entry settled before the field
    existed has no changes_code and is not held back."""
    return bool(entry.get("changes_code") is True and not entry.get("verified_by")
                and not entry.get("verify_waived") and not is_verify_title(task_title(entry)))


def record_verified(path, task_id):
    """A verify Task passed: write verified_by into every Task its deps name. Returns those ids."""
    hit = []

    def mutate(state):
        v = find_entry(state, task_id)
        if v is None or v.get("status") != "settled" or not is_verify_title(task_title(v)):
            return
        row = roster_entry(state, v.get("terminal")) or {}
        by = {"task": str(task_id), "worker": v.get("base_title") or row.get("title") or v.get("terminal"),
              "agent": row.get("agent") or "", "model": v.get("model") or row.get("model") or "", "at": now_ts()}
        for dep in dep_ids(v.get("deps")):
            d = find_entry(state, dep)
            if d is not None and str(dep) != str(task_id):
                d["verified_by"] = by
                hit.append(str(dep))
    locked_update(path, mutate)
    return hit


def verify_waive(path, task_id, user_said):
    """The user said this Task needs no verify Task: verify_waived = {user_said, at}."""
    said = " ".join(str(user_said or "").split())
    if not said:
        raise ValueError('--user-said "<the user\'s words>" is required: only the user waives a verify')

    def mutate(state):
        d = find_entry(state, task_id)
        if d is None:
            raise ValueError(f"no dispatches[] entry for {task_id}")
        d["verify_waived"] = {"user_said": said, "at": now_ts()}
    locked_update(path, mutate)


def verify_next_line(state, task_id):
    """The line settle.sh prints after a Task that changed code passed: who verifies it, and how."""
    d = find_entry(state, task_id)
    if d is None or not needs_verify(d):
        return ""
    who = [str(r.get("title") or r.get("handle")) for r in roster_rows(state) if r.get("role") == "evaluator"]
    title = re.sub(r"[^a-z0-9]+", "-", task_title(d).lower()).strip("-") or str(task_id)
    return (f"NEXT {task_id} changed code: dispatch verify-{title} with --deps '[\"{task_id}\"]' to "
            + (" or ".join(who) if who else "a worker that did not write it")
            + ". The request is not closed as done before that Task passed.")


def verify_stats(state):
    """How much of the code-changing work was verified, by whom, and how often a verify Task failed."""
    rows = [d for d in state.get("dispatches") or [] if isinstance(d, dict)]
    code = [d for d in rows if d.get("changes_code") is True and d.get("status") == "settled"
            and not is_verify_title(task_title(d))]
    by_agent = {}
    for d in code:
        if d.get("verified_by"):
            a = str((d["verified_by"] or {}).get("agent") or "unknown")
            by_agent[a] = by_agent.get(a, 0) + 1
    checks = [d for d in rows if is_verify_title(task_title(d))]
    return {"changedCode": len(code), "verified": sum(1 for d in code if d.get("verified_by")),
            "waived": sum(1 for d in code if d.get("verify_waived") and not d.get("verified_by")),
            "notVerified": sum(1 for d in code if needs_verify(d)), "verifiedByAgent": by_agent,
            "verifyTasks": len(checks), "verifyTasksFailed": sum(1 for d in checks if d.get("status") == "verify_failed")}


def request_work(state, req):
    """(blockers, running, settled) of one request.

    blockers: why it cannot be reported as done. running: the Tasks of the request still dispatched
    or active, which also stop --partial and --no-work. settled: how many of its Tasks finished
    clean. A Task that was retried is judged by its last attempt, but any attempt at it that still
    runs is work in flight. An abandoned or dispatch_failed Task is neither: it blocks nothing and
    counts for nothing."""
    blockers, running, settled = [], [], 0
    for tid in req.get("tasks") or []:
        chain = attempt_chain(state, tid)
        live = [(cid, d) for cid, d in chain if d is not None and d.get("status") in OPEN_STATUSES]
        if live:
            running += [f"{cid} is {d.get('status')}, not settled" for cid, d in live]
            continue
        cid, d = chain[-1]
        if d is None:
            blockers.append(f"{tid} has no entry in dispatches[]")
        elif d.get("status") == "settled":
            items = unresolved_items(state, cid, d)
            if needs_verify(d):
                items = items + [f"{cid} changed code and no verify Task passed for it: dispatch a verify-<title> "
                                 f"Task with --deps '[\"{cid}\"]' to the evaluator and settle it"]
            blockers += items
            settled += 0 if items else 1
        elif d.get("status") not in GAVE_UP_STATUSES:
            blockers.append(f"{cid} is {d.get('status') or 'unknown'}, not settled")
    return running + blockers, running, settled


def request_close(path, ids, status, note, evidence=None):
    """Close requests as done, partial or no_work. Every id is written or none.

    Raises ValueError with the fix, before anything is written."""
    if status not in ("done", "partial", "no_work"):
        raise ValueError("give exactly one of --done, --partial, --no-work, each with a text")
    if not str(note or "").strip():
        raise ValueError(f"--{status.replace('_', '-')} needs a text: " + {
            "done": "the evidence a reader can check",
            "partial": "what is missing, in the words you told the user",
            "no_work": "why no Task was needed"}[status])
    if not ids:
        raise ValueError("give at least one request id")
    hit = []

    def mutate(state):
        chosen = []
        for rid in ids:
            r = find_by_id(state.get("requests"), rid)
            if r is None:
                raise ValueError(f"no request {rid} (see: orch_state.py request-list {path}); nothing was closed")
            if r.get("status") not in OPEN_REQUEST_STATUSES:
                raise ValueError(f'request {rid} is already closed ({r.get("status")}): '
                                 f'"{one_line(r.get("note"), 120)}". Closing it again would overwrite that. '
                                 f'Reopen it first: orch_state.py request-reopen {path} {rid} '
                                 f'--reason "<why it is open again>". Nothing was closed.')
            blockers, running, settled = request_work(state, r)
            if status == "done" and blockers:
                raise ValueError(f"request {rid} cannot be closed as done: " + "; ".join(blockers[:4]) +
                                 '. Settle every Task of the request first, or close it with '
                                 '--partial "<what is missing, told to the user>". Nothing was closed.')
            if status == "done" and not settled and not str(evidence or "").strip():
                raise ValueError(f"request {rid} has no settled Task, so nothing proves it is done. Close it "
                                 f'with --partial "<what is missing, told to the user>" or --no-work "<why no '
                                 f'Task was needed>". Did you do it outside a Task? Then add --evidence "<what a '
                                 f'reader can check>". Nothing was closed.')
            if status != "done" and running:
                raise ValueError(f"request {rid} cannot be closed as {status} while its work runs: " +
                                 "; ".join(running[:4]) + ". Settle or abandon each Task first. Nothing was closed.")
            chosen.append(r)
        for r in chosen:
            if str(r.get("note") or "").strip():  # a partial already told the user what was missing
                r.setdefault("history", []).append({"at": now_ts(), "status": r.get("status"),
                                                    "note": r.get("note"), "reason": f"closed as {status}"})
            # closed_at is read only by request-stats; nothing in the ledger decides on it
            r.update({"status": status, "note": " ".join(str(note).split()), "closed_at": now_ts()})
            if str(evidence or "").strip():
                r["evidence"] = " ".join(str(evidence).split())
            hit.append(r.get("id"))
        state["requests"] = prune_closed(state.get("requests") or [], OPEN_REQUEST_STATUSES)
    locked_update(path, mutate)
    return hit


def request_reopen(path, ids, reason):
    """Put closed requests back to open; each close goes to the request's history[]."""
    if not str(reason or "").strip():
        raise ValueError('--reason "<why it is open again>" is required')
    if not ids:
        raise ValueError("give at least one request id")
    hit = []

    def mutate(state):
        chosen = []
        for rid in ids:
            r = find_by_id(state.get("requests"), rid)
            if r is None:
                raise ValueError(f"no request {rid} (see: orch_state.py request-list {path}); nothing was reopened")
            if r.get("status") in OPEN_REQUEST_STATUSES:
                raise ValueError(f"request {rid} is {r.get('status')}, so it is not closed; nothing was reopened")
            chosen.append(r)
        for r in chosen:
            r.setdefault("history", []).append({"at": now_ts(), "status": r.get("status"), "note": r.get("note"),
                                                "reason": " ".join(str(reason).split())})
            r.update({"status": "open", "note": None, "closed_at": None})
            hit.append(r.get("id"))
    locked_update(path, mutate)
    return hit


def question_close(path, ids, status, note):
    """Close questions as answered or withdrawn. Every id is written or none."""
    if status not in ("answered", "withdrawn"):
        raise ValueError("give exactly one of --answer, --withdrawn, each with a text")
    if not str(note or "").strip():
        raise ValueError(f"--{'answer' if status == 'answered' else 'withdrawn'} needs a text")
    if not ids:
        raise ValueError("give at least one question id")
    hit = []

    def mutate(state):
        chosen = []
        for qid in ids:
            q = find_by_id(state.get("questions"), qid)
            if q is None:
                raise ValueError(f"no question {qid} (see: orch_state.py question-list {path}); nothing was closed")
            chosen.append(q)
        for q in chosen:
            q.update({"status": status, "note": " ".join(str(note).split()), "closed_at": now_ts()})
            hit.append(q.get("id"))
        state["questions"] = prune_closed(state.get("questions") or [], ("open",))
    locked_update(path, mutate)
    return hit


def follow_up_error(state, task_id, follow):
    """Why `follow` cannot be the follow-up of `task_id`, or "" when it can.

    The follow-up is the Task that does the rest, so it must be a dispatch of this Run that started
    at or after this Task and that is still able to deliver."""
    f = find_entry(state, follow)
    if f is None:
        return (f"no Task {follow} in the state file. Dispatch the rest as a Task of this Run first, then settle "
                f"this one with --follow-up <its task id>")
    status = str(f.get("status") or "unknown")
    if status in BAD_FOLLOW_UP_STATUSES:
        return (f"Task {follow} is {status}, so it will not do the rest. Dispatch the rest again (a retry with "
                f"--attempt 2 --retry-of {follow}) and name that Task, or rerun with --accept-partial "
                f'"<what you tell the user is missing>"')
    mine = parse_ts((find_entry(state, task_id) or {}).get("started"))
    theirs = parse_ts(f.get("started"))
    if mine is not None and (theirs is None or theirs < mine):
        return (f"Task {follow} started {f.get('started') or 'at an unknown time'}, before this Task started "
                f"{(find_entry(state, task_id) or {}).get('started')}. A Task that ran before this one cannot "
                f"hold its open items. Dispatch the rest as a new Task and name that one")
    return ""


def request_link(path, task_id, ids):
    """Record that this Task serves these requests (idempotent)."""
    def mutate(state):
        for rid in ids:
            r = find_by_id(state.get("requests"), rid)
            if r is not None and str(task_id) not in [str(t) for t in r.setdefault("tasks", [])]:
                r["tasks"].append(str(task_id))
    locked_update(path, mutate)


def request_check(state, ids):
    """(records, error): the requests a dispatch may use, or why it may not."""
    out = []
    for rid in ids:
        r = find_by_id(state.get("requests"), rid)
        if r is None:
            return [], f"no request {rid} (see: orch_state.py request-list <state> --open)"
        if r.get("status") not in OPEN_REQUEST_STATUSES:
            return [], f"request {rid} is closed ({r.get('status')}): {r.get('note') or 'no note'}"
        if not str(r.get("restated") or "").strip():
            return [], (f'request {rid} is not restated. Run: orch_state.py request-restate <state> {rid} '
                        f'--text "<one sentence: which screen, which control, what changes>"'
                        + (' --screen "<tab> / <control>"' if r.get("image") else "")
                        + ". Show that sentence to the user in the same turn, and keep working: it is a "
                          "correction they can make, not a question you wait for.")
        out.append({"id": r["id"], "restated": r["restated"], "screen": r.get("screen") or ""})
    return out, ""


def one_line(value, n=200):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:n]


def ledger_lines(state, state_path, scripts_dir, limit=5, focus=None, recorded=False):
    """The open requests and open questions, as both hooks print them in front of the model.

    focus is the id the caller cares about: the request just recorded for this prompt, or the newest
    open one after a compaction. It is named first and shown first, so it is never hidden behind
    older requests. recorded says that this prompt is what made it, which the ask hook passes."""
    st = os.path.join(scripts_dir or os.path.dirname(os.path.abspath(__file__)), "orch_state.py")
    lines = []
    reqs = [r for r in state.get("requests") or []
            if isinstance(r, dict) and r.get("status") in OPEN_REQUEST_STATUSES]
    if reqs:
        first = find_by_id(reqs, focus) if focus else None
        if first is not None and recorded:
            lines.append(f"This prompt is request {first['id']}. Next: python3 '{st}' request-restate "
                         f"'{state_path}' {first['id']} --text \"<one sentence: which screen, which control, what "
                         "changes>\"" + (' --screen "<tab> / <control>"' if first.get("image") else "") +
                         ", shown to the user in this turn.")
        rest = [r for r in reqs if r is not first]
        shown = ([first] if first is not None else []) + rest[:limit - (1 if first is not None else 0)]
        lines.append(f"Requests of this user still open ({len(reqs)}). Each one is theirs until you close it:")
        for r in shown:
            tasks = []
            for tid in r.get("tasks") or []:
                d = find_entry(state, tid) or {}
                tasks.append(f"{one_line(tid, 40)} ({d.get('status') or 'not dispatched'})")
            lines.append(f"- {r.get('id')} [{r.get('status')}] \"{one_line(r.get('text'), 80)}\" | "
                         + (f"restated: {one_line(r.get('restated'), 120)}" if r.get("restated") else "NOT RESTATED")
                         + (f" | screen: {one_line(r.get('screen'), 60)}" if r.get("screen") else "")
                         + " | Tasks: " + (", ".join(tasks) if tasks else "none"))
        if len(reqs) > len(shown):
            lines.append(f"- and {len(reqs) - len(shown)} more (orch_state.py request-list '{state_path}' --open)")
        lines.append(f"Every one of them ends in one of: python3 '{st}' request-close '{state_path}' <id> "
                     '--done "<evidence>" | --partial "<what is missing, told to the user>" | '
                     '--no-work "<reason>". Do not tell the user a request is done while it is open, and do not '
                     'dispatch a request before request-restate wrote its one sentence.')
    qs = [q for q in state.get("questions") or [] if isinstance(q, dict) and q.get("status") == "open"]
    if qs:
        lines.append(f"Questions you asked the user and that are still open ({len(qs)}):")
        for q in qs[:limit]:
            lines.append(f"- {q.get('id')} \"{one_line(q.get('text'), 160)}\"")
        if len(qs) > limit:
            lines.append(f"- and {len(qs) - limit} more (orch_state.py question-list '{state_path}')")
        lines.append(f"When the user has answered one, close it: python3 '{st}' question-close '{state_path}' <id> "
                     '--answer "<their answer>" (or --withdrawn "<why it no longer matters>"). A question that '
                     'stays open is unanswered: ask it again at the end of your next report, starting with its id '
                     '("q1: ..."), and never report work as finished while it waits.')
    return lines


# ---- the state file at `on` -------------------------------------------------------------------
# Keys on.sh must never overwrite: they are the Run's memory, not its setup. A second `on` in one
# pane, or an `on` after a compaction, has to leave them exactly as they are.
ON_KEEP = ("dispatches", "requests", "questions", "opened", "autocompact", "gate", "frontier_accepted",
           "context_resets", "started")


def on_write(path, patch):
    """Merge on.sh's top-level keys into the state file. Returns {"resumed", "path", "roster"}.

    Everything in ON_KEEP survives, and roster[] is merged by handle, so a worker's model, effort
    and role are not lost when the roster is listed again. A missing file is created."""
    out = {"resumed": os.path.isfile(path), "path": os.path.abspath(path)}
    if not out["resumed"]:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"started": now_ts(), "dispatches": [], "requests": [], "questions": [],
                       "opened": [], "autocompact": []}, f)

    def mutate(state):
        old = {r.get("handle"): r for r in state.get("roster") or [] if isinstance(r, dict)}
        for key, val in patch.items():
            if key in ON_KEEP or key == "roster":
                continue
            if val not in (None, ""):
                state[key] = val
        merged = []
        for row in patch.get("roster") or []:
            kept = dict(old.get(row.get("handle")) or {})
            kept.update({k: v for k, v in row.items() if v not in (None, "")})
            merged.append(kept)
        if merged or patch.get("roster") is not None:
            state["roster"] = merged
        for key, empty in (("dispatches", []), ("requests", []), ("questions", []),
                           ("opened", []), ("autocompact", [])):
            state.setdefault(key, empty)
        state.setdefault("started", now_ts())
        out["roster"] = len(state.get("roster") or [])
    locked_update(path, mutate)
    return out


# ---- acceptance that runs too long -------------------------------------------------------------
SLOW_ACCEPTANCE_SEC = 60  # an implement Task's acceptance runs three times per Task
SLOW_WINDOW = 5           # how many settled Tasks back the prompt hook looks


def task_title(entry):
    """The Task's own title. The entry's `title` is the tab name, "<worker> · <task title>"."""
    t = str((entry or {}).get("task_title") or "")
    if t:
        return t
    tab = str((entry or {}).get("title") or "")
    return tab.split(" · ", 1)[1] if " · " in tab else tab


def is_verify_title(title):
    """True for a verify Task: the title starts with verify-, in any case.

    The one place that decides it, for settle.sh and for slow_acceptance alike. The value may be a
    tab name that carries the worker in front ("claude-1 · verify-ui"), so the part after the first
    " · " counts too. A Task title that itself holds " · " ("verify-ui · second tab") still wins on
    its own first word."""
    t = str(title or "").strip()
    if t.lower().startswith("verify-"):
        return True
    return " · " in t and t.split(" · ", 1)[1].strip().lower().startswith("verify-")


def slow_acceptance(state, limit=None, window=SLOW_WINDOW):
    """(task id, command, seconds) of the slowest acceptance over the limit, or None.

    Only the last `window` settled Tasks whose title is not verify-* are looked at, because a
    verify Task is allowed to run the whole suite."""
    limit = SLOW_ACCEPTANCE_SEC if limit is None else limit
    rows = [d for d in state.get("dispatches") or []
            if isinstance(d, dict) and d.get("status") == "settled"
            and not is_verify_title(task_title(d))]
    rows.sort(key=lambda d: parse_ts(d.get("settled")) or datetime.datetime.min.replace(
        tzinfo=datetime.timezone.utc))
    worst = None
    for d in rows[-window:]:
        for a in ((d.get("verify") or {}).get("acceptance") or []):
            try:
                secs = float(a.get("durationSec"))
            except (TypeError, ValueError):
                continue
            if secs > limit and (worst is None or secs > worst[2]):
                worst = (str(d.get("task_id")), str(a.get("command") or ""), secs)
    return worst


def slow_acceptance_line(state, limit=None):
    """The one line the prompt hook prints, or '' when the last settled Tasks were fast."""
    worst = slow_acceptance(state, limit)
    if not worst:
        return ""
    task, cmd, secs = worst
    return (f"Slow acceptance: Task {task} ran \"{one_line(cmd, 80)}\" for {secs:.0f}s, over the "
            f"{int(SLOW_ACCEPTANCE_SEC if limit is None else limit)}s limit. The gate runs it three times per "
            "Task, so this costs minutes every time. Put only the tests of the touched modules in the "
            "acceptance of an implement Task. The whole suite goes to verify-regression-<run>, the last "
            "Task of the Run.")


# ---- what the request ledger costs -------------------------------------------------------------
def median(values):
    s = sorted(values)
    if not s:
        return None
    mid = len(s) // 2
    return float(s[mid]) if len(s) % 2 else (s[mid - 1] + s[mid]) / 2.0


def word_count(text):
    return len(str(text or "").split())


def question_open_at(questions, when):
    """True when at least one question was open at that moment.

    A question closed before closed_at existed is read as open until now, which can only raise the
    count. Such entries are reported separately as questionsWithoutCloseTime."""
    for q in questions:
        if not isinstance(q, dict):
            continue
        asked = parse_ts(q.get("at"))
        if asked is None or when is None or asked > when:
            continue
        closed = parse_ts(q.get("closed_at"))
        if q.get("status") == "open" or closed is None or closed > when:
            return True
    return False


def request_stats(state):
    """How much of the ledger is noise: counts, no_work share, word counts, open minutes.

    Measurement only. Nothing here changes the ledger or what it enforces."""
    reqs = [r for r in state.get("requests") or [] if isinstance(r, dict)]
    qs = [q for q in state.get("questions") or [] if isinstance(q, dict)]
    now = parse_ts(now_ts())
    counts = {s: 0 for s in REQUEST_STATUSES}
    no_work_words, other_words, minutes = [], [], []
    unknown_close, opened_with_question, no_work_with_question = 0, 0, 0
    for r in reqs:
        status = str(r.get("status") or "open")
        counts[status] = counts.get(status, 0) + 1
        (no_work_words if status == "no_work" else other_words).append(word_count(r.get("text")))
        opened = parse_ts(r.get("at"))
        if question_open_at(qs, opened):
            opened_with_question += 1
            if status == "no_work":
                no_work_with_question += 1
        closed = parse_ts(r.get("closed_at"))
        end = now if status in OPEN_REQUEST_STATUSES else closed
        if opened is None or end is None:
            unknown_close += 1
        else:
            minutes.append(max(0.0, (end - opened).total_seconds() / 60.0))
    total = len(reqs)
    return {
        "total": total,
        "counts": counts,
        "noWorkShare": round(counts.get("no_work", 0) / total, 3) if total else None,
        "medianWordsNoWork": median(no_work_words),
        "medianWordsOther": median(other_words),
        "openedWhileQuestionOpen": opened_with_question,
        "noWorkOpenedWhileQuestionOpen": no_work_with_question,
        "openMinutesMedian": round(median(minutes), 1) if minutes else None,
        "openMinutesSamples": len(minutes),
        "openMinutesUnknown": unknown_close,
        "questionsWithoutCloseTime": sum(1 for q in qs if q.get("status") != "open"
                                         and not q.get("closed_at")),
        "verify": verify_stats(state),
        "note": (f"Only the last {CLOSED_KEPT} closed requests are kept, so an older Run is not counted. "
                 "A request closed before closed_at existed counts in openMinutesUnknown."),
    }


# ---- the final report --------------------------------------------------------------------------
TIER_ORDER = ("light", "standard", "heavy", "frontier")
# (entry key, label) of every override and accepted reason a dispatch or a settle can store
OVERRIDE_KEYS = (("tier_override", "tier override"), ("role_override", "role override"),
                 ("overlap_override", "overlap override"), ("keep_context", "kept context"),
                 ("frontier_quote", "frontier accepted"), ("send_busy", "sent to a busy terminal"))
VERIFY_KEYS = (("scope_accepted", "scope accepted"), ("partial_accepted", "partial accepted"),
               ("follow_up", "follow-up Task"))


def report_lines(state):
    """The data of the Run's final report, as plain text lines in a stable order (dispatch order)."""
    rows = [d for d in state.get("dispatches") or [] if isinstance(d, dict)]
    cell = lambda v, n=60: one_line(v, n).replace("|", "/") or "-"  # noqa: E731
    out = [f"Tasks ({len(rows)}): task | title | worker | tier | model | effort | attempt | status"]
    for d in rows:
        out.append(" | ".join(cell(v) for v in (d.get("task_id"), task_title(d), d.get("base_title") or d.get("terminal"),
                                                d.get("tier"), d.get("model"), d.get("effort"), d.get("attempt") or 1,
                                                d.get("status"))))
    first = {}
    for d in rows:
        if str(d.get("attempt") or 1) == "1" and d.get("status") in ("settled", "verify_failed"):
            n = first.setdefault(str(d.get("tier") or "-"), [0, 0])
            n[0] += d.get("status") == "settled"
            n[1] += 1
    tiers = [t for t in TIER_ORDER if t in first] + sorted(t for t in first if t not in TIER_ORDER)
    out.append("First-attempt passes by tier: " + (", ".join(f"{t} {first[t][0]}/{first[t][1]}" for t in tiers)
                                                   or "none settled yet"))
    overrides = []
    for d in rows:
        v = d.get("verify") if isinstance(d.get("verify"), dict) else {}
        for src, keys in ((d, OVERRIDE_KEYS), (v, VERIFY_KEYS)):
            for key, label in keys:
                if str(src.get(key) or "").strip():
                    overrides.append(f"- {cell(d.get('task_id'))} {label}: {one_line(src[key], 300)}")
    out.append(f"Overrides and accepted reasons ({len(overrides)}):")
    out += overrides
    code = [d for d in rows if d.get("changes_code") is True and d.get("status") == "settled"
            and not is_verify_title(task_title(d))]
    out.append(f"Verified ({len(code)} Task(s) changed code):")
    for d in code:
        by, waived = d.get("verified_by") or {}, d.get("verify_waived") or {}
        if by:
            how = f"verified by {cell(by.get('worker'))} ({cell(by.get('agent'))}, {cell(by.get('model'))}) in {cell(by.get('task'))}"
        elif waived:
            how = f"not verified, the user said: \"{one_line(waived.get('user_said'), 200)}\""
        else:
            how = "NOT verified"
        out.append(f"- {cell(d.get('task_id'))} {cell(task_title(d))}: {how}")
    allowed = allowed_edits(state)
    out.append(f"Edits the user allowed ({len(allowed)}):")
    out += [f"- {one_line(e.get('path'), 200)} (the user said: \"{one_line(e.get('user_said'), 200)}\")" for e in allowed]
    local = [r for r in state.get("local_tasks") or [] if isinstance(r, dict)]
    out.append(f"Local Tasks ({len(local)}):")  # done by the orchestrator's own subagent, no worker and no gate
    out += [f"- {cell(r.get('id'))} {one_line(r.get('title'), 120)}: {one_line(r.get('result'), 300)}"
            + (f" (report: {one_line(r.get('report'), 200)})" if r.get("report") else "") for r in local]
    gone = [d for d in rows if d.get("status") == "abandoned"]
    out.append(f"Abandoned ({len(gone)}):")
    out += [f"- {cell(d.get('task_id'))} {cell(task_title(d))}: {one_line(d.get('abandon_reason'), 300) or '-'} "
            f"(the user said: \"{one_line(d.get('abandon_user_said'), 200)}\")" for d in gone]
    reqs = [r for r in state.get("requests") or [] if isinstance(r, dict) and r.get("status") in OPEN_REQUEST_STATUSES]
    out.append(f"Requests open or partial ({len(reqs)}):")
    out += [f"- {r.get('id')} [{r.get('status')}] {one_line(r.get('restated') or r.get('text'), 200)}"
            + (f" | missing: {one_line(r.get('note'), 200)}" if r.get("note") else "") for r in reqs]
    qs = [q for q in state.get("questions") or [] if isinstance(q, dict) and q.get("status") == "open"]
    out.append(f"Open questions ({len(qs)}):")
    out += [f"- {q.get('id')} {one_line(q.get('text'), 300)}" for q in qs]
    if not any(d.get("status") == "settled" and task_title(d).strip().lower().startswith("verify-regression-")
               for d in rows):
        out.append("No verify-regression-* Task is settled: dispatch verify-regression-<run> (the whole test suite, "
                   "and every feature of the feature map when the Run changed something a user can see) before "
                   "you report the Run as finished.")
    retried = [d for d in rows if d.get("retry_of") or str(d.get("attempt") or 1) != "1"]
    if retried:
        out.append(f"reflect: {len(retried)} Task(s) needed a retry ("
                   + ", ".join(f"{cell(d.get('task_id'))} retries {cell(d.get('retry_of'))}" for d in retried)
                   + "). Find why each first attempt failed, and fix that cause in the spec, the brief or the skill.")
    return out


# ---- gate snapshot ---------------------------------------------------------------------------
# Workers run as the same OS user in bypass mode, so they can edit this skill's scripts. The
# coordinator therefore freezes the gate scripts once (trust on first use, at the first
# dispatch.sh of a state file) into <state dir>/gate/<manifest hash>/ (read-only files), runs
# settle.sh / verify-checklist.py from that copy, and at every settle compares (a) the copy with
# its own hash and (b) the skill directory with the copy. Any difference fails the Task.
GATE_FILES = ("verify-checklist.py", "checklist_spec.py", "orch_state.py", "settle.sh", "dispatch.sh",
              "orca-done.sh", "mark-item.py", "write-report.py", "init-checklist.py", "scope-check.py",
              "worklog.py", "report_flags.py")


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def gate_manifest(d):
    missing = [n for n in GATE_FILES if not os.path.isfile(os.path.join(d, n))]
    if missing:
        raise FileNotFoundError(f"gate files missing in {d}: {', '.join(missing)}")
    return {n: file_sha(os.path.join(d, n)) for n in GATE_FILES}


def manifest_hash(m):
    return hashlib.sha256(json.dumps(m, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def gate_dir(state_path, h):
    return os.path.join(os.path.dirname(os.path.abspath(state_path)), "gate", h)


def changed(a, b):
    return sorted(n for n in GATE_FILES if a.get(n) != b.get(n))


def gate_snapshot(state_path, src, accept_change=False):
    """Freeze src's gate scripts; return (exit code, result dict)."""
    src = os.path.abspath(src)
    m = gate_manifest(src)
    h = manifest_hash(m)
    prev = load(state_path).get("gate") or {}
    if prev.get("hash") and prev["hash"] != h and not accept_change:
        diff = changed(prev.get("files") or {}, m)
        return 5, {"ok": False, "error": "gate scripts in the skill directory changed since the snapshot "
                   f"{prev['hash'][:12]} ({', '.join(diff)}). If you changed them yourself, rerun with "
                   "--accept-gate-change; otherwise a worker edited them: inspect the diff first."}
    dst = gate_dir(state_path, h)
    if os.path.isdir(dst):
        got = gate_manifest(dst)
        if manifest_hash(got) != h:
            return 6, {"ok": False, "error": f"gate snapshot {dst} was modified ({', '.join(changed(m, got))})"}
    else:
        tmp = f"{dst}.tmp.{os.getpid()}"
        os.makedirs(tmp)
        for n in GATE_FILES:
            shutil.copy2(os.path.join(src, n), os.path.join(tmp, n))
            os.chmod(os.path.join(tmp, n), 0o444)
        os.replace(tmp, dst)
        os.chmod(dst, 0o555)
    if prev.get("hash") != h:
        set_top(state_path, "gate", {"hash": h, "dir": dst, "source": src, "files": m,
                                     "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    return 0, {"ok": True, "hash": h, "dir": dst, "settle": os.path.join(dst, "settle.sh")}


def gate_check(state_path, h, allow_source_change=False):
    """Check the frozen copy h against its own hash and the skill dir against the copy."""
    dst = gate_dir(state_path, h)
    res = {"ok": True, "hash": h, "dir": dst, "errors": [], "warnings": []}
    try:
        got = gate_manifest(dst)
    except FileNotFoundError as e:
        res["errors"].append(str(e))
        got = None
    if got is not None and manifest_hash(got) != h:
        res["errors"].append(f"gate snapshot {dst} was modified after dispatch")
    src = (load(state_path).get("gate") or {}).get("source")
    if got is not None and src:
        try:
            diff = changed(got, gate_manifest(src))
        except FileNotFoundError as e:
            diff = [str(e)]
        if diff:
            msg = (f"gate scripts in the skill directory {src} differ from the snapshot used at dispatch: "
                   f"{', '.join(diff)} (the worker-side gate may have been edited)")
            (res["warnings"] if allow_source_change else res["errors"]).append(msg)
    res["ok"] = not res["errors"]
    return (0 if res["ok"] else 5), res


def extract_id(obj, kind):
    """Find the id of a task, dispatch or run in an Orca --json result, tolerating shape changes."""
    res = obj.get("result", obj) if isinstance(obj, dict) else obj
    if isinstance(res, dict):
        sub = res.get(kind)
        if isinstance(sub, dict) and sub.get("id"):
            return sub["id"]
        for k in (f"{kind}Id", f"{kind}_id"):
            if res.get(k):
                return res[k]
    prefixes = {"task": ("task_",), "dispatch": ("ctx_", "dispatch_", "dsp_"), "run": ("run_",)}[kind]

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                r = walk(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r:
                    return r
        elif isinstance(o, str) and o.startswith(prefixes):
            return o
        return None
    return walk(res)


def parse_done_when(text):
    lines = text.splitlines()
    out, inside = [], False
    for ln in lines:
        if re.match(r"^\s*(#+\s*)?\**done[- ]when\**\s*[:(]?", ln, re.I):
            inside = True
            continue
        if inside:
            m = re.match(r"^\s*(\d+)[.)]\s+(.*\S)", ln)
            if m:
                out.append(m.group(2))
            elif ln.strip() and out and not ln.startswith((" ", "\t")):
                break
    return out


# Every flag of the ledger commands takes the token after it, whatever that token looks like, so a
# text or an id may start with "--". A flag this table does not name is a mistake, never an id.
VALUE_FLAGS = ("--text", "--screen", "--no-screen", "--done", "--partial", "--no-work", "--answer",
               "--withdrawn", "--evidence", "--reason", "--scripts")
BOOL_FLAGS = ("--image", "--open")


def ledger_args(argv, start):
    """(positional ids, {flag: value}) of a ledger command. Raises ValueError on a flag we do not know."""
    ids, flags, i = [], {}, start
    while i < len(argv):
        a = argv[i]
        if a in VALUE_FLAGS:
            if i + 1 >= len(argv):
                raise ValueError(f"{a} needs a value")
            flags[a] = argv[i + 1]
            i += 2
            continue
        if a in BOOL_FLAGS:
            flags[a] = True
            i += 1
            continue
        if a.startswith("--"):
            raise ValueError(f"unknown flag {a} (see the header of orch_state.py)")
        ids.append(a)
        i += 1
    return ids, flags


def ledger_main(cmd, argv):
    """The requests[] and questions[] commands (see this module's docstring)."""
    path = argv[2]
    try:
        ids, flags = ledger_args(argv, 3)
        if cmd == "request-add":
            print(json.dumps(request_add(path, flags.get("--text") or "", "--image" in flags), ensure_ascii=False))
        elif cmd == "question-add":
            rec = question_add(path, flags.get("--text") or "")
            print(json.dumps(rec or {"skipped": "the same question is already recorded"}, ensure_ascii=False))
        elif cmd == "request-restate":
            request_restate(path, ids[0], flags.get("--text"), flags.get("--screen"), flags.get("--no-screen"))
        elif cmd == "request-close":
            given = [s for s in ("done", "partial", "no_work") if "--" + s.replace("_", "-") in flags]
            status = given[0] if len(given) == 1 else None
            note = flags.get("--" + str(status).replace("_", "-")) or ""
            print(json.dumps({"closed": request_close(path, ids, status, note, flags.get("--evidence"))}))
        elif cmd == "request-reopen":
            print(json.dumps({"reopened": request_reopen(path, ids, flags.get("--reason") or "")}))
        elif cmd == "question-close":
            given = [s for s in ("answer", "withdrawn") if "--" + s in flags]
            status = {"answer": "answered", "withdrawn": "withdrawn"}[given[0]] if len(given) == 1 else None
            note = flags.get("--" + given[0]) if given else ""
            print(json.dumps({"closed": question_close(path, ids, status, note or "")}))
        elif cmd == "request-link":
            request_link(path, ids[0], ids[1:])
        elif cmd == "request-check":
            recs, err = request_check(load(path), ids)
            if err:
                print(f"request-check: {err}", file=sys.stderr)
                return 2
            print(json.dumps({"requests": recs}, ensure_ascii=False))
        elif cmd == "request-list":
            only_open = "--open" in flags
            for r in load(path).get("requests") or []:
                if only_open and r.get("status") not in OPEN_REQUEST_STATUSES:
                    continue
                print(f"{r.get('id')}\t{r.get('status')}\t{'image' if r.get('image') else 'no-image'}\t"
                      f"{r.get('restated') or 'NOT RESTATED'}\t{r.get('screen') or '-'}\t"
                      f"{','.join(str(t) for t in r.get('tasks') or []) or '-'}\t{one_line(r.get('text'), 120)}")
        elif cmd == "question-list":
            only_open = "--open" in flags
            for q in load(path).get("questions") or []:
                if only_open and q.get("status") != "open":
                    continue
                print(f"{q.get('id')}\t{q.get('status')}\t{one_line(q.get('text'), 200)}")
        elif cmd == "ledger":
            for line in ledger_lines(load(path), path, flags.get("--scripts") or
                                     os.path.dirname(os.path.abspath(__file__))):
                print(line)
    except ValueError as e:
        print(f"{cmd}: {e}", file=sys.stderr)
        return 2
    except IndexError:
        print(f"{cmd}: an id is required (see the header of orch_state.py)", file=sys.stderr)
        return 2
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd = argv[1]
    if cmd == "get":
        e = find_entry(load(argv[2]), argv[3])
        if e is None:
            return 3
        if len(argv) > 4:
            v = e.get(argv[4])
            if v is None:
                return 4
            print(v if not isinstance(v, (dict, list)) else json.dumps(v))
        else:
            print(json.dumps(e, ensure_ascii=False))
        return 0
    if cmd == "field":
        v = load(argv[2]).get(argv[3])
        if v is None:
            return 4
        print(v if not isinstance(v, (dict, list)) else json.dumps(v))
        return 0
    if cmd == "roster-title":
        for r in roster_rows(load(argv[2])):
            if r.get("handle") == argv[3] and r.get("title"):
                print(r["title"])
                return 0
        return 4
    if cmd == "upsert":
        patch = json.loads(argv[3])
        if not patch.get("task_id"):
            print("upsert: task_id required", file=sys.stderr)
            return 2
        upsert(argv[2], patch)
        return 0
    if cmd == "model-tier":
        print(model_tier(argv[2] if len(argv) > 2 else ""))
        return 0
    if cmd == "worker-info":
        r = roster_entry(load(argv[2]), argv[3])
        print(model_tier(r.get("model")) if argv[4] == "tier" else r.get(argv[4]) or "")
        return 0
    if cmd == "tier-workers":
        for r in roster_rows(load(argv[2])):
            if model_tier(r.get("model")) == argv[3]:
                print(f"{r.get('title') or r.get('handle')} ({r.get('model') or 'unknown'})")
        return 0
    if cmd == "opened-add":
        opts = {"--agent": "", "--title": "", "--model": "", "--effort": ""}
        for k in opts:
            if k in argv[4:]:
                i = argv.index(k, 4)
                opts[k] = argv[i + 1] if i + 1 < len(argv) else ""
        if len(argv) < 4 or not argv[3] or argv[3].startswith("--"):
            print("opened-add: STATE HANDLE is required", file=sys.stderr)
            return 2
        opened_add(argv[2], argv[3], opts["--agent"], opts["--title"], opts["--model"], opts["--effort"],
                   "--failed" in argv[4:])
        return 0
    if cmd in ("retry-check", "keep-context-check", "change-check"):
        def opt(name, default=""):
            return argv[argv.index(name) + 1] if name in argv[:-1] else default
        if cmd == "change-check":
            err = change_error(argv[2] if len(argv) > 2 else "", opt("--template") or None)
        elif cmd == "retry-check":
            err = retry_error(load(argv[2]), opt("--title"), opt("--attempt", "1"), opt("--retry-of"), opt("--own"),
                              opt("--deps"), opt("--task") or None)
        else:
            err = keep_context_error(load(argv[2]), argv[3], opt("--own"), opt("--exclude") or None)
        if err:
            print(err, file=sys.stderr)
            return 2
        return 0
    if cmd == "verify-model-check":
        deps = argv[argv.index("--deps") + 1] if "--deps" in argv[:-1] else ""
        err, warning = verify_model_check(load(argv[2]), argv[3], deps)
        if err:
            print(err, file=sys.stderr)
            return 2
        if warning:
            print(warning)
        return 0
    if cmd == "report":
        for line in report_lines(load(argv[2])):
            print(line)
        return 0
    if cmd == "orca-exe":
        print(orca_exe())
        return 0
    if cmd == "role-workers":
        for r in roster_rows(load(argv[2])):
            if (r.get("role") or "worker") == argv[3]:
                print(f"{r.get('title') or r.get('handle')} ({r.get('model') or 'unknown'})")
        return 0
    if cmd == "planner":
        r, locked = planner(load(argv[2]))
        if r:
            print(f"{r['handle']}\t{r.get('title') or r['handle']}\t{'locked' if locked else 'open'}")
        return 0
    if cmd == "note-autocompact":
        def add(state):
            seen = state.setdefault("autocompact", [])
            if argv[3] not in seen:
                seen.append(argv[3])
        locked_update(argv[2], add)
        return 0
    if cmd == "overlap":
        own = argv[argv.index("--own") + 1] if "--own" in argv[:-1] else ""
        prot = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--protected"]
        task = argv[argv.index("--task") + 1] if "--task" in argv[:-1] else ""
        for line in overlaps(load(argv[2]), task, own, prot):
            print(line)
        return 0
    if cmd == "accept-frontier":
        i = argv.index("--quote") if "--quote" in argv else -1
        try:
            accept_frontier(argv[2], argv[3], argv[i + 1] if 0 <= i < len(argv) - 1 else "")
        except ValueError as e:
            print(f"accept-frontier: {e}", file=sys.stderr)
            return 2
        return 0
    if cmd == "frontier-accepted":
        rec = (load(argv[2]).get("frontier_accepted") or {}).get(str(argv[3]))
        if not rec:
            return 4
        print(rec.get(argv[4], "") if len(argv) > 4 else json.dumps(rec, ensure_ascii=False))
        return 0
    if cmd == "open-dispatches":
        ex = argv[argv.index("--exclude") + 1] if "--exclude" in argv[4:] else None
        for d in open_dispatches(load(argv[2]), argv[3], ex):
            print(f"{d.get('task_id')} ({d.get('title') or 'no title yet'}), status {d.get('status')}, "
                  f"started {d.get('started') or 'unknown'}")
        return 0
    if cmd == "verify-waive":
        said = argv[argv.index("--user-said") + 1] if "--user-said" in argv[3:] and argv.index("--user-said") + 1 < len(argv) else ""
        try:
            verify_waive(argv[2], argv[3] if len(argv) > 3 else "", said)
        except ValueError as e:
            print(f"verify-waive: {e}", file=sys.stderr)
            return 2
        print(json.dumps({"task": argv[3], "verify_waived": True}))
        return 0
    if cmd == "record-verified":
        print(json.dumps({"verified": record_verified(argv[2], argv[3])}))
        return 0
    if cmd == "verify-next":
        line = verify_next_line(load(argv[2]), argv[3])
        if line:
            print(line)
        return 0
    if cmd == "abandon":
        opts = {"--reason": None, "--task": None, "--terminal": None, "--user-said": None}
        for k in opts:
            if k in argv[3:]:
                i = argv.index(k, 3)
                opts[k] = argv[i + 1] if i + 1 < len(argv) else ""
        try:
            hit = abandon(argv[2], opts["--reason"], opts["--task"], opts["--terminal"], "--all" in argv[3:],
                          opts["--user-said"])
        except ValueError as e:
            print(f"abandon: {e}", file=sys.stderr)
            return 2
        print(json.dumps({"abandoned": len(hit), "tasks": hit}))
        return 0
    if cmd in ("method-lines", "local-task"):
        rest = argv[2:] if cmd == "method-lines" else argv[3:]
        opts = {rest[i]: (rest[i + 1] if i + 1 < len(rest) else "") for i in range(0, len(rest), 2)}
        try:
            if cmd == "method-lines":
                for line in method_lines(opts.get("--family"), opts.get("--title"), opts.get("--tier"),
                                         opts.get("--agent"), opts.get("--plugin") == "1", opts.get("--method")):
                    print(line)
            else:
                rec = local_task(argv[2], opts.get("--title"), opts.get("--result"), opts.get("--request"),
                                 opts.get("--no-request"), opts.get("--report"))
                close = ""
                if rec.get("request"):
                    close = (f"python3 {os.path.abspath(__file__)} request-close {argv[2]} {' '.join(rec['request'])} "
                             f"--done \"<what you told the user>\" --evidence \"{rec['id']}: <what a reader can check>\"")
                print(json.dumps({"id": rec["id"], "next": close}, ensure_ascii=False))
        except ValueError as e:
            print(f"{cmd}: {e}", file=sys.stderr)
            return 2
        return 0
    if cmd == "bind-pending":
        bind_pending(argv[2])
        return 0
    if cmd == "allow-edit":
        opts = {"--path": None, "--user-said": None}
        for k in opts:
            if k in argv[3:]:
                i = argv.index(k, 3)
                opts[k] = argv[i + 1] if i + 1 < len(argv) else ""
        try:
            stored = allow_edit(argv[2], opts["--path"], opts["--user-said"])
        except ValueError as e:
            print(f"allow-edit: {e}", file=sys.stderr)
            return 2
        print(json.dumps({"allowed": stored}, ensure_ascii=False))
        return 0
    if cmd == "tasks-since-reset":
        ex = argv[argv.index("--exclude") + 1] if "--exclude" in argv[4:] else None
        print(tasks_since_reset(load(argv[2]), argv[3], ex))
        return 0
    if cmd == "context-reset":
        i = argv.index("--handoff") if "--handoff" in argv[4:] else -1
        context_reset(argv[2], argv[3], argv[i + 1] if 0 <= i < len(argv) - 1 else None)
        return 0
    if cmd == "roster-set":
        opts = {"--model": "", "--effort": "", "--role": ""}
        for k in opts:
            if k in argv[4:]:
                i = argv.index(k, 4)
                opts[k] = argv[i + 1] if i + 1 < len(argv) else ""
        if not opts["--model"] and not opts["--role"]:
            print("roster-set: --model or --role is required", file=sys.stderr)
            return 2
        if opts["--role"] not in ("", "evaluator", "planner", "worker"):
            print(f"roster-set: --role must be evaluator, planner or worker (got '{opts['--role']}')", file=sys.stderr)
            return 2
        if not roster_set(argv[2], argv[3], opts["--model"], opts["--effort"], opts["--role"]):
            print(f"roster-set: no roster entry for {argv[3]}", file=sys.stderr)
            return 3
        return 0
    if cmd in ("request-add", "request-restate", "request-close", "request-reopen", "request-list",
               "request-check", "request-link", "question-add", "question-close", "question-list", "ledger"):
        return ledger_main(cmd, argv)
    if cmd == "on-write":
        try:
            patch = json.loads(argv[3])
        except (IndexError, ValueError) as e:
            print(f"on-write: a JSON object of the top-level keys is required ({e})", file=sys.stderr)
            return 2
        print(json.dumps(on_write(argv[2], patch), ensure_ascii=False))
        return 0
    if cmd == "slow-acceptance":
        limit = os.environ.get("ORCH_SLOW_ACCEPTANCE_SEC")
        try:
            limit = float(limit) if limit else None
        except ValueError:
            limit = None
        line = slow_acceptance_line(load(argv[2]), limit)
        if line:
            print(line)
        return 0
    if cmd == "request-stats":
        print(json.dumps(request_stats(load(argv[2])), ensure_ascii=False, indent=1))
        return 0
    if cmd == "follow-up-check":
        err = follow_up_error(load(argv[2]), argv[3], argv[4])
        if err:
            print(f"follow-up-check: --follow-up {argv[4]}: {err}", file=sys.stderr)
            return 2
        return 0
    if cmd == "extract-id":
        try:
            obj = json.loads(sys.stdin.read())
        except Exception:
            return 3
        v = extract_id(obj, argv[2])
        if not v:
            return 3
        print(v)
        return 0
    if cmd == "parse-done-when":
        for it in parse_done_when(open(argv[2], encoding="utf-8").read()):
            print(it)
        return 0
    if cmd == "gate-snapshot":
        rc, res = gate_snapshot(argv[2], argv[3], "--accept-gate-change" in argv[4:])
        print(json.dumps(res, ensure_ascii=False))
        return rc
    if cmd == "gate-check":
        rc, res = gate_check(argv[2], argv[3], "--allow-gate-change" in argv[4:])
        print(json.dumps(res, ensure_ascii=False))
        return rc
    if cmd == "now":
        print(time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        return 0
    print(f"unknown command {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
