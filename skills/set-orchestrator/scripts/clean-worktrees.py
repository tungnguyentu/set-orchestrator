#!/usr/bin/env python3
"""Remove the git worktrees of Task branches that are merged, so finished work leaves no litter.

Usage:
  clean-worktrees.py --pane <repo or worktree dir> [--base <branch>]... [--state <state file>]
                     [--dry-run] [--brief] [--detached]

A worktree is removed (git worktree remove, then git branch -d) only when ALL of these hold:
  - it is not the main checkout and not the pane itself
  - it is on a branch, and that branch is an ancestor of a base branch (merged). The bases are
    every --base, else: the branch of the main checkout, the default branch (main or master), and
    the remote default branch (origin/HEAD, as last fetched: a local main can be behind the branch
    that the Tasks were merged and pushed to). A squash merge is not an ancestor: such a worktree
    is kept and listed, remove it by hand after you checked the merge
  - a branch that points at a base tip itself may be a Task that has no commit yet: without
    --state it is kept, with --state it is kept while an open Task names it (see below)
  - it has no modified and no untracked file (ignored files such as installed packages do not count)
  - no open Task uses it: with --state, no dispatches[] entry in status dispatched or active names
    its path or its branch in its spec, checklist, ownership or title
  - no other worktree holds a symbolic link into it (workers link installed packages across
    worktrees: removing the target would break the other one)
Nothing is forced: no --force, no branch -D. A removal that git refuses is reported and kept.

--detached also removes a worktree that is on no branch, such as an old deploy checkout under /tmp.
Without the flag such a worktree is always kept, which is the behaviour this script had. With it,
the worktree goes only when ALL of these hold: its HEAD is an ancestor of a base branch, it is
clean, no bisect, rebase, merge, cherry-pick or revert is in progress in it, no open Task names it,
no other worktree links into it, and no running process has its current directory inside it. That
last check uses /proc where it exists and `lsof` otherwise. A sandbox hands `lsof` only the caller's
own family and reports no error, so the listing counts only when it also holds a process of this
user that is neither an ancestor nor a descendant of this one. Without that proof the worktree is
kept and the reason says to rerun outside the sandbox. There is no branch to delete.

Output: JSON {"bases", "removed": [{path, branch, merged_into}], "kept": [{path, branch, reason}]}.
--brief prints one line and only when a merged worktree can be removed (for the hooks), with
--dry-run implied. The --brief line never counts a detached worktree, because removing one is a
decision the user makes with --detached and not a reminder. Exit 0, or 2 for bad input.
"""
import argparse, json, os, subprocess, sys


def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def worktrees(repo):
    rc, out, _ = git(repo, "worktree", "list", "--porcelain")
    if rc != 0:
        return []
    rows, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                rows.append(cur)
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = line[9:]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].replace("refs/heads/", "", 1)
        elif line.startswith("HEAD "):
            cur["head"] = line[5:]
        elif line in ("bare", "detached", "locked") or line.startswith("locked "):
            cur[line.split()[0]] = True
    return rows


def open_task_text(state):
    """Text of every open Task (title, ownership, spec, checklist), to see which worktree it names."""
    try:
        with open(state, encoding="utf-8") as f:
            st = json.load(f) or {}
    except Exception:
        return ""
    parts = []
    for e in st.get("dispatches") or []:
        if e.get("status") not in ("dispatched", "active"):
            continue
        parts += [str(e.get("base_title") or ""), str(e.get("title") or ""), str(e.get("ownership") or "")]
        for key in ("spec_path", "checklist"):
            try:
                with open(e.get(key) or "", encoding="utf-8") as f:
                    parts.append(f.read(400_000))
            except Exception:
                pass
    return "\n".join(parts)


def links_into(target, others):
    """A path in another worktree (top two levels) that is a symbolic link into target, or ''."""
    target = os.path.realpath(target) + os.sep
    for other in others:
        try:
            level1 = [os.path.join(other, n) for n in os.listdir(other)]
        except OSError:
            continue
        level2 = []
        for p in level1:
            if os.path.isdir(p) and not os.path.islink(p) and os.path.basename(p) != ".git":
                try:
                    level2 += [os.path.join(p, n) for n in os.listdir(p)]
                except OSError:
                    pass
        for p in level1 + level2:
            if os.path.islink(p) and (os.path.realpath(p) + os.sep).startswith(target):
                return p
    return ""


