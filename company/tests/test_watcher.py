"""The watcher (lib/watcher.py): run liveness at read time, run.lost, the views caught up, the self-check, the thread
in `company serve`; and SPEC Acceptance 1: a `company run` killed with `kill -9` shows stopped within 15 s."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.realpath(os.path.join(HERE, "..", "lib"))
BIN = os.path.realpath(os.path.join(HERE, "..", "bin", "company"))
sys.path.insert(0, LIB)

import compat  # noqa: E402
import events  # noqa: E402
import progress_serve  # noqa: E402
import state  # noqa: E402
import statedb  # noqa: E402
import watcher  # noqa: E402

WORK = "2026-11-18-demo"
SEAT = {"provider": "claude", "model_id": "claude-haiku-5-5", "tier": "low", "family": "claude"}
OTHER = "abcdefabcdef"


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                          capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    NAME = "WatchDemo"

    def setUp(self):
        self.dirs = []
        self.root = self.tmp("company-watch-root-")
        git(self.root, "init", "-q", "-b", "main")
        os.makedirs(os.path.join(self.root, "company"))
        self.cfg = {"product": self.NAME, "state": "v2", "roles": {"builder": {}, "qa": {}, "lead": {}}}
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nstate: v2\nlead_family: claude\nproviders: [claude]\n"
                    "roles: {builder: {tier: [low, mid]}, qa: {}, lead: {}}\n" % self.NAME)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.data = self.tmp("company-watch-data-")
        state.set_data_dir(self.NAME, self.data)
        for sub in ("events", "work", "handoffs", "views"):
            os.makedirs(os.path.join(self.data, sub), exist_ok=True)
        self.p = state.Product(self.NAME, self.cfg)
        self.procs = []

    def tearDown(self):
        for pr in self.procs:
            if pr.poll() is None:
                pr.kill()
                pr.wait()
        self.p.close()
        try:
            os.remove(state.db_path(self.NAME))
        except OSError:
            pass
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def tmp(self, prefix):
        d = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.dirs.append(d)
        return d

    def sleeper(self):
        pr = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.procs.append(pr)
        return pr

    def start_run(self, pid, item="f-" + WORK, work=WORK, task=None, workdir=None, beat=True):
        rid = events.ulid()
        self.p.write("run.started", item, {"run": rid, "role": "builder", "label": "x", "work": work, "task": task,
                                           "seat": SEAT, "workdir": workdir or self.root, "pid": pid, "lstart": "",
                                           "host": "h"}, actor="builder")
        if beat:
            statedb.beat(self.p.cx, rid, pid=pid, lstart="")
        return rid


class StatesTest(Base):
    def test_running_stalled_stopped_and_lost_once(self):
        pr = self.sleeper()
        rid = self.start_run(pr.pid)
        self.assertEqual(watcher.run_states(self.p)[rid]["state"], "running")
        self.assertEqual(watcher.run_states(self.p, now=time.time() + 20)[rid]["state"], "stalled")
        self.assertEqual(watcher.judge(self.p, now=time.time() + 20), [])
        pr.kill()
        pr.wait()
        s = watcher.run_states(self.p)[rid]
        self.assertEqual((s["state"], s["machine_name"]), ("stopped", None))
        self.assertEqual(watcher.judge(self.p), [rid])
        self.assertEqual(watcher.judge(self.p), [])
        r = self.p.cx.execute("SELECT lost, lost_reason FROM runs WHERE id = ?", (rid,)).fetchone()
        self.assertTrue(r["lost"])
        self.assertEqual(r["lost_reason"], "process gone")
        ev = self.p.cx.execute("SELECT actor, item, data FROM events WHERE type = 'run.lost'").fetchone()
        self.assertEqual((ev["actor"], ev["item"]), ("system", "f-" + WORK))
        self.assertEqual(json.loads(ev["data"]), {"run": rid, "reason": "process gone", "auto": True})
        self.assertNotIn(rid, watcher.run_states(self.p))

    def test_finished_runs_and_no_beat_yet(self):
        pr = self.sleeper()
        rid = self.start_run(pr.pid, beat=False)
        self.assertEqual(watcher.run_states(self.p)[rid]["state"], "running")  # started < 15 s ago
        self.p.write("run.finished", "f-" + WORK, {"run": rid, "exit": 0, "minutes": 0.1, "outage": False})
        self.assertEqual(watcher.run_states(self.p), {})

    def test_no_pid_is_unknown_not_lost(self):
        rid = self.start_run(None, beat=False)
        self.assertEqual(watcher.run_states(self.p, now=time.time() + 60)[rid]["state"], "unknown")
        self.assertEqual(watcher.judge(self.p, now=time.time() + 60), [])

    def test_no_pid_older_than_12_h_is_stopped_and_lost(self):
        rid = self.start_run(None, beat=False)
        later = time.time() + watcher.NOPID_S + 60
        self.assertEqual(watcher.run_states(self.p, now=later)[rid]["state"], "stopped")
        self.assertEqual(watcher.judge(self.p, now=later), [rid])
        r = self.p.cx.execute("SELECT lost_reason FROM runs WHERE id = ?", (rid,)).fetchone()
        self.assertEqual(r["lost_reason"], "no process recorded, started over 12 h ago")

    def test_other_machine_needs_a_fresh_marker(self):
        rid = events.ulid()
        ev = events.make("run.started", "f-" + WORK, {"run": rid, "role": "builder", "work": WORK, "seat": SEAT,
                                                      "pid": 1, "workdir": "/elsewhere"}, actor="builder",
                         machine_id=OTHER)
        events.append(self.data, ev)
        self.p.ingest()
        s = watcher.run_states(self.p)[rid]
        self.assertEqual((s["state"], s["machine_name"], s["last_seen_s"]), ("unknown", OTHER, None))
        events.append(self.data, events.make("sync.marker", "m-" + OTHER, {"name": "laptop", "live_runs": [rid],
                                                                          "head": "x"}, machine_id=OTHER))
        self.p.ingest()
        s = watcher.run_states(self.p)[rid]
        self.assertEqual((s["state"], s["machine_name"]), ("remote", "laptop"))
        self.assertEqual(watcher.run_states(self.p, now=time.time() + 200)[rid]["state"], "unknown")
        self.assertEqual(watcher.judge(self.p, now=time.time() + 200), [])  # never another machine's run


class TickTest(Base):
    def test_tick_ingests_and_catches_up_views(self):
        w = watcher.Watcher(self.root, self.cfg, selfcheck_s=3600)
        self.assertEqual(w.tick()["new"], 0)
        events.append(self.data, events.make("item.created", "i-direct", {"kind": "idea", "title": "Written by hand",
                                                                          "status": "idea"}, actor="ceo"))
        out = w.tick()
        self.assertEqual(out["new"], 1)
        with open(os.path.join(self.data, "views", "STATUS.md")) as f:
            self.assertIn("Written by hand", f.read())
        self.assertEqual(w.tick(), {"new": 0, "lost": []})
        w.p.close()

    def test_no_event_log_yet(self):
        shutil.rmtree(os.path.join(self.data, "events"))
        self.assertEqual(watcher.Watcher(self.root, self.cfg).tick(), {})


class SelfCheckTest(Base):
    def worktree(self, branch, commit=True):
        wd = os.path.join(self.tmp("company-watch-wt-"), "wt")
        git(self.root, "worktree", "add", "-q", "-b", branch, wd, "main")
        if commit:
            with open(os.path.join(wd, "x.txt"), "w") as f:
                f.write(branch)
            git(wd, "add", "x.txt")
            git(wd, "commit", "-q", "-m", "T01: x")
        return wd

    def feature(self, work, status="in_progress"):
        self.p.write("item.created", "f-" + work, {"kind": "feature", "title": work, "status": status})

    def finish(self, rid, item):
        self.p.write("run.finished", item, {"run": rid, "exit": 0, "minutes": 1, "outage": False})

    def test_merged_branch_moves_to_qa_once(self):
        """The stage follows the facts (lib/facts.py): a run's branch merged into main moves the feature to qa by
        itself, once, with the fact as its note (it used to be only a suggestion of done)."""
        wd = self.worktree("task/one")
        self.feature(WORK)
        self.finish(self.start_run(None, workdir=wd), "f-" + WORK)
        self.assertEqual(watcher.selfcheck(self.p, self.root), [])  # not merged yet
        git(self.root, "merge", "-q", "--no-ff", "-m", "Merge task/one", "task/one")
        made = watcher.selfcheck(self.p, self.root)
        self.assertEqual(made, [("f-" + WORK, "qa", "fact: branch task/one merged into main")])
        it = self.p.cx.execute("SELECT status, note FROM items WHERE id = ?", ("f-" + WORK,)).fetchone()
        self.assertEqual(it["status"], "qa")
        self.assertEqual(it["note"], "fact: branch task/one merged into main")
        self.assertEqual(watcher.selfcheck(self.p, self.root), [])

    def test_fresh_branch_is_not_merged(self):
        wd = self.worktree("task/fresh", commit=False)
        self.feature(WORK)
        self.finish(self.start_run(None, workdir=wd), "f-" + WORK)
        self.assertEqual(watcher.selfcheck(self.p, self.root), [])

    def test_task_worktree_gone(self):
        wd = self.worktree("task/two")
        self.feature(WORK)
        item = "t-%s-T02" % WORK
        self.p.write("item.created", item, {"kind": "task", "title": "T02", "status": "in_progress",
                                            "parent": "f-" + WORK})
        self.finish(self.start_run(None, item=item, task="T02", workdir=wd), item)
        git(self.root, "worktree", "remove", "--force", wd)
        made = watcher.selfcheck(self.p, self.root)
        self.assertIn((item, "blocked", "worktree gone: %s" % wd), made)
        self.assertEqual(watcher.selfcheck(self.p, self.root), [])

    def test_handoff_file_without_item(self):
        path = os.path.join(self.data, "handoffs", "2026-11-18-lead-to-qa-check-it.md")
        with open(path, "w") as f:
            f.write("# Hand-off: Check the state build\n\nStatus: in progress\nFrom: lead · To: qa · Created: x\n")
        fresh = os.path.join(self.data, "handoffs", "2026-11-18-pm-to-lead-new.md")
        with open(fresh, "w") as f:
            f.write("# Hand-off: Being written\n\nStatus: queued\nFrom: pm · To: lead\n")
        old = time.time() - 120
        os.utime(path, (old, old))
        made = watcher.selfcheck(self.p, self.root)
        hid = "h-2026-11-18-lead-to-qa-check-it"
        self.assertEqual(made, [(hid, "created", "hand-off file with no item")])
        it = self.p.cx.execute("SELECT * FROM items WHERE id = ?", (hid,)).fetchone()
        self.assertEqual((it["kind"], it["title"], it["status"], it["owner"], it["from_role"], it["path"],
                          it["imported"]),
                         ("handoff", "Check the state build", "in_progress", "qa", "lead",
                          "handoffs/2026-11-18-lead-to-qa-check-it.md", 1))
        self.assertEqual(watcher.selfcheck(self.p, self.root), [])


class ServeTest(Base):
    def test_watcher_only_for_v2(self):
        self.assertIsNone(progress_serve.start_watcher(self.root, {"product": "X"}))
        w = progress_serve.start_watcher(self.root, self.cfg)
        try:
            self.assertIsInstance(w, watcher.Watcher)
            self.assertTrue(w._thread.is_alive())
        finally:
            w.stop()
        self.assertFalse(w._thread.is_alive())


DRIVER = textwrap.dedent("""
    import argparse, importlib.machinery, importlib.util, sys
    loader = importlib.machinery.SourceFileLoader("company_cli_kill", {bin!r})
    company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_kill", loader))
    loader.exec_module(company)
    company.resolve = lambda cfg, role, tier=None, **k: dict({seat!r})
    company.headless_cmd = lambda seat, pf, workdir, args="": "sleep 60"
    company.session_read_back = lambda prov, wd, sid: sid
    company.run_tokens = lambda provider, sid, start: None
    company.progress_hook = lambda *a, **k: None
    company.progress_refresh = lambda *a, **k: None
    company.key_env = lambda provider: (None, ())
    company.repo_root = lambda: {root!r}
    a = argparse.Namespace(role="builder", task=None, task_file={task!r}, tier="low", workdir={root!r}, family=None,
                           backup=False, no_fallback=True, avoid=None, provider=None, dry_run=False, resume=False)
    company.cmd_run(a)
