"""Quota is a warning, not a basis (T04): apply_switches never downs a seat; the overview marks old readings stale."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import usage  # noqa: E402

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
Q = {"glm": {"plan": "Lite", "resets": "Wed 11:27", "tz": "Asia/Riyadh", "budget": 10, "switch_at": 0.9,
             "min_hours_left": 24}}


class Fake:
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


class ApplySwitchesTest(unittest.TestCase):
    def test_95_percent_with_the_reset_far_away_downs_nothing(self):
        reset = NOW + timedelta(days=3)
        st = {"glm": {"plan": "Lite", "used": 9.5, "budget": 10, "pct": 0.95, "start": NOW - timedelta(days=4),
                      "reset": reset, "models": [], "hours_left": 72}}
        state = {}
        with Fake({}) as f:
            ev = usage.apply_switches(st, Q, state, [], NOW)
        self.assertEqual(ev, [])
        self.assertEqual(f.calls, [])
        self.assertEqual(state.get("auto_down", {}), {})

    def test_an_old_auto_quota_down_is_lifted_after_its_reset(self):
        ds = {"down": {"glm": {"since": "2026-11-20 10:00", "reason": "auto-quota: 91%"}}}
        state = {"auto_down": {"glm": "2026-11-25T11:27:00+03:00"}}
        with Fake(ds) as f:
            ev = usage.apply_switches({}, Q, state, [], NOW)
        self.assertEqual([e[:2] for e in ev], [("up", "glm")])
        self.assertTrue(any(c[:2] == ["up", "glm"] for c in f.calls))


class OverviewQuotaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="company-quota-warning-")
        subprocess.run(["git", "init", "-q", cls.root], check=True)
        c = os.path.join(cls.root, "company")
        os.makedirs(os.path.join(c, ".dispatch"))
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles:\n  lead: {tier: high}\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def overview(self, age, fams):
        c = api.cli()
        d = os.path.join(c.STATE_ROOT, "usage")
        os.makedirs(d, exist_ok=True)
        updated = (datetime.now(timezone.utc) - age).isoformat()
        with open(os.path.join(d, "status.json"), "w") as f:
            json.dump({"updated": updated, "families": {k: {"percent": v} for k, v in fams.items()}}, f)
        st, body = api.handle(self.root, "Demo", 8795, "GET", "/api/overview", {}, b"")
        self.assertEqual(st, 200, body)
        return body["quick"]["quota"], updated

    def test_a_two_day_old_reading_is_stale(self):
        q, updated = self.overview(timedelta(days=2), {"glm": 95})
        self.assertEqual(q, [{"family": "glm", "percent": 95, "measured": updated, "stale": True}])

    def test_an_hour_old_reading_is_fresh(self):
        q, updated = self.overview(timedelta(hours=1), {"glm": 85})
        self.assertEqual(q, [{"family": "glm", "percent": 85, "measured": updated, "stale": False}])

    def test_no_entry_below_80_percent(self):
        q, _ = self.overview(timedelta(hours=1), {"glm": 79.9, "claude": 10})
        self.assertEqual(q, [])


if __name__ == "__main__":
    unittest.main()
