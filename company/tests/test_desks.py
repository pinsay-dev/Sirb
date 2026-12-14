"""The diagram's live data (state_views.desks, GET /api/desks; PLAN decision 16) and SPEC Acceptance 9–10: a builder
run on a task reaches its desk within 1 s of its run.started on the stream and leaves when it ends; `company handoff
qa` from the lead and `company ask ceo` reach the stream with from/to and the receiver's desk within 1 s."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import subprocess
import sys
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import events  # noqa: E402
import state_cmds  # noqa: E402
import state_views  # noqa: E402
import statedb  # noqa: E402
from test_stream import Base  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")
WORK = "2026-11-18-demo"
SEAT = {"provider": "claude", "model_id": "claude-sonnet-5-5", "tier": "mid", "family": "claude"}
DRIVER = textwrap.dedent("""
    import argparse, importlib.machinery, importlib.util, sys
    loader = importlib.machinery.SourceFileLoader("company_cli_desk", {bin!r})
    company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_desk", loader))
    loader.exec_module(company)
    company.resolve = lambda cfg, role, tier=None, **k: dict({seat!r})
    SLEEP = "sleep 3" if sys.platform != "win32" else '"%s" -c "import time; time.sleep(3)"' % sys.executable
    company.headless_cmd = lambda seat, pf, workdir, args="": SLEEP  # cmd.exe has no sleep
    company.session_read_back = lambda prov, wd, sid: sid
    company.run_tokens = lambda provider, sid, start: None
    company.progress_hook = lambda *a, **k: None
    company.progress_refresh = lambda *a, **k: None
    company.key_env = lambda provider: (None, ())
    company.repo_root = lambda: {root!r}
    a = argparse.Namespace(role="builder", task=None, task_file={task!r}, tier="mid", workdir={root!r}, family=None,
                           backup=False, no_fallback=True, avoid=None, provider=None, dry_run=False, resume=False)
    company.cmd_run(a)
