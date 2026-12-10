#!/usr/bin/env python3
"""Remove the git worktrees of Task branches that are merged, so finished work leaves no litter.

Usage:
  clean-worktrees.py --pane <repo or worktree dir> [--base <branch>] [--state <state file>]
                     [--dry-run] [--brief]

A worktree is removed (git worktree remove, then git branch -d) only when ALL of these hold:
  - it is not the main checkout and not the pane itself
  - it is on a branch, and that branch is an ancestor of the base branch (merged). The base is
    --base, else the branch of the main checkout. A squash merge is not an ancestor: such a
    worktree is kept and listed, remove it by hand after you checked the merge
  - the branch has at least one commit of its own history behind the base tip, or equals an older
    base commit. A branch that points at the base tip itself may be a Task that has not committed
    yet, so it is kept while an open Task names it (see the next point) and removed otherwise
  - it has no modified and no untracked file (ignored files such as installed packages do not count)
  - no open Task uses it: with --state, no dispatches[] entry in status dispatched or active names
    its path or its branch in its spec, checklist, ownership or title
  - no other worktree holds a symbolic link into it (workers link installed packages across
    worktrees: removing the target would break the other one)
Nothing is forced: no --force, no branch -D. A removal that git refuses is reported and kept.

Output: JSON {"base", "removed": [{path, branch}], "kept": [{path, branch, reason}]}.
--brief prints one line and only when a merged worktree can be removed (for the hooks), with
--dry-run implied. Exit 0, or 2 for bad input.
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pane", required=True)
    ap.add_argument("--base")
    ap.add_argument("--state")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--brief", action="store_true")
    a = ap.parse_args()
    dry = a.dry_run or a.brief

    rows = worktrees(a.pane)
    if not rows:
        if a.brief:
            return 0
        print(f"clean-worktrees: {a.pane} is not a git checkout", file=sys.stderr)
        return 2
    main_wt = rows[0]
    base = a.base or main_wt.get("branch")
    if not base or git(a.pane, "rev-parse", "--verify", "--quiet", base + "^{commit}")[0] != 0:
        if a.brief:
            return 0
        print("clean-worktrees: no base branch (the main checkout is detached): pass --base <branch>", file=sys.stderr)
        return 2
    base_tip = git(a.pane, "rev-parse", base)[1]
    pane_real = os.path.realpath(a.pane)
    busy = open_task_text(a.state) if a.state else ""
    out = {"base": base, "removed": [], "kept": []}

    def keep(w, reason):
        out["kept"].append({"path": w["path"], "branch": w.get("branch"), "reason": reason})

    for w in rows[1:]:
        path, branch = w["path"], w.get("branch")
        real = os.path.realpath(path)
        if real == pane_real or pane_real.startswith(real + os.sep):
            keep(w, "this is the pane")
        elif w.get("bare") or w.get("locked"):
            keep(w, "locked or bare")
        elif not branch:
            keep(w, "detached HEAD: no branch to check")
        elif branch == base:
            keep(w, "it is on the base branch")
        elif not os.path.isdir(path):
            keep(w, "directory is gone: run git worktree prune")
        elif git(a.pane, "merge-base", "--is-ancestor", branch, base)[0] != 0:
            keep(w, f"not merged into {base} (a squash merge does not count: check it, then remove by hand)")
        elif busy and (path in busy or real in busy or branch in busy):
            keep(w, "an open Task names it")
        elif w.get("head") == base_tip and not a.state:
            keep(w, f"points at the tip of {base}: it may be a Task that has no commit yet (pass --state to decide)")
        elif git(path, "status", "--porcelain")[1]:
            keep(w, "has modified or untracked files")
        else:
            link = links_into(path, [r["path"] for r in rows if r["path"] != path])
            if link:
                keep(w, f"{link} is a symbolic link into it")
            elif dry:
                out["removed"].append({"path": path, "branch": branch, "dry_run": True})
            else:
                rc, _, err = git(a.pane, "worktree", "remove", path)
                if rc != 0:
                    keep(w, "git worktree remove refused: " + err[:200])
                    continue
                rc, _, err = git(a.pane, "branch", "-d", branch)
                item = {"path": path, "branch": branch}
                if rc != 0:
                    item["branch_kept"] = err[:200]
                out["removed"].append(item)

    if a.brief:
        n = len(out["removed"])
        if n:
            names = ", ".join(os.path.basename(r["path"]) for r in out["removed"][:5])
            cmd = f"python3 '{os.path.abspath(__file__)}' --pane '{a.pane}'" + (f" --state '{a.state}'" if a.state else "")
            print(f"Merged worktrees: {n} worktree(s) are merged into {base} and unused ({names}"
                  f"{', ...' if n > 5 else ''}). The user decided that a merged worktree is removed: run {cmd}")
        return 0
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
