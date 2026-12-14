"""qa acceptance tests for the dispatcher (work folder 2026-11-19-company-dispatcher, REQUEST.md must-haves 1–8 as
AC1–AC8; AC9, the questions step, is in test_qa_dispatcher_questions.py; the console in
test_qa_dispatcher_console.py; serve, restarts and two consoles in test_qa_dispatcher_serve.py).

Each test drives the real dispatcher (lib/dispatch.py) over a throwaway v2 product; every run it starts is a real
`company run <role>` whose agent is the stub of qa_dispatch_kit (no model is ever called). Titles: `dispatcher AC<n>
— <criterion>` (the first docstring line). Prepared before the build: expected to fail until the feature lands.
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import re
import time
import unittest
from unittest import mock

import qa_dispatch_kit as kit
from qa_dispatch_kit import FID, WORK, wait

import api  # noqa: E402,F401  (lib on sys.path through the kit)
import state_cmds  # noqa: E402

try:
    import dispatch  # the feature (T03); absent before the build
except ImportError:   # pragma: no cover - before the build every test fails on this
    dispatch = None

RUN_WAIT = 45   # seconds a stub run (python start + `company run` + stub) may take to be judged


# ---------- the only places these tests touch dispatch.py's inside (PLAN.md T03 contents) ----------
def new_dispatcher(prod, on_busy=None):
    """A Dispatcher for the product, quick for tests: no settle delay, a short start timeout.
    The build: `Dispatcher(root, cfg, tick_s, on_busy, ..., settle_s=SETTLE_S)` (settle_s is bound at definition, so it
    is passed, not patched); START_S is read at run time; tick() takes the product lock itself (holds_lock)."""
    if dispatch is None:
        raise AssertionError("company/lib/dispatch.py is not there yet (the feature has not landed)")
    dispatch.SETTLE_S = 0
    dispatch.START_S = 30
    return dispatch.Dispatcher(prod.root, prod.cfg(), 3600, on_busy, settle_s=0)


def stop(d):
    for name in ("stop", "close"):
        f = getattr(d, name, None)
        if f:
            try:
                f()
            except Exception:
                pass
            return


def held(prod, d=None, out=None):
    """The holds now: tick()'s "held" list, else status.json's (D12)."""
    if out and out.get("held") is not None:
        # tick() returns the trigger with its hold text under "held" ("why" is the trigger's reason);
        # status.json writes the hold text as "why": give both the status.json shape
        return [dict(h, why=h["held"]) for h in out["held"]]
    return prod.status_file().get("held") or []


class Base(unittest.TestCase):
    DISPATCHER = {"mode": "on"}
    ROLES = kit.ROLES

    def setUp(self):
        self.prod = kit.Product(dispatcher=None, roles=self.ROLES, tag=self.id().rsplit(".", 1)[-1][-10:])
        self.addCleanup(self.prod.close)
        self.ds = []
        if self.DISPATCHER is not None:
            self.switch("on")
            if len(self.DISPATCHER) > 1:
                self.prod.set_dispatcher(**{k: v for k, v in self.DISPATCHER.items() if k != "mode"})
        time.sleep(0.05)   # every trigger seeded after this is newer than `since` (D6)

    def tearDown(self):
        for d in self.ds:
            stop(d)
        self.assertEqual(self.prod.real_calls(), "", "a non-Claude tool was called")

    def switch(self, mode):
        st, obj = self.prod.api("PUT", "/api/dispatch", {"mode": mode})
        self.assertEqual(st, 200, obj)
        return obj

    def dispatcher(self, on_busy=None):
        d = new_dispatcher(self.prod, on_busy)
        self.ds.append(d)
        return d

    def tick(self, d):
        out = d.tick() or {}
        self.last = out
        return out

    def run_until(self, d, pred, timeout=RUN_WAIT):
        v = wait(pred, timeout, step=0.5, tick=lambda: self.tick(d))
        self.assertTrue(v, "timed out; started=%r ended=%r held=%r" % (
            self.prod.started(), self.prod.ended(), held(self.prod, out=getattr(self, "last", None))))
        return v

    def settle(self, d, n=4):
        """A few more ticks with a pause: whatever would start a second time has its chance."""
        for _ in range(n):
            self.tick(d)
            time.sleep(0.3)

    def ended_with(self, outcome, count=1):
        return lambda: len([e for e in self.prod.ended() if e["data"].get("outcome") == outcome]) >= count

    def handoff(self, to, what, who="lead", about=None):
        with self.prod.open() as p:
            return state_cmds.handoff(p, to, what, who, about=about)


# ======================================================================== AC1
class AC1PlainScript(unittest.TestCase):
    def test_ac1_no_model_in_the_dispatcher(self):
        """dispatcher AC1 — a plain script: dispatch.py calls no model API and starts only `company run`"""
        path = os.path.join(kit.KIT, "company", "lib", "dispatch.py")
        self.assertTrue(os.path.isfile(path), "company/lib/dispatch.py is missing")
        src = open(path, encoding="utf-8").read()
        for bad in (r"\banthropic\b", r"\bopenai\b", r"\burllib\b", r"http\.client", r"import requests",
                    r"\bgenai\b"):
            self.assertIsNone(re.search(bad, src), "dispatch.py mentions %s" % bad)

    def test_ac1_lives_in_serve(self):
        """dispatcher AC1 — it lives in `company serve`, beside the watcher, with no new service"""
        src = open(os.path.join(kit.KIT, "company", "lib", "progress_serve.py"), encoding="utf-8").read()
        self.assertTrue("start_dispatcher" in src, "progress_serve.py does not start the dispatcher")
        self.assertNotIn("launchctl", open(os.path.join(kit.KIT, "company", "lib", "dispatch.py")).read())

    def test_ac1_file_mode_has_none(self):
        """dispatcher AC1 — a file-mode product gets no dispatcher, and the console and CLI say so"""
        prod = kit.Product(v2=False, tag="filemode")
        self.addCleanup(prod.close)
        st, obj = prod.api("GET", "/api/dispatch")
        self.assertEqual((st, obj.get("mode")), (200, "file"), obj)
        self.assertIn("needs the recorded state (state: v2)", obj.get("message", ""))
        st, obj = prod.api("PUT", "/api/dispatch", {"mode": "on"})
        self.assertEqual(st, 409, obj)
        r = prod.cli("dispatch", "status")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("needs the recorded state (state: v2)", r.stdout + r.stderr)
        import progress_serve
        self.assertIsNone(progress_serve.start_dispatcher(prod.root, prod.cfg()))
        # nothing was started for it
        self.assertEqual(prod.calls(), [])


# ======================================================================== AC2
class AC2Rules(Base):
    def test_ac2_handoff_starts_its_owner(self):
        """dispatcher AC2 — a hand-off on a role's desk starts that role, once"""
        h = self.handoff("qa", "check: demo merged at abc123")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        st = self.prod.started()
        self.assertEqual(len(st), 1, st)
        self.assertEqual((st[0]["data"]["rule"], st[0]["data"]["role"], st[0]["item"]), ("handoff", "qa", h["id"]))
        self.assertEqual([c["role"] for c in self.prod.calls()], ["qa"])
        self.assertEqual(self.prod.item(h["id"])["status"], "done")
        self.settle(d)
        self.assertEqual(len(self.prod.started()), 1)

    def test_ac2_handoff_to_ceo_is_left(self):
        """dispatcher AC2 — what no rule covers (a hand-off to the CEO) is left as it is"""
        h = self.handoff("ceo", "please look at the logo")
        d = self.dispatcher()
        self.settle(d, 6)
        self.assertEqual(self.prod.started(), [])
        self.assertEqual(self.prod.calls(), [])
        self.assertEqual(self.prod.item(h["id"])["status"], "backlog")

    def test_ac2_approved_spec_starts_the_lead_plan_run(self):
        """dispatcher AC2 — a feature's SPEC approved by the CEO starts the lead's plan run"""
        self.prod.on("lead", 'printf "# PLAN\\n\\n## Run log\\n- 2026-11-19 plan run: done · next: phase 1 · '
                             'status: stop\\n" > "$QA_DATA/work/%s/PLAN.md"' % WORK)
        self.prod.feature("approved")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("approved", "lead")])
        call = self.prod.calls("lead")[0]
        self.assertIn("plan run: company/work/%s" % WORK, call["prompt"])
        self.settle(d)
        self.assertEqual(len(self.prod.started()), 1, "status: stop must start nothing more")

    def test_ac2_approved_with_lead_handoff_open_starts_one_run(self):
        """dispatcher AC2 — an approval that also handed off to the lead starts one lead run, not two"""
        self.prod.feature("spec")
        # the lead's run on that hand-off writes PLAN.md, as a real plan run does (else the approved rule rightly
        # asks for the plan again once the hand-off is closed)
        self.prod.on("lead", 'H=$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)\ncompany handoff take "$H"\n'
                             'printf "# PLAN\\n" > "$QA_DATA/work/%s/PLAN.md"\ncompany handoff done "$H"' % WORK)
        with self.prod.open() as p:
            dec = state_cmds.ask(p, "ceo", "Approve the SPEC of demo?", "pm", about=FID, kind="spec")
        st, obj = self.prod.api("POST", "/api/waiting/%s/approve" % dec["id"])
        self.assertEqual(st, 200, obj)
        d = self.dispatcher()
        self.run_until(d, lambda: self.prod.ended())
        self.settle(d)
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("handoff", "lead")])

    def test_ac2_runlog_next_status_ok_starts_the_lead(self):
        """dispatcher AC2 — PLAN.md Run log `next: <run>` with `status: ok` starts the lead for that run"""
        self.prod.feature("in_progress", plan="# PLAN\n\n## Run log\n- 2026-11-19 plan run: done PLAN.md · next: "
                                              "phase 1 · status: ok\n")
        self.prod.on("lead", 'echo "- 2026-11-19 phase 1 run: done T01 · next: finish · status: stop" >> '
                             '"$QA_DATA/work/%s/PLAN.md"' % WORK)
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("runlog", "lead")])
        self.assertIn("phase 1 run: company/work/%s" % WORK, self.prod.calls("lead")[0]["prompt"])
        self.settle(d)
        self.assertEqual(len(self.prod.started()), 1)

    def test_ac2_runlog_stop_done_or_no_status_start_nothing(self):
        """dispatcher AC2 — Run log `status: stop`, `status: done` or no status starts nothing"""
        self.prod.feature("in_progress", plan="# PLAN\n")
        d = self.dispatcher()
        for last in ("next: phase 2 · status: stop", "next: – · status: done", "next: phase 1"):
            with open(self.prod.plan_path(), "w") as f:
                f.write("# PLAN\n\n## Run log\n- 2026-11-19 plan run: done · %s\n" % last)
            self.settle(d, 3)
            self.assertEqual(self.prod.started(), [], last)

    def test_ac2_ceo_answer_starts_the_asker(self):
        """dispatcher AC2 — the CEO answered a question: the role that asked runs again with the answer"""
        with self.prod.open() as p:
            idea = state_cmds.add_idea(p, "dark mode for the console", "ceo")
            dec = state_cmds.ask(p, "ceo", "Which pages first?", "pm", about=idea["id"])
        self.prod.on("pm", 'company idea add "follow-up from the answer"')
        d = self.dispatcher()
        self.settle(d, 2)
        self.assertEqual(self.prod.started(), [], "an open question starts nothing")
        st, obj = self.prod.api("POST", "/api/waiting/%s/answer" % dec["id"], {"text": "Settings and Command"})
        self.assertEqual(st, 200, obj)
        self.run_until(d, self.ended_with("ok"))
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("answer", "pm")])
        prompt = self.prod.calls("pm")[0]["prompt"]
        self.assertIn(dec["id"], prompt)
        self.assertIn("Settings and Command", prompt)

    def test_ac2_answer_held_while_the_asker_runs_on_the_item(self):
        """dispatcher AC2 — an answer waits while the asking role already has a run going on that item"""
        with self.prod.open() as p:
            idea = state_cmds.add_idea(p, "an export button", "ceo")
            dec = state_cmds.ask(p, "ceo", "CSV or JSON?", "pm", about=idea["id"])
            state_cmds.answer(p, dec["id"], "CSV", "ceo")
        self.prod.fake_open_run("pm", item=idea["id"])
        d = self.dispatcher()
        self.settle(d, 3)
        self.assertEqual(self.prod.started(), [])
        self.assertTrue([h for h in held(self.prod, out=self.last) if h.get("role") == "pm"], self.last)

    def test_ac2_lead_answered_blocked_restarts_the_builder(self):
        """dispatcher AC2 — a BLOCKED task the lead answered starts the builder again, for that task"""
        self.prod.feature("in_progress")
        tf = os.path.join(self.prod.data, "work", WORK, "tasks", "T01.md")
        with open(tf, "w") as f:
            f.write("# T01: make the thing\n\nTier: low\n\nDo it.\n")
        with self.prod.open() as p:
            state_cmds.task_block(p, WORK, "T01", "Which file?", "builder")
            state_cmds.task_answer(p, WORK, "T01", "lib/x.py; the task now says so", "lead")
        self.prod.on("builder", 'company task block T01 "one more thing"')
        d = self.dispatcher()
        self.run_until(d, lambda: self.prod.ended())
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("unblocked", "builder")])
        runs = [r["data"] for r in self.prod.events("run.started")]
        self.assertEqual([(r["role"], r["task"], r["seat"]["tier"]) for r in runs], [("builder", "T01", "low")])
        self.assertIn("lib/x.py", self.prod.calls("builder")[0]["prompt"])

    def test_ac2_plan_cli_lists_without_starting(self):
        """dispatcher AC2 — `company dispatch plan` lists what one tick would start, starting nothing"""
        self.handoff("qa", "check: plan listing")
        with mock.patch.dict(os.environ, {"COMPANY_DISPATCH_SETTLE_S": "0"}):   # else the new hand-off still settles
            r = self.prod.cli("dispatch", "plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"qa")
        self.assertRegex(r.stdout, r"hand-off")
        time.sleep(1)
        self.assertEqual(self.prod.started(), [])
        self.assertEqual(self.prod.calls(), [])
        self.assertEqual(self.prod.events("run.started"), [])


# ======================================================================== AC3
class AC3Brief(Base):
    def test_ac3_brief_template_has_every_field(self):
        """dispatcher AC3 — one kit template for the brief, with who started the run and why"""
        path = os.path.join(kit.KIT, "company", "templates", "DISPATCH.md")
        src = open(path, encoding="utf-8").read()
        for field in ("{role}", "{product}", "{machine}", "{when}", "{dispatch}", "{why}", "{item}", "{work_line}",
                      "{what}", "{ending}"):
            self.assertIn(field, src)
        self.assertIn("No person started this run.", src)
        self.assertIn("Do exactly one run", src)
        self.assertIn("COMPANY.md § Limits", src)

    def test_ac3_dispatched_prompt_and_record(self):
        """dispatcher AC3 — the run gets the brief first and its record names the dispatcher and the trigger"""
        h = self.handoff("qa", "check: brief text")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        ev = self.prod.started()[0]
        prompt = self.prod.calls("qa")[0]["prompt"]
        self.assertIn("# Dispatched run: qa", prompt)
        self.assertIn("Started by: the dispatcher of %s" % self.prod.name, prompt)
        self.assertIn("(dispatch %s)" % ev["id"], prompt)
        self.assertIn("Why: hand-off from lead to qa: check: brief text", prompt)
        self.assertIn("Item: %s" % h["id"], prompt)
        self.assertIn("company handoff take %s" % h["id"], prompt)
        self.assertLess(prompt.index("# Dispatched run"), prompt.index("company handoff take"))
        runs = [r["data"] for r in self.prod.events("run.started")]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["dispatch"]["id"], ev["id"])
        self.assertEqual(runs[0]["dispatch"]["rule"], "handoff")
        self.assertIn("hand-off from lead", runs[0]["dispatch"]["why"])
        self.assertEqual(ev["actor"], "system")


