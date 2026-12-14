"""Tests for per-model quotas (models.yml `quotas.<family>.models`): counting, the switch and the lift (usage.py)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import usage  # noqa: E402

NOW = datetime(2026, 10, 29, 8, 0, tzinfo=timezone.utc)  # Thu; gemini resets Wed 11:27 Riyadh
Q = {"gemini": {"plan": "Pro", "models": ["gemini-4-argon"], "resets": "Wed 11:27", "tz": "Asia/Riyadh",
                "budget": 10, "switch_at": 0.9, "min_hours_left": 24},
     "glm": {"plan": "Lite", "resets": "Wed 11:27", "tz": "Asia/Riyadh", "budget": 10, "switch_at": 0.9,
             "min_hours_left": 24}}


def rec(fam, model, usd, hours_ago=1):
    return {"ts": NOW - timedelta(hours=hours_ago), "family": fam, "model": model, "usd": usd}


class Fake:
    """Stands in for down.yml and the `company` CLI."""
    def __init__(self, ds):
        self.ds, self.calls = ds, []

    def __enter__(self):
        self.saved = usage.down_state, usage._company, usage.refresh_products
        usage.down_state = lambda: self.ds
        usage._company = lambda args, cwd=None: (self.calls.append(args), (0, ""))[1]
        usage.refresh_products = lambda products: None
        return self

    def __exit__(self, *exc):
        usage.down_state, usage._company, usage.refresh_products = self.saved


class ModelQuotaTest(unittest.TestCase):
    def test_only_the_listed_models_count(self):
        recs = [rec("gemini", "gemini-4-argon", 6), rec("gemini", "gemini-3.8-flash", 50),
                rec("gemini", "gemini", 50), rec("glm", "glm-5.3", 3)]
        st = usage.quota_status(recs, Q, {}, NOW)
        self.assertAlmostEqual(st["gemini"]["used"], 6)
        self.assertEqual(st["gemini"]["models"], ["gemini-4-argon"])
        self.assertAlmostEqual(st["glm"]["used"], 3)
        self.assertEqual(st["glm"]["models"], [])

    def test_quota_never_downs_a_model_or_a_family(self):
        st = usage.quota_status([rec("gemini", "gemini-4-argon", 9.5), rec("glm", "glm-5.3", 9.5)], Q, {}, NOW)
        state = {}
        with Fake({}) as f:
            ev = usage.apply_switches(st, Q, state, [], NOW)
        self.assertEqual(ev, [])
        self.assertEqual(f.calls, [])
        self.assertEqual(state.get("auto_down", {}), {})

    def test_an_already_down_model_is_not_downed_again(self):
        st = usage.quota_status([rec("gemini", "gemini-4-argon", 9.5)], Q, {}, NOW)
        ds = {"down_models": {"gemini-4-argon": {"since": "2026-10-29 10:00", "reason": "by hand"}}}
        with Fake(ds) as f:
            ev = usage.apply_switches(st, Q, {}, [], NOW)
        self.assertEqual(ev, [])
        self.assertEqual(f.calls, [])

    def test_flash_usage_alone_never_switches(self):
        st = usage.quota_status([rec("gemini", "gemini-3.8-flash", 500)], Q, {}, NOW)
        with Fake({}) as f:
            self.assertEqual(usage.apply_switches(st, Q, {}, [], NOW), [])
        self.assertEqual(f.calls, [])

    def test_a_down_model_lifts_after_its_quotas_reset(self):
        ds = {"down_models": {"gemini-4-argon": {"since": "2026-10-29 11:00", "reason": "weekly limit"}}}
        state = {"auto_down": {"gemini-4-argon": "2026-11-04T11:27:00+03:00"}}
        with Fake(ds) as f:
            self.assertEqual(usage.lift_after_reset(Q, state, NOW), [])
            later = datetime(2026, 11, 4, 9, 0, tzinfo=timezone.utc)  # Wed 12:00 Riyadh
            ev = usage.lift_after_reset(Q, state, later)
        self.assertEqual([e[:2] for e in ev], [("up", "gemini-4-argon")])
        self.assertIn(["up", "gemini-4-argon", "--model"], f.calls)
        self.assertNotIn("gemini-4-argon", state["auto_down"])

    def test_models_yml_counts_only_argon_for_gemini(self):
        q = usage.load_models()["quotas"]
        self.assertEqual(q["gemini"]["models"], ["gemini-4-argon"])
        for fam in ("claude", "glm", "gpt"):
            self.assertNotIn("models", q[fam])


if __name__ == "__main__":
    unittest.main()
