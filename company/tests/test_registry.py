import hermetic  # noqa: F401
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
LIB = os.path.join(KIT, "company", "lib")
BIN = os.path.join(KIT, "company", "bin", "company")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import registry  # noqa: E402
import state  # noqa: E402


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _make_product(parent, folder, product_name, extra_yml=""):
    root = os.path.join(parent, folder)
    os.makedirs(os.path.join(root, "company"), exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    yml = f"product: {product_name}\n" + extra_yml
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write(yml)
    _git(root, "add", "company/company.yml")
    _git(root, "commit", "-q", "-m", "init")
    return os.path.realpath(root)


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="company-reg-")
        self.state_dir = os.path.join(self.tmp, "state")
        os.makedirs(self.state_dir, exist_ok=True)
        self.env_patch = mock.patch.dict(os.environ, {"COMPANY_STATE_DIR": self.state_dir})
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_remember_keeps_data_and_skips_unchanged_rewrite(self):
        root = _make_product(self.tmp, "alpha", "Alpha App")
        data_path = os.path.join(self.tmp, "alpha-data")
        state.set_data_dir("Alpha App", data_path)

        slug = registry.remember(root)
        self.assertEqual(slug, "alpha-app")
        conf_file = state.conf_path("Alpha App")
        conf = state.load_conf("Alpha App")
        self.assertEqual(conf["root"], root)
        self.assertEqual(conf["name"], "Alpha App")
        self.assertTrue(conf.get("seen"))
        self.assertEqual(conf["data"], os.path.abspath(data_path))

        mtime_before = os.stat(conf_file).st_mtime_ns
        slug2 = registry.remember(root)
        self.assertEqual(slug2, "alpha-app")
        self.assertEqual(os.stat(conf_file).st_mtime_ns, mtime_before)

    def test_remember_worktree_records_main_checkout(self):
        root = _make_product(self.tmp, "mainrepo", "MainRepo")
        wt = os.path.join(self.tmp, "wt-branch")
        _git(root, "worktree", "add", "-q", "-b", "feature/x", wt)
        slug = registry.remember(wt)
        self.assertEqual(slug, "mainrepo")
        self.assertEqual(state.load_conf("MainRepo")["root"], root)

    def test_listed_filtering_and_invalid_yaml_kept(self):
        # 1. .yml with no root
        os.makedirs(state.products_dir(), exist_ok=True)
        with open(os.path.join(state.products_dir(), "no-root.yml"), "w") as f:
            yaml.safe_dump({"name": "No Root"}, f)

        # 2. root removed
        gone = _make_product(self.tmp, "gone", "Gone Prod")
        registry.remember(gone)
        shutil.rmtree(gone)

        # 3. root without company/company.yml
        no_cfg = _make_product(self.tmp, "nocfg", "No Cfg")
        registry.remember(no_cfg)
        os.remove(os.path.join(no_cfg, "company", "company.yml"))

        # 4. root whose company.yml names another product
        mismatch = _make_product(self.tmp, "mismatch", "First Name")
        registry.remember(mismatch)
        with open(os.path.join(mismatch, "company", "company.yml"), "w") as f:
            f.write("product: Different Name\n")

        # 5. bare products/test-x/ folder
        os.makedirs(os.path.join(state.products_dir(), "test-x"), exist_ok=True)

        # 6. root whose company.yml is invalid YAML (kept with error set, why None)
        bad_yaml = _make_product(self.tmp, "badyaml", "Bad Yaml")
        registry.remember(bad_yaml)
        with open(os.path.join(bad_yaml, "company", "company.yml"), "w") as f:
            f.write("product: [unclosed\n")

        listed = registry.listed()
        self.assertEqual([e["slug"] for e in listed], ["bad-yaml"])
        self.assertIsNone(listed[0]["why"])
        self.assertIsNotNone(listed[0]["error"])

        by_slug = {e["slug"]: e for e in registry.entries()}
        self.assertEqual(by_slug["no-root"]["why"], "no checkout recorded")
        self.assertEqual(by_slug["gone-prod"]["why"], "folder missing")
        self.assertEqual(by_slug["no-cfg"]["why"], "no company here")
        self.assertEqual(by_slug["first-name"]["why"], "another product's folder")

    def test_usage_backfill_does_not_write_product_yml(self):
        root = _make_product(self.tmp, "backfill", "Backfill Co")
        with open(os.path.join(self.state_dir, "usage.yml"), "w") as f:
            yaml.safe_dump({"products": [root]}, f)

        listed = registry.listed()
        self.assertEqual([e["slug"] for e in listed], ["backfill-co"])
        self.assertEqual(listed[0]["root"], root)
        self.assertFalse(os.path.exists(state.conf_path("Backfill Co")))

    def test_order_and_default(self):
        r_b = _make_product(self.tmp, "b", "beta")
        r_a = _make_product(self.tmp, "a", "Alpha")
        r_c = _make_product(self.tmp, "c", "Gamma")
        registry.remember(r_b)
        registry.remember(r_a)
        registry.remember(r_c)

        self.assertEqual([e["slug"] for e in registry.listed()], ["alpha", "beta", "gamma"])

        with self.assertRaises(ValueError):
            registry.set_default("nope")

        registry.set_default("gamma")
        self.assertEqual(registry.default(), "gamma")
        self.assertEqual([e["slug"] for e in registry.listed()], ["gamma", "alpha", "beta"])

        registry.set_default(None)
        self.assertIsNone(registry.default())
        self.assertEqual([e["slug"] for e in registry.listed()], ["alpha", "beta", "gamma"])

        registry.set_default("gamma")
        shutil.rmtree(r_c)
        self.assertIsNone(registry.default())

    def test_bad_product_files_never_break_the_list(self):
        """REVIEW 5 (PLAN D7): one unreadable or non-mapping products/*.yml, or a non-string usage.yml entry,
        leaves the healthy companies listed."""
        root = _make_product(self.tmp, "alpha", "Alpha App")
        self.assertEqual(registry.remember(root), "alpha-app")
        d = state.products_dir()
        with open(os.path.join(d, "bad.yml"), "w") as f:
            f.write("root: [unclosed\n")
        with open(os.path.join(d, "listy.yml"), "w") as f:
            f.write("- 1\n- 2\n")
        with open(os.path.join(d, "numname.yml"), "w") as f:
            f.write("name: 42\nroot: 7\n")
        with open(os.path.join(self.state_dir, "usage.yml"), "w") as f:
            f.write("products: [1, null, {x: 1}]\n")
        self.assertEqual([e["slug"] for e in registry.listed()], ["alpha-app"])
        why = {e["slug"]: e["why"] for e in registry.entries()}
        self.assertEqual(why["bad"], "no checkout recorded")
        self.assertEqual(why["listy"], "no checkout recorded")
        self.assertEqual(why["numname"], "no checkout recorded")
        self.assertEqual(registry.find("alpha-app")["root"], root)
        registry.mark_opened("bad")  # never raises

    def test_mark_opened_sets_once(self):
        root = _make_product(self.tmp, "opened", "Opened Co")
        registry.remember(root)
        registry._save("opened-co", {"opened": "2020-01-01"})
        registry.mark_opened("opened-co")
        self.assertEqual(state.load_conf("opened-co")["opened"], "2020-01-01")

        # Also verify mark_opened sets it when not yet set
        root2 = _make_product(self.tmp, "opened2", "Opened Two")
        registry.remember(root2)
        registry.mark_opened("opened-two")
        self.assertEqual(state.load_conf("opened-two")["opened"], registry._today())

    def test_cli_refresh_and_console(self):
        root = _make_product(
            self.tmp,
            "cli-prod",
            "Demo",
            extra_yml="lead_family: claude\nproviders: [claude]\nroles: {}\n",
        )
        env = dict(os.environ)
        env["COMPANY_STATE_DIR"] = self.state_dir
        env["COMPANY_DATA_HOME"] = os.path.join(self.state_dir, "company-data")

        r = subprocess.run([sys.executable, BIN, "refresh"], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, msg=r.stderr + r.stdout)
        self.assertEqual(state.load_conf("Demo").get("root"), root)

        r = subprocess.run([sys.executable, BIN, "console", "list"], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, msg=r.stderr + r.stdout)
        self.assertIn("demo", r.stdout)

        r = subprocess.run([sys.executable, BIN, "console", "default", "demo"], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, msg=r.stderr + r.stdout)

        r = subprocess.run([sys.executable, BIN, "console", "default"], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, msg=r.stderr + r.stdout)
        self.assertEqual(r.stdout.strip(), "demo")

        r = subprocess.run([sys.executable, BIN, "console", "default", "nope"], cwd=root, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