""")


class KillTest(Base):
    """SPEC Acceptance 1: `kill -9` of a running agent → shown stopped (and run.lost recorded) within 15 s."""

    def test_kill_9_shows_stopped_within_15_s(self):
        tdir = os.path.join(self.root, "company", "work", WORK, "tasks")
        os.makedirs(tdir)
        task = os.path.join(tdir, "T01.md")
        with open(task, "w") as f:
            f.write("# T01: wait a while\n")
        script = os.path.join(self.tmp("company-watch-drv-"), "drive.py")
        with open(script, "w") as f:
            f.write(DRIVER.format(bin=BIN, seat=SEAT, root=self.root, task=task))
        pr = subprocess.Popen([sys.executable, script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)
        self.procs.append(pr)
        rid, deadline = None, time.time() + 20
        while time.time() < deadline and rid is None:
            self.p.ingest()
            r = self.p.cx.execute("SELECT id FROM runs WHERE ended IS NULL AND lost IS NULL").fetchone()
            rid = r["id"] if r else None
            time.sleep(0.1)
        self.assertIsNotNone(rid, "company run never recorded run.started")
        w = watcher.Watcher(self.root, self.cfg, selfcheck_s=3600).start()
        try:
            time.sleep(0.5)
            self.assertEqual(watcher.run_states(self.p)[rid]["state"], "running")
            if compat.IS_WIN:
                compat.terminate(pr.pid)  # the driver and its `company run` child (no process groups)
            else:
                os.killpg(pr.pid, signal.SIGKILL)
            t0 = time.time()
            pr.wait()
            lost = None
            while time.time() - t0 < 15 and not lost:
                time.sleep(0.1)
                self.p.ingest()
                lost = self.p.cx.execute("SELECT lost FROM runs WHERE id = ?", (rid,)).fetchone()["lost"]
            took = time.time() - t0
        finally:
            w.stop()
        self.assertTrue(lost, "no run.lost within 15 s of kill -9")
        self.assertLess(took, 15)
        print("\nAC1: kill -9 → run.lost after %.1f s" % took, file=sys.stderr)
        self.assertNotIn(rid, watcher.run_states(self.p))


if __name__ == "__main__":
    unittest.main()
