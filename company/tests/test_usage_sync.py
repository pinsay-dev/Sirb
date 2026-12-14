"""Tests for `company usage sync` (past runs matched to their logs, orchestrator and subagent sessions) and the
--by-role text."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

_LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib"))
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import ledger  # noqa: E402
import usage  # noqa: E402

PRICES = {"claude-haiku-5-5": [0.1, 0.5], "claude-sonnet": [2, 10], "claude-opus-5-5": [4, 20], "glm-5.3": [1.4, 4.4]}
MODELS = {"prices": PRICES}
SINCE = datetime(2026, 10, 1, tzinfo=timezone.utc)
BASE = datetime(2026, 10, 14, 12, 0)  # naive local time, as in RUNS.md
HEAD = "| when | role | seat | work | workdir | result |\n|---|---|---|---|---|---|\n"
ROWS = ("| 2026-10-14 12:00 | builder | claude · claude-haiku-5-5 · tier low | w1 | `/wt` | started |\n"
        "| 2026-10-14 12:10 | builder | claude · claude-haiku-5-5 · tier low | w1 | `/wt` | exit 0, 10 min |\n"
        "| 2026-10-14 13:00 | lead | opencode · glm-5.3 · tier mid | w2 | `/wt2` | started |\n"
        "| 2026-10-14 13:30 | lead | opencode · glm-5.3 · tier mid | w2 | `/wt2` | exit 1, 30 min |\n")


def iso(minutes):
    t = BASE.replace(tzinfo=usage.local_tz()) + timedelta(minutes=minutes)
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def turn(mid, minutes, n, model, cwd):
    return json.dumps({"type": "assistant", "timestamp": iso(minutes), "cwd": cwd,
                       "message": {"id": mid, "model": model, "usage": {
                           "input_tokens": n, "cache_creation_input_tokens": n * 10,
                           "cache_read_input_tokens": n * 100, "output_tokens": n * 2}}})


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prod = os.path.join(self.tmp.name, "prod")
        os.makedirs(os.path.join(self.prod, "company", ".dispatch"))
        os.makedirs(os.path.join(self.prod, "company", "work", "2026-10-14-w9"))
        with open(os.path.join(self.prod, "company", ".dispatch", "RUNS.md"), "w") as f:
            f.write(HEAD + ROWS)
        cl = os.path.join(self.tmp.name, "claude")
        self.old = (usage.CLAUDE_DIR, usage.OPENCODE_DB, usage.AGY_GLOB)
        usage.CLAUDE_DIR = cl
        usage.OPENCODE_DB = os.path.join(self.tmp.name, "none.db")
        usage.AGY_GLOB = os.path.join(self.tmp.name, "agy", "*", "transcript_full.jsonl")
        os.makedirs(os.path.join(cl, "-wt"))
        with open(os.path.join(cl, "-wt", "s1.jsonl"), "w") as f:  # the builder run's headless session
            f.write(turn("a1", 1, 10, "claude-haiku-5-5", "/wt") + "\n")
        sub = os.path.join(cl, "-prod", "o1", "subagents")
        os.makedirs(sub)
        with open(os.path.join(cl, "-prod", "o1.jsonl"), "w") as f:  # the orchestrator, in the main checkout
            f.write(turn("b1", 5, 1, "claude-opus-5-5", self.prod) + "\n")
        asks = {"agent-r": "Review company/work/2026-10-14-w9/PLAN.md.", "agent-e": "Look in company/work/2026-10-14-nope."}
        for name, kind, n in (("agent-r", "reviewer", 2), ("agent-e", "Explore", 3)):
            with open(os.path.join(sub, name + ".jsonl"), "w") as f:
                f.write(json.dumps({"type": "user", "message": {"role": "user", "content": [
                    {"type": "text", "text": asks[name]}]}}) + "\n")
                f.write(turn("c" + name, 6, n, "claude-sonnet-5-5", self.prod) + "\n")
            with open(os.path.join(sub, name + ".meta.json"), "w") as f:
                json.dump({"agentType": kind}, f)

    def tearDown(self):
        usage.CLAUDE_DIR, usage.OPENCODE_DB, usage.AGY_GLOB = self.old
        self.tmp.cleanup()

    def entries(self):
        return {(e["via"], e["role"]): e for e in ledger.read(ledger.path(self.prod))}

    def test_runs_are_estimated_or_unknown_and_sessions_are_counted(self):
        self.assertEqual(usage.sync(SINCE, MODELS, [self.prod])[self.prod], (2, 1, 3))
        es = self.entries()
        self.assertEqual(set(es), {("company run", "builder"), ("company run", "lead"), ("orchestrator", "orchestrator"),
                                   ("subagent", "reviewer"), ("subagent", "orchestrator")})
        b = es[("company run", "builder")]
        self.assertEqual((b["source"], b["input"], b["cache_write"], b["cache_read"], b["output"], b["end"], b["exit"]),
                         ("estimate", 10, 100, 1000, 20, "2026-10-14 12:10", 0))
        lead = es[("company run", "lead")]
        self.assertEqual((lead["source"], lead["exit"]), ("unknown", 1))
        self.assertEqual(es[("subagent", "reviewer")]["session"], "agent-r")
        self.assertEqual(es[("orchestrator", "orchestrator")]["seat"], "claude · claude-opus-5-5")
        self.assertEqual(es[("subagent", "reviewer")]["work"], "2026-10-14-w9")
        self.assertIsNone(es[("subagent", "orchestrator")]["work"])
        self.assertIsNone(es[("orchestrator", "orchestrator")]["work"])

    def test_a_second_sync_changes_nothing(self):
        usage.sync(SINCE, MODELS, [self.prod])
        self.assertEqual(usage.sync(SINCE, MODELS, [self.prod])[self.prod], (0, 0, 0))

    def test_a_run_with_a_live_entry_is_not_estimated_again(self):
        ledger.append(ledger.path(self.prod), {
            "start": "2026-10-14 12:00", "end": "2026-10-14 12:10", "role": "builder",
            "seat": "claude · claude-haiku-5-5 · tier low", "work": "w1", "workdir": "/wt", "via": "company run",
            "session": "s1", "source": "session", "input": 1, "cache_write": 0, "cache_read": 0, "output": 0,
            "usd": 0.0, "models": []})
        self.assertEqual(usage.sync(SINCE, MODELS, [self.prod])[self.prod][:2], (1, 1))

    def test_by_role_text(self):
        usage.sync(SINCE, MODELS, [self.prod])
        out = usage.by_role_text("prod", ledger.by_role(ledger.read(ledger.path(self.prod))))
        self.assertIn("prod: tokens by role since 2026-10-14 · 5 runs (1 estimated from past logs, 1 without token data)", out)
        self.assertIn("| builder | company run | 1 | 0 |", out)
        self.assertIn("| orchestrator | orchestrator, subagent | 2 | 0 |", out)
        self.assertIn("Most expensive work folders", out)

    def test_an_empty_ledger_says_how_to_fill_it(self):
        self.assertIn("company usage sync --all", usage.by_role_text("prod", ledger.by_role([])))


if __name__ == "__main__":
    unittest.main()