# ======================================================================== AC4
class AC4Limits(Base):
    def assert_held(self, d, pattern, role="qa"):
        self.settle(d, 3)
        self.assertEqual(self.prod.started(), [], "a limit must hold the start")
        hs = [h for h in held(self.prod, out=self.last) if h.get("role") == role]
        self.assertTrue(hs, "no hold for %s: %r" % (role, self.last))
        # the exact hold texts of dispatch.check() (D8)
        self.assertRegex(hs[0]["why"], pattern)
        return hs[0]

    def test_ac4_defaults(self):
        """dispatcher AC4 — defaults: Off, 3 at once, 2 per family, quota 90 %, 40 a day, no never-roles"""
        prod = kit.Product(tag="defaults")
        self.addCleanup(prod.close)
        st, obj = prod.api("GET", "/api/dispatch")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["mode"], "off")
        st, s = prod.api("GET", "/api/settings")
        self.assertEqual(st, 200, s)
        self.assertEqual({k: s["dispatcher"][k] for k in ("max_runs", "max_per_family", "quota_stop", "daily_cap",
                                                          "never")},
                         {"max_runs": 3, "max_per_family": 2, "quota_stop": 90, "daily_cap": 40, "never": []})

    def test_ac4_settings_round_trip_and_ranges(self):
        """dispatcher AC4 — the CEO sets the limits in Settings (company.yml); out-of-range values are refused"""
        body = {"max_runs": 5, "max_per_family": 1, "quota_stop": 80, "daily_cap": 10, "never": ["builder"]}
        st, obj = self.prod.api("PUT", "/api/settings", {"dispatcher": body})
        self.assertEqual(st, 200, obj)
        st, s = self.prod.api("GET", "/api/settings")
        self.assertEqual({k: s["dispatcher"][k] for k in body}, body)
        self.assertEqual({k: self.prod.cfg()["dispatcher"][k] for k in body}, body)
        for bad in ({"max_runs": 0}, {"max_runs": 21}, {"max_per_family": 0}, {"quota_stop": 0},
                    {"quota_stop": 101}, {"daily_cap": -1}, {"daily_cap": 501}, {"never": ["nobody"]},
                    {"max_runs": "three"}):
            st, obj = self.prod.api("PUT", "/api/settings", {"dispatcher": bad})
            self.assertEqual(st, 400, (bad, obj))
        self.assertEqual(self.prod.cfg()["dispatcher"]["max_runs"], 5, "a refused value must not be saved")
        self.assertEqual(self.prod.cfg()["dispatcher"]["mode"], "on", "settings must keep the switch")

    def test_ac4_max_runs_holds(self):
        """dispatcher AC4 — runs at once (all roles): held at the limit"""
        self.prod.set_dispatcher(max_runs=1)
        self.prod.fake_open_run("lead")
        self.handoff("qa", "check: max runs")
        self.assert_held(self.dispatcher(), r"^1 runs at once \(limit 1\)$")

    def test_ac4_per_family_holds(self):
        """dispatcher AC4 — runs at once on one seat family: held at the limit"""
        self.prod.set_dispatcher(max_runs=5, max_per_family=1)
        self.prod.fake_open_run("lead", family="claude")
        self.handoff("qa", "check: per family")
        self.assert_held(self.dispatcher(), r"^1 runs on claude \(limit 1\)$")

    def test_ac4_quota_holds(self):
        """dispatcher AC4 — a family at or above the quota % starts nothing"""
        qdir = os.path.join(hermetic.STATE_DIR, "usage")
        os.makedirs(qdir, exist_ok=True)
        qf = os.path.join(qdir, "status.json")
        # dispatch.default_quotas() reads api.quotas_view: $COMPANY_STATE_DIR/usage/status.json `families`
        with open(qf, "w") as f:
            f.write('{"updated": "2026-11-19T10:00:00Z", "families": {"claude": {"percent": 90}}}')
        self.addCleanup(os.remove, qf)
        self.handoff("qa", "check: quota")
        self.assert_held(self.dispatcher(), r"^claude quota at 90% \(stop at 90%\)$")

    def test_ac4_daily_cap_holds(self):
        """dispatcher AC4 — the daily cap of dispatched runs holds the next start"""
        self.prod.set_dispatcher(daily_cap=1)
        self.handoff("qa", "check: first of the day")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        self.handoff("qa", "check: second of the day")
        self.settle(d, 3)
        self.assertEqual(len(self.prod.started()), 1)
        hs = [h for h in held(self.prod, out=self.last) if h.get("role") == "qa"]
        self.assertTrue(hs, self.last)
        self.assertRegex(hs[0]["why"], r"^1 dispatched runs today \(cap 1\)$")

    def test_ac4_never_role_holds(self):
        """dispatcher AC4 — a role the CEO listed under never is not started"""
        self.prod.set_dispatcher(never=["qa"])
        self.handoff("qa", "check: never")
        self.assert_held(self.dispatcher(), r"^the dispatcher never starts qa$")
        self.assertEqual(self.prod.calls(), [])

    def test_ac4_hold_shows_in_status(self):
        """dispatcher AC4 — a held start shows `held: <why>` with its item instead of starting"""
        self.prod.set_dispatcher(daily_cap=0)
        h = self.handoff("qa", "check: status")
        d = self.dispatcher()
        self.settle(d, 2)
        hs = [x for x in self.prod.status_file().get("held", []) if x.get("item") == h["id"]]
        self.assertEqual(len(hs), 1, self.prod.status_file())
        self.assertEqual(hs[0]["role"], "qa")
        st, obj = self.prod.api("GET", "/api/dispatch")
        self.assertIn(h["id"], str(obj))


