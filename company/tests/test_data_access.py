"""lib/data_access.py + `company start|refresh|state init|data-access`: the data repo in the product's Claude Code local
settings (.claude/settings.local.json permissions.additionalDirectories; work folder 2026-11-29-company-data-access).
Throwaway products only."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import ntpath
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import data_access as da  # noqa: E402
import state  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")
GIT = ["-c", "user.name=t", "-c", "user.email=t@t"]
REL = os.path.join(".claude", "settings.local.json")


def run(root, *args):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    for k in ("COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_RUN"):
        env.pop(k, None)
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env)


class Base(unittest.TestCase):
    def setUp(self):
        # no global git excludes (Claude Code may have put settings.local.json in this machine's): each test decides
        g = tempfile.NamedTemporaryFile(prefix="company-da-gitconfig-", delete=False)
        g.close()
        self.addCleanup(os.remove, g.name)
        xdg = tempfile.mkdtemp(prefix="company-da-xdg-")  # git's default global excludes: $XDG_CONFIG_HOME/git/ignore
        self.addCleanup(shutil.rmtree, xdg, True)
        for k, v in (("GIT_CONFIG_GLOBAL", g.name), ("XDG_CONFIG_HOME", xdg)):
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.__setitem__(k, old) if old is not None
                            else os.environ.pop(k, None))

    def make(self, v2=True, extra=""):
        root = os.path.realpath(tempfile.mkdtemp(prefix="company-da-"))
        data = os.path.realpath(tempfile.mkdtemp(prefix="company-da-data-"))
        os.rmdir(data)
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, data, True)
        name = "Da " + os.path.basename(root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
        os.makedirs(os.path.join(root, "company"))
        with open(os.path.join(root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {}\n%s%s"
                    % (name, "state: v2\n" if v2 else "", extra))
        subprocess.run(["git", "-C", root, *GIT, "add", "-A"], check=True)
        subprocess.run(["git", "-C", root, *GIT, "commit", "-q", "-m", "init"], check=True)
        state.set_data_dir(name, data)
        return root, data, name

    def settings(self, root):
        with open(os.path.join(root, REL)) as f:
            return json.load(f)

    def write_settings(self, root, obj):
        os.makedirs(os.path.join(root, ".claude"), exist_ok=True)
        with open(os.path.join(root, REL), "w") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def dirs(self, root):
        return self.settings(root)["permissions"]["additionalDirectories"]

    def ignored(self, root):
        return subprocess.run(["git", "-C", root, "check-ignore", "-q", ".claude/settings.local.json"]).returncode == 0


class RefreshTest(Base):
    def test_refresh_creates_the_file_with_only_the_data_repo_and_keeps_it_out_of_git(self):
        root, data, name = self.make()
        r = run(root, "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.dirs(root), [data])
        self.assertEqual(list(self.settings(root)), ["permissions"])
        line = [x for x in r.stdout.splitlines() if "settings.local.json" in x]
        self.assertEqual(line, ["company: added %s to .claude/settings.local.json (permissions.additionalDirectories), "
                                "so Claude Code writes company/work without asking; undo: `company data-access off`"
                                % data])
        self.assertTrue(self.ignored(root))
        status = subprocess.run(["git", "-C", root, "status", "--porcelain", "--", ".claude"], capture_output=True,
                                text=True).stdout
        self.assertEqual(status, "")
        with open(os.path.join(root, ".git", "info", "exclude")) as f:
            self.assertIn("/.claude/settings.local.json\n", f.read())
        self.assertEqual(da.added(name, os.path.join(root, REL)), data)
        # again: in step, silent, never duplicated, the exclude line once
        r = run(root, "refresh")
        self.assertNotIn("settings.local.json", r.stdout)
        self.assertEqual(self.dirs(root), [data])
        with open(os.path.join(root, ".git", "info", "exclude")) as f:
            self.assertEqual(f.read().count("/.claude/settings.local.json"), 1)

    def test_merge_keeps_every_other_key_and_entry(self):
        root, data, name = self.make()
        user = {"permissions": {"allow": ["Bash(ls:*)"], "additionalDirectories": ["../docs/", "~/notes"],
                                "deny": []}, "env": {"X": "1"}, "model": "opus"}
        self.write_settings(root, user)
        run(root, "refresh")
        s = self.settings(root)
        self.assertEqual(s["permissions"]["additionalDirectories"], ["../docs/", "~/notes", data])
        self.assertEqual(s["permissions"]["allow"], ["Bash(ls:*)"])
        self.assertEqual(s["env"], {"X": "1"})
        self.assertEqual(s["model"], "opus")
        self.assertEqual(list(s), ["permissions", "env", "model"])
        self.assertEqual(list(s["permissions"]), ["allow", "additionalDirectories", "deny"])

    def test_a_users_own_entry_for_the_data_repo_is_kept_and_never_claimed(self):
        root, data, name = self.make()
        self.write_settings(root, {"permissions": {"additionalDirectories": [data + os.sep]}})
        r = run(root, "refresh")
        self.assertNotIn("settings.local.json", r.stdout)
        self.assertEqual(self.dirs(root), [data + os.sep])
        self.assertIsNone(da.added(name, os.path.join(root, REL)))
        r = run(root, "data-access", "off")
        self.assertEqual(self.dirs(root), [data + os.sep])  # the user's, untouched

    def test_moved_data_repo_replaces_only_the_kits_entry(self):
        root, data, name = self.make()
        run(root, "refresh")
        self.write_settings(root, {"permissions": {"additionalDirectories": ["/opt/mine", data]}})
        new = os.path.realpath(tempfile.mkdtemp(prefix="company-da-moved-"))
        os.rmdir(new)
        self.addCleanup(shutil.rmtree, new, True)
        r = run(root, "state", "init", "--data", new)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.dirs(root), ["/opt/mine", new])
        self.assertIn("company: the data repo moved: %s replaces %s in .claude/settings.local.json" % (new, data),
                      r.stdout)
        self.assertEqual(da.added(name, os.path.join(root, REL)), new)

    def test_off_removes_only_the_kits_entry_and_on_adds_it_back(self):
        root, data, name = self.make()
        self.write_settings(root, {"permissions": {"additionalDirectories": ["/opt/mine"]}})
        run(root, "refresh")
        r = run(root, "data-access", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "company: removed %s from .claude/settings.local.json "
                         "(permissions.additionalDirectories); `company data-access on` adds it back" % data)
        self.assertEqual(self.dirs(root), ["/opt/mine"])
        with open(os.path.join(root, "company", "company.yml")) as f:
            self.assertIn("data_access: false", f.read())
        self.assertNotIn("settings.local.json", run(root, "refresh").stdout)
        self.assertEqual(self.dirs(root), ["/opt/mine"])
        self.assertIn("off", run(root, "data-access").stdout)
        r = run(root, "data-access", "on")
        self.assertIn("company: added %s" % data, r.stdout)
        self.assertEqual(self.dirs(root), ["/opt/mine", data])
        with open(os.path.join(root, "company", "company.yml")) as f:
            self.assertNotIn("data_access", f.read())
        show = run(root, "data-access").stdout
        self.assertIn("%s (added by company)" % data, show)
        self.assertIn("/opt/mine,", show)

    def test_yml_opt_out_never_writes(self):
        root, data, name = self.make(extra="data_access: false\n")
        run(root, "refresh")
        self.assertFalse(os.path.exists(os.path.join(root, REL)))

    def test_legacy_product_untouched(self):
        root, data, name = self.make(v2=False)
        r = run(root, "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(root, ".claude")))

    def test_bad_json_is_left_alone(self):
        root, data, name = self.make()
        self.write_settings(root, "{not json")
        r = run(root, "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("company: did not add the data repo to .claude/settings.local.json", r.stdout)
        self.assertIn("is not valid JSON", r.stdout)
        with open(os.path.join(root, REL)) as f:
            self.assertEqual(f.read(), "{not json")
        self.write_settings(root, {"permissions": {"additionalDirectories": "/x"}})
        self.assertIn("is not a list", run(root, "refresh").stdout)

    def test_tracked_settings_file_is_never_written(self):
        root, data, name = self.make()
        self.write_settings(root, {"model": "opus"})
        subprocess.run(["git", "-C", root, *GIT, "add", "-f", REL], check=True)
        subprocess.run(["git", "-C", root, *GIT, "commit", "-q", "-m", "s"], check=True)
        r = run(root, "refresh")
        self.assertIn("is tracked in git; the kit writes no machine path into it", r.stdout)
        self.assertEqual(self.settings(root), {"model": "opus"})

    def test_already_ignored_adds_no_exclude_line(self):
        root, data, name = self.make()
        with open(os.path.join(root, ".gitignore"), "w") as f:
            f.write(".claude/\n")
        run(root, "refresh")
        self.assertEqual(self.dirs(root), [data])
        with open(os.path.join(root, ".git", "info", "exclude")) as f:
            self.assertNotIn("settings.local.json", f.read())

    def test_atomic_write_leaves_no_temp_and_keeps_mode(self):
        root, data, name = self.make()
        self.write_settings(root, {})
        os.chmod(os.path.join(root, REL), 0o600)
        run(root, "refresh")
        self.assertEqual(os.stat(os.path.join(root, REL)).st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(os.path.join(root, ".claude")), ["settings.local.json"])


class ReviewFindingsTest(Base):
    """The feature review's findings 1-6 (REVIEW-feature-gpt.md)."""

    def test_1_a_claude_link_out_of_the_project_is_never_written(self):
        root, data, name = self.make()
        outside = os.path.realpath(tempfile.mkdtemp(prefix="company-da-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        os.symlink(outside, os.path.join(root, ".claude"))
        r = run(root, "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("did not add the data repo", r.stdout)
        self.assertIn("leads out of the project", r.stdout)
        self.assertEqual(os.listdir(outside), [])

    def test_2_temp_files_are_unique_and_never_left(self):
        root, data, name = self.make()
        seen = []
        real = da.tempfile.mkstemp

        def spy(*a, **k):
            fd, path = real(*a, **k)
            seen.append(path)
            return fd, path
        da.tempfile.mkstemp = spy
        try:
            da.save(os.path.join(root, REL), {"a": 1})
            da.save(os.path.join(root, REL), {"a": 2})
        finally:
            da.tempfile.mkstemp = real
        self.assertEqual(len(set(seen)), 2)
        self.assertEqual(os.listdir(os.path.join(root, ".claude")), ["settings.local.json"])
        self.assertEqual(self.settings(root), {"a": 2})

    def test_3_two_checkouts_keep_both_records(self):
        root, data, name = self.make()
        wt = os.path.realpath(tempfile.mkdtemp(prefix="company-da-wt-"))
        os.rmdir(wt)
        self.addCleanup(shutil.rmtree, wt, True)
        subprocess.run(["git", "-C", root, "worktree", "add", "-q", "--detach", wt], check=True)
        import threading
        cfg = {"product": name, "state": "v2"}
        run(root, "state", "init")
        ts = [threading.Thread(target=da.ensure, args=(r, cfg), kwargs={"out": lambda x: None}) for r in (root, wt)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(da.added(name, os.path.join(root, REL)), data)
        self.assertEqual(da.added(name, os.path.join(wt, REL)), data)
        self.assertTrue(os.path.exists(state.conf_path(name)[:-4] + ".data-access.lock"))

    def test_4_opt_out_never_writes_a_tracked_file(self):
        root, data, name = self.make()
        run(root, "refresh")
        subprocess.run(["git", "-C", root, *GIT, "add", "-f", REL], check=True)
        with open(os.path.join(root, REL)) as f:
            before = f.read()
        r = run(root, "data-access", "off")
        self.assertIn("is tracked in git", r.stdout)
        with open(os.path.join(root, REL)) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(da.added(name, os.path.join(root, REL)), data)  # still known as the kit's

    def test_5_moving_the_data_repo_into_the_project_removes_the_old_grant(self):
        root, data, name = self.make()
        self.write_settings(root, {"permissions": {"additionalDirectories": ["/opt/mine"]}})
        run(root, "refresh")
        inside = os.path.join(root, "data-inside")
        r = run(root, "state", "init", "--data", inside)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("company: the data repo moved into the project: removed %s" % data, r.stdout)
        self.assertEqual(self.dirs(root), ["/opt/mine"])
        self.assertIsNone(da.added(name, os.path.join(root, REL)))

    def test_6_a_users_own_entry_still_keeps_the_file_out_of_git(self):
        root, data, name = self.make()
        self.write_settings(root, {"permissions": {"additionalDirectories": [data]}})
        self.assertFalse(self.ignored(root))
        with open(os.path.join(root, REL), "rb") as f:
            before = f.read()
        run(root, "refresh")
        self.assertTrue(self.ignored(root))
        with open(os.path.join(root, REL), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIsNone(da.added(name, os.path.join(root, REL)))


class StartTest(Base):
    def blank(self, data_parent):
        root = os.path.realpath(tempfile.mkdtemp(prefix="company-da-start-"))
        self.addCleanup(shutil.rmtree, root, True)
        subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
        return root

    def test_start_no_data_access_writes_the_opt_out(self):
        root = self.blank(None)
        r = run(root, "start", "--yes", "--product", "Da start " + os.path.basename(root)[-6:], "--providers",
                "claude", "--no-data-access")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(root, "company", "company.yml")) as f:
            self.assertIn("data_access: false", f.read())
        self.assertFalse(os.path.exists(os.path.join(root, REL)))

    def test_start_on_a_v2_product_adds_the_data_repo(self):
        root, data, name = self.make()
        r = run(root, "start", "--yes", "--providers", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("company: added %s to .claude/settings.local.json" % data, r.stdout)
        self.assertEqual(self.dirs(root), [data])


class SwitchTest(Base):
    def test_switch_adds_the_data_repo_after_its_commit_and_says_so_once(self):
        from test_import import fixture
        root, data, name = fixture(self)
        state.set_data_dir(name, data)
        r = run(root, "state", "switch", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        want = os.path.realpath(data)
        self.assertEqual(self.dirs(root), [want])
        self.assertEqual(r.stdout.count("company: added %s to .claude/settings.local.json" % want), 1)
        self.assertEqual(subprocess.run(["git", "-C", root, "status", "--porcelain"], capture_output=True,
                                        text=True).stdout, "")
        self.assertEqual(subprocess.run(["git", "-C", root, "show", "--stat", "--format=", "HEAD"],
                                        capture_output=True, text=True).stdout.count(".claude"), 0)


class SafetyTest(unittest.TestCase):
    def test_never_home_a_drive_or_a_folder_holding_the_project(self):
        home = "/Users/x"
        self.assertIsNotNone(da.unsafe("/Users/x", "/Users/x/p", home=home, win=False))
        self.assertIsNotNone(da.unsafe("/Users", "/Users/x/p", home=home, win=False))
        self.assertIsNotNone(da.unsafe("/", "/Users/x/p", home=home, win=False))
        self.assertIsNotNone(da.unsafe("/work", "/work/p", home=home, win=False))
        self.assertIsNone(da.unsafe("/Users/x/company-data/p", "/Users/x/code/p", home=home, win=False))
        self.assertIsNone(da.unsafe("/Users/xy", "/Users/x/p", home=home, win=False))  # a sibling, not a parent

    def test_windows_paths(self):
        home = "C:\\Users\\X"
        self.assertIsNotNone(da.unsafe("C:\\", "C:\\Users\\X\\p", home=home, win=True))
        self.assertIsNotNone(da.unsafe("c:\\users\\x", "C:\\Users\\X\\p", home=home, win=True))
        self.assertIsNotNone(da.unsafe("D:\\work", "d:/work/p", home=home, win=True))
        self.assertIsNone(da.unsafe("C:\\Users\\X\\company-data\\p", "C:\\Users\\X\\code\\p", home=home, win=True))
        self.assertTrue(da.same("C:\\Users\\X\\company-data\\p", "c:/users/x/company-data/p/", win=True))
        self.assertFalse(da.same("C:\\Users\\X\\company-data\\p", "C:\\Users\\X\\company-data", win=True))
        self.assertTrue(da.same("..\\data", "C:\\Users\\X\\data", root="C:\\Users\\X\\p", win=True))
        self.assertEqual(da.norm("C:/A/b/", win=True), ntpath.normcase("C:\\A\\b"))

    def test_posix_compare(self):
        self.assertTrue(da.same("/a/b/", "/a/b", win=False))
        self.assertFalse(da.same("/a/B", "/a/b", win=False))
        self.assertTrue(da.same("../d", "/x/d", root="/x/p", win=False))

    def test_unreadable_or_not_utf8_file_is_skipped(self):
        # QA-BUG-01: a UTF-16 or unreadable settings file is left alone with a reason, never a traceback
        d = os.path.realpath(tempfile.mkdtemp(prefix="company-da-load-"))
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "settings.local.json")
        with open(f, "wb") as h:
            h.write(b'\xff\xfe{\x00}\x00')
        with self.assertRaisesRegex(da.Skip, "not UTF-8 text"):
            da.load(f)
        with self.assertRaisesRegex(da.Skip, "cannot be read"):
            da.load(d)  # a folder where the file should be: an OSError other than not-found
        self.assertEqual(da._removed(True), "removed")
        self.assertEqual(da._removed("skipped"), "skipped")
        self.assertIsNone(da._removed(False))

    def test_parent_data_folder_is_never_added(self):
        # the shared ~/company-data parent is not a data repo (no company-data.yml): only the product's own folder
        root = os.path.realpath(tempfile.mkdtemp(prefix="company-da-p-"))
        parent = os.path.realpath(tempfile.mkdtemp(prefix="company-da-parent-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, parent, True)
        state.set_data_dir("Da parent", parent)
        out = []
        self.assertIsNone(da.ensure(root, {"product": "Da parent", "state": "v2"}, out=out.append))
        self.assertFalse(os.path.exists(os.path.join(root, REL)))
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
