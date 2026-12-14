"""Tests for the RUNS.md `tokens` column: bin/company writes it; usage.company_runs and progress._runs read old
6-cell rows and new 7-cell rows alike."""
import hermetic  # noqa: F401  (first: isolates machine state)
import datetime
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
_LIB = os.path.join(HERE, "..", "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import progress  # noqa: E402
import runs as runlog  # noqa: E402
import usage  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)

OLD_ROWS = ("| 2026-10-14 10:00 | builder | opencode · glm-5.3 · tier mid | w1 | `/w1` | started |\n"
            "| 2026-10-14 10:05 | builder | opencode · glm-5.3 · tier mid | w1 | `/w1` | exit 0, 5 min |\n")
NEW_ROWS = ("| 2026-10-14 11:00 | lead | claude · claude-opus-5-5 · tier high | w2 | `/w2` | started | – |\n"
            "| 2026-10-14 11:30 | lead | claude · claude-opus-5-5 · tier high | w2 | `/w2` | exit 0, 30 min | "
            "1.2M tok · $3.40 |\n")


class RunsTokensColumnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = os.path.join(self.tmp.name, "company", ".dispatch")
        os.makedirs(d)
        self.runs = os.path.join(d, "RUNS.md")
        with open(self.runs, "w") as f:
            f.write(company.RUNS_HEADER + OLD_ROWS + NEW_ROWS)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_header_has_the_tokens_column(self):
        self.assertIn("| result | tokens |\n|---|---|---|---|---|---|---|\n", company.RUNS_HEADER)

    def test_usage_reads_old_and_new_rows(self):
        since = datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)
        runs = usage.company_runs([self.tmp.name], since)
        self.assertEqual([(r["role"], r["minutes"], r["ok"]) for r in runs], [("builder", 5, True), ("lead", 30, True)])

    def test_progress_sees_finished_new_rows_as_closed(self):
        self.assertEqual(progress._runs([self.runs], datetime.datetime(2026, 10, 14, 11, 40), self.tmp.name), ([], []))

    def test_progress_sees_an_open_new_row(self):
        with open(self.runs, "a") as f:
            f.write("| 2026-10-14 11:35 | qa | claude · claude-opus-5-5 · tier high | w3 | `/w3` | started | – |\n")
        with mock.patch.object(runlog, "processes", return_value=None):  # no ps: counted by age, as before
            open_runs, _ = progress._runs([self.runs], datetime.datetime(2026, 10, 14, 11, 40), self.tmp.name)
        self.assertEqual([(r["role"], r["slug"]) for r in open_runs], [("qa", "w3")])

    def test_tokens_cell(self):
        self.assertEqual(company.tokens_cell({"source": "session", "input": 1000, "cache_write": 0, "cache_read": 0,
                                              "output": 500, "usd": 0.5}), "1.5k tok · $0.50")
        self.assertEqual(company.tokens_cell(None), "unknown")

    def test_token_reading_never_fails_a_run(self):
        old = usage.run_tokens
        usage.run_tokens = lambda *a: 1 / 0
        try:
            self.assertIsNone(company.run_tokens("claude", "x", datetime.datetime(2026, 10, 14, 12, 0)))
        finally:
            usage.run_tokens = old
        with tempfile.NamedTemporaryFile() as f:  # a file where a folder must be: the ledger cannot be written
            self.assertIsNone(company.ledger_add(os.path.join(f.name, "prod"), {"role": "x"}))


if __name__ == "__main__":
    unittest.main()
