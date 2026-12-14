"""The v2 console API (lib/api_state.py) and the views from the DB (lib/state_views.py): /api/state, /api/items (five
views, counts, staleness), ideas, status, move, to-pm, decisions answer/keep/drop, the old routes (/api/waiting,
/api/runs, /api/overview via progress.collect) reading the DB, AC1 through /api/runs, and legacy refusal."""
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
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import events  # noqa: E402
import progress  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402
import statedb  # noqa: E402

WORK = "2026-11-18-demo"
SEAT = {"provider": "claude", "model_id": "claude-haiku-5-5", "tier": "low", "family": "claude"}


class Base(unittest.TestCase):
    V2 = True

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-apis-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="company-apis-data-"))
        self.name = "Apis " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {pm: {}, lead: {}, builder: {}, "
                    "qa: {}}\n%s" % (self.name, "state: v2\n" if self.V2 else ""))
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        os.makedirs(os.path.join(self.data, "work", WORK, "tasks"))
        with open(os.path.join(self.data, "work", WORK, "SPEC.md"), "w") as f:
            f.write("# SPEC: demo\n\nStatus: draft\n")
        with open(os.path.join(self.data, "work", WORK, "PLAN.md"), "w") as f:
            f.write("# PLAN\n\n| T01 | x | low | – | 1 |\n| T02 | y | low | T01 | 2 |\n\n## Run log\n- 2026-11-18 plan "
                    "run: done · next: phase 1\n")
        for t in ("T01", "T02"):
            with open(os.path.join(self.data, "work", WORK, "tasks", t + ".md"), "w") as f:
                f.write("# %s: do %s\n" % (t, t.lower()))
        cfg = {"product": self.name, "roles": {"pm": {}, "lead": {}, "builder": {}, "qa": {}}}
        if self.V2:
            cfg["state"] = "v2"
        self.p = state.Product(self.name, cfg)

    def tearDown(self):
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def call(self, method, path, body=None, query=None):
        st, obj = api.handle(self.root, self.name, 8795, method, path, query or {},
                             json.dumps(body).encode() if body is not None else b"")
        return st, obj

    def ok(self, method, path, body=None, query=None):
        st, obj = self.call(method, path, body, query)
        self.assertEqual(st, 200, obj)
        return obj


class LegacyTest(Base):
    V2 = False

    def test_off(self):
        self.assertEqual(self.ok("GET", "/api/state")["mode"], "off")
        st, obj = self.call("GET", "/api/items", query={"view": "backlog"})
        self.assertEqual((st, obj["error"]["code"]), (409, "state_off"))
        self.assertEqual(self.call("POST", "/api/ideas", {"text": "x"})[0], 409)
        self.assertEqual(self.ok("GET", "/api/waiting"), [])          # the board (no STATUS.md: nothing waits)
        self.assertNotIn("mode", progress.collect(self.root))          # the legacy model, unchanged


