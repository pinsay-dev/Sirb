"""qa: acceptance tests for work folder 2026-11-29-company-data-access (REQUEST.md, PLAN.md D1-D8).

The kit adds exactly the product's data repo to `<checkout>/.claude/settings.local.json`
permissions.additionalDirectories. Every test runs `company` as the CEO would, on a throwaway product and data repo in
temp folders (machine state in hermetic's temp dir, global git excludes isolated). Never company-stable,
:8795 or the CEO's ~/.claude. One file: cd company/tests && python3 -m unittest test_qa_data_access
"""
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
GIT = ["-c", "user.name=qa", "-c", "user.email=qa@example.invalid"]
REL = os.path.join(".claude", "settings.local.json")
LINE = ("company: added %s to .claude/settings.local.json (permissions.additionalDirectories), so Claude Code writes "
        "company/work without asking; undo: `company data-access off`")


def company(root, *args):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    for k in ("COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_RUN", "COMPANY_DATA_ACCESS_HOLD"):
        env.pop(k, None)
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env)


def git(root, *args):
    return subprocess.run(["git", "-C", root, *GIT, *args], capture_output=True, text=True)


class QaBase(unittest.TestCase):
    def setUp(self):
        g = tempfile.NamedTemporaryFile(prefix="company-qa-da-gitconfig-", delete=False)
        g.close()
        self.addCleanup(os.remove, g.name)
        xdg = tempfile.mkdtemp(prefix="company-qa-da-xdg-")
        self.addCleanup(shutil.rmtree, xdg, True)
        for k, v in (("GIT_CONFIG_GLOBAL", g.name), ("XDG_CONFIG_HOME", xdg)):
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.__setitem__(k, old) if old is not None
                            else os.environ.pop(k, None))

    def tmp(self, prefix, create=True):
        p = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.addCleanup(shutil.rmtree, p, True)
        if not create:
            os.rmdir(p)
        return p

    def product(self, settings=None):
        """A throwaway state: v2 product whose data repo is outside it; `settings` (dict or raw text) is written to
        .claude/settings.local.json before the kit ever runs."""
        root = self.tmp("company-qa-da-")
        data = self.tmp("company-qa-da-data-", create=False)
        name = "Qa da " + os.path.basename(root)[-8:]
        git(root, "init", "-q", "-b", "main")
        os.makedirs(os.path.join(root, "company"))
        with open(os.path.join(root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {}\nstate: v2\n" % name)
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        state.set_data_dir(name, data)
        if settings is not None:
            self.put(root, settings)
        return root, data, name

    def put(self, root, obj):
        os.makedirs(os.path.join(root, ".claude"), exist_ok=True)
        with open(os.path.join(root, REL), "w") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj, indent=2))

    def raw(self, root):
        with open(os.path.join(root, REL), "rb") as f:
            return f.read()

    def settings(self, root):
        return json.loads(self.raw(root))

    def dirs(self, root):
        return self.settings(root)["permissions"]["additionalDirectories"]

    def start(self, root, *extra):
        r = company(root, "start", "--yes", "--providers", "claude", *extra)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def lines(self, r):
        return [x for x in (r.stdout + r.stderr).splitlines() if "settings.local.json" in x]


