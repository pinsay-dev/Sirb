"""Sirb rename & backward-compatibility tests (T02)."""
import hermetic  # noqa: F401  (must be first: isolates machine state)
import json
import os
import shutil
import site
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KIT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(KIT, "company", "lib"))
import compat  # noqa: E402
import dispatch  # noqa: E402
import env as cenv  # noqa: E402
import keystore  # noqa: E402
import run_state  # noqa: E402

COMPANY_BIN = os.path.join(KIT, "company", "bin", "company")
INSTALL = os.path.join(KIT, "install.sh")


class EnvPriorityTest(unittest.TestCase):
    def test_get_priority_and_zero(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(cenv.get("PROGRESS", "1"), "1")
            self.assertFalse(cenv.is_set("PROGRESS"))
        with mock.patch.dict(os.environ, {"COMPANY_PROGRESS": "0"}, clear=True):
            self.assertEqual(cenv.get("PROGRESS"), "0")
            self.assertTrue(cenv.is_set("PROGRESS"))
        with mock.patch.dict(os.environ, {"SIRB_PROGRESS": "0", "COMPANY_PROGRESS": "1"}, clear=True):
            self.assertEqual(cenv.get("PROGRESS"), "0")
        with mock.patch.dict(os.environ, {"SIRB_PROGRESS": "", "COMPANY_PROGRESS": "0"}, clear=True):
            self.assertEqual(cenv.get("PROGRESS"), "0")

    def test_set_and_pop_both(self):
        d = {}
        cenv.set_both(d, "PORT", 8799)
        self.assertEqual(d, {"SIRB_PORT": "8799", "COMPANY_PORT": "8799"})
        cenv.pop_both(d, "PORT")
        self.assertEqual(d, {})

    def test_mirror_all_supported_vars(self):
        d = {"SIRB_PROGRESS": "0", "SIRB_PORT": "8799", "COMPANY_PORT": "8795", "COMPANY_KEYSTORE": "file"}
        cenv.mirror(d)
        self.assertEqual(d["COMPANY_PROGRESS"], "0")
        self.assertEqual(d["SIRB_PORT"], "8799")
        self.assertEqual(d["COMPANY_PORT"], "8799")
        self.assertEqual(d["SIRB_KEYSTORE"], "file")


class StateDirPrecedenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sirb-state-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_precedence(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        base = {"HOME": home, "USERPROFILE": home}
        # 5. Fresh HOME -> ~/.config/sirb
        with mock.patch.dict(os.environ, base, clear=True):
            self.assertEqual(cenv.state_dir(), os.path.join(home, ".config", "sirb"))
        # 4. Pre-existing ~/.config/company -> uses it without moving/deleting
        old = os.path.join(home, ".config", "company")
        os.makedirs(old)
        marker = os.path.join(old, "keep.txt")
        with open(marker, "w") as f:
            f.write("keep")
        with mock.patch.dict(os.environ, base, clear=True):
            self.assertEqual(cenv.state_dir(), old)
        self.assertTrue(os.path.isfile(marker))
        self.assertFalse(os.path.exists(os.path.join(home, ".config", "sirb")))
        # 3. Existing ~/.config/sirb wins over ~/.config/company
        new = os.path.join(home, ".config", "sirb")
        os.makedirs(new)
        with mock.patch.dict(os.environ, base, clear=True):
            self.assertEqual(cenv.state_dir(), new)
        # 2. COMPANY_STATE_DIR overrides ~/.config/sirb
        c_override = os.path.join(self.tmp, "c-state")
        with mock.patch.dict(os.environ, {**base, "COMPANY_STATE_DIR": c_override}, clear=True):
            self.assertEqual(cenv.state_dir(), c_override)
        # 1. SIRB_STATE_DIR overrides COMPANY_STATE_DIR
        s_override = os.path.join(self.tmp, "s-state")
        with mock.patch.dict(os.environ, {**base, "COMPANY_STATE_DIR": c_override, "SIRB_STATE_DIR": s_override},
                             clear=True):
            self.assertEqual(cenv.state_dir(), s_override)


@unittest.skipIf(compat.IS_WIN, "POSIX symlink test")
class SirbAliasAndChildEnvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sirb-cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_sirb_symlink_alias(self):
        sirb_bin = os.path.join(self.tmp, "sirb")
        os.symlink(COMPANY_BIN, sirb_bin)
        for args in (["where"], ["--help"]):
            r_co = subprocess.run([COMPANY_BIN] + args, capture_output=True, text=True)
            r_sb = subprocess.run([sirb_bin] + args, capture_output=True, text=True)
            self.assertEqual(r_co.returncode, 0, r_co.stderr)
            self.assertEqual(r_sb.returncode, 0, r_sb.stderr)
            self.assertEqual(r_sb.stdout, r_co.stdout)
        # status in an isolated temp product with isolated HOME/state
        home = os.path.join(self.tmp, "alias-home")
        state = os.path.join(self.tmp, "alias-state")
        prod = os.path.join(self.tmp, "alias-prod")
        for d in (home, state, prod, os.path.join(prod, "company")):
            os.makedirs(d)
        with open(os.path.join(prod, "company", "company.yml"), "w") as f:
            f.write("product: AliasDemo\nlead_family: claude\nproviders: [claude]\nroles: {}\nstate: files\n")
        with open(os.path.join(prod, "company", "STATUS.md"), "w") as f:
            f.write("# Status\n\n## Waiting for the CEO\n\n## Active\n")
        e = dict(os.environ, HOME=home, USERPROFILE=home, PYTHONPATH=site.getusersitepackages(),
                 SIRB_STATE_DIR=state, SIRB_PROGRESS="0", COMPANY_STATE_DIR=state, COMPANY_PROGRESS="0")
        r_co = subprocess.run([COMPANY_BIN, "status"], cwd=prod, env=e, capture_output=True, text=True)
        r_sb = subprocess.run([sirb_bin, "status"], cwd=prod, env=e, capture_output=True, text=True)
        self.assertEqual(r_co.returncode, 0, r_co.stderr)
        self.assertEqual(r_sb.returncode, 0, r_sb.stderr)
        self.assertEqual(r_sb.stdout, r_co.stdout)
        self.assertIn("AliasDemo", r_sb.stdout)

    def test_child_process_receives_both_sirb_and_company_env(self):
        # Set up a minimal v2 product + fake provider that dumps its env to JSON
        home = os.path.join(self.tmp, "home")
        state = os.path.join(self.tmp, "state")
        data_home = os.path.join(self.tmp, "data")
        prod = os.path.join(self.tmp, "prod")
        fakebin = os.path.join(self.tmp, "fakebin")
        dump_path = os.path.join(self.tmp, "child_env.json")
        for d in (home, state, data_home, prod, fakebin):
            os.makedirs(d)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=prod, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=prod, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=prod, check=True)

        # Fake claude CLI on PATH
        fake_claude = os.path.join(fakebin, "claude")
        with open(fake_claude, "w") as f:
            f.write(f"""#!{sys.executable}
import json, os, sys
if "--version" in sys.argv:
    print("claude 0.0.0-test")
    sys.exit(0)
if sys.argv[1:3] in (["auth", "status"], ["login", "status"]):
    print('{{"loggedIn": true}}')
    sys.exit(0)
with open({dump_path!r}, "w") as out:
    json.dump(dict(os.environ), out)
print("ok")
""")
        os.chmod(fake_claude, os.stat(fake_claude).st_mode | stat.S_IEXEC)

        # Fake provider yml in state/providers so only fake claude is needed
        base_env = {
            "HOME": home,
            "USERPROFILE": home,
            "PATH": fakebin + os.pathsep + os.environ.get("PATH", ""),
            "PYTHONPATH": site.getusersitepackages(),
            "SIRB_STATE_DIR": state,
            "SIRB_DATA_HOME": data_home,
            "SIRB_PROGRESS": "0",
            "SIRB_PROGRESS_OPEN": "0",
            "SIRB_PORT": "8899",
            "SIRB_KEYSTORE": "file",
            "SIRB_DATA_ACCESS_HOLD": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        r = subprocess.run(
            [sys.executable, COMPANY_BIN, "start", "--product", "Demo", "--providers", "claude",
             "--lead-family", "claude", "--yes", "--no-data-access"],
            cwd=prod, env=base_env, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        work_slug = "2026-12-14-demo"
        tdir = os.path.join(prod, "company", "work", work_slug, "tasks")
        os.makedirs(tdir, exist_ok=True)
        tfile = os.path.join(tdir, "T01.md")
        with open(tfile, "w") as f:
            f.write("# T01\n")

        r = subprocess.run(
            [sys.executable, COMPANY_BIN, "run", "builder", "--tier", "low", "--task-file", tfile],
            cwd=prod, env=base_env, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(dump_path) as f:
            child = json.load(f)
        for suffix in ("KIT", "STATE_DIR", "ROLE", "WORK", "TASK", "RUN",
                       "PROGRESS", "PROGRESS_OPEN", "PORT", "KEYSTORE", "DATA_ACCESS_HOLD", "DATA_HOME"):
            self.assertIn("SIRB_" + suffix, child)
            self.assertIn("COMPANY_" + suffix, child)
            self.assertEqual(child["SIRB_" + suffix], child["COMPANY_" + suffix])
            self.assertTrue(child["SIRB_" + suffix], f"SIRB_{suffix} should be non-empty")
        self.assertEqual(child["SIRB_ROLE"], "builder")
        self.assertEqual(child["SIRB_WORK"], work_slug)
        self.assertEqual(child["SIRB_TASK"], "T01")

    def test_dispatch_spawn_job_mirrors_sirb_env(self):
        captured = {}
        def fake_start(cmd, log, cwd, env):
            captured["env"] = dict(env)
            return {"id": "1", "pid": 1, "log": log}
        test_env = {
            "PATH": "/usr/bin:/bin",
            "SIRB_PROGRESS": "0",
            "SIRB_PORT": "8899",
            "SIRB_KEYSTORE": "file",
            "SIRB_DATA_ACCESS_HOLD": "1",
            "SIRB_KIT": "/tmp/kit",
            "SIRB_STATE_DIR": "/tmp/state",
        }
        with mock.patch.dict(os.environ, test_env, clear=True), mock.patch.object(dispatch.jobs, "start", fake_start):
            dispatch.spawn_job(["echo", "hi"], os.path.join(self.tmp, "d.log"), self.tmp)
        for suffix in ("PROGRESS", "PORT", "KEYSTORE", "DATA_ACCESS_HOLD", "KIT", "STATE_DIR"):
            self.assertEqual(captured["env"]["SIRB_" + suffix], test_env["SIRB_" + suffix])
            self.assertEqual(captured["env"]["COMPANY_" + suffix], test_env["SIRB_" + suffix])


class KeystoreFallbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sirb-ks-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = os.path.join(self.tmp, "kc")
        self.fakebin = os.path.join(self.tmp, "bin")
        os.makedirs(self.store)
        os.makedirs(self.fakebin)
        sec = os.path.join(self.fakebin, "security")
        with open(sec, "w") as f:
            f.write(f"""#!{sys.executable}
import os, re, sys
store = {self.store!r}
args = sys.argv[1:]
def flag(name):
    return args[args.index(name) + 1] if name in args else ""
if args[:1] == ["-i"]:
    line = sys.stdin.read()
    s = re.search(r' -s ([^ ]+)', line).group(1)
    a = re.search(r' -a ([^ ]+)', line).group(1)
    w = re.search(r' -w "(.*)"', line).group(1)
    with open(os.path.join(store, f"{{s}}__{{a}}"), "w") as out:
        out.write(w)
    sys.exit(0)
s, a = flag("-s"), flag("-a")
p = os.path.join(store, f"{{s}}__{{a}}")
if args[:1] == ["find-generic-password"]:
    if os.path.exists(p):
        with open(p) as inp:
            print(inp.read())
        sys.exit(0)
    sys.exit(44)
if args[:1] == ["delete-generic-password"]:
    if os.path.exists(p):
        os.remove(p)
        sys.exit(0)
    sys.exit(44)
sys.exit(1)
""")
        os.chmod(sec, os.stat(sec).st_mode | stat.S_IEXEC)

    def test_legacy_fallback_prefer_sirb_and_delete_both(self):
        new_svc = "dev.sirb.credentials"
        old_svc = keystore.LEGACY_SERVICE
        env = {
            "PATH": self.fakebin + os.pathsep + os.environ.get("PATH", ""),
            "SIRB_KEYSTORE": "keychain",
        }
        with mock.patch.dict(os.environ, env), mock.patch.object(keystore, "SERVICE", new_svc):
            # 1. Only legacy exists -> falls back to legacy
            with open(os.path.join(self.store, f"{old_svc}__anthropic"), "w") as f:
                f.write("legacy-secret-1234")
            self.assertEqual(keystore._get("keychain", "anthropic"), "legacy-secret-1234")

            # 2. Both exist -> prefers dev.sirb.credentials
            keystore._put("keychain", "anthropic", "sirb-secret-5678")
            self.assertEqual(keystore._get("keychain", "anthropic"), "sirb-secret-5678")

            # 3. Delete removes both
            keystore._del("keychain", "anthropic")
            self.assertIsNone(keystore._get("keychain", "anthropic"))
            self.assertFalse(os.path.exists(os.path.join(self.store, f"{new_svc}__anthropic")))
            self.assertFalse(os.path.exists(os.path.join(self.store, f"{old_svc}__anthropic")))


@unittest.skipIf(compat.IS_WIN, "install.sh is POSIX")
class InstallStateSelectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sirb-inst-state-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_fresh_home_creates_sirb(self):
        home = os.path.join(self.tmp, "fresh")
        os.makedirs(home)
        r = subprocess.run(["bash", INSTALL, "bin"], env={"HOME": home, "PATH": "/usr/bin:/bin"},
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isdir(os.path.join(home, ".config", "sirb")))
        self.assertFalse(os.path.exists(os.path.join(home, ".config", "company")))

    def test_existing_company_dir_reused(self):
        home = os.path.join(self.tmp, "legacy")
        old = os.path.join(home, ".config", "company")
        os.makedirs(old)
        r = subprocess.run(["bash", INSTALL, "bin"], env={"HOME": home, "PATH": "/usr/bin:/bin"},
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isdir(old))
        self.assertFalse(os.path.exists(os.path.join(home, ".config", "sirb")))


if __name__ == "__main__":
    unittest.main()