class ViewsTest(Base):
    def test_state_and_idea_flow(self):
        s = self.ok("GET", "/api/state")
        self.assertEqual((s["mode"], s["remote"], s["sync"]["state"]), ("v2", None, "none"))
        a = self.ok("POST", "/api/ideas", {"text": "First idea\nwith more words"})
        b = self.ok("POST", "/api/ideas", {"text": "Second idea"})
        c = self.ok("POST", "/api/ideas", {"text": "Third idea"})
        self.assertEqual(self.call("POST", "/api/ideas", {"text": " "})[0], 400)
        order = lambda: [i["id"] for i in self.ok("GET", "/api/items", query={"view": "backlog"})["items"]]  # noqa
        self.assertEqual(order(), [a["id"], b["id"], c["id"]])
        self.ok("POST", "/api/items/%s/move" % c["id"], {"before": a["id"]})
        self.assertEqual(order(), [c["id"], a["id"], b["id"]])
        self.ok("POST", "/api/items/%s/move" % c["id"], {"before": b["id"]})
        self.assertEqual(order(), [a["id"], c["id"], b["id"]])
        self.ok("POST", "/api/items/%s/move" % a["id"], {"before": None})
        self.assertEqual(order(), [c["id"], b["id"], a["id"]])
        st, obj = self.call("POST", "/api/items/%s/status" % b["id"], {"status": "in_progress"})
        self.assertEqual((st, obj["error"]["code"]), (422, "invalid"))
        self.ok("POST", "/api/items/%s/status" % b["id"], {"status": "dropped"})
        self.assertEqual(order(), [c["id"], a["id"]])
        out = self.ok("POST", "/api/items/%s/to-pm" % a["id"])
        self.assertEqual(out["item"]["status"], "spec")
        self.assertEqual((out["handoff"]["owner"], out["handoff"]["from_role"]), ("pm", "ceo"))
        self.assertTrue(os.path.isfile(os.path.join(self.data, out["handoff"]["path"])))
        d = self.ok("GET", "/api/items/" + a["id"])
        self.assertEqual([e["type"] for e in d["events"]], ["item.created", "item.edited", "item.linked",
                                                            "item.status"])
        self.assertEqual(self.call("GET", "/api/items/i-nothing")[0], 404)
        counts = self.ok("GET", "/api/items", query={"view": "done"})["counts"]
        self.assertEqual(counts, {"waiting": 0, "in_progress": 0, "backlog": 3, "blocked": 0, "done": 0,
                                  "archive": 1, "live": 0, "suggested": 0})

    def test_decisions_waiting_keep_drop_answer_and_stale(self):
        d1 = state_cmds.ask(self.p, "ceo", "Keep the old page?", "lead")
        d2 = state_cmds.ask(self.p, "ceo", "Ship on Friday?", "pm")
        old = events.make("waiting.opened", "d-old", {"question": "Still?", "to": "ceo", "from": "lead"},
                          actor="lead", machine_id=self.p.machine["id"], ts="2026-10-01T00:00:00.000Z",
                          id_=events.ulid())
        events.append(self.data, old)
        w = self.ok("GET", "/api/items", query={"view": "waiting"})
        self.assertEqual([i["id"] for i in w["items"]], ["d-old", d1["id"], d2["id"]])
        self.assertEqual([i["stale"] for i in w["items"]], [True, False, False])
        self.assertEqual(w["counts"]["waiting"], 3)
        self.assertEqual(self.ok("POST", "/api/decisions/d-old/keep")["stale"], False)
        self.ok("POST", "/api/decisions/%s/drop" % d2["id"])
        self.assertEqual(self.call("POST", "/api/decisions/%s/drop" % d2["id"])[0], 409)
        board = self.ok("GET", "/api/waiting")
        self.assertEqual([(b["id"], b["kind"], b["role"]) for b in board],
                         [("d-old", "other", "lead"), (d1["id"], "other", "lead")])
        out = self.ok("POST", "/api/waiting/%s/answer" % d1["id"], {"text": "yes"})
        self.assertEqual((out["state"], out["answer"]), ("answered", "yes"))
        self.assertEqual([b["id"] for b in self.ok("GET", "/api/waiting")], ["d-old"])

    def test_a_fresh_open_decision_can_be_closed_and_leaves_waiting(self):
        d = state_cmds.ask(self.p, "ceo", "Ship it?", "lead")
        self.assertEqual([i["id"] for i in self.ok("GET", "/api/items", query={"view": "waiting"})["items"]], [d["id"]])
        self.assertFalse(self.ok("GET", "/api/items", query={"view": "waiting"})["items"][0]["stale"])
        self.ok("POST", "/api/decisions/%s/drop" % d["id"])
        self.assertEqual(state_cmds.get_decision(self.p, d["id"])["state"], "dropped")
        self.assertEqual(self.ok("GET", "/api/waiting"), [])
        self.assertEqual(self.ok("GET", "/api/items", query={"view": "waiting"})["items"], [])

    def test_blocked_task_answer_and_spec_approve(self):
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        state_cmds.task_block(self.p, WORK, "T01", "Which port?", "builder")
        dl = self.p.cx.execute("SELECT id FROM decisions WHERE about = ?", ("t-%s-T01" % WORK,)).fetchone()["id"]
        dc = state_cmds.ask(self.p, "ceo", "Port 80 or 8080?", "lead", about="t-%s-T01" % WORK, kind="blocked")
        board = self.ok("GET", "/api/waiting")
        self.assertEqual(board[0]["task"], {"folder": WORK, "id": "T01", "question": "Port 80 or 8080?"})
        self.assertNotIn(dl, [b["id"] for b in board])               # the builder's ask went to the lead, not the CEO
        self.ok("POST", "/api/waiting/%s/answer" % dc["id"], {"text": "8080"})
        self.assertEqual(state_cmds.get(self.p, "t-%s-T01" % WORK)["status"], "planned")
        self.p.write("item.status", "f-" + WORK, {"status": "spec"}, actor="pm")
        sp = state_cmds.ask(self.p, "ceo", "Approve the SPEC?", "pm", about="f-" + WORK, kind="spec")
        self.assertEqual(self.call("POST", "/api/waiting/%s/approve" % dc["id"])[0], 409)
        out = self.ok("POST", "/api/waiting/%s/approve" % sp["id"])
        self.assertTrue(out["handoff"].startswith("handoffs/"))
        self.assertEqual(state_cmds.get(self.p, "f-" + WORK)["status"], "approved")
        with open(os.path.join(self.data, "work", WORK, "SPEC.md")) as f:
            self.assertIn("Status: approved by the CEO (", f.read())

    def test_progress_model_from_the_db(self):
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        state_cmds.ensure_task(self.p, WORK, "T02", "lead")
        m = progress.collect(self.root)
        self.assertEqual(m["mode"], "v2")
        it = m["items"][0]
        self.assertEqual((it["slug"], it["stage"], it["percent"], it["counts"]["building"], it["counts"]["pending"]),
                         (WORK, "build", 0, 1, 1))
        self.assertEqual([(t["id"], t["state"], t["phase"]) for t in it["tasks"]],
                         [("T01", "building", 1), ("T02", "pending", 2)])
        self.assertEqual(it["next"], "builders working: T01")
        self.assertEqual(it["log"], "2026-11-18 plan run: done · next: phase 1")
        self.assertEqual(it["links"]["plan"], "work/%s/PLAN.md" % WORK)
        self.assertEqual(it["links"]["request"], None)
        ov = self.ok("GET", "/api/overview")
        self.assertIn(WORK, json.dumps(ov))

    def test_a_feature_whose_folder_is_gone_is_not_listed(self):
        state_cmds.ensure_task(self.p, WORK, "T01", "lead")
        self.assertEqual([i["slug"] for i in progress.collect(self.root)["items"]], [WORK])
        self.assertEqual(self.ok("GET", "/api/items", query={"view": "backlog"})["counts"]["backlog"], 2)
        shutil.rmtree(os.path.join(self.data, "work", WORK))
        self.assertEqual(progress.collect(self.root)["items"], [])
        self.assertNotIn(WORK, json.dumps(self.ok("GET", "/api/overview")["items"]))
        for view in ("backlog", "in_progress", "done"):
            r = self.ok("GET", "/api/items", query={"view": view})
            self.assertNotIn(WORK, json.dumps(r["items"]))
        self.assertEqual(r["counts"]["backlog"], 0)

    def test_a_feature_whose_folder_is_only_in_a_worktree_is_still_listed(self):
        import state_views
        state_cmds.ensure_feature(self.p, WORK, "lead")
        shutil.rmtree(os.path.join(self.data, "work", WORK))
        g = ["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
        wt = self.root + "-wt"
        self.addCleanup(shutil.rmtree, wt, True)
        subprocess.run(g + ["worktree", "add", "-q", "-b", "task/x", wt], check=True)
        os.makedirs(os.path.join(wt, "company", "work", WORK))
        state_views._WT_CACHE.clear()
        self.assertEqual([i["slug"] for i in progress.collect(self.root)["items"]], [WORK])

    def test_ac1_killed_run_shows_stopped_through_api_runs(self):
        pr = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        rid = events.ulid()
        self.p.write("run.started", "f-" + WORK, {"run": rid, "role": "builder", "label": "x", "work": WORK,
                                                  "task": "T01", "seat": SEAT, "workdir": self.root, "pid": pr.pid,
                                                  "lstart": "", "host": "h"}, actor="builder")
        statedb.beat(self.p.cx, rid, pid=pr.pid, lstart="")
        r = self.ok("GET", "/api/runs")
        self.assertEqual(r["open"], {"running": 1, "stopped": 0})
        self.assertEqual(r["rows"][0]["status"], "started")
        self.assertEqual(progress.collect(self.root)["running"][0]["task"], "T01")
        pr.kill()
        pr.wait()
        t0 = time.time()
        r = self.ok("GET", "/api/runs")
        self.assertLess(time.time() - t0, 15)
        self.assertEqual(r["open"], {"running": 0, "stopped": 1})
        m = progress.collect(self.root)
        self.assertEqual((m["running"], [s["run"] for s in m["stopped"]]), ([], [rid]))
        self.p.write("run.finished", "f-" + WORK, {"run": rid, "exit": 0, "minutes": 2, "outage": False,
                                                   "tokens": {"input": 10, "output": 5, "cache_read": 0,
                                                              "cache_write": 0, "source": "log", "models": []}},
                     actor="builder")
        r = self.ok("GET", "/api/runs")
        self.assertEqual((r["rows"][0]["status"], r["rows"][0]["tokens"], r["total"]), ("ok", 15, 2))
        self.assertEqual(r["open"], {"running": 0, "stopped": 0})


if __name__ == "__main__":
    unittest.main()