def process_cwds():
    """[(pid, ppid, uid, cwd)] of the running processes, or None when they cannot be listed here."""
    if os.path.isdir("/proc"):
        rows = []
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open(os.path.join("/proc", name, "stat"), encoding="utf-8", errors="replace") as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
                uid = os.stat(os.path.join("/proc", name)).st_uid
                cwd = os.path.realpath(os.readlink(os.path.join("/proc", name, "cwd")))
            except (OSError, ValueError, IndexError):
                continue
            rows.append((int(name), ppid, uid, cwd))
        return rows or None
    try:
        r = subprocess.run(["lsof", "-a", "-d", "cwd", "-F", "pRun"], capture_output=True, text=True, timeout=30)
    except Exception:
        return None
    rows, pid, ppid, uid = [], None, None, None
    for line in (r.stdout or "").splitlines():
        tag, value = line[:1], line[1:]
        if tag == "p" and value.isdigit():
            pid, ppid, uid = int(value), None, None
        elif tag == "R" and value.lstrip("-").isdigit():
            ppid = int(value)
        elif tag == "u" and value.isdigit():
            uid = int(value)
        elif tag == "n" and pid is not None:
            rows.append((pid, ppid if ppid is not None else 0, uid if uid is not None else -1,
                         os.path.realpath(value)))
    return rows or None


def sees_other_processes(listing):
    """True when the listing holds a process of this user outside this process's own family.

    A sandbox hands lsof only the caller's own family and reports no error, so a listing that shows
    this process proves nothing. Only a stranger in it proves that the question can be answered."""
    if not listing:
        return False
    me, uid = os.getpid(), os.getuid()
    parent = {}
    for pid, ppid, _, _ in listing:
        parent.setdefault(pid, ppid)
    if me not in parent:
        return False
    family, cur = set(), me
    while cur and cur not in family:
        family.add(cur)
        cur = parent.get(cur, 0)
    grew = True
    while grew:
        grew = False
        for pid, ppid, _, _ in listing:
            if ppid in family and pid not in family:
                family.add(pid)
                grew = True
    return any(pid not in family and u == uid for pid, _, u, _ in listing)


def works_inside(path, listing):
    """True, False, or None when the listing cannot be trusted to answer it."""
    if not sees_other_processes(listing):
        return None
    target = os.path.realpath(path)
    return any(cwd == target or cwd.startswith(target + os.sep) for _, _, _, cwd in listing)


# A worktree in the middle of one of these holds work that only the person who started it can finish
IN_PROGRESS = ("BISECT_LOG", "rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD",
               "REVERT_HEAD")


