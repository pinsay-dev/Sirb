"""Tests for seat variants in `company seat` (bin/company): a role's `variant:` takes a named model of its seat."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)

CFG = {"product": "T", "lead_family": "claude", "providers": ["claude", "agy", "opencode"],
       "roles": {"pm": {"tier": "high", "family": "not-lead", "backup": ["gemini", "glm"], "variant": "pro"},
                "reviewer": {"tier": "high", "family": "not-lead"},
                "db-architect": {"tier": "high", "family": "not-lead", "backup": ["gemini", "glm"]},
                "qa": {"tier": "high", "backup": ["gemini"]},
                "builder": {"tier": ["low", "mid"], "variant": "pro"}}}


def ids(seats):
    return [s["model_id"] for s in seats]


class SeatVariantTest(unittest.TestCase):
    def setUp(self):
        self._saved = company.down_families, company.down_providers, company.down_models
        company.down_families = lambda: {}
        company.down_providers = lambda: {}
        company.down_models = lambda: {}

    def tearDown(self):
        company.down_families, company.down_providers, company.down_models = self._saved

    def test_models_yml_keeps_flash_high_as_the_gemini_high_seat_and_argon_as_pro(self):
        g = company.models()["families"]["gemini"]["planning"]
        self.assertEqual(g["id"], "gemini-4-neon-high")
        self.assertEqual(g["variants"]["pro"], {"id": "gemini-4-argon-high",
                                                "ids": {"agy": "pro", "agy_cli": "gemini-4-argon-high"}})

    def test_a_role_with_the_variant_runs_on_argon(self):
        s = company.resolve(CFG, "pm")
        self.assertEqual((s["provider"], s["family"], s["model_id"], s["variant"]),
                         ("agy", "gemini", "gemini-4-argon-high", "pro"))
        cmd = company.headless_cmd(s, "/tmp/p.md", "/w")  # a string on POSIX, an argv list on Windows
        self.assertIn("--model gemini-4-argon-high", cmd if isinstance(cmd, str) else " ".join(cmd))

    def test_its_backups_are_flash_high_then_glm(self):
        self.assertEqual(ids(company.try_backups(CFG, "pm")), ["gemini-4-neon-high", "glm-5.4"])
        self.assertEqual(company.resolve(CFG, "pm", backup=True)["model_id"], "gemini-4-neon-high")
        self.assertIsNone(company.resolve(CFG, "pm", backup=True)["variant"])
        self.assertEqual(company.resolve(CFG, "pm", backup=2)["model_id"], "glm-5.4")

    def test_roles_without_the_variant_are_unchanged(self):
        for role in ("reviewer", "db-architect"):
            with self.subTest(role):
                self.assertEqual(company.resolve(CFG, role)["model_id"], "gemini-4-neon-high")
                self.assertEqual(ids(company.try_backups(CFG, role)), ["glm-5.4"])
        self.assertEqual(ids(company.try_backups(CFG, "qa")), ["gemini-4-neon-high"])

    def test_the_variant_is_ignored_where_the_family_has_none(self):
        company.down_families = lambda: {"gemini": {}}
        s = company.resolve(CFG, "pm")
        self.assertEqual((s["family"], s["model_id"], s["variant"]), ("glm", "glm-5.4", None))
        self.assertEqual(company.resolve(CFG, "builder", "mid")["model_id"], "glm-5.4")
        company.down_families = lambda: {}
        self.assertEqual(company.resolve(CFG, "builder", "mid", family="gemini")["model_id"], "gemini-4-argon-medium")
        self.assertEqual(company.resolve(CFG, "builder", "low", family="gemini")["model_id"], "gemini-4-neon-low")

    def test_the_agents_md_seats_line_names_both_backups(self):
        self.assertIn("`pm` gemini · gemini-4-argon-high (backup gemini · gemini-4-neon-high, then glm · glm-5.4)",
                      company.agents_block(CFG))
        self.assertIn("`reviewer` gemini · gemini-4-neon-high (backup glm · glm-5.4)", company.agents_block(CFG))


if __name__ == "__main__":
    unittest.main()
