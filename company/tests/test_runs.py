import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import runs  # noqa: E402

HEAD = "# Company runs\n\n| when | role | seat | work | workdir | result | tokens |\n|---|---|---|---|---|---|---|\n"


def row(when, role, workdir, result, work="2026-10-21-x"):
    return "| %s | %s | claude · claude-sonnet-5-5 · tier mid | %s | `%s` | %s | – |" % (when, role, work, workdir,
                                                                                         result)


def log(main, *rows):
    p = os.path.join(main, "company", ".dispatch", "RUNS.md")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(HEAD + "\n".join(rows) + "\n")
    return p


def rec(main, row_text, pid, lstart="L"):
    p = runs.sidecar_path(main)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps({"row": row_text, "pid": pid, "host": "h1", "lstart": lstart}) + "\n")


class RunsTest(unittest.TestCase):
    def setUp(self):
        self.main = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.main, True)

    def test_record_and_load(self):
        runs.record(self.main, "R1", pid=os.getpid())
        r = runs.load(self.main)["R1"][0]
        self.assertEqual(r["pid"], os.getpid())
        self.assertEqual(r["host"], socket.gethostname())
        self.assertTrue(r["lstart"])
        self.assertEqual(r["lstart"], runs.processes()[os.getpid()][0])

    def test_processes_has_self(self):
        self.assertIn(os.getpid(), runs.processes())

    def test_state_running_and_stopped(self):
        procs = {100: ("Wed Oct 21 10:00:00 2026", "x")}
        self.assertEqual(runs.state("R", "lead", "/w/a", [{"pid": 100, "lstart": "Wed Oct 21 10:00:00 2026",
                                                           "host": "h1"}], procs, host="h1"), "running")
        self.assertEqual(runs.state("R", "lead", "/w/a", [{"pid": 100, "lstart": "Wed Oct 21 09:00:00 2026",
                                                           "host": "h1"}], procs, host="h1"), "stopped")
        self.assertEqual(runs.state("R", "lead", "/w/a", [{"pid": 101, "host": "h1"}], procs, host="h1"), "stopped")
        self.assertEqual(runs.state("R", "lead", "/w/a", [{"pid": 101, "host": "h2"}], procs, host="h1"), "unknown")
        self.assertEqual(runs.state("R", "lead", "/w/a", [{"pid": 100, "host": "h1"}], None, host="h1"), "unknown")

    def test_state_legacy(self):
        def probe(cmd):
            return runs.state("R", "lead", "/w/a", None, {1: ("", cmd)}, host="h1")

        self.assertEqual(probe("/usr/bin/python3 /u/.local/bin/company run lead --task x --workdir /w/a"), "running")
        self.assertEqual(probe("/usr/bin/python3 /u/.local/bin/company run lead --task x --workdir /w/b"), "stopped")
        self.assertEqual(probe("/usr/bin/python3 /u/.local/bin/company run lead --task x"), "unknown")
        self.assertEqual(probe("/usr/bin/python3 /u/.local/bin/company run reviewer --workdir /w/a"), "stopped")
        self.assertEqual(probe("/bin/zsh -c cd /w && company run lead --workdir '/w/a'"), "running")
        self.assertEqual(probe("/bin/sh -c cd /w/a && claude -p --model m \"$(cat /tmp/p)\""), "running")
        self.assertEqual(probe("/bin/sh -c cd '/w/a/' && /opt/bin/opencode run x"), "running")
        self.assertEqual(probe("/bin/sh -c cd /w/a && agy x"), "running")
        self.assertEqual(probe("/bin/sh -c cd /w/ab && claude -p x"), "stopped")
        self.assertEqual(probe("/bin/sh -c cd /w/a && vim x"), "stopped")
        self.assertEqual(probe("/bin/sh -c cd /w/b && claude -p x"), "stopped")
        self.assertEqual(runs.state("R", "lead", "/w/a", None, {}, host="h1"), "stopped")

    def test_open_rows_pairing(self):
        central = log(self.main,
                      row("2026-10-21 10:00", "lead", "/w/a", "started"),
                      row("2026-10-21 11:00", "lead", "/w/a", "started"),
                      row("2026-10-21 11:30", "lead", "/w/a", "exit 0, 30 min"))
        out = runs.open_rows([central])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["when"], datetime(2026, 10, 21, 10, 0))
        central = log(self.main,
                      row("2026-10-21 10:00", "lead", "/w/a", "started"),
                      row("2026-10-21 11:00", "lead", "/w/a", "started"),
                      row("2026-10-21 11:30", "lead", "/w/a", "exit 0, 30 min"),
                      row("2026-10-21 12:00", "lead", "/w/a", "stopped (no exit recorded; started 2026-10-21 10:00)"))
        self.assertEqual(runs.open_rows([central]), [])

    def test_open_rows_dedupe_and_files(self):
        line = row("2026-10-21 10:00", "lead", "/w/a", "started")
        central = log(self.main, line)
        work = os.path.join(self.main, "company", "work", "2026-10-21-x", "RUNS.md")
        os.makedirs(os.path.dirname(work), exist_ok=True)
        with open(work, "w") as f:
            f.write(HEAD + line + "\n")
        out = runs.open_rows(runs.run_paths(self.main))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["files"], [central, work])

    def test_reconcile_appends_only_for_dead(self):
        a = row("2026-10-21 10:00", "lead", "/w/a", "started")
        b = row("2026-10-21 10:05", "lead", "/w/b", "started")
        central = log(self.main, a, b)
        rec(self.main, a, 100)
        rec(self.main, b, 200)
        with open(central) as f:
            before = f.read()
        with mock.patch.object(runs, "processes", return_value={200: ("L", "x")}):
            out = runs.reconcile(self.main, now=datetime(2026, 10, 21, 12, 0), host="h1")
        self.assertEqual(len(out), 1)
        with open(central) as f:
            after = f.read()
        expected = ("| 2026-10-21 12:00 | lead | claude · claude-sonnet-5-5 · tier mid | 2026-10-21-x | `/w/a` | "
                    "stopped (no exit recorded; started 2026-10-21 10:00) | – |\n")
        self.assertTrue(after.startswith(before))
        self.assertEqual(after, before + expected)
        with mock.patch.object(runs, "processes", return_value={200: ("L", "x")}):
            self.assertEqual(runs.reconcile(self.main, now=datetime(2026, 10, 21, 12, 0), host="h1"), [])
        with open(central) as f:
            self.assertEqual(f.read(), after)

    def test_reconcile_dry_and_no_ps(self):
        a = row("2026-10-21 10:00", "lead", "/w/a", "started")
        central = log(self.main, a)
        rec(self.main, a, 100)
        with open(central) as f:
            before = f.read()
        with mock.patch.object(runs, "processes", return_value={}):
            out = runs.reconcile(self.main, now=datetime(2026, 10, 21, 12, 0), dry=True, host="h1")
        self.assertEqual(len(out), 1)
        self.assertIn("line", out[0])
        with open(central) as f:
            self.assertEqual(f.read(), before)
        with mock.patch.object(runs, "processes", return_value=None):
            self.assertEqual(runs.reconcile(self.main, now=datetime(2026, 10, 21, 12, 0), host="h1"), [])
        with open(central) as f:
            self.assertEqual(f.read(), before)


if __name__ == "__main__":
    unittest.main()
