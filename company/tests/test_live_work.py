"""T08: Live work shows only what is live (state_views.live, GET /api/live), the Archive view, task_state and the
children of item_detail (task_state, by)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import sys
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import events  # noqa: E402
import state_cmds  # noqa: E402
import state_views  # noqa: E402
import statedb  # noqa: E402
from test_api_state import Base, SEAT  # noqa: E402


class LiveWorkTest(Base):
    def feature(self, slug, status="in_progress", ts=None):
        fid = "f-" + slug
        os.makedirs(os.path.join(self.data, "work", slug), exist_ok=True)   # else the feature counts as gone
        data = {"kind": "feature", "title": "Feature " + slug, "status": status}
        if ts:
            events.append(self.data, events.make("item.created", fid, data, actor="lead",
                                                 machine_id=self.p.machine["id"], ts=ts, id_=events.ulid()))
            self.p.ingest()
        else:
            self.p.write("item.created", fid, data, actor="lead")
        return fid

    def task(self, fid, tid, status):
        iid = "t-%s-%s" % (fid[2:], tid)
        self.p.write("item.created", iid, {"kind": "task", "title": "Task " + tid, "status": status, "parent": fid},
                     actor="lead")
        return iid

    def start(self, item, role="builder", task=None):
        rid = events.ulid()
        self.p.write("run.started", item, {"run": rid, "role": role, "label": "x", "work": item.split("-", 1)[1],
                                           "task": task, "seat": SEAT, "workdir": self.root, "pid": os.getpid(),
                                           "lstart": "", "host": "h"}, actor=role)
        statedb.beat(self.p.cx, rid, pid=os.getpid(), lstart="")
        return rid

    def test_running_waiting_and_archive(self):
        run = self.feature("2026-12-01-run")
        t1 = self.task(run, "T01", "in_progress")
        self.task(run, "T02", "done")
        self.start(t1, task="T01")
        ask = self.feature("2026-12-01-ask")
        t2 = self.task(ask, "T01", "planned")
        state_cmds.ask(self.p, "ceo", "Which price?", "lead", about=t2)
        old = self.feature("2025-10-05-old", ts="2026-10-05T10:00:00.000Z")
        lv = state_views.live(self.p)
        self.assertEqual([x["id"] for x in lv["running"]], [run])
        r = lv["running"][0]
        self.assertEqual((r["kind"], r["status"], r["stage"], r["waiting"]), ("feature", "in_progress", "build", 0))
        self.assertEqual([(x["role"], x["model"], x["task"]) for x in r["roles"]],
                         [("builder", "claude-haiku-5-5", "T01")])
        self.assertEqual(r["tasks"], {"done": 1, "running": 1, "not_started": 0, "stopped": 0, "total": 2})
        self.assertEqual([(x["id"], x["waiting"], x["roles"]) for x in lv["waiting"]], [(ask, 1, [])])
        self.assertNotIn(old, [x["id"] for x in lv["running"] + lv["waiting"]])
        arch = [i["id"] for i in state_views.item_rows(self.p, "archive")["items"]]
        self.assertIn(old, arch)
        self.assertNotIn(run, arch)
        self.assertNotIn(ask, arch)
        c = state_views.counts(self.p)
        self.assertEqual(c["live"], 2)
        self.assertEqual(c["archive"], len(arch))

    def test_task_state(self):
        f = self.feature("2026-12-01-ts")
        done = self.task(f, "T01", "done")
        running = self.task(f, "T02", "in_progress")
        fresh = self.task(f, "T03", "planned")
        blocked = self.task(f, "T04", "blocked")
        lost = self.task(f, "T05", "in_progress")
        failed = self.task(f, "T06", "in_progress")
        self.start(running, task="T02")
        rid = self.start(lost, task="T05")
        self.p.write("run.lost", lost, {"run": rid, "reason": "pid gone"}, actor="company")
        rid = self.start(failed, task="T06")
        self.p.write("run.finished", failed, {"run": rid, "exit": 1, "minutes": 1, "outage": False}, actor="builder")
        got = {c["id"]: state_views.task_state(self.p, c) for c in
               self.p.cx.execute("SELECT * FROM items WHERE parent = ?", (f,))}
        self.assertEqual(got, {done: "done", running: "running", fresh: "not_started", blocked: "stopped",
                               lost: "stopped", failed: "stopped"})

    def test_detail_children_and_api(self):
        f = self.feature("2026-12-01-det")
        t1 = self.task(f, "T01", "in_progress")
        t2 = self.task(f, "T02", "planned")
        self.start(t1, task="T01")
        d = self.ok("GET", "/api/items/" + f)
        by = {c["id"]: c for c in d["children"]}
        self.assertEqual((by[t1]["task_state"], by[t1]["by"]), ("running", {"role": "builder",
                                                                          "model": "claude-haiku-5-5"}))
        self.assertEqual((by[t2]["task_state"], by[t2]["by"]), ("not_started", None))
        lv = self.ok("GET", "/api/live")
        self.assertEqual([x["id"] for x in lv["running"]], [f])
        self.assertEqual(lv["waiting"], [])


class SubtasksRefetchTest(unittest.TestCase):
    def test_every_view_rereads_open_rows_on_refresh(self):
        from pathlib import Path
        ui = Path(HERE).resolve().parents[1] / "ui" / "views"
        for name in ("work.js", "command.js", "floor.js"):
            s = (ui / name).read_text(encoding="utf-8")
            self.assertGreaterEqual(s.count("ctx.get(`items/${id}`)"), 2, name)
        self.assertIn("refreshSub()", (ui / "work.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
