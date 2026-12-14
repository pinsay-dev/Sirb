"""Machine state is the kit's own: $COMPANY_STATE_DIR, its own launchd labels, no built-in product list."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
USAGE = os.path.join(HERE, "..", "lib", "usage.py")
BIN = os.path.join(HERE, "..", "bin", "company")
OLD = "ai" + "-kit"  # the old kit's name, never written literally


def load(path, name, env):
    """A fresh copy of a module, its module-level paths computed from `env` (COMPANY_* unset unless given)."""
    base = {k: v for k, v in os.environ.items()
            if k not in ("SIRB_STATE_DIR", "SIRB_DOWN_FILE", "COMPANY_STATE_DIR", "COMPANY_DOWN_FILE")}
    base.update(env)
    with mock.patch.dict(os.environ, base, clear=True):
        loader = importlib.machinery.SourceFileLoader(name, path)
        spec = importlib.util.spec_from_loader(name, loader)
        mod = importlib.util.module_from_spec(spec)
        import sys
        sys.path.insert(0, os.path.dirname(USAGE))
        try:
            loader.exec_module(mod)
        finally:
            sys.path.pop(0)
    return mod


class StandaloneStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_state_dir_env(self):
        env = {"COMPANY_STATE_DIR": self.tmp}
        u, c = load(USAGE, "usage_a", env), load(BIN, "company_a", env)
        self.assertEqual(u.STATE_DIR, os.path.join(self.tmp, "usage"))
        self.assertEqual(u.CONFIG_FILE, os.path.join(self.tmp, "usage.yml"))
        self.assertEqual(u.DOWN_FILE, os.path.join(self.tmp, "down.yml"))
        self.assertEqual(c.DOWN_FILE, os.path.join(self.tmp, "down.yml"))

    def test_down_file_env(self):
        x = os.path.join(self.tmp, "x.yml")
        env = {"COMPANY_STATE_DIR": self.tmp, "COMPANY_DOWN_FILE": x}
        self.assertEqual(load(USAGE, "usage_b", env).DOWN_FILE, x)
        self.assertEqual(load(BIN, "company_b", env).DOWN_FILE, x)

    def test_default_under_home(self):
        u = load(USAGE, "usage_c", {"HOME": self.tmp, "USERPROFILE": self.tmp})
        self.assertEqual(u.STATE_ROOT, os.path.join(self.tmp, ".config", "sirb"))

    def test_labels_are_not_the_old_kits(self):
        u = load(USAGE, "usage_d", {"COMPANY_STATE_DIR": self.tmp})
        self.assertNotIn(OLD, u.LABEL + u.LABEL_CHECK + u.PLIST + u.PLIST_CHECK)

    def test_register_product_once(self):
        u = load(USAGE, "usage_e", {"COMPANY_STATE_DIR": self.tmp})
        prod = os.path.join(self.tmp, "prod")
        self.assertTrue(u.register_product(prod))
        self.assertFalse(u.register_product(prod))
        self.assertEqual(u.load_config()["products"], [os.path.realpath(prod)])

    def test_no_builtin_products(self):
        u = load(USAGE, "usage_f", {"COMPANY_STATE_DIR": os.path.join(self.tmp, "empty")})
        self.assertEqual(u.load_config()["products"], [])

    def test_check_job_not_created_without_install(self):
        u = load(USAGE, "usage_g", {"COMPANY_STATE_DIR": self.tmp})
        u.HOME = self.tmp
        u.PLIST = os.path.join(self.tmp, "LaunchAgents", "a.plist")
        u.PLIST_CHECK = os.path.join(self.tmp, "LaunchAgents", "b.plist")
        with mock.patch.object(u.subprocess, "run", side_effect=AssertionError("launchctl must not run")):
            self.assertIsNone(u.sync_check_job({}, {}, force=False))
        self.assertFalse(os.path.exists(u.PLIST_CHECK))

    def test_plist_carries_company_env(self):
        u = load(USAGE, "usage_h", {"COMPANY_STATE_DIR": self.tmp})
        with mock.patch.dict(os.environ, {"COMPANY_STATE_DIR": "/x/a&b"}):
            xml = u._plist("dev.sirb.usage", "nightly", [{"Hour": 23, "Minute": 30}],
                           os.path.join(self.tmp, "nightly.log"))
        self.assertIn("<key>SIRB_STATE_DIR</key><string>/x/a&amp;b</string>", xml)
        self.assertIn("<key>COMPANY_STATE_DIR</key><string>/x/a&amp;b</string>", xml)
        self.assertIn("<key>PATH</key>", xml)

    def test_plist_omits_unset_company_env(self):
        u = load(USAGE, "usage_i", {"COMPANY_STATE_DIR": self.tmp})
        env = {k: v for k, v in os.environ.items()
               if k not in ("SIRB_STATE_DIR", "SIRB_DOWN_FILE", "SIRB_KIT",
                            "COMPANY_STATE_DIR", "COMPANY_DOWN_FILE", "COMPANY_KIT")}
        with mock.patch.dict(os.environ, env, clear=True):
            xml = u._plist("dev.sirb.usage-check", "check", [], os.path.join(self.tmp, "check.log"))
        self.assertIn("<key>PATH</key>", xml)
        self.assertNotIn("SIRB_STATE_DIR", xml)
        self.assertNotIn("COMPANY_STATE_DIR", xml)

    def test_load_creates_launchagents_folder(self):
        u = load(USAGE, "usage_j", {"COMPANY_STATE_DIR": self.tmp})
        plist = os.path.join(self.tmp, "nope", "LaunchAgents", "x.plist")
        with mock.patch.object(u.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stderr="")
            u._load(plist, "dev.x", "nightly", [{"Hour": 23, "Minute": 30}], os.path.join(self.tmp, "log"))
        self.assertTrue(os.path.isfile(plist))
        with open(plist) as f:
            self.assertIn("<key>Label</key><string>dev.x</string>", f.read())

    def test_kit_env(self):
        u = load(USAGE, "usage_k", {"COMPANY_KIT": self.tmp})
        self.assertEqual(u.KIT, os.path.realpath(self.tmp))


if __name__ == "__main__":
    unittest.main()