# ======================================================================== AC5
class AC5NeverTwice(Base):
    def test_ac5_restart_starts_nothing_again(self):
        """dispatcher AC5 — a trigger starts one run once, also after a restart of the dispatcher"""
        self.handoff("qa", "check: once")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        stop(d)
        self.ds.remove(d)
        d2 = self.dispatcher()
        self.settle(d2, 4)
        self.assertEqual(len(self.prod.started()), 1)
        self.assertEqual(len(self.prod.calls("qa")), 1)

    def test_ac5_two_dispatchers_start_once(self):
        """dispatcher AC5 — two dispatchers on one product (two consoles) start a trigger once"""
        self.prod.on("qa", 'sleep 2; company handoff take "$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)"; '
                           'company handoff done "$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)"')
        self.handoff("qa", "check: two consoles")
        d1, d2 = self.dispatcher(), self.dispatcher()
        wait(self.ended_with("ok"), RUN_WAIT, step=0.3, tick=lambda: (self.tick(d1), self.tick(d2)))
        for _ in range(3):
            self.tick(d1)
            self.tick(d2)
            time.sleep(0.3)
        self.assertEqual(len(self.prod.started()), 1)
        self.assertEqual(len(self.prod.calls("qa")), 1)

    def test_ac5_stuck_run_goes_to_the_ceo_and_is_not_restarted(self):
        """dispatcher AC5 — a run that records nothing is not restarted: the CEO gets `stuck after <role> run`"""
        self.prod.on("qa", "exit 0", n=1)   # the first qa run does nothing at all
        h = self.handoff("qa", "check: stuck")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("stuck"))
        self.settle(d, 4)
        self.assertEqual(len(self.prod.calls("qa")), 1)
        qs = [q for q in self.prod.decisions(to_role="ceo", state="open") if q["question"].startswith("Dispatcher:")]
        self.assertEqual(len(qs), 1, qs)
        self.assertIn("stuck after qa run", qs[0]["question"])
        self.assertEqual(qs[0]["from_role"], "qa")
        # the CEO's answer starts qa again, with the answer in its brief (the `answer` rule)
        st, obj = self.prod.api("POST", "/api/waiting/%s/answer" % qs[0]["id"], {"text": "Take %s and finish it"
                                                                                   % h["id"]})
        self.assertEqual(st, 200, obj)
        self.run_until(d, lambda: len(self.prod.calls("qa")) >= 2)
        self.assertIn("Take %s and finish it" % h["id"], self.prod.calls("qa")[1]["prompt"])
        self.assertEqual(self.prod.started()[-1]["data"]["rule"], "answer")

    def test_ac5_failed_twice_stops_and_asks_the_ceo(self):
        """dispatcher AC5 — a run that fails twice in a row on the same item stops for it and asks the CEO"""
        self.prod.on("qa", "exit 3")
        self.handoff("qa", "check: failing")
        d = self.dispatcher()
        self.run_until(d, lambda: [e for e in self.prod.ended() if e["data"].get("outcome") == "stopped"],
                       timeout=2 * RUN_WAIT)
        self.settle(d, 4)
        self.assertEqual(len(self.prod.calls("qa")), 2, "one try, one retry, no third")
        self.assertEqual(len(self.prod.started()), 2)
        self.assertEqual(sorted(s["data"].get("attempt") for s in self.prod.started()), [1, 2])
        qs = [q for q in self.prod.decisions(to_role="ceo", state="open") if q["question"].startswith("Dispatcher:")]
        self.assertEqual(len(qs), 1, qs)
        self.assertIn("failed twice", qs[0]["question"])


