"""The console's data: models.yml `recommend`, provider labels/checks/links, providers/keys.yml."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import os
import re
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)


class ProviderDataTest(unittest.TestCase):
    def test_planning_order_names_only_known_families(self):
        M = company.models()
        order = M["recommend"]["planning_order"]
        self.assertTrue(order)
        self.assertEqual(set(order) - set(M["families"]), set())

    def test_every_provider_has_label_links_and_a_check(self):
        provs = company.providers_all()
        self.assertEqual(set(provs), {"claude", "codex", "agy", "opencode"})
        for name, p in provs.items():
            with self.subTest(name):
                self.assertTrue(p["label"])
                self.assertTrue(p["links"]["install"].startswith("https://"))
                self.assertTrue(p["links"]["signup"].startswith("https://"))
                self.assertEqual(p["check"]["bin"], p["check"]["version"][0])
                re.compile(p["check"]["signed_in"])

    def test_keys_catalogue_is_consistent(self):
        keys = company.key_catalogue()
        provs = company.providers_all()
        self.assertIn("anthropic", keys)
        for kid, k in keys.items():
            with self.subTest(kid):
                self.assertTrue(k["label"] and k["env"] and k["signup"].startswith("https://"))
                self.assertEqual(set(k["tools"]) - set(provs), set())
                if "test" in k:
                    self.assertTrue(k["test"]["url"].startswith("https://"))
                    self.assertTrue(any("{key}" in v for v in k["test"]["headers"].values()))
                    self.assertNotIn("{key}", k["test"]["url"])
        for name, p in provs.items():
            if p.get("api_key"):
                self.assertIn(name, keys[p["api_key"]]["tools"])

    def test_no_referral_codes_in_links(self):
        texts = [str(p["links"]) for p in company.providers_all().values()]
        texts += [k["signup"] for k in company.key_catalogue().values()]
        for t in texts:
            self.assertNotRegex(t, r"(?i)ref=|referral|affiliate|utm_|invite")


if __name__ == "__main__":
    unittest.main()
