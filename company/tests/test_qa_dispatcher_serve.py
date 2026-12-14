"""qa acceptance test for the dispatcher inside `company serve` (work folder 2026-11-19-company-dispatcher, REQUEST.md
must-haves 5 and 7 = AC5, AC7): real console processes on free ports, a throwaway v2 product, the stub tools of
qa_dispatch_kit first on PATH (no model is ever called). Slow on purpose (the real tick and settle times, about
2–3 minutes): the runner runs it. Prepared before the build: expected to fail until the feature lands.
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import unittest
import urllib.request

import qa_dispatch_kit as kit
import compat  # noqa: E402  (qa_dispatch_kit puts company/lib on sys.path)
from qa_dispatch_kit import wait

START_WAIT = 90     # SETTLE_S 20 + TICK_S 10 + a `company run` start, with margin
QUIET_S = 45        # more than 4 ticks of 10 s


def free_port():
    with contextlib.closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def log_tail(path, n=40):
    """The last `n` lines of a console's log file, for a failure message."""
    try:
        with open(path, errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError as e:
        return "(no log: %s)" % e


class Console:
    def __init__(self, prod, port, log):
        self.port = port
        env = dict(os.environ, COMPANY_PROGRESS_OPEN="0")
        self.log = open(log, "ab")
        spawn = {} if compat.IS_WIN else {"start_new_session": True}
        self.proc = subprocess.Popen([sys.executable, kit.COMPANY, "serve", "--port", str(port)], cwd=prod.root,
                                     env=env, stdout=self.log, stderr=subprocess.STDOUT, **spawn)
        self.token = None
        ok = wait(lambda: self._token() or self.proc.poll() is not None, 30)
        if not ok or self.proc.poll() is not None:
            self.log.flush()
            raise AssertionError("console on %d did not start (exit %r), log %s:\n%s"
                                 % (port, self.proc.poll(), log, log_tail(log)))

    def _token(self):
        """The console's API token, from index.html's company-token meta (new on every start)."""
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/app/" % self.port, timeout=2) as r:
                m = re.search(rb'name="company-token" content="([^"]+)"', r.read())
        except Exception:
            return None
        self.token = m.group(1).decode() if m else None
        return self.token

    def call(self, method, path, body=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "X-Company-Token": self.token,
                                              "Origin": "http://127.0.0.1:%d" % self.port})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read() or b"null")

    def get(self, path):
        try:
            return self.call("GET", path)
        except Exception:
            return None

    def stop(self):
        if self.proc.poll() is None:
            with contextlib.suppress(OSError):
                if compat.IS_WIN:
                    compat.terminate(self.proc.pid)
                else:
                    os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    if compat.IS_WIN:
                        compat.terminate(self.proc.pid)
                    else:
                        os.killpg(self.proc.pid, signal.SIGKILL)
        self.log.close()


class AC7Serve(unittest.TestCase):
    def setUp(self):
        self.prod = kit.Product(tag="serve")
        self.addCleanup(self.prod.close)
        self.consoles = []

    def tearDown(self):
        for c in self.consoles:
            c.stop()

    def console(self, port, name):
        c = Console(self.prod, port, os.path.join(self.prod.stubs, "serve-%s.log" % name))
        self.consoles.append(c)
        return c

    def test_ac7_serve_runs_it_runs_survive_and_restarts_start_once(self):
        """dispatcher AC7 — in `company serve`: a run survives the console, a restart and a second console start nothing again"""
        p1, p2 = free_port(), free_port()
        a = self.console(p1, "a")
        view = a.call("PUT", "/api/dispatch", {"mode": "on"})
        self.assertEqual(view["mode"], "on")
        time.sleep(0.1)
        # the qa run outlives the console: it waits, then takes and finishes its hand-off
        self.prod.on("qa", 'sleep 12\nH=$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)\n'
                           'company handoff take "$H"\ncompany handoff done "$H"')
        r = self.prod.cli("handoff", "qa", "check: x merged at abc123", "--as", "lead")
        self.assertEqual(r.returncode, 0, r.stderr)
        hid = [i for i in r.stdout.split() if i.startswith("h-")][0]
        self.assertTrue(wait(lambda: self.prod.events("run.started"), START_WAIT), "the console started no run")
        run = self.prod.events("run.started")[0]["data"]
        self.assertTrue(run.get("dispatch", {}).get("id"), run)
        self.assertTrue(a.get("/api/dispatch").get("alive"))
        # stop the console while the run works: the run goes on and finishes by itself
        a.stop()
        stopped = time.time()
        self.assertTrue(wait(lambda: self.prod.events("run.finished"), 60), "the run died with the console")
        self.assertGreater(time.time(), stopped)
        self.assertEqual(self.prod.item(hid)["status"], "done")
        self.assertEqual(self.prod.ended(), [], "nobody judged it while no console ran")
        # the console again, and a second one at the same time: the restart judges it, nothing starts again
        self.console(p1, "a2")
        b = self.console(p2, "b")
        self.assertTrue(wait(lambda: self.prod.ended(), START_WAIT), "the restarted console did not judge the run")
        time.sleep(QUIET_S)
        self.assertEqual(len(self.prod.started()), 1, self.prod.started())
        self.assertEqual([e["data"].get("outcome") for e in self.prod.ended()], ["ok"])
        self.assertEqual(len(self.prod.calls("qa")), 1)
        self.assertEqual(self.prod.real_calls(), "", "a non-Claude tool was called")
        self.assertEqual(b.get("/api/dispatch")["mode"], "on")


if __name__ == "__main__":
    unittest.main()
