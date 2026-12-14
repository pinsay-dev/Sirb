"""Tests for one run's tokens from its own log (usage.run_tokens, the per-file collectors) and the token ledger."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

_LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib"))
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import ledger  # noqa: E402
import usage  # noqa: E402

PRICES = {"claude-haiku-5-5": [0.1, 0.5], "glm-5.3": [1.4, 4.4], "gemini": [0.3, 2.5]}
START = datetime(2026, 10, 14, 12, 0)  # naive local time, as `company run` passes it


def at(minutes):
    return START.replace(tzinfo=usage.local_tz()) + timedelta(minutes=minutes)


def iso(minutes):
    return at(minutes).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def turn(mid, minutes, inp, cw, cr, out, model="claude-haiku-5-5", cwd="/w"):
    return json.dumps({"type": "assistant", "timestamp": iso(minutes), "cwd": cwd,
                       "message": {"id": mid, "model": model, "usage": {
                           "input_tokens": inp, "cache_creation_input_tokens": cw,
                           "cache_read_input_tokens": cr, "output_tokens": out}}})


class ClaudeRunTokensTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = usage.CLAUDE_DIR
        usage.CLAUDE_DIR = self.tmp.name
        proj = os.path.join(self.tmp.name, "-w")
        os.makedirs(os.path.join(proj, "sid1", "subagents"))
        with open(os.path.join(proj, "sid1.jsonl"), "w") as f:
            f.write("\n".join([
                turn("m0", -30, 999, 999, 999, 999),  # the earlier run of a resumed session: not this run
                turn("m1", 1, 10, 100, 1000, 5),
                turn("m1", 1, 10, 100, 1000, 5),      # one message logged twice counts once
                turn("m2", 2, 20, 0, 2000, 15),
            ]) + "\n")
        with open(os.path.join(proj, "sid1", "subagents", "agent-a.jsonl"), "w") as f:
            f.write(turn("m3", 3, 1, 2, 3, 4) + "\n")
        with open(os.path.join(proj, "other.jsonl"), "w") as f:
            f.write(turn("m4", 1, 7, 7, 7, 7) + "\n")

    def tearDown(self):
        usage.CLAUDE_DIR = self.old
        self.tmp.cleanup()

    def test_sums_the_session_and_its_subagents_from_the_start(self):
        t = usage.run_tokens("claude", "sid1", START, PRICES)
        self.assertEqual((t["input"], t["cache_write"], t["cache_read"], t["output"]), (31, 102, 3003, 24))
        self.assertEqual(t["models"], ["claude-haiku-5-5"])
        self.assertAlmostEqual(t["usd"], usage.usd("claude-haiku-5-5", PRICES, 31, 102, 3003, 24), places=4)

    def test_a_session_with_no_log_is_none(self):
        self.assertIsNone(usage.run_tokens("claude", "nope", START, PRICES))


class OpencodeRunTokensTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = usage.OPENCODE_DB
        usage.OPENCODE_DB = os.path.join(self.tmp.name, "opencode.db")
        con = sqlite3.connect(usage.OPENCODE_DB)
        con.execute("create table session (id text primary key, parent_id text)")
        con.execute("create table message (id text primary key, session_id text, time_created integer, data text)")
        con.executemany("insert into session values (?, ?)", [("ses_a", None), ("ses_child", "ses_a"), ("ses_b", None)])

        def msg(i, sess, m, provider, model, inp, out, cr=0, reasoning=0):
            ms = int(at(m).timestamp() * 1000)
            d = {"role": "assistant", "providerID": provider, "modelID": model, "time": {"created": ms},
                 "tokens": {"input": inp, "output": out, "reasoning": reasoning, "cache": {"read": cr, "write": 0}},
                 "path": {"cwd": "/w"}}
            return (i, sess, ms, json.dumps(d))
        con.executemany("insert into message values (?, ?, ?, ?)", [
            msg("1", "ses_a", 1, "zai-coding-plan", "glm-5.3", 100, 10, cr=50, reasoning=5),
            msg("2", "ses_child", 2, "zai-coding-plan", "glm-5.3-flash", 20, 2),
            msg("3", "ses_a", -10, "zai-coding-plan", "glm-5.3", 999, 999),  # before this run
            msg("4", "ses_b", 1, "zai-coding-plan", "glm-5.3", 7, 7),        # another session
            msg("5", "ses_a", 3, "xiaomi", "mimo-v2.6-pro", 500, 500),     # a past MiMo turn: no plan, not counted
        ])
        con.commit()
        con.close()

    def tearDown(self):
        usage.OPENCODE_DB = self.old
        self.tmp.cleanup()

    def test_sums_the_session_and_its_child_sessions(self):
        t = usage.run_tokens("opencode", "ses_a", START, PRICES)
        self.assertEqual((t["input"], t["cache_write"], t["cache_read"], t["output"]), (120, 0, 50, 17))
        self.assertEqual(t["models"], ["glm-5.3", "glm-5.3-flash"])

    def test_only_the_glm_plan_is_counted(self):
        recs, _ = usage.glm_records(at(-60), PRICES)
        self.assertEqual({r["family"] for r in recs}, {"glm"})
        self.assertFalse([r for r in recs if r["model"].startswith("mimo")])


class AgyRunTokensTest(unittest.TestCase):
    TAG = "0f8c1a52-6a7e-4c3b-9a43-2d0d6f1e9b11"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = usage.AGY_GLOB
        usage.AGY_GLOB = os.path.join(self.tmp.name, "*", "transcript_full.jsonl")
        for name, tag in (("c1", self.TAG), ("c2", "11111111-2222-3333-4444-555555555555")):
            os.makedirs(os.path.join(self.tmp.name, name))
            with open(os.path.join(self.tmp.name, name, "transcript_full.jsonl"), "w") as f:
                f.write(json.dumps({"step_index": 0, "type": "USER_INPUT", "created_at": iso(0),
                                    "content": "<USER_REQUEST>\nYou are the reviewer.\nWork in /wt. Task:\nreview\n"
                                               "(company run id: %s)\n" % tag}) + "\n")
                f.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": iso(1),
                                    "input_tokens": 1000, "cache_read_tokens": 400, "output_tokens": 50}) + "\n")

    def tearDown(self):
        usage.AGY_GLOB = self.old
        self.tmp.cleanup()

    def test_finds_the_transcript_by_its_run_id(self):
        t = usage.run_tokens("agy", self.TAG, START, PRICES)
        self.assertEqual((t["input"], t["cache_write"], t["cache_read"], t["output"]), (1000, 0, 400, 50))

    def test_the_transcript_carries_its_workdir(self):
        recs, _ = usage.gemini_records(at(-60), PRICES)
        self.assertEqual({r["cwd"] for r in recs}, {"/wt"})


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = ledger.path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def e(self, **kw):
        d = {"start": "2026-10-14 12:00", "end": "2026-10-14 12:10", "role": "builder",
             "seat": "opencode · glm-5.3 · tier mid", "work": "w1", "workdir": "/w", "via": "company run",
             "session": None, "source": "session", "input": 10, "cache_write": 0, "cache_read": 80, "output": 10,
             "usd": 1.0, "models": ["glm-5.3"]}
        d.update(kw)
        return d

    def test_append_then_read(self):
        ledger.append(self.p, self.e())
        self.assertEqual(ledger.read(self.p), [self.e()])

    def test_merge_skips_a_run_already_there_and_replaces_a_grown_session(self):
        ledger.append(self.p, self.e())
        self.assertEqual(ledger.merge(self.p, [self.e(source="estimate", usd=9.0)]), 0)
        s = self.e(via="orchestrator", role="orchestrator", session="abc", usd=1.0)
        self.assertEqual(ledger.merge(self.p, [s], replace=True), 1)
        self.assertEqual(ledger.merge(self.p, [dict(s, usd=2.0, end="2026-10-14 13:00")], replace=True), 1)
        self.assertEqual(ledger.merge(self.p, [dict(s, usd=2.0, end="2026-10-14 13:00")], replace=True), 0)
        self.assertEqual([x["usd"] for x in ledger.read(self.p)], [1.0, 2.0])

    def test_cell(self):
        self.assertEqual(ledger.cell(self.e()), "100 tok · $1.00")
        self.assertEqual(ledger.cell(self.e(source="estimate", input=1500000)), "~1.5M tok · $1.00")
        self.assertEqual(ledger.cell(self.e(source="unknown")), "unknown")
        self.assertEqual(ledger.cell(None), "unknown")

    def test_by_role(self):
        es = [self.e(), self.e(end="2026-10-14 12:20", usd=3.0),
              self.e(role="lead", seat="claude · claude-opus-5-5 · tier high · backup", usd=5.0, work="w2"),
              self.e(role="lead", seat="claude · claude-opus-5-5 · tier high", source="unknown",
                     end="2026-10-14 12:30", work="w2"),
              self.e(role="orchestrator", via="orchestrator", session="s1", usd=2.0, work=None,
                     start="2026-09-01 09:00", end="2026-09-01 10:00")]
        r = ledger.by_role(es)
        self.assertEqual([x["role"] for x in r["roles"]], ["lead", "builder", "orchestrator"])
        lead = r["roles"][0]
        self.assertEqual((lead["runs"], lead["known"], lead["unknown"], lead["avg_usd"], lead["avg_tokens"]),
                         (2, 1, 1, 5.0, 100))
        builder = r["roles"][1]
        self.assertEqual((builder["runs"], builder["avg_usd"]), (2, 2.0))
        self.assertAlmostEqual(builder["share"], 4.0 / 11.0)
        self.assertEqual({(x["role"], x["seat"]) for x in r["seats"]},
                         {("lead", "claude · claude-opus-5-5 · tier high"),
                          ("builder", "opencode · glm-5.3 · tier mid"), ("orchestrator", "opencode · glm-5.3 · tier mid")})
        self.assertEqual([(w["work"], w["roles"]) for w in r["work"]], [("w2", {"lead": 5.0}), ("w1", {"builder": 4.0})])
        self.assertEqual((r["since"], r["runs"], r["unknown"], r["usd"]), ("2026-09-01", 5, 1, 11.0))
        self.assertEqual(ledger.by_role(es, since="2026-10-01")["runs"], 4)

    def test_by_role_work_counts_sessions_with_a_folder(self):
        es = [self.e(),
              self.e(role="lead", via="subagent", session="a1", seat="claude · claude-opus-5-5", usd=6.0),
              self.e(role="orchestrator", via="orchestrator", session="s1", usd=9.0, work=None)]
        self.assertEqual([(w["work"], w["runs"], w["roles"]) for w in ledger.by_role(es)["work"]],
                         [("w1", 2, {"builder": 1.0, "lead": 6.0})])


if __name__ == "__main__":
    unittest.main()
