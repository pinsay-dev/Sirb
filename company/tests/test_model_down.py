"""Tests for model-level downs in bin/company: `company down <model> --model` and seat resolution around it."""
import hermetic  # noqa: F401  (first: isolates machine state)
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli_md", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_md", _loader))
_loader.exec_module(company)

CFG = {"product": "T", "lead_family": "claude", "providers": ["claude", "agy", "opencode"],
       "roles": {"pm": {"tier": "high", "family": "not-lead", "backup": ["gemini", "glm"], "variant": "pro"},
                 "reviewer": {"tier": "high", "family": "not-lead"},
                 "builder": {"tier": ["low", "mid"], "variant": "pro"}}}
ARGON = {"gemini-4-argon": {"since": "2026-10-29 08:00", "reason": "weekly limit"}}


def ids(seats):
    return [s["model_id"] for s in seats]


class ModelDownResolveTest(unittest.TestCase):
    def setUp(self):
        self._saved = company.down_families, company.down_providers, company.down_models
        company.down_families = lambda: {}
        company.down_providers = lambda: {}
        company.down_models = lambda: dict(ARGON)

    def tearDown(self):
        company.down_families, company.down_providers, company.down_models = self._saved

    def test_a_prefix_covers_its_models_at_a_dash_only(self):
        self.assertEqual(company.model_down("gemini-4-argon-high", ARGON), "gemini-4-argon")
        self.assertEqual(company.model_down("gemini-4-argon-medium", ARGON), "gemini-4-argon")
        self.assertEqual(company.model_down("gemini-4-argon", ARGON), "gemini-4-argon")
        self.assertIsNone(company.model_down("gemini-4-argonx-high", ARGON))
        self.assertIsNone(company.model_down("gemini-4-neon-high", ARGON))

    def test_the_variant_role_runs_on_flash_high_when_argon_is_down(self):
        s = company.resolve(CFG, "pm")
        self.assertEqual((s["provider"], s["model_id"], s["variant"]), ("agy", "gemini-4-neon-high", None))
        self.assertEqual(ids(company.try_backups(CFG, "pm")), ["glm-5.4"])

    def test_flash_seats_stay_on(self):
        self.assertEqual(company.resolve(CFG, "reviewer")["model_id"], "gemini-4-neon-high")
        self.assertEqual(company.resolve(CFG, "builder", tier="mid", family="gemini")["model_id"],
                         "gemini-4-neon-medium")

    def test_a_down_seat_model_takes_its_family_off_that_seat(self):
        company.down_models = lambda: {"gemini-4-neon-high": {}}
        self.assertEqual(company.resolve(CFG, "reviewer")["model_id"], "glm-5.4")
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            company.resolve(CFG, "reviewer", family="gemini")
        self.assertIn("company up gemini-4-neon-high --model", err.getvalue())
        self.assertEqual(company.resolve(CFG, "builder", tier="low", family="gemini")["model_id"], "gemini-4-neon-low")

    def test_nothing_down_keeps_argon(self):
        company.down_models = lambda: {}
        self.assertEqual(company.resolve(CFG, "pm")["model_id"], "gemini-4-argon-high")


class ModelDownCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._saved = company.DOWN_FILE, company.repo_root
        company.DOWN_FILE = os.path.join(self.tmp.name, "down.yml")
        company.repo_root = lambda: (_ for _ in ()).throw(SystemExit(1))  # no product: skip the refresh

    def tearDown(self):
        company.DOWN_FILE, company.repo_root = self._saved
        self.tmp.cleanup()

    def run_cmd(self, name, up=False, provider=False, model=True, reason=None):
        a = argparse.Namespace(family=name, provider=provider, model=model, reason=reason)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            company.cmd_down(a, up=up)

    def read(self):
        with open(company.DOWN_FILE) as f:
            return yaml.safe_load(f)

    def test_down_and_up_a_model(self):
        self.run_cmd("gemini-4-argon", reason="weekly limit")
        d = self.read()
        self.assertEqual(d["down_models"]["gemini-4-argon"]["reason"], "weekly limit")
        self.assertNotIn("gemini", d.get("down") or {})
        self.run_cmd("gemini-4-argon", up=True)
        self.assertEqual(self.read()["down_models"], {})

    def test_refuses_a_family_an_unknown_model_and_both_flags(self):
        for kw in ({"name": "gemini"}, {"name": "gemini-9"}, {"name": "gemini-4-argon", "provider": True}):
            with self.subTest(kw), self.assertRaises(SystemExit):
                self.run_cmd(**kw)
        self.assertFalse(os.path.exists(company.DOWN_FILE))

    def test_the_family_down_is_unchanged(self):
        self.run_cmd("glm", model=False, reason="probe")
        self.assertEqual(self.read()["down"]["glm"]["reason"], "probe")


if __name__ == "__main__":
    unittest.main()
