"""New companies start on recorded state (work folder 2026-11-30-company-waiting-answered, item 3, the CEO's "Yes,
make it default"): `company start` and the console's Create make a local data repo (default
$COMPANY_DATA_HOME/<slug>, `git init`, no remote), `state: v2`, the links, data access and the onboarding lines as
the CEO's decisions; `--files` (or `files: true`) keeps files only; an existing v1 product is untouched; the data
folder is checked (GET setup/data); and QA-BUG-01: `company state switch --yes` completes on a product with no
tracked company/handoffs. Throwaway folders only (hermetic COMPANY_STATE_DIR and COMPANY_DATA_HOME); no model runs."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import state  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")


def run(root, *args):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    for k in ("COMPANY_RUN", "COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK"):
        env.pop(k, None)
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env,
                          stdin=subprocess.DEVNULL)


def git(root, *args):
    return subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout


def repo():
    root = tempfile.mkdtemp(prefix="company-start-v2-")
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root


def answers(root, **extra):
    p = os.path.join(root, "..", os.path.basename(root) + "-answers.yml")
    with open(p, "w") as f:
        yaml.safe_dump(dict({"product": extra.pop("product", "Wans Two"), "providers": ["claude"],
                             "lead_family": "claude", "roles": {}}, **extra), f)
    return p


def cfg(root):
    with open(os.path.join(root, "company", "company.yml")) as f:
        return yaml.safe_load(f)


def call(root, method, path, body=None, query=None):
    raw = json.dumps(body).encode() if body is not None else b""
    return api.handle(root, os.path.basename(root), 8899, method, path, query or {}, raw)


class StartV2Test(unittest.TestCase):
    def setUp(self):
        self.root = repo()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.data = os.path.join(state.data_home(), "wans-two")
        self.addCleanup(shutil.rmtree, self.data, True)
        for name in ("Wans Two", "Third", "Fourth", "Other One"):   # a folder another test chose is forgotten
            if os.path.exists(state.conf_path(name)):
                os.remove(state.conf_path(name))

    def test_default_is_v2_with_a_local_data_repo(self):
        r = run(self.root, "start", "--answers", answers(self.root), "--yes")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("state: recorded (v2)", r.stdout)
        c = cfg(self.root)
        self.assertEqual(c.get("state"), "v2")
        self.assertNotIn("data_repo", c)                       # no remote, ever
        self.assertTrue(os.path.isdir(os.path.join(self.data, ".git")))
        self.assertTrue(os.path.isfile(os.path.join(self.data, "company-data.yml")))
        self.assertEqual(subprocess.run(["git", "-C", self.data, "remote"], capture_output=True, text=True).stdout, "")
        for name in ("work", "handoffs"):
            link = os.path.join(self.root, "company", name)
            self.assertTrue(os.path.islink(link), name)
            self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(self.data, name)))
        board = os.path.join(self.root, "company", "STATUS.md")
        self.assertTrue(os.path.islink(board))
        with open(board) as f:
            text = f.read()
        self.assertIn("## Waiting for you", text)
        self.assertIn("Approve PRODUCT.md", text)
        with open(os.path.join(self.root, ".gitignore")) as f:
            gi = f.read()
        for line in ("/company/work", "/company/handoffs", "/company/STATUS.md"):
            self.assertIn(line + "\n", gi)
        with open(os.path.join(self.root, ".claude", "settings.local.json")) as f:
            dirs = json.load(f)["permissions"]["additionalDirectories"]
        self.assertEqual([os.path.realpath(d) for d in dirs], [os.path.realpath(self.data)])
        show = run(self.root, "state", "show")
        self.assertIn("state: v2", show.stdout)
        self.assertIn("remote: none", show.stdout)
        st = run(self.root, "status")
        self.assertNotIn("waiting for the CEO: 0", st.stdout)  # the onboarding lines are the CEO's decisions
        sync = run(self.root, "sync")
        self.assertEqual(sync.returncode, 0, sync.stderr + sync.stdout)
        # the API sees the decisions and the dispatcher is available (not "needs v2")
        st_, waiting = call(self.root, "GET", "/api/waiting")
        self.assertEqual(st_, 200)
        self.assertTrue(any("Approve PRODUCT.md" in (w.get("text") or w.get("question") or json.dumps(w))
                            for w in waiting))

    def test_files_opt_out_is_v1(self):
        r = run(self.root, "start", "--answers", answers(self.root), "--yes", "--files")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("state", cfg(self.root))
        self.assertFalse(os.path.exists(self.data))
        board = os.path.join(self.root, "company", "STATUS.md")
        self.assertFalse(os.path.islink(board))
        with open(board) as f:
            self.assertIn("## Waiting for CEO", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude", "settings.local.json")))
        # answers file `state: files` does the same
        other = repo()
        self.addCleanup(shutil.rmtree, other, True)
        r = run(other, "start", "--answers", answers(other, product="Other One", state="files"), "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("state", cfg(other))

    def test_data_folder_chosen_and_checked(self):
        where = tempfile.mkdtemp(prefix="company-start-v2-data-")
        self.addCleanup(shutil.rmtree, where, True)
        mine = os.path.join(where, "mine")
        r = run(self.root, "start", "--answers", answers(self.root), "--yes", "--data", mine)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.isdir(os.path.join(mine, ".git")))
        self.assertEqual(os.path.realpath(state.data_dir("Wans Two")), os.path.realpath(mine))
        # a folder with other files, a file, the project itself: refused before anything is written
        busy = os.path.join(where, "busy")
        os.makedirs(busy)
        open(os.path.join(busy, "x.txt"), "w").close()
        for bad in (busy, os.path.join(busy, "x.txt")):
            other = repo()
            self.addCleanup(shutil.rmtree, other, True)
            r = run(other, "start", "--answers", answers(other, product="Third"), "--yes", "--data", bad)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("the data repo cannot go there", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(other, "company", "company.yml")))
        other = repo()
        self.addCleanup(shutil.rmtree, other, True)
        r = run(other, "start", "--answers", answers(other, product="Fourth"), "--yes", "--data",
                os.path.join(other, "data"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("outside the project", r.stderr)
        # another product's data repo is refused, the same product's is reused
        r = run(other, "start", "--answers", answers(other, product="Fourth"), "--yes", "--data", mine)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is the data repo of Wans Two", r.stderr)

    def test_tracked_work_starts_on_files(self):
        os.makedirs(os.path.join(self.root, "company", "work", "2026-11-30-x"))
        with open(os.path.join(self.root, "company", "work", "2026-11-30-x", "REQUEST.md"), "w") as f:
            f.write("# x\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        r = run(self.root, "start", "--answers", answers(self.root), "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("company state import", r.stdout)
        self.assertNotIn("state", cfg(self.root))

    def test_existing_v1_untouched(self):
        r = run(self.root, "start", "--answers", answers(self.root), "--yes", "--files")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            before = f.read()
        r = run(self.root, "start", "--answers", answers(self.root), "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            self.assertEqual(f.read(), before)
        self.assertFalse(os.path.exists(self.data))
        r = run(self.root, "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("state", cfg(self.root))

    def test_console_create_and_data_check(self):
        st, out = call(self.root, "GET", "/api/setup")
        self.assertEqual(st, 200)
        self.assertEqual(out["data_home"], state.data_home())
        self.assertFalse(out["data_default"]["files"])
        st, out = call(self.root, "GET", "/api/setup/data", query={"product": "Wans Two"})
        self.assertEqual((st, out["path"], out["problem"]), (200, self.data, None))
        st, out = call(self.root, "GET", "/api/setup/data", query={"product": "Wans Two", "data": self.root})
        self.assertIn("outside the project", out["problem"])
        st, out = call(self.root, "GET", "/api/setup/data", query={"product": "متجر"})
        self.assertEqual((out["files"], out["why"]), (True, "name"))
        body = {"product": "Wans Two", "providers": ["claude"], "lead_family": "claude", "product_md": None,
                "roles": {}}
        st, out = call(self.root, "POST", "/api/setup/create", dict(body, data=self.root))
        self.assertEqual((st, out["error"]["code"]), (400, "bad_data"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "company", "company.yml")))
        st, out = call(self.root, "POST", "/api/setup/create", dict(body, files="yes"))
        self.assertEqual(st, 400)
        st, out = call(self.root, "POST", "/api/setup/create", body)
        self.assertEqual(st, 200, out)
        self.assertEqual((out["state"], out["data"]), ("v2", self.data))
        self.assertEqual(cfg(self.root).get("state"), "v2")

    def test_console_create_files(self):
        body = {"product": "Wans Two", "providers": ["claude"], "lead_family": "claude", "product_md": None,
                "roles": {}, "files": True}
        st, out = call(self.root, "POST", "/api/setup/create", body)
        self.assertEqual(st, 200, out)
        self.assertEqual((out["state"], out["data"]), ("files", None))
        self.assertNotIn("state", cfg(self.root))


class SwitchNoHandoffsTest(unittest.TestCase):
    """QA-BUG-01: the switch on a `company start --files` product with a tracked work folder and no company/handoffs."""

    def test_switch_completes(self):
        root = repo()
        self.addCleanup(shutil.rmtree, root, True)
        data = os.path.join(state.data_home(), "wanstwo")
        self.addCleanup(shutil.rmtree, data, True)
        r = run(root, "start", "--answers", answers(root, product="WansTwo"), "--yes", "--files")
        self.assertEqual(r.returncode, 0, r.stderr)
        seed = os.path.join(root, "company", "work", "2026-11-30-seed")
        os.makedirs(seed)
        with open(os.path.join(seed, "REQUEST.md"), "w") as f:
            f.write("# seed\n")
        self.assertFalse(os.path.exists(os.path.join(root, "company", "handoffs")))
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "seed")
        self.assertEqual(run(root, "state", "import").returncode, 0)
        r = run(root, "state", "switch", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("switched: commit", r.stdout)
        self.assertEqual(cfg(root).get("state"), "v2")
        self.assertIn("state: v2", run(root, "state", "show").stdout)
        self.assertTrue(os.path.isfile(os.path.join(data, "work", "2026-11-30-seed", "REQUEST.md")))
        self.assertTrue(os.path.islink(os.path.join(root, "company", "STATUS.md")))


if __name__ == "__main__":
    unittest.main()
