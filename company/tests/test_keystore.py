"""API keys (lib/keystore.py) and their use in `company run`: stores, validation, sign-in mode, env, redaction, test.
The real keychain is never touched: COMPANY_KEYSTORE forces a backend and a fake `security` sits first on PATH."""
import hermetic  # noqa: F401  (first: isolates machine state)
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import stat
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import compat  # noqa: E402
import keystore  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)
CAT = company.key_catalogue()
PROVS = company.providers_all()
SECRET = "sk-ant-api03-TESTtestTEST1234567890abcd"

FAKE_SECURITY = r'''#!/usr/bin/python3
import os, re, sys
store = os.environ["FAKE_KEYCHAIN"]
with open(os.path.join(store, "argv.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
def path(s, a):
    return os.path.join(store, s + "__" + a)
args = sys.argv[1:]
if args == ["-i"]:
    line = sys.stdin.read()
    m = re.match(r'add-generic-password -U -s (\S+) -a (\S+) -l "[^"]*" -w "([^"]*)"\n$', line)
    if not m:
        sys.exit(2)
    open(path(m.group(1), m.group(2)), "w").write(m.group(3))
    sys.exit(0)
s, a = args[args.index("-s") + 1], args[args.index("-a") + 1]
if args[0] == "find-generic-password":
    if not os.path.exists(path(s, a)):
        sys.exit(44)
    print(open(path(s, a)).read())
elif args[0] == "delete-generic-password":
    if os.path.exists(path(s, a)):
        os.remove(path(s, a))
'''


class Base(unittest.TestCase):
    backend = "file"

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="keys-state-")
        self.bin = tempfile.mkdtemp(prefix="keys-bin-")
        self.chain = tempfile.mkdtemp(prefix="keys-chain-")
        p = os.path.join(self.bin, "security")
        with open(p, "w") as f:
            f.write(FAKE_SECURITY)
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        self.env = mock.patch.dict(os.environ, {"COMPANY_STATE_DIR": self.state, "COMPANY_KEYSTORE": self.backend,
                                                "FAKE_KEYCHAIN": self.chain,
                                                "PATH": self.bin + os.pathsep + os.environ.get("PATH", "")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        for d in (self.state, self.bin, self.chain):
            shutil.rmtree(d, ignore_errors=True)

    def files_text(self, root):
        out = ""
        for dp, _, fns in os.walk(root):
            for fn in fns:
                with open(os.path.join(dp, fn), errors="replace") as f:
                    out += f.read()
        return out


class FileStoreTest(Base):
    def test_an_old_loose_secrets_folder_is_tightened(self):
        os.makedirs(os.path.join(self.state, "secrets"), mode=0o755)
        os.chmod(os.path.join(self.state, "secrets"), 0o755)
        keystore.save("anthropic", SECRET, CAT)
        if not compat.IS_WIN:  # POSIX file modes: Windows has no 0600/0700 bits
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.state, "secrets")).st_mode), 0o700)

    def test_save_get_delete(self):
        e = keystore.save("anthropic", SECRET + "\n", CAT)
        self.assertEqual(e, {"id": "anthropic", "saved": e["saved"], "masked": "••••abcd", "backend": "file"})
        f = os.path.join(self.state, "secrets", "anthropic")
        if not compat.IS_WIN:  # POSIX file modes: Windows has no 0600/0700 bits
            self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(f)).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(keystore.meta_path()).st_mode), 0o600)
        with open(keystore.meta_path()) as fh:
            self.assertNotIn(SECRET, fh.read())
        self.assertEqual(keystore.get("anthropic"), SECRET)
        self.assertTrue(keystore.delete("anthropic", CAT))
        self.assertFalse(os.path.exists(f))
        self.assertIsNone(keystore.get("anthropic"))

    def test_refuses_bad_keys_and_ids(self):
        for bad in ("short", "has space 12345", 'quote"123456', "back\\slash123", "x" * 600):
            with self.subTest(bad):
                with self.assertRaises(keystore.KeyError_):
                    keystore.save("openai", bad, CAT)
        with self.assertRaises(keystore.KeyError_):
            keystore.save("nope", SECRET, CAT)
        with self.assertRaises(keystore.KeyError_):
            keystore.save("../etc", SECRET, CAT)

    def test_signin_env_and_delete_resets(self):
        with self.assertRaises(keystore.KeyError_):
            keystore.set_signin("claude", "api_key", PROVS)  # key not saved yet
        with self.assertRaises(keystore.KeyError_):
            keystore.set_signin("agy", "api_key", PROVS)  # agy has no API-key sign-in
        keystore.save("anthropic", SECRET, CAT)
        self.assertEqual(keystore.env_for("claude", PROVS, CAT), {})  # still on its subscription
        keystore.set_signin("claude", "api_key", PROVS)
        self.assertEqual(keystore.env_for("claude", PROVS, CAT), {"ANTHROPIC_API_KEY": SECRET})
        self.assertEqual(keystore.env_for("codex", PROVS, CAT), {})
        keystore.delete("anthropic", CAT)
        self.assertEqual(keystore.signin("claude"), "subscription")

    def test_redact(self):
        text = f"key {SECRET} and sk-proj-AAAAAAAAAAAAAAAAAAAAAAAA1234 and AIza{'B' * 35} and mine-secret-9999"
        out = keystore.redact(text, ["mine-secret-9999"])
        self.assertNotIn(SECRET, out)
        self.assertNotIn("mine-secret-9999", out)
        self.assertIn("••••abcd", out)
        self.assertIn("••••1234", out)
        self.assertEqual(keystore.redact("nothing here", []), "nothing here")

    def test_key_test(self):
        keystore.save("openai", "sk-test-0123456789abcdefWXYZ", CAT)
        seen = {}

        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class Ok:
            def open(self, req, timeout=None):
                seen["auth"] = req.get_header("Authorization")
                seen["url"] = req.full_url
                return Resp()

        class Denied:
            def open(self, req, timeout=None):
                raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)

        r = keystore.test("openai", CAT, opener=Ok())
        self.assertTrue(r["ok"])
        self.assertEqual(seen["auth"], "Bearer sk-test-0123456789abcdefWXYZ")
        self.assertNotIn("sk-test", seen["url"])
        r = keystore.test("openai", CAT, opener=Denied())
        self.assertEqual((r["ok"], r["status"], r["error"]), (False, 401, "rejected"))
        self.assertEqual(keystore.test("zhipu", CAT)["error"], "no_test")
        self.assertEqual(keystore.test("groq", CAT)["error"], "not_saved")


