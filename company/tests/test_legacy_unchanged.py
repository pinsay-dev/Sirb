"""The generated AGENTS.md block: a product without `state: v2` gets the same text as before recorded state; a v2
product gets one more paragraph (T16)."""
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

CFG = {"product": "T", "lead_family": "claude", "providers": ["claude"], "roles": {}}


class AgentsBlockTest(unittest.TestCase):
    def test_legacy_has_no_v2_text(self):
        b = company.agents_block(dict(CFG))
        self.assertNotIn("{{", b)
        self.assertNotIn("State is recorded", b)
        self.assertRegex(b, r"Seats today: \(none\)\.\n\n\*\*If you are the session")

    def test_v2_adds_one_paragraph(self):
        legacy = company.agents_block(dict(CFG))
        b = company.agents_block(dict(CFG, state="v2"))
        self.assertNotIn("{{", b)
        self.assertIn("**State is recorded (`state: v2`).**", b)
        self.assertIn(company.kit_path() + "/company/COMPANY.md", b)
        self.assertEqual(re.sub(r"\n\n\*\*State is recorded.*?\n(?=\n)", "\n", b, flags=re.S), legacy)


if __name__ == "__main__":
    unittest.main()
