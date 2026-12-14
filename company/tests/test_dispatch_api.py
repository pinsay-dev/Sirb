"""The dispatcher's wiring (company-hq work folder 2026-11-19-company-dispatcher, PLAN.md D11, D12, D15, D16):
GET/PUT /api/dispatch, the limits in /api/settings, `company dispatch`, the thread in `company serve`, and the
`dispatch` field on the floor's run rows and trails. No test starts a run."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.realpath(os.path.join(HERE, "..", "bin", "company"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import dashboard  # noqa: E402
import dispatch  # noqa: E402
import events  # noqa: E402
import progress_serve  # noqa: E402
import state_cmds  # noqa: E402
import state_views  # noqa: E402
import yaml  # noqa: E402

from test_api_state import Base  # noqa: E402


def load(root):
    with open(os.path.join(root, "company", "company.yml")) as f:
        return yaml.safe_load(f)


def cli(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_") or k == "COMPANY_STATE_DIR"}
    return subprocess.run([sys.executable, BIN, *args], cwd=root, env=env, capture_output=True, text=True,
                          timeout=60)


class V2(Base):
    def test_switch(self):
        v = self.ok("GET", "/api/dispatch")
        self.assertEqual((v["mode"], v["since"], v["alive"]), ("off", None, False))
        self.assertEqual(v["limits"], {"max_runs": 3, "max_per_family": 2, "quota_stop": 90, "daily_cap": 40,
                                       "never": []})
        v = self.ok("PUT", "/api/dispatch", {"mode": "on"})
        self.assertEqual(v["mode"], "on")
        self.assertEqual(v["machine"], events.machine()["id"])
        self.assertFalse(v["elsewhere"])
        since = load(self.root)["dispatcher"]["since"]
        self.assertTrue(since)
        self.ok("PUT", "/api/dispatch", {"mode": "pause"})
        self.ok("PUT", "/api/dispatch", {"mode": "on"})
        self.assertEqual(load(self.root)["dispatcher"]["since"], since)
        self.assertEqual(self.ok("PUT", "/api/dispatch", {"mode": "off"})["mode"], "off")
        st, obj = self.call("PUT", "/api/dispatch", {"mode": "fast"})
        self.assertEqual((st, obj["error"]["code"]), (400, "bad_request"))

    def test_status_file_shown(self):
        p = self.p
        os.makedirs(dispatch.state_dir(p), exist_ok=True)
        with open(dispatch.status_path(p), "w") as f:
            json.dump({"ticked": events.now_ts(), "held": [{"why": "x"}]}, f)
        v = self.ok("GET", "/api/dispatch")
        self.assertTrue(v["alive"])
        self.assertEqual(v["status"]["held"], [{"why": "x"}])

    def test_settings_limits(self):
        v = self.ok("GET", "/api/settings")
        self.assertEqual(v["dispatcher"]["max_runs"], 3)
        v = self.ok("PUT", "/api/settings", {"dispatcher": {"max_runs": 5, "daily_cap": 10, "never": ["qa"]}})
        self.assertEqual((v["dispatcher"]["max_runs"], v["dispatcher"]["daily_cap"], v["dispatcher"]["never"]),
                         (5, 10, ["qa"]))
        self.assertEqual(load(self.root)["dispatcher"], {"max_runs": 5, "daily_cap": 10, "never": ["qa"]})
        for bad in ({"max_runs": 21}, {"quota_stop": 0}, {"never": ["media"]}, {"mode": "on"}):
            st, obj = self.call("PUT", "/api/settings", {"dispatcher": bad})
            self.assertEqual(st, 400, bad)
        self.assertEqual(load(self.root)["dispatcher"]["max_runs"], 5)
        self.ok("PUT", "/api/settings", {"modules": {"agency": False}})
        self.assertEqual(load(self.root)["dispatcher"]["max_runs"], 5)

    def test_cli(self):
        r = cli(self.root, "dispatch", "plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("dispatcher: off", r.stdout)
        self.assertIn("limits: 3 runs at once, 2 per family, quota stop 90%, 40 a day, never: –", r.stdout)
        r = cli(self.root, "dispatch", "on")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(load(self.root)["dispatcher"]["mode"], "on")
        self.assertIn("last tick: never", r.stdout)

    def test_thread_started_for_v2(self):
        cfg = load(self.root)
        d = progress_serve.start_dispatcher(self.root, cfg)
        try:
            self.assertIsInstance(d, dispatch.Dispatcher)
        finally:
            d.stop()
            d.release()

    def test_keep_alive(self):
        class Srv:
            last_request = 0.0
        srv = Srv()
        cfg = dict(load(self.root), dispatcher={"mode": "on"})
        state_cmds.handoff(self.p, "qa", "check: x", "lead")
        d = dispatch.Dispatcher(self.root, cfg, spawn=lambda *a: None, quotas={}, settle_s=0,
                                family_of=lambda *a: "claude", on_busy=lambda: setattr(srv, "last_request", 1.0))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            yaml.safe_dump(cfg, f)
        try:
            d.tick()
        finally:
            d.release()
            d.p.close()
        self.assertEqual(srv.last_request, 1.0)

    def test_runs_carry_dispatch(self):
        p = self.p
        h = state_cmds.handoff(p, "qa", "check: x", "lead")
        ev = p.write("dispatch.started", h["id"], {"key": "h:" + h["id"], "rule": "handoff", "role": "qa",
                                                   "why": "hand-off from lead to qa: check: x"})
        rid = events.ulid()
        p.write("run.started", h["id"], {"run": rid, "role": "qa", "pid": os.getpid(), "seat": {"family": "claude"},
                                         "dispatch": {"id": ev["id"], "rule": "handoff",
                                                      "why": "hand-off from lead to qa: check: x"}}, actor="qa")
        want = {"id": ev["id"], "rule": "handoff", "why": "hand-off from lead to qa: check: x"}
        self.assertEqual(state_views.run_dispatch(p, rid, h["id"]), want)
        self.assertIn(json.dumps({"dispatch": want})[1:-1], json.dumps(state_views.desks(p), sort_keys=True))
        t = self.ok("GET", "/api/trail/" + rid)
        self.assertEqual((t["dispatch"], t["now"]["dispatch"]), (want, want))
        self.assertIn("dispatch", dashboard.RUN_KEYS)


class FileMode(Base):
    V2 = False

    def test_file_mode(self):
        self.assertEqual(self.ok("GET", "/api/dispatch")["mode"], "file")
        st, obj = self.call("PUT", "/api/dispatch", {"mode": "on"})
        self.assertEqual((st, obj["error"]["code"]), (409, "file_mode"))
        self.assertIsNone(progress_serve.start_dispatcher(self.root, load(self.root)))
        r = cli(self.root, "dispatch")
        self.assertEqual(r.returncode, 2)
        self.assertIn("The dispatcher needs the recorded state (state: v2)", r.stderr)


if __name__ == "__main__":
    unittest.main()
