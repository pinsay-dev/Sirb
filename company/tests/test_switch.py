"""lib/state_switch.py: `company state switch` (the CEO's one step to recorded state: import, untrack, links,
`state: v2`, one commit, never pushed) and `company state adopt <branch>` (a branch's work-folder changes move to
the data repo so it merges into the switched main cleanly). Throwaway repos only."""
import hermetic  # noqa: F401  (first: isolates machine state)
import glob
import os
import subprocess
import unittest

from test_import import B, GIT, company, fixture, porcelain, write
import compat  # noqa: E402
import state  # noqa: E402  (test_import put lib/ on sys.path)


def git(root, *args):
    return subprocess.run(["git", "-C", root, *GIT, *args], capture_output=True, text=True)


class SwitchTest(unittest.TestCase):
    def setUp(self):
        self.root, self.data, self.name = fixture(self)
        state.set_data_dir(self.name, self.data)

    def test_without_yes_nothing_changes(self):
        head, before = git(self.root, "rev-parse", "HEAD").stdout, porcelain(self.root)
        r = company(self.root, "state", "switch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Nothing changed. Run `company state switch --yes` to do it.", r.stdout)
        self.assertEqual((git(self.root, "rev-parse", "HEAD").stdout, porcelain(self.root)), (head, before))
        self.assertFalse(os.path.exists(self.data))

    def test_switch_makes_one_commit_and_links(self):
        head = git(self.root, "rev-parse", "HEAD").stdout.strip()
        r = company(self.root, "state", "switch", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(git(self.root, "rev-parse", "HEAD~1").stdout.strip(), head)
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").stdout.strip(),
                         "company: switch state to v2 (data repo %s)" % self.data)
        self.assertEqual(git(self.root, "status", "--porcelain").stdout, "")
        self.assertEqual(git(self.root, "ls-files", "company/work", "company/handoffs", "company/STATUS.md").stdout, "")
        for name in ("work", "handoffs"):
            link = os.path.join(self.root, "company", name)
            self.assertTrue(compat.is_dir_link(link), name)
            self.assertEqual(os.path.normcase(compat.read_dir_link(link)), os.path.normcase(os.path.join(self.data, name)))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "company", "work", B, "SPEC.md")))
        if not compat.IS_WIN:  # Windows without developer mode makes no file symlink: the board is read from the data repo
            self.assertEqual(os.readlink(os.path.join(self.root, "company", "STATUS.md")),
                             os.path.join(self.data, "views", "STATUS.md"))
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            self.assertIn("\nstate: v2\n", f.read())
        with open(os.path.join(self.root, ".gitignore")) as f:
            gi = f.read()
        for line in ("/company/work\n", "/company/handoffs\n", "/company/STATUS.md\n"):
            self.assertIn(line, gi)
        kept = glob.glob(os.path.join(os.environ["COMPANY_STATE_DIR"], "products", state.slug(self.name),
                                      "before-v2-*", "work", B, "SPEC.md"))
        self.assertEqual(len(kept), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.data, "STATUS-before-v2.md")))
        self.assertIn("state: v2", company(self.root, "state", "show").stdout)
        self.assertEqual(company(self.root, "state", "doctor").returncode, 0)
        self.assertEqual(git(self.data, "status", "--porcelain").stdout, "")      # the sync committed the data repo
        self.assertEqual(git(self.root, "remote").stdout, "")
        again = company(self.root, "state", "switch", "--yes")
        self.assertEqual(again.returncode, 1)
        self.assertIn("already on `state: v2`", again.stdout)

    def test_refuses_dirty_tree(self):
        write(os.path.join(self.root, "company", "company.yml"), "product: %s\nroles: {}\n# edited\n" % self.name)
        r = company(self.root, "state", "switch", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted changes to tracked files", r.stdout)

    def test_open_branch_refuses_then_adopt_brings_it_in(self):
        wt = self.root + "-wt"
        self.addCleanup(subprocess.run, ["rm", "-rf", wt])
        git(self.root, "worktree", "add", "-q", "-b", "task/beta", wt)
        write(os.path.join(wt, "company", "work", B, "tasks", "T02.status.md"), "T02 done on the branch\n")
        write(os.path.join(wt, "company", "work", B, "NOTES.md"), "new on the branch\n")
        write(os.path.join(wt, "app.txt"), "product code\n")
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "-m", "T02: work")
        r = company(self.root, "state", "switch", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("(task/beta) changes 2 work-folder file(s)", r.stdout)
        self.assertEqual(company(self.root, "state", "adopt", "task/beta").returncode, 1)   # not v2 yet
        r = company(self.root, "state", "switch", "--yes", "--force-open")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = company(self.root, "state", "adopt", "task/beta")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("adopted 2 file(s) from task/beta", r.stdout)
        with open(os.path.join(self.data, "work", B, "tasks", "T02.status.md")) as f:
            self.assertEqual(f.read(), "T02 done on the branch\n")
        self.assertTrue(os.path.isfile(os.path.join(self.data, "work", B, "NOTES.md")))
        self.assertEqual(git(wt, "log", "-1", "--format=%s").stdout.strip(),
                         "company: work-folder changes moved to the data repo (company state adopt)")
        self.assertEqual(git(self.root, "diff", "--name-only", "main...task/beta").stdout.strip(), "app.txt")
        m = git(self.root, "merge", "--no-edit", "-q", "task/beta")
        self.assertEqual(m.returncode, 0, m.stdout + m.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.root, "app.txt")))
        self.assertEqual(git(self.root, "ls-files", "company/work").stdout, "")
        r = company(self.root, "state", "adopt", "task/beta")
        self.assertIn("nothing to adopt", r.stdout)

    def test_adopt_never_overwrites_a_data_repo_change(self):
        wt = self.root + "-wt"
        self.addCleanup(subprocess.run, ["rm", "-rf", wt])
        git(self.root, "worktree", "add", "-q", "-b", "task/x", wt)
        write(os.path.join(wt, "company", "work", B, "SPEC.md"), "branch version\n")
        git(wt, "commit", "-qam", "spec on the branch")
        self.assertEqual(company(self.root, "state", "switch", "--yes", "--force-open").returncode, 0)
        write(os.path.join(self.data, "work", B, "SPEC.md"), "edited after the switch\n")
        r = company(self.root, "state", "adopt", "task/x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("company/work/%s/SPEC.md" % B, r.stdout)
        with open(os.path.join(self.data, "work", B, "SPEC.md")) as f:
            self.assertEqual(f.read(), "edited after the switch\n")


class AdoptPathTest(unittest.TestCase):
    def test_unsafe_destinations(self):
        import tempfile
        import state_switch
        data = os.path.realpath(tempfile.mkdtemp(prefix="company-adopt-"))
        out = os.path.realpath(tempfile.mkdtemp(prefix="company-adopt-out-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", data, out])
        os.makedirs(os.path.join(data, "work", "f"))
        os.symlink(out, os.path.join(data, "work", "link"))
        self.assertFalse(state_switch._unsafe_dst(data, "company/work/f/SPEC.md"))
        self.assertFalse(state_switch._unsafe_dst(data, "company/work/new/SPEC.md"))
        for bad in ("company/work/../../x", "company/work/f/../../../x", "company/work//x", "company/work/./x",
                    "company/work/link/x", "company/work/f/a\nb"):
            self.assertTrue(state_switch._unsafe_dst(data, bad), bad)


if __name__ == "__main__":
    unittest.main()