# ======================================================================== AC6
class AC5JobEnd(unittest.TestCase):
    def test_ac5_a_job_that_ended_is_judged_with_its_exit_code(self):
        """dispatcher AC5 — a job that ended with exit 0 is never judged "ended, no exit code" (failed, then started again)"""
        # QA-BUG-01: _job_done reads the exit file, then asks whether the job still runs; a job that ends between the
        # two reads as (ended, None), and judge() records a run that went fine as failed (attempt 2 starts it again)
        import shutil
        import tempfile
        import jobs
        if dispatch is None:
            self.fail("company/lib/dispatch.py is not there yet (the feature has not landed)")
        d = tempfile.mkdtemp(prefix="company-qadisp-jobend-")
        self.addCleanup(shutil.rmtree, d, True)
        bad = []
        for i in range(30):
            log = os.path.join(d, "j%d.log" % i)
            jobs.start("sleep 0.%d" % (1 + i % 5), log=log)
            end = time.time() + 10
            while time.time() < end:
                done, code = dispatch._job_done(log)
                if done:
                    if code != 0:
                        bad.append((i, code))
                    break
        self.assertEqual(bad, [], "jobs that exited 0 judged ended with exit %r" % bad)


class AC6Switch(Base):
    DISPATCHER = None   # Off: the key absent

    def test_ac6_off_by_default_starts_nothing(self):
        """dispatcher AC6 — Off by default: nothing starts by itself"""
        self.assertNotIn("dispatcher", self.prod.cfg())
        self.handoff("qa", "check: off")
        d = self.dispatcher()
        self.settle(d, 3)
        self.assertEqual(self.prod.started(), [])
        self.assertEqual(self.prod.calls(), [])

    def test_ac6_switch_on_pause_off(self):
        """dispatcher AC6 — the CEO's switch: On starts, Pause and Off start nothing new"""
        obj = self.switch("on")
        self.assertEqual(obj["mode"], "on")
        dc = self.prod.cfg()["dispatcher"]
        self.assertEqual(dc["mode"], "on")
        self.assertTrue(dc.get("since"), dc)
        with self.prod.open() as p:
            self.assertEqual(dc.get("machine"), p.machine["id"])
        since = dc["since"]
        self.assertEqual(self.switch("pause")["mode"], "pause")
        time.sleep(0.05)
        self.handoff("qa", "check: paused")
        d = self.dispatcher()
        self.settle(d, 3)
        self.assertEqual(self.prod.started(), [], "Pause starts nothing new")
        self.assertEqual(self.switch("on")["mode"], "on")
        self.assertEqual(self.prod.cfg()["dispatcher"]["since"], since, "Pause → On keeps since (D6)")
        self.run_until(d, self.ended_with("ok"))
        self.assertEqual(self.switch("off")["mode"], "off")
        self.handoff("qa", "check: off again")
        self.settle(d, 3)
        self.assertEqual(len(self.prod.started()), 1, "Off starts nothing")
        st, obj = self.prod.api("PUT", "/api/dispatch", {"mode": "fast"})
        self.assertEqual(st, 400, obj)

    def test_ac6_waiting_before_on_is_not_started(self):
        """dispatcher AC6 — what already waited when the CEO turned it on is counted, not started (D6)"""
        self.handoff("qa", "check: from before")
        time.sleep(0.05)
        self.switch("on")
        d = self.dispatcher()
        self.settle(d, 3)
        self.assertEqual(self.prod.started(), [])
        self.assertEqual(self.prod.status_file().get("before"), 1, self.prod.status_file())

    def test_ac6_runs_show_who_started_them(self):
        """dispatcher AC6 — a dispatched run's card and trail say it was started by the dispatcher and why"""
        self.switch("on")
        time.sleep(0.05)
        self.prod.on("qa", "sleep 30")
        self.handoff("qa", "check: card")
        d = self.dispatcher()
        self.run_until(d, lambda: self.prod.events("run.started"))
        run = self.prod.events("run.started")[0]["data"]
        st, desks = self.prod.api("GET", "/api/desks")
        self.assertEqual(st, 200, desks)
        rows = list(_dicts_with(desks, "run", run["run"]))
        self.assertTrue(rows, "the run is not on the desks")
        self.assertTrue(any((r.get("dispatch") or {}).get("rule") == "handoff" for r in rows), rows)
        st, trail = self.prod.api("GET", "/api/trail/%s" % run["run"])
        self.assertEqual(st, 200, trail)
        self.assertEqual((trail.get("dispatch") or {}).get("rule"), "handoff", trail)
        self.assertIn("hand-off from lead", trail["dispatch"]["why"])
        self.prod.kill_stub_runs()

    def test_ac6_status_view(self):
        """dispatcher AC6 — the console's status: mode, limits, running, held, alive"""
        self.switch("on")
        d = self.dispatcher()
        self.tick(d)
        st, obj = self.prod.api("GET", "/api/dispatch")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["mode"], "on")
        for k in ("max_runs", "max_per_family", "quota_stop", "daily_cap", "never"):
            self.assertIn(k, str(obj))
        self.assertTrue(obj.get("alive"), obj)

    def test_ac6_strings_in_both_languages(self):
        """dispatcher AC6 — the switch, states, holds and `started:` exist in English and Arabic"""
        keys = ["dispatch.title", "dispatch.mode.off", "dispatch.mode.on", "dispatch.mode.pause",
                "dispatch.state.off", "dispatch.state.on", "dispatch.state.pause", "dispatch.state.file",
                "dispatch.held", "dispatch.before", "floor.card.dispatched"] + \
               ["dispatch.rule." + r for r in ("handoff", "approved", "runlog", "answer", "unblocked")]
        en, ar = i18n("en"), i18n("ar")
        for k in keys:
            self.assertTrue(en.get(k), "en " + k)
            self.assertTrue(ar.get(k), "ar " + k)
            self.assertNotEqual(en[k], ar[k], k)
        self.assertEqual(en["dispatch.title"], "Dispatcher")
        self.assertIn("{why}", en["floor.card.dispatched"])