@unittest.skipIf(compat.IS_WIN, "drives the macOS `security` stub; Windows has wincred (test_keystore_win)")
class KeychainTest(Base):
    backend = "keychain"

    def test_secret_goes_in_on_stdin_never_argv(self):
        keystore.save("anthropic", SECRET, CAT)
        self.assertEqual(keystore.get("anthropic"), SECRET)
        with open(os.path.join(self.chain, "argv.log")) as f:
            argv = f.read()
        self.assertNotIn(SECRET, argv)
        self.assertIn("-i", argv)
        self.assertNotIn(SECRET, self.files_text(self.state))  # only the keychain holds it
        keystore.delete("anthropic", CAT)
        self.assertIsNone(keystore.get("anthropic"))


class RunTest(Base):
    def test_run_streaming_redacts_and_passes_env(self):
        keystore.save("anthropic", SECRET, CAT)
        keystore.set_signin("claude", "api_key", PROVS)
        env, known = company.key_env("claude")
        self.assertEqual(env["ANTHROPIC_API_KEY"], SECRET)
        out = io.StringIO()
        echo_cmd = 'echo "got %ANTHROPIC_API_KEY%"' if compat.IS_WIN else 'echo "got $ANTHROPIC_API_KEY"'
        with contextlib.redirect_stdout(out):
            rc, tail = company.run_streaming(echo_cmd, env, known)
        self.assertEqual(rc, 0)
        self.assertNotIn(SECRET, out.getvalue() + tail)
        self.assertIn("got ••••abcd", out.getvalue())
        env, _ = company.key_env("codex")
        self.assertIsNone(env)


if __name__ == "__main__":
    unittest.main()