class AcceptanceTest(QaBase):
    def test_AC1_start_adds_exactly_the_data_repo(self):
        """data-access AC1 — company start adds exactly the data repo path, one plain line"""
        root, data, name = self.product()
        r = self.start(root)
        self.assertEqual(self.settings(root), {"permissions": {"additionalDirectories": [data]}})
        self.assertTrue(os.path.isfile(os.path.join(data, "company-data.yml")))  # the folder is the product's repo
        self.assertEqual(self.lines(r), [LINE % data])
        self.assertNotIn(os.path.dirname(data), self.dirs(root))
        self.assertNotIn(os.path.expanduser("~"), self.dirs(root))

    def test_AC2_every_other_setting_and_the_users_entries_are_kept(self):
        """data-access AC2 — keeps every other setting, the user's own entries and the key order"""
        user = {"model": "opus", "env": {"A": "1", "B": "ü"},
                "permissions": {"defaultMode": "acceptEdits", "allow": ["Bash(ls:*)", "Read(~/x)"],
                                "additionalDirectories": ["~/notes", "../docs/", "/opt/shared", 7],
                                "deny": ["Bash(rm:*)"], "ask": []},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]},
                "enabledPlugins": {"x@y": True}}
        root, data, name = self.product(settings=user)
        self.start(root)
        s = self.settings(root)
        want = json.loads(json.dumps(user))
        want["permissions"]["additionalDirectories"].append(data)
        self.assertEqual(s, want)
        self.assertEqual(list(s), list(user))
        self.assertEqual(list(s["permissions"]), list(user["permissions"]))
        self.assertEqual(s["env"]["B"], "ü")

    def test_AC3_twice_never_duplicates_and_is_silent(self):
        """data-access AC3 — start twice (and refresh) adds no duplicate, no second line, no second exclude line"""
        root, data, name = self.product()
        self.start(root)
        before = self.raw(root)
        r2 = self.start(root)
        r3 = company(root, "refresh")
        self.assertEqual(self.lines(r2) + self.lines(r3), [])
        self.assertEqual(self.raw(root), before)
        self.assertEqual(self.dirs(root), [data])
        with open(os.path.join(root, ".git", "info", "exclude")) as f:
            self.assertEqual(f.read().count("/.claude/settings.local.json"), 1)

    def test_AC3b_a_user_entry_spelled_differently_is_not_duplicated(self):
        """data-access AC3 — a user's entry for the same folder (trailing slash, `..`) is not added twice"""
        root, data, name = self.product()
        spelled = os.path.join(data, "sub", "..") + os.sep
        self.put(root, {"permissions": {"additionalDirectories": [spelled]}})
        r = self.start(root)
        self.assertEqual(self.dirs(root), [spelled])
        self.assertEqual(self.lines(r), [])
        self.assertIsNone(da.added(name, os.path.join(root, REL)))  # never claimed as the kit's

    def test_AC4_opt_out_at_start(self):
        """data-access AC4 — company start --no-data-access writes data_access: false and never the file"""
        root, data, name = self.product()
        r = self.start(root, "--no-data-access")
        self.assertFalse(os.path.exists(os.path.join(root, REL)))
        self.assertEqual(self.lines(r), [])
        with open(os.path.join(root, "company", "company.yml")) as f:
            self.assertIn("data_access: false", f.read())
        company(root, "refresh")
        self.assertFalse(os.path.exists(os.path.join(root, REL)))

    def test_AC4b_opt_out_after_start_removes_only_the_kits_entry(self):
        """data-access AC4 — start --no-data-access on a product that has the entry removes it, keeps the user's"""
        root, data, name = self.product(settings={"permissions": {"additionalDirectories": ["/opt/mine"]},
                                                  "model": "x"})
        self.start(root)
        self.assertEqual(self.dirs(root), ["/opt/mine", data])
        self.start(root, "--no-data-access")
        self.assertEqual(self.settings(root), {"permissions": {"additionalDirectories": ["/opt/mine"]}, "model": "x"})

    def test_AC5_off_removes_on_restores(self):
        """data-access AC5 — company data-access off removes only the kit's entry; on adds it back"""
        root, data, name = self.product(settings={"permissions": {"additionalDirectories": ["/opt/mine"]}})
        self.start(root)
        r = company(root, "data-access", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.dirs(root), ["/opt/mine"])
        self.assertIn("removed %s" % data, r.stdout)
        self.assertIsNone(da.added(name, os.path.join(root, REL)))
        self.assertEqual(self.lines(self.start(root)), [])  # start respects the opt-out
        self.assertEqual(self.dirs(root), ["/opt/mine"])
        r = company(root, "data-access", "on")
        self.assertEqual(self.dirs(root), ["/opt/mine", data])
        self.assertIn(LINE % data, r.stdout)

    def test_AC5b_off_when_the_user_deleted_the_entry_by_hand(self):
        """data-access AC5 — off after the user removed the kit's entry by hand: nothing else touched"""
        root, data, name = self.product()
        self.start(root)
        self.put(root, {"permissions": {"additionalDirectories": ["/opt/mine"]}})
        before = self.raw(root)
        r = company(root, "data-access", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.raw(root), before)

    def test_AC6_moved_repo_replaces_only_the_kits_old_entry(self):
        """data-access AC6 — a moved data repo replaces only the kit's old entry, the user's stay"""
        root, data, name = self.product(settings={"permissions": {"additionalDirectories": ["/opt/a"]}})
        self.start(root)
        s = self.settings(root)
        s["permissions"]["additionalDirectories"].append("/opt/b")  # the user adds one after the kit's
        self.put(root, s)
        new = self.tmp("company-qa-da-moved-", create=False)
        r = company(root, "state", "init", "--data", new)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dirs(root), ["/opt/a", "/opt/b", new])
        self.assertEqual(len(self.lines(r)), 1, r.stdout)
        self.assertIn("the data repo moved: %s replaces %s" % (new, data), r.stdout)
        self.assertEqual(da.added(name, os.path.join(root, REL)), new)
        # the next start is in step
        self.assertEqual(self.lines(self.start(root)), [])
        self.assertEqual(self.dirs(root), ["/opt/a", "/opt/b", new])

    def test_AC6b_the_users_own_entry_for_the_old_repo_is_never_removed(self):
        """data-access AC6 — a move never removes a user's own entry for the old folder"""
        root, data, name = self.product()
        os.makedirs(data)  # the user listed it before the kit ever ran
        self.put(root, {"permissions": {"additionalDirectories": [data]}})
        self.start(root)
        self.assertIsNone(da.added(name, os.path.join(root, REL)))
        new = self.tmp("company-qa-da-moved-", create=False)
        company(root, "state", "init", "--data", new)
        self.assertEqual(self.dirs(root), [data, new])

    def test_AC7_the_file_stays_out_of_git_in_the_checkout_and_its_worktrees(self):
        """data-access AC7 — the settings file stays out of git (status, add -A), in a worktree too"""
        root, data, name = self.product()
        self.start(root)
        git(root, "add", "-A")
        self.assertNotIn(".claude/settings.local.json", git(root, "diff", "--cached", "--name-only").stdout)
        self.assertEqual(git(root, "check-ignore", ".claude/settings.local.json").returncode, 0)
        with open(os.path.join(root, ".git", "info", "exclude")) as f:  # ignored machine-locally, not via a
            self.assertIn("/.claude/settings.local.json", f.read())       # tracked file
        if os.path.exists(os.path.join(root, ".gitignore")):
            with open(os.path.join(root, ".gitignore")) as f:
                self.assertNotIn("settings.local.json", f.read())
        git(root, "commit", "-q", "-m", "after start")
        wt = self.tmp("company-qa-da-wt-", create=False)
        git(root, "worktree", "add", "-q", "--detach", wt)
        self.start(wt)
        self.assertEqual(self.dirs(wt), [data])
        self.assertEqual(git(wt, "status", "--porcelain", "--", ".claude/settings.local.json").stdout, "")
        with open(os.path.join(root, ".git", "info", "exclude")) as f:
            self.assertEqual(f.read().count("/.claude/settings.local.json"), 1)

    def test_AC8_malformed_json_is_not_clobbered_and_says_why(self):
        """data-access AC8 — malformed JSON (and non-object / non-list) is left byte for byte, with a clear line"""
        cases = ['{"permissions": {"additionalDirectories": [', "[]", "null", '{"permissions": []}',
                 '{"permissions": {"additionalDirectories": "/x"}}', '\ufeff{"model": "x"}', "{//c\n}"]
        for text in cases:
            with self.subTest(text=text):
                root, data, name = self.product(settings=text)
                before = self.raw(root)
                r = self.start(root)
                self.assertEqual(self.raw(root), before)
                ls = self.lines(r)
                self.assertEqual(len(ls), 1, r.stdout + r.stderr)
                self.assertIn("did not add the data repo", ls[0])
                self.assertNotIn("Traceback", r.stderr)
                for action in ("on", "off", "show"):
                    ra = company(root, "data-access", *([] if action == "show" else [action]))
                    self.assertNotIn("Traceback", ra.stderr, action)
                    self.assertEqual(self.raw(root), before, action)

    def test_AC8b_undecodable_or_unreadable_file_gives_a_clear_message_not_a_traceback(self):
        """data-access AC8 — a settings file that is not UTF-8 (or unreadable) is left alone with a clear line"""
        root, data, name = self.product(settings="{}")
        with open(os.path.join(root, REL), "wb") as f:
            f.write(b'\xff\xfe{\x00}\x00')  # UTF-16 as some Windows editors save it
        before = self.raw(root)
        for args in (("refresh",), ("data-access", "on"), ("data-access", "off"), ("data-access",)):
            with self.subTest(args=args):
                r = company(root, *args)
                self.assertNotIn("Traceback", r.stderr, r.stderr)
                self.assertEqual(self.raw(root), before)

    def test_AC8c_off_on_an_unreadable_file_does_not_claim_nothing_was_there(self):
        """data-access AC8 — off on a broken file says it left the entry, not that none was there"""
        root, data, name = self.product()
        self.start(root)
        self.put(root, '{"permissions": {"additionalDirectories": ["%s"]' % data)  # broken by hand, kit's entry in
        r = company(root, "data-access", "off")
        self.assertIn("left as it is", r.stdout)
        self.assertNotIn("nothing of the kit's was in", r.stdout)

    def test_AC9_windows_paths(self):
        """data-access AC9 — Windows paths: case and slashes folded, never a drive, HOME or a project parent"""
        home, proj = "C:\\Users\\Ceo", "C:\\Users\\Ceo\\code\\shop"
        refused = ["C:\\", "c:", "D:\\", "\\\\srv\\share", "C:\\Users", "c:/users/ceo/", "C:\\Users\\Ceo\\code"]
        for p in refused:
            self.assertIsNotNone(da.unsafe(p, proj, home=home, win=True), p)
        for p in ["C:\\Users\\Ceo\\company-data\\shop", "D:\\company-data\\shop", "C:\\Users\\Ceox\\data",
                  "\\\\srv\\share\\company-data\\shop"]:
            self.assertIsNone(da.unsafe(p, proj, home=home, win=True), p)
        self.assertTrue(da.same("C:\\Users\\Ceo\\company-data\\shop", "c:/USERS/ceo/company-data/shop/", win=True))
        self.assertTrue(da.same("..\\..\\company-data\\shop", "C:\\Users\\Ceo\\company-data\\shop", root=proj,
                                win=True))
        self.assertFalse(da.same("C:\\Users\\Ceo\\company-data\\shop", "C:\\Users\\Ceo\\company-data", win=True))
        self.assertFalse(da.same("C:\\data", "D:\\data", win=True))
        self.assertTrue(da._holds(da.norm(proj, win=True), da.norm("c:/users/ceo/code/shop/data", win=True), win=True))
        # a kit entry written with Windows spelling is found and dropped whatever the user's case and slashes
        s = {"permissions": {"additionalDirectories": ["D:/Mine", "c:/users/ceo/company-data/shop/"]}}
        orig_win = da.compat.IS_WIN
        da.compat.IS_WIN = True
        try:
            self.assertEqual(da._drop(s, "C:\\Users\\Ceo\\company-data\\shop", proj), 1)
        finally:
            da.compat.IS_WIN = orig_win
        self.assertEqual(s["permissions"]["additionalDirectories"], ["D:/Mine"])
        self.assertEqual(ntpath.normcase(da.norm("C:/A/b/", win=True)), ntpath.normcase("C:\\A\\b"))


if __name__ == "__main__":
    unittest.main()
