"""The kit finds itself (bin/company KIT, COMPANY_KIT override) and generated text names that real location."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", "bin", "company")
REAL_KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
OLD = "ai" + "-kit"  # the old kit's name, never written literally

CFG = {"product": "T", "lead_family": "claude", "providers": ["claude", "agy", "opencode"],
       "roles": {"pm": {"tier": "high", "family": "not-lead", "backup": ["gemini", "glm"]},
                "reviewer": {"tier": "high", "family": "not-lead"},
                "qa": {"tier": "high", "backup": ["gemini"]},
                "builder": {"tier": ["low", "mid"]}}}


def load(kit_env=None):
    """A fresh copy of bin/company, loaded with COMPANY_KIT set to kit_env (or unset)."""
    env = {k: v for k, v in os.environ.items() if k != "COMPANY_KIT"}
    if kit_env is not None:
        env["COMPANY_KIT"] = kit_env
    loader = importlib.machinery.SourceFileLoader("company_fresh", BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_fresh", loader))
    with mock.patch.dict(os.environ, env, clear=True):
        loader.exec_module(mod)
    return mod


class StandalonePathsTest(unittest.TestCase):
    def test_kit_is_the_folder_the_script_lives_in(self):
        self.assertEqual(load().KIT, REAL_KIT)

    def test_company_kit_overrides(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(load(d).KIT, os.path.realpath(d))

    def test_kit_path_shows_home_as_tilde(self):
        c = load()
        with mock.patch.dict(os.environ, {"HOME": os.path.dirname(c.KIT), "USERPROFILE": os.path.dirname(c.KIT)}):
            shown = c.kit_path("company", "COMPANY.md").replace("\\", "/")
            self.assertTrue(shown.startswith("~/"))
            self.assertEqual(shown, "~/" + os.path.basename(c.KIT) + "/company/COMPANY.md")

    def test_kit_path_is_absolute_outside_home(self):
        c = load()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"HOME": d, "USERPROFILE": d}):
            self.assertEqual(c.kit_path("company", "COMPANY.md"), os.path.join(c.KIT, "company", "COMPANY.md"))

    def test_agents_block_names_the_real_kit(self):
        c = load()
        c.down_families = c.down_providers = c.down_models = lambda: {}
        block = c.agents_block(CFG)
        self.assertIn(c.kit_path("company", "COMPANY.md").replace("\\", "/"), block.replace("\\", "/"))
        self.assertNotIn(OLD, block)

    def test_agents_begin_marker_is_fixed(self):
        c = load()
        self.assertTrue(c.AGENTS_BEGIN.startswith("<!-- company:begin"))
        self.assertNotIn(OLD, c.AGENTS_BEGIN)


if __name__ == "__main__":
    unittest.main()
