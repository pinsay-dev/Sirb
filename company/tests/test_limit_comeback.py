"""A model down for a limit comes back on its own after the reset time the tool named (lib/comeback.py): the reset
time is read from the tool's words, a check runs only when due, a pass marks the move returned and refreshes seats."""
import hermetic  # noqa: F401  (first: isolates machine state)
import datetime
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import comeback  # noqa: E402
import moves  # noqa: E402

D = datetime.datetime


class ResetAtTest(unittest.TestCase):
    def test_clock_with_zone_and_ampm(self):
        since = D(2026, 12, 3, 12, 5)
        at = comeback.reset_at("You've hit your 5-hour limit · resets 1:20pm (Asia/Riyadh)", since)
        # the expected local time is 13:20 in Riyadh converted to this machine's zone
        import zoneinfo
        want = since.astimezone(zoneinfo.ZoneInfo("Asia/Riyadh")).replace(hour=13, minute=20)
        self.assertEqual(at, want.astimezone().replace(tzinfo=None))

    def test_clock_without_zone_rolls_to_tomorrow(self):
        self.assertEqual(comeback.reset_at("usage limit · resets 7pm", D(2026, 12, 3, 20, 0)), D(2026, 12, 4, 19, 0))
        self.assertEqual(comeback.reset_at("try again at 15:05", D(2026, 12, 3, 9, 0)), D(2026, 12, 3, 15, 5))

    def test_relative(self):
        self.assertEqual(comeback.reset_at("Rate limit. Try again in 2 hours", D(2026, 12, 3, 9, 0)), D(2026, 12, 3, 11, 0))
        self.assertEqual(comeback.reset_at("quota: try again in 45 minutes", D(2026, 12, 3, 9, 0)), D(2026, 12, 3, 9, 45))

    def test_utc_and_unknown_zone(self):
        since = D(2026, 12, 3, 9, 0)
        want = since.astimezone(datetime.timezone.utc).replace(hour=13, minute=20)
        if want <= since.astimezone(datetime.timezone.utc):
            want += datetime.timedelta(days=1)
        self.assertEqual(comeback.reset_at("resets 1:20pm (UTC)", since), want.astimezone().replace(tzinfo=None))
        self.assertIsNone(comeback.reset_at("resets 1:20pm (Nowhere/Atlantis)", since))

    def test_relative_sums_and_days(self):
        since = D(2026, 12, 3, 9, 0)
        self.assertEqual(comeback.reset_at("try again in 2 hours 30 minutes", since), D(2026, 12, 3, 11, 30))
        self.assertEqual(comeback.reset_at("try again in 1h30m", since), D(2026, 12, 3, 10, 30))
        self.assertEqual(comeback.reset_at("try again in 4 days", since), D(2026, 12, 7, 9, 0))
        self.assertEqual(comeback.reset_at("Please retry in 30s", since), D(2026, 12, 3, 9, 0, 30))

    def test_24h_with_pm(self):
        self.assertEqual(comeback.reset_at("resets 13:00pm", D(2026, 12, 3, 9, 0)), D(2026, 12, 3, 13, 0))

    def test_none(self):
        self.assertIsNone(comeback.reset_at("You've hit your 5-hour limit", D(2026, 12, 3, 9, 0)))
        self.assertIsNone(comeback.reset_at("", D(2026, 12, 3, 9, 0)))


class NextCheckTest(unittest.TestCase):
    def test_only_limits(self):
        self.assertIsNone(comeback.next_check({"since": "2026-12-03 12:05", "reason": ""}))
        self.assertIsNone(comeback.next_check({"since": "2026-12-03 12:05", "reason": "outage"}))

    def test_reset_then_every_recheck(self):
        e = {"since": "2026-12-03 12:05", "reason": "limit: usage limit · resets 7pm"}
        self.assertEqual(comeback.next_check(e), D(2026, 12, 3, 19, 2))
        e["checked"] = "2026-12-03 19:02"  # a check after the reset failed: again in RECHECK
        self.assertEqual(comeback.next_check(e), D(2026, 12, 3, 19, 32))
        e["checked"] = "2026-12-03 13:00"  # a manual check before the reset failed: still at the reset
        self.assertEqual(comeback.next_check(e), D(2026, 12, 3, 19, 2))

    def test_backoff_after_failed_auto_checks(self):
        e = {"since": "2026-12-03 12:00", "reason": "limit: weekly limit", "checked": "2026-12-03 12:30",
             "auto_checks": 1}
        self.assertEqual(comeback.next_check(e), D(2026, 12, 3, 13, 0))
        e["auto_checks"] = 3
        self.assertEqual(comeback.next_check(e), D(2026, 12, 3, 14, 30))
        e["auto_checks"] = 10
        self.assertEqual(comeback.next_check(e), D(2026, 12, 3, 16, 30))

    def test_no_time_named(self):
        self.assertEqual(comeback.next_check({"since": "2026-12-03 12:05", "reason": "limit: weekly limit"}),
                         D(2026, 12, 3, 12, 35))


