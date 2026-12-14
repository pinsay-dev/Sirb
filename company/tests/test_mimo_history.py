"""MiMo was removed on 2026-11-15 (CEO: "remove mimo at all"). Past runs that name it must still display."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import sys
import unittest

_LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib"))
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import ledger  # noqa: E402
import usage  # noqa: E402

OLD = {"cache_read": 1000, "cache_write": 0, "end": "2026-10-20 10:05", "exit": 0, "input": 200,
       "model_id": "mimo-v2.6-pro", "models": ["mimo-v2.6-pro"], "output": 100, "provider": "opencode",
       "role": "builder", "seat": "opencode · mimo-v2.6-pro · tier mid · backup", "session": None,
       "source": "estimate", "start": "2026-10-20 10:00", "tier": "mid", "usd": 0.05, "via": "company run",
       "work": "2026-10-20-old-work", "workdir": "/w"}
NEW = dict(OLD, model_id="glm-5.3", models=["glm-5.3"], seat="opencode · glm-5.3 · tier mid", usd=0.2,
           end="2026-11-15 10:05", start="2026-11-15 10:00", work="2026-11-15-new-work")


class MimoHistoryTest(unittest.TestCase):
    def test_models_yml_has_no_mimo(self):
        m = usage.load_models()
        self.assertNotIn("mimo", m["families"])
        self.assertNotIn("mimo", m["implementation_order"])
        self.assertNotIn("mimo", m["quotas"])
        self.assertFalse([k for k in m["prices"] if k.startswith("mimo")])

    def test_a_mimo_model_is_unpriced_and_has_no_family(self):
        prices = usage.load_models()["prices"]
        self.assertIsNone(usage.price_for("mimo-v2.6-pro", prices))
        self.assertEqual(usage.usd("mimo-v2.6-pro", prices, 1000, 0, 0, 1000), 0.0)
        self.assertIsNone(usage.family_of("mimo-v2.6-pro"))

    def test_old_mimo_ledger_rows_still_display_with_their_stored_cost(self):
        br = ledger.by_role([OLD, NEW])
        self.assertEqual(br["runs"], 2)
        self.assertAlmostEqual(br["usd"], 0.25)
        seats = {s["seat"]: s for s in br["seats"]}
        self.assertIn("opencode · mimo-v2.6-pro · tier mid", seats)
        self.assertAlmostEqual(seats["opencode · mimo-v2.6-pro · tier mid"]["usd"], 0.05)
        self.assertIn("2026-10-20-old-work", {w["work"] for w in br["work"]})
        self.assertEqual(ledger.cell(OLD), "~1.3k tok · $0.05")


if __name__ == "__main__":
    unittest.main()
