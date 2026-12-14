"""lib/datarepo.py: the data repo (init), the company/work and company/handoffs symlinks in every checkout (SPEC
Acceptance 5), the v2 .gitignore lines, and the generated views (STATUS.md, RUNS.md)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import compat  # noqa: E402
import datarepo  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")
WORK = "2026-11-18-demo"
GIT = ["-c", "user.name=t", "-c", "user.email=t@t"]


def run(root, *args):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    for k in ("COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_RUN"):
        env.pop(k, None)
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env)


class Base(unittest.TestCase):
    def make(self, v2=True, tracked_work=False):
        root = os.path.realpath(tempfile.mkdtemp(prefix="company-dr-"))
        data = os.path.realpath(tempfile.mkdtemp(prefix="company-dr-data-"))
        os.rmdir(data)                              # init makes it
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, data, True)
        name = "Dr " + os.path.basename(root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
        os.makedirs(os.path.join(root, "company"))
        with open(os.path.join(root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {}\n%s"
                    % (name, "state: v2\n" if v2 else ""))
        if tracked_work:
            os.makedirs(os.path.join(root, "company", "work", WORK))
            with open(os.path.join(root, "company", "work", WORK, "REQUEST.md"), "w") as f:
                f.write("# x\n")
        subprocess.run(["git", "-C", root, *GIT, "add", "-A"], check=True)
        subprocess.run(["git", "-C", root, *GIT, "commit", "-q", "-m", "init"], check=True)
        state.set_data_dir(name, data)
        return root, data, name


class InitTest(Base):
    def test_init_commit_is_the_machine_even_with_git_identity_env(self):
        root, data, name = self.make()
        env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0", GIT_AUTHOR_EMAIL="x@example.invalid",
                   GIT_COMMITTER_EMAIL="x@example.invalid", GIT_AUTHOR_NAME="x", GIT_COMMITTER_NAME="x")
        r = subprocess.run([sys.executable, COMPANY, "state", "init"], cwd=root, capture_output=True, text=True,
                           env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        log = subprocess.run(["git", "-C", data, "log", "--format=%an %ae %cn %ce"], capture_output=True,
                             text=True).stdout
        self.assertRegex(log, r"^company ([0-9a-f]{12})@company\.local company \1@company\.local\n$")

    def test_init_is_idempotent(self):
        root, data, name = self.make()
        r = run(root, "state", "init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "created the data repo at " + data)
        for sub in ("events", "work", "handoffs", "views"):
            self.assertTrue(os.path.isdir(os.path.join(data, sub)), sub)
        with open(os.path.join(data, "company-data.yml")) as f:
            self.assertEqual(f.read(), "format: 1\nproduct: %s\n" % name)
        with open(os.path.join(data, ".gitignore")) as f:
            self.assertEqual(f.read(), datarepo.GITIGNORE)
        log = subprocess.run(["git", "-C", data, "log", "--format=%s %ae"], capture_output=True, text=True).stdout
        self.assertRegex(log, r"^company data: init \(%s\) [0-9a-f]{12}@company\.local\n$" % name)
        self.assertEqual(run(root, "state", "init").stdout.strip(), "the data repo is already at " + data)
        self.assertEqual(len(subprocess.run(["git", "-C", data, "log", "--oneline"], capture_output=True,
                                            text=True).stdout.splitlines()), 1)

    def test_init_with_data_flag_in_legacy(self):
        root, _, name = self.make(v2=False)
        other = os.path.realpath(tempfile.mkdtemp(prefix="company-dr-other-"))
        self.addCleanup(shutil.rmtree, other, True)
        r = run(root, "state", "init", "--data", other)
        self.assertIn("created the data repo at " + other, r.stdout)
        self.assertIn("still keeps its state in files", r.stdout)
        self.assertEqual(state.data_dir(name), other)


class LinksTest(Base):
    def test_refresh_links_and_gitignore(self):
        root, data, _ = self.make()
        r = run(root, "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("work", "handoffs"):
            link = os.path.join(root, "company", name)
            self.assertTrue(compat.is_dir_link(link), name)
            self.assertEqual(os.path.normcase(compat.read_dir_link(link)), os.path.normcase(os.path.join(data, name)))
        with open(os.path.join(root, ".gitignore")) as f:
            gi = f.read()
        self.assertIn("\n/company/work\n/company/handoffs\n", gi)
        run(root, "refresh")
        with open(os.path.join(root, ".gitignore")) as f:
            self.assertEqual(f.read(), gi)                     # idempotent
        st = subprocess.run(["git", "-C", root, "status", "--porcelain"], capture_output=True, text=True).stdout
        self.assertNotIn("company/work", st)
        self.assertNotIn("company/handoffs", st)

    def test_legacy_refresh_makes_nothing(self):
        root, data, _ = self.make(v2=False)
        run(root, "refresh")
        self.assertFalse(os.path.lexists(os.path.join(root, "company", "work")))
        with open(os.path.join(root, ".gitignore")) as f:
            self.assertNotIn("/company/work", f.read())
        self.assertFalse(os.path.exists(data))

    def test_tracked_work_is_never_linked(self):
        root, data, _ = self.make(tracked_work=True)
        r = run(root, "refresh")
        self.assertIn("state: %s: company/work is still tracked in git" % root, r.stdout)
        self.assertFalse(compat.is_dir_link(os.path.join(root, "company", "work")))
        self.assertTrue(os.path.isfile(os.path.join(root, "company", "work", WORK, "REQUEST.md")))

    def test_folder_with_files_is_kept(self):
        root, data, name = self.make()
        os.makedirs(os.path.join(root, "company", "handoffs"))
        with open(os.path.join(root, "company", "handoffs", "x.md"), "w") as f:
            f.write("x")
        r = run(root, "refresh")
        self.assertIn("handoffs is a folder with files in it", r.stdout)
        self.assertTrue(compat.is_dir_link(os.path.join(root, "company", "work")))
        self.assertFalse(compat.is_dir_link(os.path.join(root, "company", "handoffs")))

    def test_workdir_of_another_repo_is_not_linked(self):
        root, data, _ = self.make()
        other = os.path.realpath(tempfile.mkdtemp(prefix="company-dr-repo-"))
        self.addCleanup(shutil.rmtree, other, True)
        subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
        with open(os.path.join(root, "company", "company.yml")) as f:
            import yaml
            cfg = yaml.safe_load(f)
        self.assertEqual(datarepo.prepare(root, cfg, other), [])
        self.assertTrue(compat.is_dir_link(os.path.join(root, "company", "work")))
        self.assertFalse(os.path.lexists(os.path.join(other, "company")))


class WorktreeTest(Base):
    """SPEC Acceptance 5: every worktree of a product sees the same company/work and the same state."""

    def test_main_and_two_worktrees_share_one_copy(self):
        root, data, _ = self.make()
        trees = [root]
        for n in (1, 2):
            wt = os.path.realpath(tempfile.mkdtemp(prefix="company-dr-wt-"))
            os.rmdir(wt)
            self.addCleanup(shutil.rmtree, wt, True)
            subprocess.run(["git", "-C", root, "worktree", "add", "-q", "-b", "task/t%d" % n, wt], check=True)
            trees.append(wt)
        for t in trees:
            self.assertEqual(run(t, "refresh").returncode, 0)
        self.assertEqual({os.path.realpath(os.path.join(t, "company", "work")) for t in trees},
                         {os.path.realpath(os.path.join(data, "work"))})
        r = run(trees[1], "idea", "add", "made in worktree 1")
        self.assertEqual(r.returncode, 0, r.stderr)
        os.makedirs(os.path.join(trees[2], "company", "work", WORK))
        self.assertTrue(os.path.isdir(os.path.join(root, "company", "work", WORK)))
        shows = [json.loads(run(t, "state", "show", "--json").stdout) for t in trees]
        self.assertEqual(shows[0]["items"], {"idea": 1})
        self.assertEqual(shows[0], shows[1])
        self.assertEqual(shows[0], shows[2])


class ViewsTest(Base):
    def test_views_follow_writes(self):
        root, data, name = self.make()
        run(root, "state", "init")
        os.makedirs(os.path.join(data, "work", WORK, "tasks"))
        p = state.Product(name, {"state": "v2", "roles": {"qa": {}}}, data=data)
        self.addCleanup(p.close)
        state_cmds.ask(p, "ceo", "Ship it?", "lead")
        datarepo.write_views(p, force=True)
        with open(os.path.join(data, "views", "STATUS.md")) as f:
            st = f.read()
        self.assertTrue(st.startswith(datarepo.VIEW_HEADER))
        self.assertIn("## Waiting for you\n- Ship it? (`d-", st)
        for h in ("## Blocked", "## In progress", "## Running now", "## Backlog", "## Done"):
            self.assertIn(h, st)
        seat = {"provider": "claude", "model_id": "claude-haiku-5-5", "tier": "low", "family": "claude"}
        p.write("run.started", "t-%s-T01" % WORK, {"run": "01RUN0000000000000000000AA", "role": "builder",
                                                   "label": "claude · claude-haiku-5-5 · tier low", "work": WORK,
                                                   "task": "T01", "seat": seat, "workdir": "/w", "pid": 1},
                actor="builder")
        with open(os.path.join(data, "work", WORK, "RUNS.md")) as f:
            rows = f.read().split(datarepo.RUNS_HEAD)[1].splitlines()
        self.assertEqual(len(rows), 1)
        self.assertRegex(rows[0], r"^\| \d{4}-\d\d-\d\d \d\d:\d\d \| builder \| claude · claude-haiku-5-5 · tier low \| "
                                  r"%s \| `/w` \| started \| – \|$" % WORK)
        with open(os.path.join(data, "views", "STATUS.md")) as f:
            self.assertIn("## Running now\n- builder on T01 (claude · claude-haiku-5-5) since ", f.read())
        p.write("run.finished", "t-%s-T01" % WORK, {"run": "01RUN0000000000000000000AA", "exit": 0, "minutes": 3.2,
                                                    "outage": False, "tokens": {"input": 1000, "cache_write": 0,
                                                                                "cache_read": 500, "output": 0,
                                                                                "source": "session", "models": []}},
                actor="builder")
        with open(os.path.join(data, "views", "RUNS.md")) as f:
            rows = f.read().split(datarepo.RUNS_HEAD)[1].splitlines()
        self.assertEqual(len(rows), 2)
        self.assertRegex(rows[1], r"\| exit 0, 3 min \| 1\.5k tok \|$")
        ignored = subprocess.run(["git", "-C", data, "check-ignore", "views/STATUS.md", "work/%s/RUNS.md" % WORK],
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(ignored, ["views/STATUS.md", "work/%s/RUNS.md" % WORK])


if __name__ == "__main__":
    unittest.main()