class FakeCli:
    def __init__(self, down, state_dir):
        self.down = {"down_models": down}
        self.refreshed = []
        self.DOWN_FILE = os.path.join(state_dir, "down.yml")
        self.fail_refresh = False

    def set_down(self, key, name, entry):
        d = self.down.setdefault(key, {})
        if entry is None:
            d.pop(name, None)
        else:
            d[name] = entry

    def down_state(self):
        return self.down

    def load_company(self, root):
        return {}

    def cmd_refresh(self, root, quiet=False):
        if self.fail_refresh:
            raise SystemExit(1)
        self.refreshed.append(root)


class TickTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-comeback-"))
        self.addCleanup(lambda: os.path.exists(moves._file()) and os.remove(moves._file()))
        self.mid = moves.record(self.root, "lead", {"family": "fa", "model_id": "model-a", "provider": "tool-a"},
                                {"family": "fb", "model_id": "model-b", "provider": "tool-b"}, "usage limit · resets 7pm")
        self.state = tempfile.mkdtemp(prefix="company-comeback-state-")
        self.cli = FakeCli({"model-a": {"since": "2026-12-03 12:05", "reason": "limit: usage limit · resets 7pm"}},
                           self.state)
        self.calls = []
        import probe
        self.can_run = True
        t = mock.patch.object(probe, "target", lambda *a, **k: {} if self.can_run else None)
        t.start()
        self.addCleanup(t.stop)
        self.lock = threading.Lock()

    def check(self, ok):
        def run(cli, cfg, name, kind, provider=None):
            self.calls.append((name, provider))
            if ok:
                cli.down["down_models"].pop(name)
            return {"ok": ok, "detail": "" if ok else "still"}
        return run

    def test_not_due_no_check(self):
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 18, 0), check=self.check(True))
        self.assertEqual(self.calls, [])
        self.assertEqual(out["returned"], [])
        self.assertNotIn("back_at", moves.recent(self.root)[0])

    def test_due_pass_returns_and_refreshes(self):
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(True))
        self.assertEqual(self.calls, [("model-a", "tool-a")])
        self.assertEqual(self.cli.down["down_models"], {})
        self.assertEqual(out["returned"], [self.mid])
        self.assertEqual(self.cli.refreshed, [self.root])
        self.assertIn("back_at", moves.recent(self.root)[0])
        # a second round does nothing more
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 4), check=self.check(True))
        self.assertEqual(out, {"checked": [], "returned": []})

    def test_claim_written_before_check(self):
        comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(False))
        e = self.cli.down["down_models"]["model-a"]
        self.assertEqual((e["checked"], e["auto_checks"]), ("2026-12-03 19:03", 1))
        self.calls.clear()
        comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 20), check=self.check(False))
        self.assertEqual(self.calls, [])  # not due before 19:33

    def test_other_console_holds_the_check(self):
        lock = comeback._claim(self.state, "model-a")
        self.addCleanup(os.remove, lock)
        comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(True))
        self.assertEqual(self.calls, [])

    def test_product_cannot_run_it(self):
        self.can_run = False
        comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(True))
        self.assertEqual(self.calls, [])
        self.assertNotIn("auto_checks", self.cli.down["down_models"]["model-a"])

    def test_refresh_fails_move_stays(self):
        self.cli.fail_refresh = True
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(True))
        self.assertEqual(out["returned"], [])
        self.assertNotIn("back_at", moves.recent(self.root)[0])
        self.cli.fail_refresh = False
        comeback._REFRESH_FAILED.clear()
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 4), check=self.check(True))
        self.assertEqual(out["returned"], [self.mid])

    def test_refresh_retry_waits(self):
        self.cli.fail_refresh = True
        comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(True))
        self.cli.fail_refresh = False
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 4), check=self.check(True))
        self.assertEqual(out["returned"], [])  # within REFRESH_RETRY_S
        comeback._REFRESH_FAILED.clear()

    def test_due_fail_keeps_move(self):
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 19, 3), check=self.check(False))
        self.assertEqual(out["returned"], [])
        self.assertEqual(self.cli.refreshed, [])

    def test_up_by_hand_also_returns(self):
        self.cli.down["down_models"] = {}
        out = comeback.tick(self.cli, self.root, lock=self.lock, now=D(2026, 12, 3, 13, 0), check=self.check(True))
        self.assertEqual(self.calls, [])
        self.assertEqual(out["returned"], [self.mid])

    def test_returned_hidden_after_hours(self):
        moves.returned(self.mid)
        self.assertEqual(len(moves.recent(self.root)), 1)
        self.assertEqual(moves.recent(self.root, back_hours=0), [])


if __name__ == "__main__":
    unittest.main()