""")


def env():
    e = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    for k in ("COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_RUN"):
        e.pop(k, None)
    return e


class DeskBase(Base):
    def desks(self):
        st, obj = api.handle(self.root, self.name, self.port, "GET", "/api/desks", {}, b"")
        self.assertEqual(st, 200, obj)
        return obj

    def wait_desks(self, pred, timeout=1.0):
        """Poll /api/desks until pred(desks) holds; returns (desks, seconds) or (last desks, None)."""
        t0 = time.time()
        d = self.desks()
        while not pred(d):
            if time.time() - t0 > timeout:
                return d, None
            time.sleep(0.02)
            d = self.desks()
        return d, time.time() - t0

    def lag(self, m):
        ev = self.p.cx.execute("SELECT ts FROM events WHERE seq = ?", (m["data"]["seq"],)).fetchone()
        return m["at"] - events.parse_ts(ev["ts"]).timestamp()


class HolderTest(DeskBase):
    def test_holder_rules(self):
        h = state_views.holder
        self.assertEqual([h("task", "planned"), h("bug", "backlog"), h("bug", "in_progress"), h("feature", "spec"),
                          h("feature", "planned"), h("feature", "review"), h("feature", "qa"), h("idea", "idea"),
                          h("handoff", "backlog", "qa")],
                         ["builder", "lead", "builder", "pm", "lead", "reviewer", "qa", None, "qa"])

    def test_desks_lists_runs_items_decisions_and_recent(self):
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        state_cmds.add_idea(self.p, "An idea stays off the desks", "ceo")
        h = state_cmds.handoff(self.p, "qa", "Check the console", "lead")
        d = state_cmds.ask(self.p, "ceo", "Ship it?", "lead")
        rid = events.ulid()
        self.p.write("run.started", "t-%s-T01" % WORK, {"run": rid, "role": "builder", "label": "x", "work": WORK,
                                                        "task": "T01", "seat": SEAT, "workdir": self.root,
                                                        "pid": os.getpid(), "lstart": "", "host": "h"},
                     actor="builder")
        statedb.beat(self.p.cx, rid, pid=os.getpid(), lstart="")
        out = self.desks()
        self.assertEqual(out["mode"], "v2")
        b = out["roles"]["builder"]
        self.assertEqual(b["counts"], {"runs": 1, "items": 1})
        run = b["runs"][0]
        self.assertEqual((run["task"], run["seat"], run["state"], run["machine_name"], run["title"]),
                         ("T01", "claude · claude-sonnet-5-5", "running", None, "T01"))
        self.assertEqual(b["items"][0]["id"], "t-%s-T01" % WORK)
        self.assertEqual(out["roles"]["lead"]["items"][0]["id"], "f-" + WORK)
        q = out["roles"]["qa"]["items"][0]
        self.assertEqual((q["id"], q["kind"], q["from"], q["status"]), (h["id"], "handoff", "lead", "backlog"))
        c = out["roles"]["ceo"]["items"][0]
        self.assertEqual((c["id"], c["kind"], c["from"], c["status"]), (d["id"], "decision", "lead", "waiting_ceo"))
        self.assertNotIn("pm", out["roles"])
        self.assertEqual([(r["from"], r["to"], r["type"]) for r in out["recent"]],
                         [("lead", "qa", "item.created"), ("lead", "ceo", "waiting.opened")])
        state_cmds.answer(self.p, d["id"], "yes", "ceo")
        self.p.write("run.finished", "t-%s-T01" % WORK, {"run": rid, "exit": 0, "minutes": 1, "outage": False},
                     actor="builder")
        out = self.desks()
        self.assertEqual(out["roles"]["builder"]["counts"], {"runs": 0, "items": 1})
        self.assertNotIn("ceo", out["roles"])                       # an empty desk is not listed
        self.assertEqual(out["recent"][-1], dict(out["recent"][-1], **{"from": "ceo", "to": "lead"}))

    def test_waiting_now_holds_only_ceo_questions_about_running_work(self):
        self.p.write("item.created", "f-" + WORK, {"kind": "feature", "title": "Demo", "status": "in_progress"},
                     actor="lead")
        about = state_cmds.ask(self.p, "ceo", "Which price?", "lead", about="f-" + WORK)
        state_cmds.ask(self.p, "ceo", "An old note with no feature", "lead")
        self.assertEqual(self.desks()["waiting_now"], [])               # nothing runs: nothing is waiting now
        rid = events.ulid()
        self.p.write("run.started", "t-%s-T01" % WORK, {"run": rid, "role": "builder", "label": "x", "work": WORK,
                                                        "task": "T01", "seat": SEAT, "workdir": self.root,
                                                        "pid": os.getpid(), "lstart": "", "host": "h"},
                     actor="builder")
        statedb.beat(self.p.cx, rid, pid=os.getpid(), lstart="")
        out = self.desks()
        self.assertEqual([(w["id"], w["about"], w["from"]) for w in out["waiting_now"]],
                         [(about["id"], "f-" + WORK, "lead")])
        self.assertEqual(out["roles"]["ceo"]["counts"]["items"], 2)     # the desk still holds every open question
        self.p.write("run.finished", "t-%s-T01" % WORK, {"run": rid, "exit": 0, "minutes": 1, "outage": False},
                     actor="builder")
        self.assertEqual(self.desks()["waiting_now"], [])

    def test_legacy_is_off(self):
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            text = f.read()
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(text.replace("state: v2\n", ""))
        self.assertEqual(self.desks(), {"mode": "off"})


class FloorDataTest(DeskBase):
    """The live floor (work folder 2026-11-18-company-live-floor, PLAN contract): every desk run carries its
    family and plan phase, lost runs stay 15 min on the desk's `lost` list, and GET /api/trail/<run> tells where one
    run's work has been, is now and goes next."""

    PLAN = ("# PLAN\n\n| Task | Summary | Tier | Seat | Depends on | Phase |\n|---|---|---|---|---|---|\n"
            "| T01 | one | low | x | – | 1 |\n| T02 | two | mid | x | T01 | 2 |\n")

    def start_run(self, role, task, item):
        rid = events.ulid()
        self.p.write("run.started", item, {"run": rid, "role": role, "label": "x", "work": WORK, "task": task,
                                           "seat": SEAT, "workdir": self.root, "pid": os.getpid(), "lstart": "",
                                           "host": "h"}, actor=role)
        statedb.beat(self.p.cx, rid, pid=os.getpid(), lstart="")
        return rid

    def trail(self, rid):
        return api.handle(self.root, self.name, self.port, "GET", "/api/trail/" + rid, {}, b"")

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.data, "work", WORK))
        with open(os.path.join(self.data, "work", WORK, "PLAN.md"), "w") as f:
            f.write(self.PLAN)

    def test_desk_runs_carry_family_and_phase(self):
        state_cmds.task_start(self.p, WORK, "T02", "builder")
        self.start_run("builder", "T02", "t-%s-T02" % WORK)
        self.start_run("lead", None, "f-" + WORK)
        out = self.desks()
        b = out["roles"]["builder"]["runs"][0]
        self.assertEqual((b["family"], b["phase"]), ("claude", {"n": 2, "of": 2}))
        self.assertEqual(out["roles"]["lead"]["runs"][0]["phase"], {"n": 1, "of": 2})   # T01 not done yet
        self.assertEqual(out["roles"]["builder"]["lost"], [])

    def test_lost_runs_stay_on_the_lost_list(self):
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        rid = self.start_run("builder", "T01", "t-%s-T01" % WORK)
        self.p.write("run.lost", "t-%s-T01" % WORK, {"run": rid, "reason": "pid gone"}, actor="company")
        b = self.desks()["roles"]["builder"]
        self.assertEqual((b["counts"]["runs"], [(x["run"], x["state"], x["phase"]) for x in b["lost"]]),
                         (0, [(rid, "lost", {"n": 1, "of": 2})]))
        old = self.desks()
        later = state_views.desks(self.p, now=time.time() + state_views.LOST_SHOW_S + 60)
        self.assertEqual(later["roles"]["builder"]["lost"], [])
        self.assertEqual(old["roles"]["builder"]["counts"]["runs"], 0)

    def test_trail_of_a_builder_run(self):
        fid = "f-" + WORK
        state_cmds.ensure_feature(self.p, WORK, "pm")
        state_cmds.set_status(self.p, fid, "spec", "pm")
        state_cmds.set_status(self.p, fid, "planned", "lead")
        d = state_cmds.ask(self.p, "ceo", "Which reading?", "lead", about=fid)
        state_cmds.answer(self.p, d["id"], "the first", "ceo")
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        first = self.start_run("builder", "T01", "t-%s-T01" % WORK)
        self.p.write("run.finished", "t-%s-T01" % WORK, {"run": first, "exit": 0, "minutes": 1}, actor="builder")
        state_cmds.handoff(self.p, "qa", "T01 ready for a check", "builder", about=fid)
        rid = self.start_run("qa", "T01", "t-%s-T01" % WORK)
        self.start_run("runner", None, "t-%s-T01" % WORK)
        st, tr = self.trail(rid)
        self.assertEqual(st, 200, tr)
        self.assertEqual([(s["role"], s["kind"], s.get("status") or s.get("to") or s.get("task"))
                          for s in tr["steps"]],
                         [("pm", "created", None), ("pm", "status", "spec"), ("lead", "status", "planned"),
                          ("lead", "ask", "ceo"), ("ceo", "answer", "lead"), ("builder", "status", "in_progress"),
                          ("builder", "run", "T01"), ("builder", "handoff", "qa")])
        self.assertEqual((tr["mode"], tr["role"], tr["task"], tr["root"], tr["more"], tr["phase"], tr["next"]),
                         ("v2", "qa", "T01", fid, 0, {"n": 1, "of": 2}, ["done"]))
        self.assertEqual(tr["now"]["kind"], "run")
        runner = self.desks()["roles"]["runner"]["runs"][0]["run"]
        st, tr = self.trail(runner)
        self.assertEqual((st, tr["next"], tr["steps"][-1]["role"]), (200, ["qa"], "qa"))

    def test_a_qa_run_before_the_hand_off_prepares(self):
        fid = "f-" + WORK
        state_cmds.ensure_feature(self.p, WORK, "lead")
        state_cmds.set_status(self.p, fid, "planned", "lead")
        state_cmds.handoff(self.p, "qa", "prepare: %s: QA-PLAN.md and the tests" % WORK, "lead", about=fid)
        prep = self.start_run("qa", None, fid)
        q = self.desks()["roles"]["qa"]
        self.assertEqual([(r["run"], r["prepare"]) for r in q["runs"]], [(prep, True)])
        self.assertEqual(q["items"][0]["title"], "prepare: %s: QA-PLAN.md and the tests" % WORK)
        st, tr = self.trail(prep)
        self.assertEqual((st, tr["prepare"], tr["now"]["kind"], tr["next"]),
                         (200, True, "prepare", ["builder", "reviewer", "qa", "done"]))
        f = self.p.cx.execute("SELECT * FROM items WHERE id = ?", (fid,)).fetchone()
        it = state_views._feature(self.p, f, state_views.run_lists(self.p)[0], set())
        self.assertEqual(([r["prepare"] for r in it["running"]], it["qa"]), ([True], None))
        self.p.write("run.finished", fid, {"run": prep, "exit": 0, "minutes": 3}, actor="qa")
        state_cmds.set_status(self.p, fid, "qa", "lead")
        check = self.start_run("qa", None, fid)
        self.assertEqual([r["prepare"] for r in self.desks()["roles"]["qa"]["runs"]], [False])
        st, tr = self.trail(check)
        self.assertEqual((tr["prepare"], tr["now"]["kind"], tr["next"]), (False, "run", ["done"]))
        self.assertIn(("qa", "prepare"), [(s["role"], s["kind"]) for s in tr["steps"]])
        self.assertEqual(tr["steps"][-1], dict(tr["steps"][-1], role="lead", kind="status", status="qa"))

    def test_trail_unknown_and_legacy(self):
        st, out = self.trail("01ZZZZZZZZZZZZZZZZZZZZZZZZ")
        self.assertEqual(st, 404, out)
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            text = f.read()
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(text.replace("state: v2\n", ""))
        self.assertEqual(self.trail("01ZZZZZZZZZZZZZZZZZZZZZZZZ"), (200, {"mode": "off"}))


