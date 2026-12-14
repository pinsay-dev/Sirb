"""Tests for `company run`'s PID record and `company runs [list|reconcile]` (bin/company, lib/runs.py)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)

import compat  # noqa: E402  (the script puts lib on sys.path)
import runs  # noqa: E402  (the script puts lib on sys.path)

ROW = "| 2026-10-21 10:00 | lead | claude · claude-opus-5-5 · tier high | 2026-10-21-x | `/w/dead` | started | – |"


def make_repo():
    repo = tempfile.mkdtemp()
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    return repo


def unused_pid():
    if compat.IS_WIN:  # os.kill(pid, 0) terminates a process on Windows: a pid we started and waited for
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid
    pid = 999999
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return pid
        except PermissionError:
            pass
        pid -= 1


class RunsCliTest(unittest.TestCase):
    def test_log_started_records_pid(self):
        repo = make_repo()
        path = os.path.join(repo, "company", ".dispatch", "RUNS.md")
        company.log_started(repo, [path], ROW)
        with open(path) as f:
            self.assertTrue(f.read().endswith(ROW + "\n"))
        self.assertEqual(runs.load(repo)[ROW][0]["pid"], os.getpid())

    def test_runs_reconcile_cli(self):
        repo = make_repo()
        path = os.path.join(repo, "company", ".dispatch", "RUNS.md")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write(company.RUNS_HEADER + ROW + "\n")
        with open(runs.sidecar_path(repo), "w") as f:
            f.write(json.dumps({"row": ROW, "pid": unused_pid(), "host": socket.gethostname(), "lstart": "x"}) + "\n")
        env = dict(os.environ, COMPANY_PROGRESS="0")
        script = os.path.join(HERE, "..", "bin", "company")

        def run(*args):
            return subprocess.run([sys.executable if compat.IS_WIN else "python3", script, "runs"] + list(args),
                                  cwd=repo, env=env, capture_output=True, text=True)

        before = open(path).read()
        r = run("reconcile", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would close:", r.stdout)
        self.assertEqual(open(path).read(), before)
        r = run("reconcile")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 run(s) closed", r.stdout)
        lines = open(path).read().splitlines()
        self.assertEqual(len(lines), len(before.splitlines()) + 1)
        self.assertTrue(lines[-1].endswith("| stopped (no exit recorded; started 2026-10-21 10:00) | – |"))
        self.assertIn("0 open", run().stdout)


if __name__ == "__main__":
    unittest.main()
