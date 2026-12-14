"""Tests for `company bg` / `company wait` (bin/company, lib/jobs.py). The CLI runs as a subprocess so the job is
not a child of the test process."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
CLI = os.path.join(HERE, "..", "bin", "company")
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import compat  # noqa: E402
import jobs  # noqa: E402

SLEEP30 = [sys.executable, "-c", "import time; time.sleep(30)"]  # the Windows twin of `sleep 30`


class JobsCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "x.log")
        self.env = dict(os.environ, COMPANY_BG_DIR=self.tmp)

    def co(self, *args):
        return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, env=self.env, timeout=60)

    def bg(self, *cmd):
        return self.co("bg", "--log", self.log, "--", *cmd)

    def kill_on_cleanup(self):
        def kill():
            try:
                with open(self.log + ".job") as f:
                    pid = json.load(f)["pid"]
                if compat.IS_WIN:
                    compat.terminate(pid)  # the wrapper and its command (no process groups)
                else:
                    os.killpg(pid, signal.SIGKILL)
            except (OSError, ValueError):
                pass
        self.addCleanup(kill)

    @staticmethod
    def between(text, a, b):
        return text.split(a, 1)[1].split(b, 1)[0]

    def test_bg_then_wait_reports_exit_and_failure_lines(self):
        if compat.IS_WIN:
            r = self.bg(sys.executable, "-c", "print('ok'); print('boom FAILED here'); print('0 failed'); "
                                              "raise SystemExit(3)")
        else:
            r = self.bg('echo ok; echo "boom FAILED here"; echo "0 failed"; exit 3')
        self.assertIn("started pid ", r.stdout)
        self.assertIn(f"wait with: company wait {self.log}", r.stdout)
        w = self.co("wait", self.log)
        self.assertEqual(w.returncode, 3)
        self.assertTrue(w.stdout.startswith("exit 3 · "))
        block = self.between(w.stdout, "failure lines", "last")
        self.assertIn("boom FAILED here", block)
        self.assertNotIn("0 failed", block)

    def test_wait_success_prints_no_failure_block(self):
        self.bg("echo error handling ok; exit 0")
        w = self.co("wait", self.log)
        self.assertEqual(w.returncode, 0)
        self.assertTrue(w.stdout.startswith("exit 0 · "))
        self.assertNotIn("failure lines", w.stdout)
        self.assertIn("error handling ok", w.stdout)

    def test_wait_returns_75_while_running(self):
        self.bg(*(SLEEP30 if compat.IS_WIN else ["sleep 30"]))
        self.kill_on_cleanup()
        w = self.co("wait", self.log, "--max", "1")
        self.assertEqual(w.returncode, 75)
        self.assertTrue(w.stdout.startswith("STILL RUNNING"))
        self.assertIn(f"run again: company wait {self.log}", w.stdout)
        self.assertEqual(len(w.stdout.splitlines()), 2)

    def test_wait_on_a_killed_job_is_exit_unknown(self):
        self.bg(*(SLEEP30 if compat.IS_WIN else ["sleep 30"]))
        self.kill_on_cleanup()
        with open(self.log + ".job") as f:
            pid = json.load(f)["pid"]
        if compat.IS_WIN:
            compat.terminate(pid)
        else:
            os.killpg(pid, signal.SIGKILL)
        w = self.co("wait", self.log, "--max", "10")
        self.assertEqual(w.returncode, 125)
        self.assertTrue(w.stdout.startswith("exit unknown"))
        self.assertIn("treat as FAILED", w.stdout)

    def test_bg_one_string_keeps_shell_syntax(self):
        self.bg("echo a | findstr a" if compat.IS_WIN else "echo a | tr a b")  # find.exe wants its string in quotes
        w = self.co("wait", self.log)
        self.assertEqual(w.returncode, 0)
        if compat.IS_WIN:  # cmd.exe's echo keeps the space before the pipe
            self.assertTrue([l for l in w.stdout.splitlines() if l.strip() == "a"], w.stdout)
        else:
            self.assertIn("  b", w.stdout.splitlines())

    def test_bg_several_args_are_quoted(self):
        if compat.IS_WIN:  # no printf without Git's usr\bin on PATH: an argv with a space, no shell
            self.bg(sys.executable, "-c", "import sys; print(sys.argv[1])", "two words")
        else:
            self.bg("printf", "%s\n", "two words")
        w = self.co("wait", self.log)
        self.assertEqual(w.returncode, 0)
        self.assertIn("  two words", w.stdout.splitlines())

    def test_bg_refuses_a_running_log(self):
        self.bg(*(SLEEP30 if compat.IS_WIN else ["sleep 30"]))
        self.kill_on_cleanup()
        r = self.bg("echo x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("still writing", r.stderr)

    def test_wait_unknown_log(self):
        w = self.co("wait", os.path.join(self.tmp, "nothing.log"))
        self.assertEqual(w.returncode, 2)
        self.assertIn("no job for", w.stderr)

    def test_grep_replaces_the_pattern(self):
        if compat.IS_WIN:
            self.bg(sys.executable, "-c", "print('E2E-MARK one'); print('x FAILED'); raise SystemExit(1)")
        else:
            self.bg('echo "E2E-MARK one"; echo "x FAILED"; exit 1')
        w = self.co("wait", self.log, "--grep", "E2E-MARK")
        block = self.between(w.stdout, "failure lines", "last")
        self.assertIn("E2E-MARK one", block)
        self.assertNotIn("x FAILED", block)

    @unittest.skipIf(compat.IS_WIN, "on Windows the wrapper is the job's only liveness (no process groups), so a "
                                    "killed wrapper is a dead job by design (lib/jobs.py running)")
    def test_wrapper_killed_while_command_runs_is_still_running(self):
        self.bg("sleep 20")
        self.kill_on_cleanup()
        with open(self.log + ".job") as f:
            pid = json.load(f)["pid"]
        os.kill(pid, signal.SIGKILL)
        w = self.co("wait", self.log, "--max", "1")
        self.assertEqual(w.returncode, 75)
        self.assertIn("STILL RUNNING", w.stdout)
        os.killpg(pid, signal.SIGKILL)
        w = self.co("wait", self.log, "--max", "10")
        self.assertEqual(w.returncode, 125)
        self.assertTrue(w.stdout.splitlines()[0].startswith("exit unknown"))


class JobsInProcess(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "x.log")
        self.recs = []
        self.addCleanup(self.kill_all)

    def kill_all(self):
        for rec in self.recs:
            try:
                if compat.IS_WIN:
                    compat.terminate(rec["pid"])  # the wrapper and its command (no process groups)
                else:
                    os.killpg(rec["pid"], signal.SIGKILL)
            except OSError:  # gone already (ProcessLookupError, PermissionError are OSError too)
                pass

    def start(self, cmd):
        rec = jobs.start(cmd, log=self.log)
        self.recs.append(rec)
        return rec

    def test_a_zombie_is_not_running(self):
        rec = self.start("sleep 30" if not compat.IS_WIN else SLEEP30)
        if compat.IS_WIN:
            compat.terminate(rec["pid"])
        else:
            os.killpg(rec["pid"], signal.SIGKILL)
        self.assertEqual(jobs.wait(rec, max_s=5), 125)

    def test_a_later_job_does_not_answer_for_an_earlier_one(self):
        a = self.start("exit 7")
        self.assertEqual(jobs.wait(a, max_s=10), 7)
        b = self.start("sleep 1; exit 0" if not compat.IS_WIN
                       else [sys.executable, "-c", "import time; time.sleep(1)"])
        self.assertEqual(jobs.wait(a, max_s=1), 7)
        self.assertEqual(jobs.wait(b, max_s=10), 0)

    @unittest.skipIf(compat.IS_WIN, "a ps process group; on Windows running() is the wrapper's pid (lib/jobs.py D3)")
    def test_running_rejects_a_reused_group_and_an_earlier_boot(self):
        rec = {"pid": 100, "lstart": "A", "boot": "1"}
        # a reused pid whose new leader is a zombie while its child runs (review fix pass, finding 3)
        self.assertFalse(jobs.running(rec, procs=[(100, 100, "Z", "B"), (101, 100, "S", "B")], boot="1"))
        self.assertTrue(jobs.running(rec, procs=[(100, 100, "Z", "A"), (101, 100, "S", "A")], boot="1"))
        # a record from before a restart is never running
        self.assertFalse(jobs.running(rec, procs=[(100, 100, "S", "A")], boot="2"))
        self.assertTrue(jobs.running(rec, procs=[(100, 100, "S", "A")], boot="1"))

    def test_boot_id_is_the_session_uuid_not_the_boot_time(self):
        from unittest import mock
        def fake(out, rc=0):
            return mock.patch.object(jobs.subprocess, "run", return_value=mock.Mock(stdout=out, returncode=rc))
        with mock.patch("builtins.open", side_effect=OSError):
            with fake("3F2504E0-4F89-11D3-9A0C-0305E82C3301\n"):
                self.assertEqual(jobs.boot_id(), "3F2504E0-4F89-11D3-9A0C-0305E82C3301")
            with fake("{ sec = 1800000060, usec = 123456 } Fri Jan 15 08:01:00 2027\n"):
                self.assertIsNone(jobs.boot_id())  # a boot time is never taken as the boot's identity
            with fake("", rc=1):
                self.assertIsNone(jobs.boot_id())
        rec = {"pid": 100, "lstart": "A", "boot": "U1"}
        if not compat.IS_WIN:  # the ps process-group path; Windows decides by the wrapper's pid
            with mock.patch.object(jobs, "boot_id", return_value=None):  # unknown boot: the processes decide
                self.assertTrue(jobs.running(rec, procs=[(100, 100, "S", "A")]))

    @unittest.skipIf(compat.IS_WIN, "a ps process group; on Windows running() is the wrapper's pid (lib/jobs.py D3)")
    def test_running_reads_the_process_group(self):
        rec = {"pid": 100, "lstart": "A"}
        self.assertTrue(jobs.running(rec, procs=[(100, 100, "S", "A")]))
        self.assertFalse(jobs.running(rec, procs=[(100, 100, "S", "B")]))
        self.assertFalse(jobs.running(rec, procs=[(100, 100, "Z", "A")]))
        self.assertTrue(jobs.running(rec, procs=[(101, 100, "S", "X")]))
        self.assertFalse(jobs.running(rec, procs=[(5, 5, "S", "A")]))

    def test_concurrent_starts_on_one_log_start_one(self):
        out, errs = [], []

        def go():
            try:
                out.append(jobs.start("sleep 5" if not compat.IS_WIN
                                      else [sys.executable, "-c", "import time; time.sleep(5)"], log=self.log))
            except RuntimeError as e:
                errs.append(e)
        ts = [threading.Thread(target=go) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.recs.extend(out)
        self.assertEqual((len(out), len(errs)), (1, 7))


class JobsUnit(unittest.TestCase):
    def test_failure_lines_keep_the_last_30(self):
        hits, more = jobs.failure_lines([f"err {i} failed" for i in range(1, 41)])
        self.assertEqual(len(hits), 30)
        self.assertEqual(more, 10)
        self.assertEqual(hits[0], (11, "err 11 failed"))

    def test_ansi_is_stripped(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.log")
            with open(path, "w") as f:
                f.write("\x1b[31mtest x failed\x1b[0m\n")
            self.assertEqual(jobs._lines(path), ["test x failed"])


if __name__ == "__main__":
    unittest.main()