class RunOnDeskTest(DeskBase):
    """SPEC Acceptance 9."""

    def test_ac9_builder_run_appears_on_its_desk_and_leaves(self):
        tdir = os.path.join(self.root, "company", "work", WORK, "tasks")
        os.makedirs(tdir)
        task = os.path.join(tdir, "T03.md")
        with open(task, "w") as f:
            f.write("# T03: the desk test\n")
        drv = os.path.join(self.root, "drive.py")
        with open(drv, "w") as f:
            f.write(DRIVER.format(bin=os.path.realpath(COMPANY), seat=SEAT, root=self.root, task=task))
        r = self.open()
        time.sleep(0.2)
        pr = subprocess.Popen([sys.executable, drv], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env())
        try:
            m = None
            deadline = time.time() + 10
            while time.time() < deadline:
                m = r.next("change", 1)
                if m and m["data"]["type"] == "run.started":
                    break
            self.assertTrue(m and m["data"]["type"] == "run.started", "no run.started on the stream")
            self.assertLess(self.lag(m), 1.0)
            d, took = self.wait_desks(lambda d: d["roles"].get("builder", {}).get("counts", {}).get("runs"))
            self.assertIsNotNone(took, "the run is not on the builder desk within 1 s: %s" % json.dumps(d)[:400])
            run = d["roles"]["builder"]["runs"][0]
            self.assertEqual((run["task"], run["seat"], run["state"]), ("T03", "claude · claude-sonnet-5-5",
                                                                         "running"))
            print("\nAC9: run.started on the stream after %.3f s, on the desk %.3f s later"
                  % (self.lag(m), took), file=sys.stderr)
            pr.wait(timeout=20)
            deadline = time.time() + 10
            while time.time() < deadline:
                m = r.next("change", 1)
                if m and m["data"]["type"] == "run.finished":
                    break
            self.assertTrue(m and m["data"]["type"] == "run.finished", "no run.finished on the stream")
            d, took = self.wait_desks(lambda d: not d["roles"].get("builder", {}).get("counts", {}).get("runs"))
            self.assertIsNotNone(took, "the run is still on the desk 1 s after it ended")
        finally:
            if pr.poll() is None:
                pr.kill()
                pr.wait()