# ======================================================================== AC7
class AC7KeepAlive(Base):
    def test_ac7_busy_keeps_the_console_up(self):
        """dispatcher AC7 — while a run it started is open, each tick keeps the console from its idle stop"""
        busy = []
        self.prod.on("qa", "sleep 30")
        self.handoff("qa", "check: keep alive")
        d = self.dispatcher(on_busy=lambda *a: busy.append(time.time()))
        self.run_until(d, lambda: self.prod.events("run.started"))
        n = len(busy)
        self.tick(d)
        self.assertGreater(len(busy), n, "on_busy not called while a run is open")
        self.prod.kill_stub_runs()

    def test_ac7_serve_restarts_keep_it(self):
        """dispatcher AC7 — `company open` and `company update` restart `serve`, which starts the dispatcher"""
        import progress_serve
        src = open(progress_serve.__file__, encoding="utf-8").read()
        self.assertTrue(re.search(r"start_dispatcher\(", src), "serve() does not call start_dispatcher")
        d = progress_serve.start_dispatcher(self.prod.root, self.prod.cfg())
        self.assertIsNotNone(d, "a v2 product's serve starts the dispatcher")
        stop(d)


# ======================================================================== AC8
class AC8NoOrchestrator(Base):
    def test_ac8_kit_texts(self):
        """dispatcher AC8 — COMPANY.md, the lead and the orchestrator's texts say what the dispatcher does"""
        read = lambda *p: open(os.path.join(kit.KIT, "company", *p), encoding="utf-8").read()  # noqa: E731
        company = read("COMPANY.md")
        self.assertIn("The dispatcher", company)
        self.assertIn("Always needs the CEO", company)
        for gate in ("**Shipping:**", "**Public:**", "**Money and accounts:**", "**Irreversible data:**"):
            self.assertIn(gate, company, "§ Limits must be unchanged")
        self.assertIn("status: ok|stop|done", read("roles", "lead.md"))
        self.assertIn("do not also start those runs by hand", read("templates", "AGENTS-company.md"))
        self.assertIn("status: ok|stop|done", read("templates", "PLAN.md"))

    def test_ac8_chain_without_a_session(self):
        """dispatcher AC8 — approval → lead plan → lead phase → qa → bug hand-off → lead, all dispatched"""
        plan = "$QA_DATA/work/%s/PLAN.md" % WORK
        self.prod.on("lead", 'printf "# PLAN\\n\\n## Run log\\n- 2026-11-19 plan run: done · next: phase 1 · '
                             'status: ok\\n" > "%s"' % plan, n=1)
        self.prod.on("lead", 'echo "- 2026-11-19 phase 1 run: done · next: check · status: stop" >> "%s"\n'
                             'company handoff qa "check: %s merged at abc123" --item %s' % (plan, WORK, FID), n=2)
        self.prod.on("qa", 'H=$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)\ncompany handoff take "$H"\n'
                           'company handoff lead "QA-BUG-01: the export is empty" --item %s\n'
                           'company handoff done "$H"' % FID)
        self.prod.on("lead", 'H=$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)\ncompany handoff take "$H"\n'
                             'echo "- 2026-11-19 bug run: done QA-BUG-01 · next: – · status: done" >> "%s"\n'
                             'company handoff done "$H"' % plan, n=3)
        self.prod.feature("approved")
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok", 4), timeout=4 * RUN_WAIT)
        self.settle(d, 4)
        got = [(s["data"]["rule"], s["data"]["role"]) for s in self.prod.started()]
        self.assertEqual(got, [("approved", "lead"), ("runlog", "lead"), ("handoff", "qa"), ("handoff", "lead")])
        self.assertEqual([c["role"] for c in self.prod.calls()], ["lead", "lead", "qa", "lead"])
        self.assertTrue(all(e["data"].get("outcome") == "ok" for e in self.prod.ended()), self.prod.ended())


# ---------- helpers ----------
def _dicts_with(obj, key, value):
    if isinstance(obj, dict):
        if obj.get(key) == value or obj.get("id") == value:
            yield obj
        for v in obj.values():
            yield from _dicts_with(v, key, value)
    elif isinstance(obj, list):
        for v in obj:
            yield from _dicts_with(v, key, value)


def i18n(lang):
    """ui/i18n/<lang>.json flattened to dotted keys (works for flat or nested files)."""
    import json
    with open(os.path.join(kit.KIT, "ui", "i18n", lang + ".json"), encoding="utf-8") as f:
        raw = json.load(f)
    out = {}

    def walk(o, pre):
        for k, v in o.items():
            q = pre + "." + k if pre else k
            if isinstance(v, dict):
                walk(v, q)
            else:
                out[q] = v
    walk(raw, "")
    return out


if __name__ == "__main__":
    unittest.main()
