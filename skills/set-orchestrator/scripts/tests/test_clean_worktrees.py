"""A worktree whose branch is merged is removed; anything still in use, dirty or unmerged is kept."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEAN = os.path.join(SCRIPTS, "clean-worktrees.py")


def sh(cwd, *args):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout.strip()


class TestCleanWorktrees(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        sh(self.repo, "git", "init", "-q", "-b", "main")
        sh(self.repo, "git", "config", "user.email", "t@example.com")
        sh(self.repo, "git", "config", "user.name", "t")
        sh(self.repo, "git", "config", "commit.gpgsign", "false")
        self.commit(self.repo, "a.txt", "one")

    def commit(self, cwd, name, text):
        with open(os.path.join(cwd, name), "w") as f:
            f.write(text)
        sh(cwd, "git", "add", name)
        sh(cwd, "git", "commit", "-q", "-m", "add " + name)

    def worktree(self, name, merged=True, work=True):
        path = os.path.join(self.tmp, "wt", name)
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "task/" + name, path)
        if work:
            self.commit(path, name + ".txt", name)
        if merged and work:
            sh(self.repo, "git", "merge", "-q", "--no-ff", "-m", "merge " + name, "task/" + name)
        return path

    def clean(self, *args):
        r = subprocess.run([sys.executable, CLEAN, "--pane", self.repo, *args], capture_output=True, text=True)
        return r

    def result(self, *args):
        r = self.clean(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        return ([os.path.basename(x["path"]) for x in d["removed"]],
                {os.path.basename(x["path"]): x["reason"] for x in d["kept"]})

    def state(self, *entries):
        path = os.path.join(self.tmp, "state.json")
        with open(path, "w") as f:
            json.dump({"run_id": "run_1", "pane_path": self.repo, "dispatches": list(entries)}, f)
        return path

    def branches(self):
        return sh(self.repo, "git", "branch", "--format=%(refname:short)").split()

    def test_a_merged_clean_worktree_and_its_branch_are_removed(self):
        done = self.worktree("done")
        removed, kept = self.result()
        self.assertEqual((removed, kept), (["done"], {}))
        self.assertFalse(os.path.exists(done))
        self.assertNotIn("task/done", self.branches())

    def test_an_unmerged_worktree_is_kept(self):
        path = self.worktree("wip", merged=False)
        removed, kept = self.result()
        self.assertEqual(removed, [])
        self.assertIn("not merged into main", kept["wip"])
        self.assertTrue(os.path.isdir(path))
        self.assertIn("task/wip", self.branches())

    def test_a_merged_worktree_with_uncommitted_or_untracked_files_is_kept(self):
        dirty = self.worktree("dirty")
        with open(os.path.join(dirty, "new.txt"), "w") as f:
            f.write("not committed")
        removed, kept = self.result()
        self.assertEqual(removed, [])
        self.assertIn("modified or untracked", kept["dirty"])
        self.assertTrue(os.path.isfile(os.path.join(dirty, "new.txt")))

    def test_ignored_files_do_not_keep_a_merged_worktree(self):
        self.commit(self.repo, ".gitignore", "deps/\n")
        path = self.worktree("withdeps")
        os.makedirs(os.path.join(path, "deps"))
        with open(os.path.join(path, "deps", "x"), "w") as f:
            f.write("installed")
        removed, kept = self.result()
        self.assertEqual(removed, ["withdeps"], kept)
        self.assertFalse(os.path.exists(path))

    def test_a_worktree_that_an_open_task_names_is_kept(self):
        path = self.worktree("busy")
        spec = os.path.join(self.tmp, "spec.json")
        with open(spec, "w") as f:
            json.dump({"acceptanceCommands": ["cd " + path + " && true"]}, f)
        state = self.state({"task_id": "t1", "status": "active", "spec_path": spec})
        removed, kept = self.result("--state", state)
        self.assertEqual(removed, [])
        self.assertEqual(kept["busy"], "an open Task names it")
        settled = self.state({"task_id": "t1", "status": "settled", "spec_path": spec})
        self.assertEqual(self.result("--state", settled)[0], ["busy"])

    def test_a_fresh_worktree_without_a_commit_is_kept_unless_the_state_shows_no_task(self):
        path = self.worktree("fresh", work=False)
        removed, kept = self.result()
        self.assertEqual(removed, [])
        self.assertIn("no commit yet", kept["fresh"])
        named = self.state({"task_id": "t1", "status": "dispatched", "ownership": "task/fresh"})
        self.assertEqual(self.result("--state", named)[1]["fresh"], "an open Task names it")
        self.assertTrue(os.path.isdir(path))

    def test_a_worktree_that_another_worktree_links_into_is_kept(self):
        self.commit(self.repo, ".gitignore", "deps\n")
        shared = self.worktree("shared")
        os.makedirs(os.path.join(shared, "deps"))
        user = self.worktree("user", merged=False)
        os.symlink(os.path.join(shared, "deps"), os.path.join(user, "deps"))
        removed, kept = self.result()
        self.assertEqual(removed, [])
        self.assertIn("symbolic link into it", kept["shared"])
        self.assertTrue(os.path.isdir(shared))

    def test_a_branch_merged_only_into_the_remote_default_branch_counts(self):
        origin = os.path.join(self.tmp, "origin.git")
        sh(self.tmp, "git", "clone", "-q", "--bare", self.repo, origin)
        sh(self.repo, "git", "remote", "add", "origin", origin)
        path = self.worktree("pushed", merged=False)
        sh(self.repo, "git", "push", "-q", "origin", "task/pushed:main")  # merged on the remote, local main is behind
        sh(self.repo, "git", "fetch", "-q", "origin")
        sh(self.repo, "git", "remote", "set-head", "origin", "main")
        self.assertIn("no commit yet", self.result()[1]["pushed"])  # the tip of a base, and no state to decide
        removed, kept = self.result("--state", self.state())
        self.assertEqual(removed, ["pushed"], kept)
        self.assertFalse(os.path.exists(path))
        self.assertIn("task/pushed", self.branches())  # git keeps a branch that local main does not hold

    def detached(self, name, merged=True):
        """A worktree on no branch, like an old deploy checkout."""
        path = os.path.join(self.tmp, "wt", name)
        if merged:
            ref = sh(self.repo, "git", "rev-parse", "HEAD")
        else:
            sh(self.repo, "git", "worktree", "add", "-q", "-b", "side/" + name, path + "-tmp")
            self.commit(path + "-tmp", name + ".txt", name)
            ref = sh(path + "-tmp", "git", "rev-parse", "HEAD")
            sh(self.repo, "git", "worktree", "remove", path + "-tmp")
        sh(self.repo, "git", "worktree", "add", "-q", "--detach", path, ref)
        return path

    def test_a_detached_worktree_is_kept_without_the_flag(self):
        path = self.detached("deploy")
        removed, kept = self.result()
        self.assertEqual(removed, [])
        self.assertIn("--detached", kept["deploy"])
        self.assertTrue(os.path.isdir(path))

    def test_a_merged_clean_unused_detached_worktree_goes_with_the_flag(self):
        path = self.detached("deploy")
        removed, kept = self.result("--detached")
        self.assertEqual(removed, ["deploy"], kept)
        self.assertFalse(os.path.exists(path))

    def test_an_unmerged_detached_worktree_is_kept(self):
        self.detached("ahead", merged=False)
        removed, kept = self.result("--detached")
        self.assertEqual(removed, [])
        self.assertIn("detached HEAD is not merged", kept["ahead"])

    def test_a_dirty_or_named_or_linked_detached_worktree_is_kept(self):
        dirty = self.detached("dirty")
        with open(os.path.join(dirty, "new.txt"), "w") as f:
            f.write("not committed")
        named = self.detached("named")
        state = self.state({"task_id": "t1", "status": "active", "ownership": named})
        removed, kept = self.result("--detached", "--state", state)
        self.assertEqual(removed, [])
        self.assertIn("modified or untracked", kept["dirty"])
        self.assertEqual(kept["named"], "an open Task names it")

    def test_a_process_working_inside_a_detached_worktree_keeps_it(self):
        path = self.detached("inuse")
        r = subprocess.run([sys.executable, CLEAN, "--pane", self.repo, "--detached", "--dry-run"],
                           cwd=path, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        kept = {os.path.basename(x["path"]): x["reason"] for x in d["kept"]}
        self.assertEqual(d["removed"], [])
        self.assertIn("inuse", kept)
        self.assertTrue("process" in kept["inuse"] or "cannot tell" in kept["inuse"], kept["inuse"])

    def test_a_listing_that_shows_only_this_process_family_keeps_every_detached_worktree(self):
        """A sandbox hands lsof the caller's own family and no error, which is not an answer."""
        path = self.detached("deploy")
        fake = os.path.join(self.tmp, "bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "lsof"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n"
                    'printf "p$PPID\\nR1\\nu%s\\nfcwd\\nn/\\n" "$(id -u)"\n')
        os.chmod(os.path.join(fake, "lsof"), 0o755)
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ["PATH"])
        r = subprocess.run([sys.executable, CLEAN, "--pane", self.repo, "--detached"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        kept = {os.path.basename(x["path"]): x["reason"] for x in d["kept"]}
        self.assertEqual(d["removed"], [], d)
        self.assertIn("sandbox", kept["deploy"])
        self.assertIn("rerun outside", kept["deploy"])
        self.assertTrue(os.path.isdir(path))

    def test_a_detached_worktree_in_the_middle_of_a_git_operation_is_kept(self):
        head = sh(self.repo, "git", "rev-parse", "HEAD")
        self.commit(self.repo, "b.txt", "two")
        bisect = self.detached("bisecting")
        sh(bisect, "git", "bisect", "start", "HEAD", head)
        merging = self.detached("merging")
        with open(sh(merging, "git", "rev-parse", "--git-path", "MERGE_HEAD"), "w") as f:
            f.write(head + "\n")
        removed, kept = self.result("--detached")
        self.assertEqual(removed, [], kept)
        self.assertIn("git operation is in progress", kept["bisecting"])
        self.assertIn("MERGE_HEAD", kept["merging"])

    def test_the_brief_line_never_counts_a_detached_worktree(self):
        self.detached("deploy")
        self.assertEqual(self.clean("--brief", "--detached").stdout, "")
        self.worktree("done")
        out = self.clean("--brief", "--detached").stdout.strip()
        self.assertIn("1 worktree(s) are merged", out)

    def test_an_explicit_base_must_exist(self):
        self.assertEqual(self.clean("--base", "nope").returncode, 2)

    def test_dry_run_removes_nothing(self):
        path = self.worktree("done")
        removed, _ = self.result("--dry-run")
        self.assertEqual(removed, ["done"])
        self.assertTrue(os.path.isdir(path))
        self.assertIn("task/done", self.branches())

    def test_brief_prints_one_line_only_when_something_can_go(self):
        self.assertEqual(self.clean("--brief").stdout, "")
        self.worktree("wip", merged=False)
        self.assertEqual(self.clean("--brief").stdout, "")
        path = self.worktree("done")
        out = self.clean("--brief").stdout.strip()
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("1 worktree(s) are merged into main", out)
        self.assertIn("clean-worktrees.py", out)
        self.assertTrue(os.path.isdir(path))

    def test_brief_is_silent_outside_a_git_checkout(self):
        r = subprocess.run([sys.executable, CLEAN, "--pane", self.tmp, "--brief"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = subprocess.run([sys.executable, CLEAN, "--pane", self.tmp], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