class HandoffAskTest(DeskBase):
    """SPEC Acceptance 10."""

    def test_ac10_handoff_and_ask_reach_the_stream_and_the_desks(self):
        r = self.open()
        time.sleep(0.2)
        out = subprocess.run([sys.executable, COMPANY, "handoff", "qa", "Check the live diagram", "--as", "lead"],
                             cwd=self.root, capture_output=True, text=True, env=env())
        self.assertEqual(out.returncode, 0, out.stderr)
        m = r.next("change", 3)
        self.assertEqual((m["data"]["type"], m["data"]["from"], m["data"]["to"]), ("item.created", "lead", "qa"))
        self.assertLess(self.lag(m), 1.0)
        d, took = self.wait_desks(lambda d: d["roles"].get("qa", {}).get("counts", {}).get("items"))
        self.assertIsNotNone(took)
        self.assertEqual(d["roles"]["qa"]["items"][0]["from"], "lead")
        print("\nAC10: hand-off lead→qa on the stream after %.3f s" % self.lag(m), file=sys.stderr)
        out = subprocess.run([sys.executable, COMPANY, "ask", "ceo", "Ship the live diagram?"], cwd=self.root,
                             capture_output=True, text=True, env=dict(env(), COMPANY_ROLE="lead"))
        self.assertEqual(out.returncode, 0, out.stderr)
        m = r.next("change", 3)
        self.assertEqual((m["data"]["type"], m["data"]["from"], m["data"]["to"]), ("waiting.opened", "lead", "ceo"))
        self.assertLess(self.lag(m), 1.0)
        d, took = self.wait_desks(lambda d: d["roles"].get("ceo", {}).get("counts", {}).get("items"))
        self.assertIsNotNone(took)
        st, w = api.handle(self.root, self.name, self.port, "GET", "/api/items", {"view": "waiting"}, b"")
        self.assertEqual([i["title"] for i in w["items"]], ["Ship the live diagram?"])
        print("AC10: ask lead→ceo on the stream after %.3f s" % self.lag(m), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
