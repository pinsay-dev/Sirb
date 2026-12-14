"""The dispatcher (lib/dispatch.py; company-hq work folder 2026-11-19-company-dispatcher, PLAN.md D1-D19): the five
rules, started once (ledger, restart, lock), the guards and limits, the outcome of a run, the brief. No test starts a
process: `spawn` is replaced by a recorder and every job is a fake record."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.realpath(os.path.join(HERE, "..", "lib"))
sys.path.insert(0, LIB)

import compat  # noqa: E402
import dispatch  # noqa: E402
import events  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402

WORK = "2026-11-19-demo"
FID = "f-" + WORK


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                          capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    NAME = "DispDemo"

    def setUp(self):
        self.dirs = []
        self.root = self.tmp("company-disp-root-")
        os.makedirs(os.path.join(self.root, "company"))
        self.data = self.tmp("company-disp-data-")
        state.set_data_dir(self.NAME, self.data)
        for sub in ("events", "work", "handoffs", "views"):
            os.makedirs(os.path.join(self.data, sub), exist_ok=True)
        os.symlink(os.path.join(self.data, "work"), os.path.join(self.root, "company", "work"))
        self.dcfg = {"mode": "on"}
        self.write_cfg()
        self.p = state.Product(self.NAME, self.cfg)
        self.spawned = []
        self.quotas = {}
        self.ds = []

    def write_cfg(self, roles=("pm", "lead", "builder", "reviewer", "qa", "devops")):
        self.cfg = {"product": self.NAME, "state": "v2", "lead_family": "claude", "providers": ["claude"],
                    "roles": {r: {} for r in roles}, "dispatcher": dict(self.dcfg)}
        import yaml
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            yaml.safe_dump(self.cfg, f)

    def set_disp(self, **kw):
        self.dcfg.update(kw)
        self.write_cfg()

    def tearDown(self):
        for d in self.ds:
            d.release()
            if d.p is not None:
                d.p.close()
        self.p.close()
        try:
            os.remove(state.db_path(self.NAME))
        except OSError:
            pass
        shutil.rmtree(os.path.join(state.products_dir(), state.slug(self.NAME)), ignore_errors=True)
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def tmp(self, prefix):
        d = tempfile.mkdtemp(prefix=prefix)
        self.dirs.append(d)
        return d

    def spawn(self, cmd, log, cwd):
        self.spawned.append({"cmd": cmd, "log": log, "cwd": cwd})

    def disp(self):
        d = dispatch.Dispatcher(self.root, self.cfg, spawn=self.spawn, quotas=self.quotas, settle_s=0,
                                family_of=lambda cfg, role, tier, fam: fam or ("glm" if role == "builder" else "claude"))
        self.ds.append(d)
        return d

    def tick(self, d=None, now=None):
        return (d or self.disp()).tick(now=now)

    def feature(self, status="backlog"):
        state_cmds.ensure_feature(self.p, WORK, "lead")
        if status != "backlog":
            state_cmds.set_status(self.p, FID, status, "ceo")
        return FID

    def plan_line(self, line):
        d = os.path.join(self.data, "work", WORK)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "PLAN.md"), "a") as f:
            f.write("# PLAN\n\n## Run log\n" + line + "\n")

    def started(self):
        return [json.loads(r[0]) for r in self.p.cx.execute(
            "SELECT data FROM events WHERE type = 'dispatch.started' ORDER BY seq")]

    def brief_of(self, i=-1):
        log = self.spawned[i]["log"]
        with open(log[:-4] + ".md") as f:
            return f.read()

    def fake_job(self, did, code):
        """The job record and exit file a real `company bg` would leave for dispatch `did`."""
        log = os.path.join(dispatch.state_dir(self.p), did + ".log")
        with open(log + ".job", "w") as f:
            json.dump({"id": "j1", "pid": 999999, "cmd": "x", "cwd": self.root, "log": log, "started": "x"}, f)
        if code is not None:
            with open(log + ".j1.exit", "w") as f:
                f.write("j1 %d" % code)

    def fake_run(self, did, role, item, exit_code=0, work=None):
        rid = events.ulid()
        self.p.write("run.started", item, {"run": rid, "role": role, "work": work, "seat": {"family": "claude"},
                                           "pid": 999999, "dispatch": {"id": did}}, actor=role)
        self.p.write("run.finished", item, {"run": rid, "exit": exit_code}, actor=role)
        return rid

    def last_did(self):
        return self.p.cx.execute("SELECT id FROM events WHERE type = 'dispatch.started' ORDER BY seq DESC "
                                 "LIMIT 1").fetchone()[0]


class Rules(Base):
    def test_handoff_starts_its_owner_once(self):
        h = state_cmds.handoff(self.p, "qa", "check: demo merged", "lead")
        out = self.tick()
        self.assertEqual([t["rule"] for t in out["started"]], ["handoff"])
        self.assertEqual(len(self.spawned), 1)
        cmd = self.spawned[0]["cmd"]
        if compat.IS_WIN:  # an argv list (D3); spawn_job drops the run variables from the child's env
            self.assertEqual(cmd[:3], compat.python_cmd())
            self.assertEqual(cmd[3:6], [dispatch.COMPANY_BIN, "run", "qa"])
            self.assertEqual(cmd[cmd.index("--task") + 1], "check: demo merged")
            self.assertEqual(cmd[cmd.index("--dispatch") + 1], self.last_did())
            self.assertEqual(cmd[cmd.index("--workdir") + 1], self.root)
        else:
            self.assertTrue(cmd.startswith("env -u COMPANY_RUN -u COMPANY_ROLE -u COMPANY_WORK -u COMPANY_TASK "))
            self.assertIn(" run qa --task 'check: demo merged' --brief ", cmd)
            self.assertIn("--dispatch " + self.last_did(), cmd)
            self.assertIn("--workdir " + self.root, cmd)
        self.assertEqual(self.started()[0]["key"], "h:" + h["id"])
        self.assertIn("Hand-off %s from lead: check: demo merged" % h["id"], self.brief_of())
        # a second tick, and a fresh dispatcher on the same DB (a console restart), start nothing again
        self.assertEqual(self.tick(self.ds[0])["started"], [])
        self.ds[0].release()
        self.assertEqual(self.tick()["started"], [])
        self.assertEqual(len(self.spawned), 1)

    def test_lock_held_elsewhere_starts_nothing(self):
        state_cmds.handoff(self.p, "qa", "check: x", "lead")
        a = self.disp()
        self.assertTrue(a.holds_lock())
        out = self.tick()
        self.assertFalse(out["here"])
        self.assertEqual(self.spawned, [])

    def test_approved_starts_the_lead_plan_run(self):
        self.feature("approved")
        out = self.tick()
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("approved", "lead")])
        cmd = self.spawned[0]["cmd"]
        if compat.IS_WIN:
            self.assertEqual(cmd[cmd.index("--task") + 1], "plan run: company/work/%s" % WORK)
        else:
            self.assertIn("--task 'plan run: company/work/%s'" % WORK, cmd)

    def test_approved_with_lead_handoff_only_the_handoff(self):
        self.feature("approved")
        state_cmds.handoff(self.p, "lead", "SPEC approved: plan it", "ceo", about=FID)
        out = self.tick()
        self.assertEqual([t["rule"] for t in out["started"]], ["handoff"])

    def test_approved_with_plan_nothing(self):
        self.feature("approved")
        self.plan_line("- 2026-11-19 plan run: done · next: phase 1 · status: stop")
        self.assertEqual(self.tick()["started"], [])

    def test_runlog_next_ok(self):
        self.feature("in_progress")
        self.plan_line("- 2026-11-19 plan run: done PLAN · next: phase 1 · status: ok")
        out = self.tick()
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("runlog", "lead")], out)
        cmd = self.spawned[0]["cmd"]
        if compat.IS_WIN:
            self.assertEqual(cmd[cmd.index("--task") + 1], "phase 1 run: company/work/%s" % WORK)
        else:
            self.assertIn("--task 'phase 1 run: company/work/%s'" % WORK, cmd)
        self.assertEqual(self.started()[0]["runlog"], "- 2026-11-19 plan run: done PLAN · next: phase 1 · status: ok")
        self.assertEqual(self.tick(self.ds[0])["started"], [])
        self.plan_line("- 2026-11-19 phase 1 run: done T01 · next: finish run · status: ok")
        out = self.tick(self.ds[0])
        self.assertEqual(len(out["started"]), 0)   # the first lead run is still open (no dispatch.ended yet)
        self.assertIn("already", out["held"][0]["held"])

    def test_runlog_stop_done_or_no_status_nothing(self):
        self.feature("in_progress")
        for line in ("- 2026-11-19 plan run: done · next: phase 1 · status: stop",
                     "- 2026-11-19 finish run: done · next: qa · status: done",
                     "- 2026-11-19 plan run: done · next: phase 1"):
            self.plan_line(line)
            self.assertEqual(self.tick()["started"], [], line)
            self.ds[-1].release()

    def test_answer_starts_the_asker(self):
        self.feature("in_progress")
        d = state_cmds.ask(self.p, "ceo", "Which port?", "lead", about=FID)
        state_cmds.answer(self.p, d["id"], "8800", "ceo")
        out = self.tick()
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("answer", "lead")])
        b = self.brief_of()
        self.assertIn("Your question %s about %s:\nWhich port?\nThe CEO's answer:\n8800" % (d["id"], FID), b)
        self.assertEqual(self.started()[0]["decisions"], [d["id"]])

    def test_answer_held_while_the_role_runs_on_the_item(self):
        self.feature("in_progress")
        d = state_cmds.ask(self.p, "ceo", "Which port?", "lead", about=FID)
        state_cmds.answer(self.p, d["id"], "8800", "ceo")
        self.p.write("run.started", FID, {"run": events.ulid(), "role": "lead", "work": WORK, "pid": os.getpid(),
                                          "seat": {"family": "claude"}}, actor="lead")
        out = self.tick()
        self.assertEqual(out["started"], [])
        self.assertEqual(out["held"][0]["held"], "lead is already working on %s" % WORK)
        st = dispatch.read_status(self.p)
        self.assertEqual(st["held"][0]["why"], "lead is already working on %s" % WORK)

    def test_approval_is_not_an_answer(self):
        self.feature("spec")
        d = state_cmds.ask(self.p, "ceo", "Approve the SPEC?", "pm", about=FID, kind="spec")
        state_cmds.answer(self.p, d["id"], "approved", "ceo")
        out = self.tick()
        self.assertNotIn("answer", [t["rule"] for t in out["started"]])

    def test_answer_round_grouped(self):
        idea = state_cmds.add_idea(self.p, "dark mode", "ceo")
        q1 = state_cmds.ask(self.p, "ceo", "Who is it for?", "pm", about=idea["id"])
        q2 = state_cmds.ask(self.p, "ceo", "Default on?", "pm", about=idea["id"])
        state_cmds.answer(self.p, q1["id"], "everyone", "ceo")
        out = self.tick()
        self.assertEqual(out["started"], [])
        self.assertEqual(out["held"][0]["held"], "waiting for 1 more answers")
        state_cmds.answer(self.p, q2["id"], "no", "ceo")
        out = self.tick(self.ds[0])
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("answer", "pm")])
        b = self.brief_of()
        self.assertIn("Who is it for?\nThe CEO's answer:\neveryone", b)
        self.assertIn("Default on?\nThe CEO's answer:\nno", b)
        self.assertIn("Continue the work they are about with these answers.", b)
        self.assertEqual(sorted(self.started()[0]["decisions"]), sorted([q1["id"], q2["id"]]))
        # the pm's run ends; a third question answered later starts the pm again with only it
        did = self.last_did()
        self.fake_job(did, 0)
        self.fake_run(did, "pm", idea["id"])
        state_cmds.ask(self.p, "ceo", "Name it?", "pm", about=idea["id"])
        q3 = self.p.cx.execute("SELECT id FROM decisions WHERE question = 'Name it?'").fetchone()[0]
        state_cmds.answer(self.p, q3, "Night", "ceo")
        out = self.tick(self.ds[0])
        self.assertEqual(len(out["started"]), 1)
        self.assertEqual(self.started()[-1]["decisions"], [q3])

    def test_unblocked_starts_the_builder(self):
        tdir = os.path.join(self.data, "work", WORK, "tasks")
        os.makedirs(tdir)
        with open(os.path.join(tdir, "T03.md"), "w") as f:
            f.write("# T03: x\n\nTier: low · Family: claude · Seat: claude\n")
        state_cmds.task_block(self.p, WORK, "T03", "Which file?", "builder")
        state_cmds.task_answer(self.p, WORK, "T03", "lib/x.py", "lead")
        out = self.tick()
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("unblocked", "builder")])
        cmd = self.spawned[0]["cmd"]
        tf = os.path.join(self.root, "company", "work", WORK, "tasks", "T03.md")
        if compat.IS_WIN:
            self.assertEqual(cmd[cmd.index("--tier") + 1], "low")
            self.assertEqual(cmd[cmd.index("--family") + 1], "claude")
            self.assertEqual(cmd[cmd.index("--task-file") + 1], tf)
        else:
            self.assertIn(" run builder --tier low --family claude --task-file %s " % tf, cmd)
        self.assertIn("Your task T03 was amended to answer your BLOCKED report (lib/x.py).", self.brief_of())

    def test_unblocked_without_tier_held(self):
        state_cmds.task_block(self.p, WORK, "T04", "Which file?", "builder")
        state_cmds.task_answer(self.p, WORK, "T04", "lib/x.py", "lead")
        out = self.tick()
        self.assertEqual(out["started"], [])
        self.assertEqual(out["held"][0]["held"], "no tier in T04")

    def test_brief_is_the_template(self):
        h = state_cmds.handoff(self.p, "qa", "check: x", "lead")
        self.tick()
        did = self.last_did()
        with open(dispatch.TEMPLATE) as f:
            tpl = f.read()
        want = tpl.format(role="qa", product=self.NAME, machine=self.p.machine["name"],
                          when=self.brief_of().split(", ", 1)[1].split(" (dispatch")[0], dispatch=did,
                          why="hand-off from lead to qa: check: x", item=h["id"], work_line="",
                          what=("Hand-off %s from lead: check: x\nFile: company/%s\nTake it (`company handoff take %s`), "
                                "do what it asks, fill its Result, and end with `company handoff done %s`."
                                % (h["id"], h["path"], h["id"], h["id"])), ending=dispatch.ENDING_OTHER)
        self.assertEqual(self.brief_of(), want)

    def test_plan_writes_nothing(self):
        state_cmds.handoff(self.p, "qa", "check: x", "lead")
        n = self.p.cx.execute("SELECT count(*) FROM events").fetchone()[0]
        pl = dispatch.plan(self.p, self.root, self.cfg, quotas={}, family_of=lambda *a: "claude", settle_s=0)
        self.assertEqual([t["rule"] for t in pl["start"]], ["handoff"])
        self.assertEqual(self.p.cx.execute("SELECT count(*) FROM events").fetchone()[0], n)
        self.assertEqual(self.spawned, [])


class Limits(Base):
    def handoffs(self, *roles):
        for i, r in enumerate(roles):
            state_cmds.handoff(self.p, r, "job %d" % i, "lead")

    def test_max_runs(self):
        self.set_disp(max_runs=1)
        self.handoffs("qa", "pm")
        out = self.tick()
        self.assertEqual(len(out["started"]), 1)
        self.assertEqual(out["held"][0]["held"], "1 runs at once (limit 1)")

    def test_per_family(self):
        self.set_disp(max_per_family=1)
        self.handoffs("qa", "pm")
        out = self.tick()
        self.assertEqual(out["held"][0]["held"], "1 runs on claude (limit 1)")

    def test_quota_and_down(self):
        self.quotas.update({"claude": {"percent": 91, "down": False}})
        self.handoffs("qa")
        self.assertEqual(self.tick()["held"][0]["held"], "claude quota at 91% (stop at 90%)")
        self.quotas["claude"] = {"percent": 10, "down": True}
        self.assertEqual(self.tick(self.ds[0])["held"][0]["held"], "claude is down")

    def test_daily_cap(self):
        self.set_disp(daily_cap=0)
        self.handoffs("qa")
        self.assertEqual(self.tick()["held"][0]["held"], "0 dispatched runs today (cap 0)")

    def test_never_and_not_hired(self):
        self.set_disp(never=["qa"])
        self.handoffs("qa")
        self.assertEqual(self.tick()["held"][0]["held"], "the dispatcher never starts qa")
        self.write_cfg(roles=("lead", "builder"))
        self.p.cx.execute("UPDATE items SET owner = 'media' WHERE kind = 'handoff'")
        self.assertEqual(self.tick(self.ds[0])["held"][0]["held"], "media is not hired")

    def test_off_pause_machine(self):
        self.handoffs("qa")
        for kw in ({"mode": "off"}, {"mode": "pause"}, {"mode": "on", "machine": "abcdefabcdef"}):
            self.set_disp(**kw)
            self.assertEqual(self.tick()["started"], [], kw)
            self.ds[-1].release()
        self.assertEqual(self.spawned, [])

    def test_since_same_millisecond_is_before(self):
        """Review finding 2: a trigger whose newest event has the switch-on timestamp itself waited from before."""
        self.handoffs("qa")
        ts = self.p.cx.execute("SELECT max(ts) FROM events").fetchone()[0]
        self.set_disp(since=ts)
        self.assertEqual(self.tick()["started"], [])
        self.assertEqual(dispatch.read_status(self.p)["before"], 1)

    def test_since_leaves_what_waited_before(self):
        self.handoffs("qa")
        self.set_disp(since=events.now_ts())
        time.sleep(0.01)
        out = self.tick()
        self.assertEqual(out["started"], [])
        self.assertEqual(dispatch.read_status(self.p)["before"], 1)
        self.handoffs("pm")
        self.assertEqual([t["role"] for t in self.tick(self.ds[0])["started"]], ["pm"])

    def test_settings_check(self):
        roles = {"qa", "pm"}
        self.assertEqual(dispatch.check_limits({"max_runs": 5, "never": ["qa"]}, roles),
                         {"max_runs": 5, "never": ["qa"]})
        for bad in ({"max_runs": 0}, {"quota_stop": 101}, {"daily_cap": True}, {"never": ["devops"]}, {"x": 1}):
            with self.assertRaises(ValueError):
                dispatch.check_limits(bad, roles)
        self.assertEqual(dispatch.config({})["mode"], "off")
        self.assertEqual(dispatch.config({"dispatcher": {"max_runs": 99}})["max_runs"], 3)
        self.assertEqual(dispatch.config({"dispatcher": {"mode": True}})["mode"], "on")   # `mode: on` in YAML

    def test_set_mode(self):
        cfg = dispatch.set_mode({}, "on", "abcdefabcdef")
        self.assertEqual(cfg["dispatcher"]["machine"], "abcdefabcdef")
        since = cfg["dispatcher"]["since"]
        cfg = dispatch.set_mode(dispatch.set_mode(cfg, "pause", "x"), "on", "x")
        self.assertEqual((cfg["dispatcher"]["since"], cfg["dispatcher"]["machine"]), (since, "abcdefabcdef"))


class Outcome(Base):
    def start_one(self):
        h = state_cmds.handoff(self.p, "qa", "check: x", "lead")
        self.tick()
        return h, self.last_did()

    def ended(self):
        return [json.loads(r[0]) for r in self.p.cx.execute(
            "SELECT data FROM events WHERE type = 'dispatch.ended' ORDER BY seq")]

    def test_ok(self):
        h, did = self.start_one()
        self.fake_job(did, 0)
        self.fake_run(did, "qa", h["id"])
        state_cmds.set_status(self.p, h["id"], "done", "qa")
        out = self.tick(self.ds[0])
        self.assertEqual(out["ended"], [(did, "ok")])
        self.assertEqual(self.tick(self.ds[0])["ended"], [])

    def test_running_job_not_judged(self):
        h, did = self.start_one()
        self.fake_job(did, None)
        log = os.path.join(dispatch.state_dir(self.p), did + ".log")
        with open(log + ".job") as f:
            rec = json.load(f)
        rec["pid"] = os.getpid() if compat.IS_WIN else os.getpgrp()   # a live process (group): the job still runs
        with open(log + ".job", "w") as f:
            json.dump(rec, f)
        self.assertEqual(self.tick(self.ds[0])["ended"], [])

    def test_stuck_asks_the_ceo_and_the_answer_restarts(self):
        h, did = self.start_one()
        self.fake_job(did, 0)
        self.fake_run(did, "qa", h["id"])
        out = self.tick(self.ds[0])
        self.assertEqual(out["ended"], [(did, "stuck")])
        q = self.p.cx.execute("SELECT * FROM decisions WHERE state = 'open'").fetchone()
        self.assertEqual((q["from_role"], q["to_role"], q["about"]), ("qa", "ceo", h["id"]))
        self.assertTrue(q["question"].startswith("Dispatcher: stuck after qa run on %s" % h["id"]))
        state_cmds.answer(self.p, q["id"], "Run the e2e suite first", "ceo")
        out = self.tick(self.ds[0])
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("answer", "qa")])
        self.assertIn("The CEO's answer:\nRun the e2e suite first", self.brief_of())

    def test_failed_then_attempt_2_then_stopped(self):
        h, did = self.start_one()
        self.fake_job(did, 1)
        self.fake_run(did, "qa", h["id"], exit_code=1)
        out = self.tick(self.ds[0])
        self.assertEqual(out["ended"], [(did, "failed")])
        self.assertEqual(len(out["started"]), 1)
        self.assertEqual(self.started()[-1]["attempt"], 2)
        did2 = self.last_did()
        self.fake_job(did2, 1)
        out = self.tick(self.ds[0])
        self.assertEqual(out["ended"], [(did2, "stopped")])
        self.assertEqual(out["started"], [])
        q = self.p.cx.execute("SELECT question FROM decisions WHERE state = 'open'").fetchone()[0]
        self.assertTrue(q.startswith("Dispatcher: qa failed twice on %s" % h["id"]))
        self.assertEqual(len(self.spawned), 2)
        self.assertEqual(self.tick(self.ds[0])["started"], [])

    def test_answer_failed_then_attempt_2_then_stopped(self):
        """Review finding 1: an answered round whose run fails gets its one more attempt, then goes to the CEO."""
        self.feature("in_progress")
        d = state_cmds.ask(self.p, "ceo", "Which port?", "lead", about=FID)
        state_cmds.answer(self.p, d["id"], "8800", "ceo")
        self.tick()
        did = self.last_did()
        self.fake_job(did, 1)
        out = self.tick(self.ds[0])
        self.assertEqual(out["ended"], [(did, "failed")])
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("answer", "lead")])
        self.assertEqual((self.started()[-1]["attempt"], self.started()[-1]["decisions"]), (2, [d["id"]]))
        did2 = self.last_did()
        self.fake_job(did2, 1)
        out = self.tick(self.ds[0])
        self.assertEqual(out["ended"], [(did2, "stopped")])
        self.assertEqual(out["started"], [])
        q = self.p.cx.execute("SELECT question FROM decisions WHERE state = 'open'").fetchone()[0]
        self.assertTrue(q.startswith("Dispatcher: lead failed twice on %s" % FID), q)
        self.assertEqual(len(self.spawned), 2)
        self.assertEqual(self.tick(self.ds[0])["started"], [])

    def test_crash_before_spawn_is_failed_not_double(self):
        h = state_cmds.handoff(self.p, "qa", "check: x", "lead")
        d = self.disp()
        d.spawn = lambda *a: None
        d.tick()
        did = self.last_did()
        self.assertEqual(d.tick()["started"], [])
        out = d.tick(now=time.time() + dispatch.START_S + 1)
        self.assertEqual(out["ended"], [(did, "failed")])

    def test_lead_new_runlog_line_is_ok(self):
        self.feature("in_progress")
        self.plan_line("- 2026-11-19 plan run: done · next: phase 1 · status: ok")
        self.tick()
        did = self.last_did()
        self.fake_job(did, 0)
        self.fake_run(did, "lead", FID, work=WORK)
        self.plan_line("- 2026-11-19 phase 1 run: done · next: phase 2 · status: stop")
        self.assertEqual(self.tick(self.ds[0])["ended"], [(did, "ok")])


class Busy(Base):
    def test_on_busy_while_work_is_open(self):
        calls = []
        state_cmds.handoff(self.p, "qa", "check: x", "lead")
        d = self.disp()
        d.on_busy = lambda: calls.append(1)
        d.tick()
        self.assertEqual(calls, [1])
        self.set_disp(mode="off")
        d.tick()
        self.assertEqual(calls, [1])


class JobDone(unittest.TestCase):
    """QA-BUG-01: a job that ends between the exit-file read and the running check is judged by its exit file."""

    def _with(self, exits, running):
        reads = list(exits)
        old = (dispatch.jobs.load, dispatch.jobs.read_exit, dispatch.jobs.running)
        dispatch.jobs.load = lambda log: {"id": "x", "log": log}
        dispatch.jobs.read_exit = lambda rec: reads.pop(0)
        dispatch.jobs.running = lambda rec: running
        try:
            return dispatch._job_done("/nowhere.log"), reads
        finally:
            dispatch.jobs.load, dispatch.jobs.read_exit, dispatch.jobs.running = old

    def test_ended_between_reads_reads_the_exit_again(self):
        self.assertEqual(self._with([None, 0], running=False), ((True, 0), []))

    def test_gone_without_exit_file_is_ended_none(self):
        self.assertEqual(self._with([None, None], running=False), ((True, None), []))

    def test_still_running(self):
        self.assertEqual(self._with([None], running=True), ((False, None), []))

    def test_exit_file_first(self):
        self.assertEqual(self._with([3], running=True), ((True, 3), []))


if __name__ == "__main__":
    unittest.main()
