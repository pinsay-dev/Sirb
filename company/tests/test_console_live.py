"""The console's live layer (T14): /api/state reports a sync conflict's files (sync.py stores them under `conflict`),
and the browser side keeps the token out of URLs: ui/lib/live.js opens /api/stream with the cookie only, app.js
opens it only in v2 and wires ctx.onChange."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import re
import unittest

from test_api_state import Base

UI = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "ui"))


def read(rel):
    with open(os.path.join(UI, rel), encoding="utf-8") as f:
        return f.read()


class SyncStateTest(Base):
    def test_conflict_files_reach_the_state(self):
        import statedb
        statedb.meta_set(self.p.cx, "sync", {"state": "conflict", "conflict": ["events/2026-11/a.jsonl"],
                                             "error": "merge conflict", "ahead": 1, "behind": 2})
        self.p.cx.commit()
        s = self.ok("GET", "/api/state")["sync"]
        self.assertEqual((s["state"], s["conflict"], s["ahead"], s["behind"]),
                         ("conflict", ["events/2026-11/a.jsonl"], 1, 2))


class LiveClientTest(unittest.TestCase):
    def test_stream_uses_the_cookie_only(self):
        src = read("lib/live.js")
        self.assertIn("new EventSource(`${BASE}/api/stream`)", src)
        self.assertNotRegex(src, r"token|withCredentials|\?")  # no token, no query string, same-origin cookie

    def test_app_opens_the_stream_only_in_v2(self):
        src = read("app.js")
        self.assertIn('import * as live from "./lib/live.js";', src)
        # goLive(): once, only on v2 (at boot, and after the start wizard's Create made a v2 company: QA-BUG-02)
        self.assertRegex(src, re.compile(r"if \(wentLive \|\| !isV2\(\)\) return;\s*wentLive = true;\s*"
                                         r"live\.onStatus\(paintFresh\);", re.S))
        self.assertEqual(src.count("live.start()"), 1)
        self.assertIn("onChange, autoRefresh };", src)
        self.assertIn('id="fresh"', src)
        self.assertIn('id="sync-banner"', src)


if __name__ == "__main__":
    unittest.main()