def git_op_in_progress(path):
    """The name of the git operation this worktree is in the middle of, or ''."""
    for name in IN_PROGRESS:
        rc, out, _ = git(path, "rev-parse", "--git-path", name)
        if rc == 0 and out and os.path.exists(out if os.path.isabs(out) else os.path.join(path, out)):
            return name
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pane", required=True)
    ap.add_argument("--base", action="append", default=[])
    ap.add_argument("--state")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--detached", action="store_true",
                    help="also remove a clean, unused worktree that is on no branch and whose HEAD is merged")
    a = ap.parse_args()
    dry = a.dry_run or a.brief
    detached = a.detached and not a.brief  # the --brief line never counts a detached worktree

    rows = worktrees(a.pane)
    if not rows:
        if a.brief:
            return 0
        print(f"clean-worktrees: {a.pane} is not a git checkout", file=sys.stderr)
        return 2
    main_wt = rows[0]
    wanted = a.base or [main_wt.get("branch"), "main", "master",
                        git(a.pane, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")[1]]
    bases = []
    for b in wanted:
        if b and b not in bases and git(a.pane, "rev-parse", "--verify", "--quiet", b + "^{commit}")[0] == 0:
            bases.append(b)
    if not bases or (a.base and len(bases) != len(a.base)):
        if a.brief:
            return 0
        print("clean-worktrees: no usable base branch: pass --base <branch> that exists", file=sys.stderr)
        return 2
    tips = {git(a.pane, "rev-parse", b)[1] for b in bases}

    def merged_into(branch):
        return next((b for b in bases if git(a.pane, "merge-base", "--is-ancestor", branch, b)[0] == 0), "")

    pane_real = os.path.realpath(a.pane)
    busy = open_task_text(a.state) if a.state else ""
    out = {"bases": bases, "removed": [], "kept": []}

    def keep(w, reason):
        out["kept"].append({"path": w["path"], "branch": w.get("branch"), "reason": reason})

    listing = process_cwds() if detached else None

    def in_use(path, real):
        """The reason this worktree is still in use, or '' when nothing holds it."""
        if busy and (path in busy or real in busy):
            return "an open Task names it"
        if git(path, "status", "--porcelain")[1]:
            return "has modified or untracked files"
        link = links_into(path, [r["path"] for r in rows if r["path"] != path])
        if link:
            return f"{link} is a symbolic link into it"
        op = git_op_in_progress(path)
        if op:
            return f"a git operation is in progress in it ({op})"
        return ""

    for w in rows[1:]:
        path, branch = w["path"], w.get("branch")
        real = os.path.realpath(path)
        if real == pane_real or pane_real.startswith(real + os.sep):
            keep(w, "this is the pane")
        elif w.get("bare") or w.get("locked"):
            keep(w, "locked or bare")
        elif not branch and not detached:
            keep(w, "detached HEAD: pass --detached to consider it")
        elif not branch:
            head = w.get("head") or ""
            into = next((b for b in bases if head and git(a.pane, "merge-base", "--is-ancestor", head, b)[0] == 0), "")
            busy_reason = in_use(path, real)
            if not os.path.isdir(path):
                keep(w, "directory is gone: run git worktree prune")
            elif not into:
                keep(w, f"detached HEAD is not merged into {' or '.join(bases)}")
            elif busy_reason:
                keep(w, busy_reason)
            else:
                inside = works_inside(path, listing)
                if inside is None:
                    keep(w, "the process listing is limited to this process family (a sandbox), so a "
                            "process working in it would not show: rerun outside the sandbox")
                elif inside:
                    keep(w, "a running process has its current directory inside it")
                elif dry:
                    out["removed"].append({"path": path, "branch": None, "merged_into": into, "dry_run": True})
                else:
                    rc, _, err = git(a.pane, "worktree", "remove", path)
                    if rc != 0:
                        keep(w, "git worktree remove refused: " + err[:200])
                    else:
                        out["removed"].append({"path": path, "branch": None, "merged_into": into})
        elif branch in bases:
            keep(w, "it is on a base branch")
        elif not os.path.isdir(path):
            keep(w, "directory is gone: run git worktree prune")
        elif not merged_into(branch):
            keep(w, f"not merged into {' or '.join(bases)} (a squash merge does not count: check it, then remove by hand)")
        elif busy and (path in busy or real in busy or branch in busy):
            keep(w, "an open Task names it")
        elif w.get("head") in tips and not a.state:
            keep(w, "points at the tip of a base branch: it may be a Task that has no commit yet (pass --state to decide)")
        elif git(path, "status", "--porcelain")[1]:
            keep(w, "has modified or untracked files")
        else:
            link = links_into(path, [r["path"] for r in rows if r["path"] != path])
            if link:
                keep(w, f"{link} is a symbolic link into it")
            elif dry:
                out["removed"].append({"path": path, "branch": branch, "merged_into": merged_into(branch), "dry_run": True})
            else:
                rc, _, err = git(a.pane, "worktree", "remove", path)
                if rc != 0:
                    keep(w, "git worktree remove refused: " + err[:200])
                    continue
                into = merged_into(branch)
                rc, _, err = git(a.pane, "branch", "-d", branch)
                item = {"path": path, "branch": branch, "merged_into": into}
                if rc != 0:
                    item["branch_kept"] = err[:200]
                out["removed"].append(item)

    if a.brief:
        n = len(out["removed"])
        if n:
            names = ", ".join(os.path.basename(r["path"]) for r in out["removed"][:5])
            cmd = f"python3 '{os.path.abspath(__file__)}' --pane '{a.pane}'" + (f" --state '{a.state}'" if a.state else "")
            print(f"Merged worktrees: {n} worktree(s) are merged into {' or '.join(bases)} and unused ({names}"
                  f"{', ...' if n > 5 else ''}). The user decided that a merged worktree is removed: run {cmd}")
        return 0
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
