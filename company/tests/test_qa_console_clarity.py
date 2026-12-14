"""qa acceptance tests for work folder 2026-12-01-company-console-clarity: a console a non-technical owner can live in
(REQUEST.md must-haves 1-8 and the hard rule "nothing fixed about AI tools, families or models"; PLAN.md § Design
A-J and § Verification). There is no SPEC.md: the CEO approved REQUEST.md itself, so its must-haves are the
criteria: AC0 = the hard rule, AC<n> = must-have <n> (QA-PLAN.md maps each test to one).

Throwaway HOME / state dir / products only (qa_clarity_kit.Box); scripted fake AI CLIs on PATH, never a model;
consoles on free ports (never :8795). The browser part (the console screens: AC2 pill and move line, AC4 chips and
Accept all, AC5/AC6 Work view, AC7 the drawing, AC8 banner; en/ar, light/dark, 1440/900, a 1920x1080 full view) is
test_qa_console_clarity_console.py.
Prepared before the build (prepare run 2026-12-01): expected to fail until the tasks land; whatever only the build
decides was marked for the hand-off and filled from the build (check run, 2026-12-01).
One file: cd company/tests && python3 -m unittest test_qa_console_clarity
Titles: `console-clarity AC<n> — <criterion in a few words>` (each test's first docstring line).
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import datetime
import json
import os
import re
import subprocess
import sys
import unittest

import yaml

import qa_clarity_kit as q
import qa_windows_kit as k

KIT = q.KIT


def models_yml():
    with open(os.path.join(KIT, "rules", "models.yml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def seat_ids(family, tool_key):
    """Every seat and variant id of `family` in the kit's models.yml, as the tool `tool_key` (e.g. agy_cli) names it."""
    out = []
    for seat in (models_yml()["families"].get(family) or {}).values():
        for spec in [seat] + list((seat.get("variants") or {}).values()):
            cid = (spec.get("ids") or {}).get(tool_key)
            if cid and cid not in out:
                out.append(cid)
    return out


def settle_all(c):
    """Answer every onboarding decision a new v2 company starts with, so only the test's decisions wait."""
    st, w = c.api("GET", "waiting")
    assert st == 200, w
    for x in w:
        st, b = c.api("POST", "waiting/%s/answer" % x["id"], {"text": "ok"})
        assert st == 200, b


class Base(unittest.TestCase):
    PROVIDERS = ("claude",)

    def setUp(self):
        self.box = q.Box()
        self.addCleanup(self.box.close)
        self.p = self.box.product(providers=self.PROVIDERS)

    def co(self, *args, **kw):
        return self.box.co(list(args), self.p, **kw)

    def console(self):
        return self.box.console(self.p)


# ================================================================================ AC1: Providers page, honest status
class AC1DownRows(Base):
    PROVIDERS = ("claude", "opencode")

    def test_ac1_down_rows_reason_and_since(self):
        """console-clarity AC1 — every model, family and tool marked down shows why and since when (GET providers downs), an old quota down flagged as such"""
        self.box.set_downs({
            "down": {"glm": {"since": "2026-11-23 09:10", "reason": "auto-quota: 93% of the weekly budget used"}},
            "down_models": {"claude-sonnet-5-5": {"since": "2026-12-01 07:00", "reason": "model not answering"}},
            "down_providers": {"opencode": {"since": "2026-11-30 12:00", "reason": "CLI broken"}}})
        c = self.console()
        st, d = c.api("GET", "providers")
        self.assertEqual(st, 200, d)
        rows = {(x["name"], x["kind"]): x for x in d["downs"]}
        self.assertEqual(set(rows), {("glm", "family"), ("claude-sonnet-5-5", "model"), ("opencode", "provider")})
        self.assertEqual(rows[("claude-sonnet-5-5", "model")]["since"], "2026-12-01 07:00")
        self.assertEqual(rows[("claude-sonnet-5-5", "model")]["reason"], "model not answering")
        self.assertTrue(rows[("glm", "family")]["auto"])
        self.assertFalse(rows[("opencode", "provider")]["auto"])
        # oldest first
        self.assertEqual([x["name"] for x in d["downs"]], ["glm", "opencode", "claude-sonnet-5-5"])

    def test_ac1_check_again_pass_makes_it_available_no_command(self):
        """console-clarity AC1 — Check again on a down model whose tool answers OK: the entry is gone and seats use it again, no command"""
        self.box.set_downs({"down_models": {"claude-sonnet-5-5": {"since": "2026-12-01 07:00", "reason": "x"}}})
        self.assertNotIn("claude-sonnet-5-5", self.box.seat(self.p, "builder", "mid"))
        c = self.console()
        st, r = c.api("POST", "downs/check", {"name": "claude-sonnet-5-5", "kind": "model"})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["ok"], r)
        self.assertNotIn("claude-sonnet-5-5", self.box.downs().get("down_models") or {})
        st, d = c.api("GET", "providers")
        self.assertEqual(d["downs"], [])
        self.assertIn("claude-sonnet-5-5", self.box.seat(self.p, "builder", "mid"))
        # the test prompt ran once on that model, in an empty temp folder outside the product
        recs = [x for x in self.box.records("claude") if "claude-sonnet-5-5" in x["model"]]
        self.assertEqual(len(recs), 1, recs)
        self.assertFalse(os.path.realpath(recs[0]["cwd"]).startswith(os.path.realpath(self.p)), recs[0]["cwd"])
        self.assertNotIn(q.SLUG_PRODUCT, recs[0]["prompt"])

    def test_ac1_check_again_fail_keeps_it_down_with_the_tools_line(self):
        """console-clarity AC1 — Check again that fails keeps the model down, with its reason and the tool's own last line and the time checked"""
        self.box.set_downs({"down_models": {"claude-sonnet-5-5": {"since": "2026-12-01 07:00", "reason": "x"}}})
        self.box.answer("claude", "error: model claude-sonnet-5-5 is not recognized", rc=1, model="claude-sonnet")
        c = self.console()
        st, r = c.api("POST", "downs/check", {"name": "claude-sonnet-5-5", "kind": "model"})
        self.assertEqual(st, 200, r)
        self.assertFalse(r["ok"], r)
        e = self.box.downs()["down_models"]["claude-sonnet-5-5"]
        self.assertEqual(e["reason"], "x")
        self.assertIn("not recognized", e["check_detail"])
        self.assertTrue(e.get("checked"))
        st, d = c.api("GET", "providers")
        self.assertIn("not recognized", d["downs"][0]["check_detail"])
        st, r = c.api("POST", "downs/check", {"name": "never-down", "kind": "model"})
        self.assertEqual(st, 404, r)

    def test_ac1_check_again_from_the_cli(self):
        """console-clarity AC1 — `company check <model> --model` (same check from the CLI): exit 1 still down, exit 0 available again"""
        self.box.set_downs({"down_models": {"claude-sonnet-5-5": {"since": "2026-12-01 07:00", "reason": "x"}}})
        self.box.answer("claude", "error: model claude-sonnet-5-5 is not recognized", rc=1, model="claude-sonnet")
        r = self.co("check", "claude-sonnet-5-5", "--model")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("still down", r.stdout)
        self.box.fake["claude"]["answers"] = []
        self.box.save_fake()
        r = self.co("check", "claude-sonnet-5-5", "--model")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("available again", r.stdout)
        self.assertNotIn("claude-sonnet-5-5", self.box.downs().get("down_models") or {})


class AC1FindModels(Base):
    PROVIDERS = ("claude", "agy", "opencode")

    def setUp(self):
        super().setUp()
        # the base Gemini seats (Gemini 4 Neon since 2026-12-03) play "the models agy dropped"
        self.flash = [x for x in seat_ids("gemini", "agy_cli") if x.startswith("gemini-4-neon-") and not x.endswith("xhigh")]
        self.assertTrue(self.flash, "the kit's models.yml no longer has gemini-4-neon seats: update this test")
        before = seat_ids("gemini", "agy_cli")
        self.box.tool("agy", models="\n".join("%s\t%s" % (m, m.upper()) for m in before))
        self.box.tool("opencode", models="zai-coding-plan/glm-5.3\nzai-coding-plan/glm-5.3-flash\n"
                                         "openrouter/qa-unsigned-model\nopencode/qa-free-model",
                      auth="Credentials ~/.local/share/opencode/auth.json\n|\n* Z.AI Coding Plan api\n|\n1 credentials")

    def test_ac1_find_models_new_gone_and_seats_to_look_at(self):
        """console-clarity AC1 — Find models asks every tool now: glm-5.4 under New, the base gemini ids under Gone, Seats to look at lists every seat and backup on them, nothing changed"""
        c = self.console()
        st, r1 = c.api("POST", "models/find")
        self.assertEqual(st, 200, r1)
        seats_before = {role: self.box.seat(self.p, role) for role in ("pm", "lead", "reviewer", "qa", "devops")}
        # today: agy drops the flash models, opencode offers glm-5.4
        self.box.tool("agy", models="\n".join("%s\t%s" % (m, m.upper()) for m in seat_ids("gemini", "agy_cli")
                                              if m not in self.flash))
        self.box.tool("opencode", models=self.box.fake["opencode"]["models"] + "\nzai-coding-plan/glm-5.4")
        st, r = c.api("POST", "models/find")
        self.assertEqual(st, 200, r)
        tools = r["tools"]
        self.assertTrue(tools["agy"]["listed"] and tools["opencode"]["listed"], tools)
        self.assertTrue(any(x.endswith("glm-5.4") for x in tools["opencode"]["new"]), tools["opencode"])
        self.assertTrue(set(self.flash) <= set(tools["agy"]["gone"]), tools["agy"])
        self.assertEqual(tools["agy"]["new"], [])
        # claude has no list command: shown as kit hints, not an error
        self.assertFalse(tools["claude"]["listed"], tools["claude"])
        affected = r["affected"]
        self.assertTrue(set(self.flash) <= {a["model"] for a in affected}, affected)
        self.assertTrue(all(a["model"] in tools[a["tool"]]["gone"] for a in affected), affected)
        for a in affected:
            self.assertEqual(a["family"], "gemini", a)
            self.assertTrue(a["choices"], a)
            self.assertFalse(set(a["choices"]) & set(self.flash), a)
        users = {(x["role"], x["as"]) for a in affected for x in a.get("roles") or []}
        for role, seat in seats_before.items():
            if any(f in seat for f in self.flash):
                self.assertIn((role, "primary"), users, (role, seat))
        # a model of a group nobody signed in to is never offered
        st, cat = c.api("GET", "models")
        ids = [m["id"] for m in cat["catalog"]["tools"]["opencode"]["models"]]
        self.assertFalse([i for i in ids if "qa-unsigned-model" in i or "qa-free-model" in i], ids)
        # nothing changed by itself
        self.assertFalse(os.path.exists(os.path.join(self.box.state, "seats.yml")))
        self.assertEqual({role: self.box.seat(self.p, role) for role in seats_before}, seats_before)

    def test_ac1_use_this_changes_only_that_seat(self):
        """console-clarity AC1 — Use this writes the owner's choice for that seat on this machine; an id no tool lists is refused"""
        c = self.console()
        self.box.tool("agy", models="\n".join("%s\tx" % m for m in seat_ids("gemini", "agy_cli") if m not in self.flash))
        st, r = c.api("POST", "models/find")
        self.assertEqual(st, 200, r)
        pick = next(m for m in seat_ids("gemini", "agy_cli") if m.endswith("-high") and m not in self.flash)
        st, b = c.api("POST", "seats/model", {"family": "gemini", "seat": "planning", "model": "gemini-4-qa-invented"})
        self.assertEqual(st, 400, b)
        self.assertFalse(os.path.exists(os.path.join(self.box.state, "seats.yml")))
        lead = self.box.seat(self.p, "lead")
        st, b = c.api("POST", "seats/model", {"family": "gemini", "seat": "planning", "model": pick})
        self.assertEqual(st, 200, b)
        self.assertTrue(os.path.exists(os.path.join(self.box.state, "seats.yml")))
        self.assertIn(pick, ok_out(self.co("seat", "reviewer", "--family", "gemini")))
        self.assertEqual(self.box.seat(self.p, "lead"), lead)      # other seats untouched


def ok_out(r):
    return q.ok(r).stdout


# ============================================================================ AC2: quota is a warning, not a basis
def _apply_switches(box, pct):
    """usage.apply_switches with claude at `pct` and its reset 3 days away, in a child with the box's state dir."""
    code = ("import sys, json; sys.path.insert(0, %r)\nimport usage\nfrom datetime import datetime, timedelta, timezone\n"
            "now = datetime.now(timezone.utc)\nq = {'claude': {'plan': 'Team', 'budget': 100, 'switch_at': 0.9, "
            "'min_hours_left': 24}}\n"
            "st = {'claude': {'plan': 'Team', 'used': %f, 'budget': 100, 'pct': %f, 'start': now - timedelta(days=4), "
            "'reset': now + timedelta(days=3), 'models': [], 'hours_left': 72.0}}\n"
            "ev = usage.apply_switches(st, q, {}, [], now)\nprint(json.dumps([list(e) for e in ev]))\n"
            % (k.LIB, pct * 100, pct))
    r = subprocess.run([sys.executable, "-c", code], env=box.e, capture_output=True, text=True, timeout=120,
                       cwd=box.root)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout.strip().splitlines()[-1])


class AC2Quota(Base):
    def status(self, updated, **pcts):
        q.write(os.path.join(self.box.state, "usage", "status.json"),
                json.dumps({"updated": updated, "families": {f: {"percent": v, "plan": "x"} for f, v in pcts.items()}}))

    def test_ac2_quota_never_marks_anything_down(self):
        """console-clarity AC2 — an estimate at 95% with the reset 3 days away marks nothing down (seats never depend on quota estimates)"""
        ev = _apply_switches(self.box, 0.95)
        self.assertEqual([e for e in ev if e[0] == "down"], [], ev)
        self.assertEqual(self.box.downs(), {})

    def test_ac2_old_auto_quota_downs_are_lifted(self):
        """console-clarity AC2 — an old auto-quota down past its reset is lifted"""
        self.box.set_downs({"down": {"claude": {"since": "2026-11-17 08:00",
                                                "reason": "auto-quota: 91% of the weekly budget used"}}})
        q.write(os.path.join(self.box.state, "usage", "state.json"),
                json.dumps({"auto_down": {"claude": "2026-11-18T08:00:00+00:00"}}))
        code = ("import sys, json; sys.path.insert(0, %r)\nimport usage\nfrom datetime import datetime, timezone\n"
                "st = json.load(open(%r))\nev = usage.apply_switches({}, {'claude': {}}, st, [], "
                "datetime.now(timezone.utc))\nprint(json.dumps([list(e) for e in ev]))\n"
                % (k.LIB, os.path.join(self.box.state, "usage", "state.json")))
        r = subprocess.run([sys.executable, "-c", code], env=self.box.e, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn("up", [e[0] for e in json.loads(r.stdout.strip().splitlines()[-1])])
        self.assertNotIn("claude", self.box.downs().get("down") or {})

    def test_ac2_pill_names_the_family_and_when_measured_old_is_not_an_alert(self):
        """console-clarity AC2 — the quota pill data names the family and when it was measured; a 2-day-old reading is stale (not an alert), a fresh one is not; under 80% no pill"""
        now = datetime.datetime.now(datetime.timezone.utc)
        c = self.console()
        self.status((now - datetime.timedelta(days=2)).isoformat(), claude=96, glm=40)
        st, d = c.api("GET", "overview")
        self.assertEqual(st, 200, d)
        self.assertNotIn("quota_alert", d["quick"])
        self.assertEqual([(x["family"], x["percent"], x["stale"]) for x in d["quick"]["quota"]], [("claude", 96, True)])
        self.assertTrue(d["quick"]["quota"][0]["measured"])
        self.status((now - datetime.timedelta(hours=1)).isoformat(), claude=96)
        st, d = c.api("GET", "overview")
        self.assertEqual([(x["family"], x["stale"]) for x in d["quick"]["quota"]], [("claude", False)])
        self.status((now - datetime.timedelta(hours=1)).isoformat(), claude=50)
        st, d = c.api("GET", "overview")
        self.assertEqual(d["quick"]["quota"], [])
        # a family marked down no longer makes a quota alert (downs show on Providers)
        self.box.set_downs({"down": {"claude": {"since": "2026-11-17 08:00", "reason": "by hand"}}})
        st, d = c.api("GET", "overview")
        self.assertEqual(d["quick"]["quota"], [])


class AC2LimitMove(Base):
    PROVIDERS = ("claude", "opencode")
    LIMIT = "You've hit your usage limit · resets 7pm (Asia/Riyadh)"

    def run_lead(self):
        return self.co("run", "lead", "--task", "qa: say done", timeout=300)

    def test_ac2_real_limit_moves_the_role_to_its_backup_and_says_so(self):
        """console-clarity AC2 — a tool that says its limit is reached: the role runs on its backup, that model is marked down with the tool's line, and one move with the real names from the seats is recorded"""
        primary = self.box.seat(self.p, "lead")
        self.assertIn("claude-opus-5-5", primary)
        backup = ok_out(self.co("seat", "lead", "--backup")).strip()
        self.box.answer("claude", self.LIMIT, rc=1, model="claude-opus")
        r = self.run_lead()
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertTrue(self.box.records("opencode"), "the backup did not run")
        e = (self.box.downs().get("down_models") or {}).get("claude-opus-5-5")
        self.assertTrue(e, self.box.downs())
        self.assertTrue(e["reason"].startswith("limit: You've hit your usage limit"), e)
        c = self.console()
        st, m = c.api("GET", "moves")
        self.assertEqual(st, 200, m)
        self.assertEqual(len(m["moves"]), 1, m)
        mv = m["moves"][0]
        self.assertEqual(mv["role"], "lead")
        self.assertEqual((mv["from"]["model_id"], mv["from"]["provider"]), ("claude-opus-5-5", "claude"))
        self.assertEqual(mv["to"]["provider"], "opencode")
        self.assertIn(mv["to"]["model_id"], backup)
        self.assertIn("usage limit", mv["said"])
        # Switch back: the tool answers again → the model is up and the line goes
        self.box.fake["claude"]["answers"] = []
        self.box.save_fake()
        st, b = c.api("POST", "moves/%s/back" % mv["id"])
        self.assertEqual(st, 200, b)
        self.assertTrue(b["ok"], b)
        self.assertNotIn("claude-opus-5-5", self.box.downs().get("down_models") or {})
        st, m = c.api("GET", "moves")
        self.assertEqual(m["moves"], [])
        self.assertIn("claude-opus-5-5", self.box.seat(self.p, "lead"))

    def test_ac2_overload_is_not_a_limit(self):
        """console-clarity AC2 — an overload (529) still re-runs on the backup but marks nothing down and records no move"""
        self.box.answer("claude", "API Error: 529 overloaded", rc=1, model="claude-opus")
        r = self.run_lead()
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertEqual(self.box.downs().get("down_models") or {}, {})
        c = self.console()
        st, m = c.api("GET", "moves")
        self.assertEqual(m["moves"], [])

    def test_ac2_move_line_can_be_hidden(self):
        """console-clarity AC2 — the move line's × hides it"""
        self.box.answer("claude", self.LIMIT, rc=1, model="claude-opus")
        self.assertEqual(self.run_lead().returncode, 0)
        c = self.console()
        st, m = c.api("GET", "moves")
        st, b = c.api("POST", "moves/%s/dismiss" % m["moves"][0]["id"])
        self.assertEqual(st, 200, b)
        st, m = c.api("GET", "moves")
        self.assertEqual(m["moves"], [])


# ===================================================================================== AC3: Suggest seats with AI
RESEARCH = r"Search the web for current"   # only templates/SEAT-RESEARCH.md's prompt has it (T09)
WRITER = r"Write the\s+final suggestion"   # only templates/SEAT-WRITE.md's prompt has it (T09)


def fenced(obj):
    return "Here is what I found.\n```json\n" + json.dumps(obj) + "\n```\n"


def research(overall, src="https://example.invalid/compare"):
    return fenced({"overall": overall, "planning": overall, "coding": overall[::-1], "reviewing": overall,
                   "notes": {m: "qa note" for m in overall},
                   "sources": [{"title": "qa comparison", "url": src, "date": "2026-11-30"}]})


SRC = {"title": "qa comparison", "url": "https://example.invalid/compare", "date": "2026-11-30"}


def writer_one(fam="claude"):
    """A writer answer for a machine with one family: every role on it, no backup."""
    m = {"high": "claude-opus-5-5", "mid": "claude-sonnet-5-5"}
    roles = {r: {"family": fam, "model": m["mid" if r in ("builder", "devops") else "high"], "backup_family": None,
                 "backup_model": None, "why": "the only family here (qa)", "sources": [SRC]}
             for r in ("pm", "lead", "builder", "reviewer", "qa", "devops")}
    return fenced({"lead_family": fam, "roles": roles,
                   "seats": {fam: {"planning": "claude-opus-5-5", "mid": "claude-sonnet-5-5", "low": "claude-haiku-5-5"}},
                   "order": {"planning": [fam], "implementation": [fam]}})


def writer(lead_family="claude", reviewer_family="glm"):
    fam_model = {"claude": "claude-opus-5-5", "glm": "glm-5.3"}
    other = "glm" if lead_family == "claude" else "claude"
    roles = {}
    for role in ("pm", "lead", "qa"):
        roles[role] = {"family": lead_family, "model": fam_model[lead_family], "backup_family": other,
                       "backup_model": fam_model[other], "why": "plans best (qa)", "sources": [SRC]}
    roles["reviewer"] = {"family": reviewer_family, "model": fam_model[reviewer_family], "backup_family": other,
                         "backup_model": fam_model[other], "why": "another family (qa)", "sources": []}
    for role in ("builder", "devops"):
        roles[role] = {"family": "glm", "model": "glm-5.3", "backup_family": "claude",
                       "backup_model": "claude-sonnet-5-5", "why": "fast coder (qa)", "sources": []}
    return fenced({"lead_family": lead_family, "roles": roles,
                   "seats": {"claude": {"planning": "claude-opus-5-5", "mid": "claude-sonnet-5-5",
                                        "low": "claude-haiku-5-5"},
                             "glm": {"planning": "glm-5.3", "mid": "glm-5.3", "low": "glm-5.3-flash"}},
                   "order": {"planning": [lead_family, other], "implementation": ["glm", "claude"]}})


def view(res):
    """The research as the Seats page table reads it: researchers (one per family), the writer, the role rows."""
    d = dict(res)
    d["researchers"] = [dict(v, family=f) for f, v in sorted((res.get("families") or {}).items())]
    d["roles_rows"] = ((res.get("proposal") or {}).get("roles")) or {}
    return d


def only_tools(box, keep):
    """This machine has only `keep` installed: the other fake AI CLIs leave PATH (research asks every family the
    machine has, not only the product's providers)."""
    for t in q.TOOLS:
        if t not in keep:
            os.remove(os.path.join(box.bin, t))


class AC3SuggestSeats(Base):
    PROVIDERS = ("claude", "opencode")

    def setUp(self):
        super().setUp()
        only_tools(self.box, self.PROVIDERS)
        self.box.tool("opencode", models="zai-coding-plan/glm-5.3\nzai-coding-plan/glm-5.3-flash")
        # both researchers rank glm-5.3 first: glm-5.3 wins the Borda count and writes, though the lead is claude
        self.box.answer("claude", research(["glm-5.3", "claude-opus-5-5"]), prompt=RESEARCH)
        self.box.answer("opencode", research(["glm-5.3", "claude-opus-5-5"]), prompt=RESEARCH)

    def research(self, rc=0):
        # `company seats research` runs the whole job in the foreground and stores it (exit 1 when it failed);
        # GET seats/research = the latest
        r = self.co("seats", "research", timeout=600)
        self.assertEqual(r.returncode, rc, r.stdout[-1500:] + r.stderr[-1500:])
        c = self.console()
        st, d = c.api("GET", "seats/research")
        self.assertEqual(st, 200, d)
        return c, view(d["research"])

    def test_ac3_every_family_researches_the_best_ranked_writes(self):
        """console-clarity AC3 — one model of each family researches; the model the findings rank best writes the suggestion; the table names the researchers and the writer"""
        self.box.answer("opencode", writer(), prompt=WRITER)
        self.box.answer("claude", writer(), prompt=WRITER)
        c, d = self.research()
        self.assertEqual(d["status"], "done", d.get("problems"))
        fams = sorted(x["family"] for x in d["researchers"])
        self.assertEqual(fams, ["claude", "glm"], d["researchers"])
        self.assertEqual(d["writer"]["model"], "glm-5.3", d["writer"])
        wrote = [x for x in self.box.records() if re.search(WRITER, x["prompt"])]
        self.assertEqual([x["tool"] for x in wrote], ["opencode"], [x["tool"] for x in wrote])
        searched = [x for x in self.box.records() if re.search(RESEARCH, x["prompt"]) and x not in wrote]
        self.assertEqual(sorted(x["tool"] for x in searched), ["claude", "opencode"])
        # names only leave the machine: no product name, no path
        for x in searched + wrote:
            self.assertNotIn(q.SLUG_PRODUCT, x["prompt"])
            self.assertNotIn(self.p, x["prompt"])
            self.assertFalse(os.path.realpath(x["cwd"]).startswith(os.path.realpath(self.p)))
        rows = d["roles_rows"]   # proposal.roles: {role: row}
        self.assertEqual(rows["reviewer"]["family"], "glm")
        for role in ("lead", "reviewer", "builder"):
            self.assertTrue(rows[role]["why"] and rows[role]["model"] and rows[role]["backup_model"], rows[role])
        self.assertTrue(any(r.get("sources") for r in rows.values()), rows)
        # nothing applied until Apply
        self.assertFalse(os.path.exists(os.path.join(self.box.state, "seats.yml")))

    def test_ac3_apply_writes_the_machine_seats_and_the_product(self):
        """console-clarity AC3 — Apply writes the machine's seats and the product's company.yml; the seats then resolve to the suggestion"""
        self.box.answer("opencode", writer(lead_family="glm", reviewer_family="claude"), prompt=WRITER)
        c, d = self.research()
        self.assertEqual(d["status"], "done", d.get("problems"))
        st, b = c.api("POST", "seats/research/apply", {"id": d.get("id")})
        self.assertEqual(st, 200, b)
        self.assertTrue(os.path.exists(os.path.join(self.box.state, "seats.yml")))
        with open(os.path.join(self.p, "company", "company.yml"), encoding="utf-8") as f:
            self.assertEqual(yaml.safe_load(f)["lead_family"], "glm")
        self.assertIn("glm-5.3", self.box.seat(self.p, "lead"))
        self.assertIn("claude", self.box.seat(self.p, "reviewer"))

    def test_ac3_reviewer_on_the_leads_family_is_refused(self):
        """console-clarity AC3 — a written suggestion that puts the reviewer on the lead's family fails the check and nothing is applied"""
        self.box.answer("opencode", writer(lead_family="claude", reviewer_family="claude"), prompt=WRITER)
        c, d = self.research(rc=1)
        # a failed check: status failed with the problems listed (seatsearch.proposal_problems)
        self.assertEqual(d["status"], "failed", d)
        self.assertTrue(d["problems"], d)
        st, b = c.api("POST", "seats/research/apply", {"id": d.get("id")})
        self.assertNotEqual(st, 200, b)
        self.assertFalse(os.path.exists(os.path.join(self.box.state, "seats.yml")))


class AC3OneFamily(Base):
    PROVIDERS = ("claude",)

    def test_ac3_one_family_researches_and_writes(self):
        """console-clarity AC3 — with one family, that family both researches and writes; the lead's tool is not required"""
        only_tools(self.box, self.PROVIDERS)
        self.box.answer("claude", writer_one(), prompt=WRITER)
        self.box.answer("claude", research(["claude-opus-5-5", "claude-sonnet-5-5"]), prompt=RESEARCH)
        r = self.co("seats", "research", timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        c = self.console()
        st, d = c.api("GET", "seats/research")
        d = view(d["research"])
        self.assertEqual([x["family"] for x in d["researchers"]], ["claude"])
        self.assertEqual(d["writer"]["model"], "claude-opus-5-5")


# ================================================================== AC0: the hard rule (nothing fixed about AI names)
def kit_names():
    """Every tool, family and model name the kit itself knows (from its own files, so the check needs no list)."""
    names = set()
    for n in os.listdir(os.path.join(KIT, "providers")):
        if n.endswith(".yml"):
            with open(os.path.join(KIT, "providers", n), encoding="utf-8") as f:
                pv = yaml.safe_load(f) or {}
            if not pv.get("headless"):
                continue                       # not an AI tool (e.g. keys.yml)
            names.add(pv.get("name") or n[:-4])
            names.update((pv.get("label") or "").split()[:1])
    m = models_yml()
    for fam, seats in m["families"].items():
        names.add(fam)
        for seat in seats.values():
            for spec in [seat] + list((seat.get("variants") or {}).values()):
                names.add(spec["id"])
    names.update({"Antigravity", "Anthropic", "OpenAI", "Gemini", "Claude", "GLM", "GPT"})
    return {n for n in names if n and len(n) > 2}


def strip_comments(text, kind):
    if kind == "js":
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        return "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in text.splitlines())
    if kind == "py":
        # docstrings are documentation like comments (an example id in a docstring is neither shown nor used)
        import ast
        lines = text.splitlines()
        for node in ast.walk(ast.parse(text)):
            body = getattr(node, "body", None)
            if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                    and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
                for i in range(body[0].lineno - 1, body[0].end_lineno):
                    lines[i] = ""
        return "\n".join(line.split("#", 1)[0] for line in lines)
    return text


class AC0HardRule(unittest.TestCase):
    def hits(self, path, kind):
        with open(path, encoding="utf-8") as f:
            text = strip_comments(f.read(), kind)
        pat = re.compile(r"(?<![\w-])(%s)(?![\w])" % "|".join(sorted(map(re.escape, kit_names()), key=len, reverse=True)),
                         re.I)
        return ["%s:%d: %s" % (os.path.relpath(path, KIT), i + 1, line.strip()[:160])
                for i, line in enumerate(text.splitlines()) if pat.search(line)]

    def test_ac0_no_tool_family_or_model_name_in_the_console(self):
        """console-clarity AC0 — no tool, family or model name is fixed in what the owner sees (ui/: views, libs, app, index, en/ar texts)"""
        bad = []
        for base, _d, files in os.walk(os.path.join(KIT, "ui")):
            for n in files:
                kind = {".js": "js", ".mjs": "js", ".html": "html", ".json": "json"}.get(os.path.splitext(n)[1])
                if kind:
                    bad += self.hits(os.path.join(base, n), kind)
        self.assertEqual(bad, [])

    def test_ac0_no_fixed_order_in_how_seats_are_chosen(self):
        """console-clarity AC0 — no tool, family or model name in how seats are chosen (recommend.py, seatsearch.py, catalog.py) and no fixed tool order in the console API"""
        bad = []
        for n in ("recommend.py", "seatsearch.py", "catalog.py", "oneshot.py", "probe.py", "moves.py"):
            self.assertTrue(os.path.exists(os.path.join(k.LIB, n)), "%s is missing (PLAN § Design)" % n)
            bad += self.hits(os.path.join(k.LIB, n), "py")
        self.assertEqual(bad, [])
        with open(os.path.join(k.LIB, "api.py"), encoding="utf-8") as f:
            self.assertNotIn("TOOL_ORDER", f.read())

    def test_ac0_start_has_no_default_lead_family_or_tool_list(self):
        """console-clarity AC0 — `company start`'s lead default and the start wizard name no family or tool"""
        with open(k.COMPANY_BIN, encoding="utf-8") as f:
            src = f.read()
        lines = [l for l in src.splitlines() if re.search(r"pick\(.*\"(lead_family|providers)\"", l)]
        self.assertEqual(len(lines), 2, lines)
        bad = []
        for l in lines:
            bad += [l.strip() for n in kit_names() if re.search(r"(?<![\w-])%s(?![\w])" % re.escape(n), l, re.I)]
        self.assertEqual(bad, [])
        bad = self.hits(os.path.join(KIT, "ui", "views", "setup.js"), "js")
        self.assertEqual(bad, [])


# ================================================================ AC4: Waiting for you, questions with suggestions
SECTION = """# PLAN: qa feature

## Open questions
1. Which launch city? (default: Riyadh)
2. Which font for Arabic headings? (default: Thmanyah)
   It shows on every page.

## Design
- not a question
"""


class AC4Waiting(Base):
    def setUp(self):
        super().setUp()
        self.slug = "2026-12-01-qa-sections"
        wd = q.work_dir(self.p, self.slug)
        q.write(os.path.join(wd, "REQUEST.md"), "# Request: qa sections\n")
        q.write(os.path.join(wd, "PLAN.md"), SECTION)
        self.c = self.console()
        settle_all(self.c)

    def ask(self, question, href):
        out = q.py(self.box, self.p,
                   "it = state_cmds.ensure_feature(p, %r, 'lead')\n"
                   "d = state_cmds.ask(p, 'ceo', %r, 'lead', about=it['id'], href=%r)\nprint(d['id'])\n"
                   % (self.slug, question, href))
        return out.strip().splitlines()[-1]

    def test_ac4_card_pointing_to_a_section_shows_its_questions(self):
        """console-clarity AC4 — a card that points to a file § section shows that section's questions, each with its suggested answer"""
        did = self.ask("Please answer the open questions in PLAN.md § Open questions",
                       "work/%s/PLAN.md#open-questions" % self.slug)
        st, w = self.c.api("GET", "waiting")
        row = next(x for x in w if x["id"] == did)
        sec = row["section"]
        self.assertEqual(sec["title"], "Open questions")
        self.assertEqual([(x["n"], x["default"]) for x in sec["questions"]], [(1, "Riyadh"), (2, "Thmanyah")])
        self.assertIn("Which launch city?", sec["questions"][0]["text"])
        self.assertIn("every page", sec["questions"][1]["text"])

    def test_ac4_section_by_heading_in_the_question(self):
        """console-clarity AC4 — the section can be named in the question (`§ Open questions`) with the file as the link"""
        did = self.ask("Answer § Open questions.", "work/%s/PLAN.md" % self.slug)
        st, w = self.c.api("GET", "waiting")
        row = next(x for x in w if x["id"] == did)
        self.assertEqual(len(row["section"]["questions"]), 2)

    def test_ac4_a_link_outside_the_product_is_not_read(self):
        """console-clarity AC4 — a link that leaves the work folder, data repo and product is never read"""
        secret = os.path.join(self.box.root, "outside.md")
        q.write(secret, "## Open questions\n1. Leak? (default: yes)\n")
        rel = os.path.relpath(secret, q.work_dir(self.p, self.slug))
        did = self.ask("See § Open questions", rel + "#open-questions")
        st, w = self.c.api("GET", "waiting")
        row = next(x for x in w if x["id"] == did)
        self.assertFalse(row.get("section"), row)

    def test_ac4_the_ai_decides_from_the_answer_no_checkbox(self):
        """console-clarity AC4 — the "my answer is a question" box is gone: an answer ending in ? goes back to the asker, a plain one settles"""
        d1 = self.ask("Ship on Monday?", "")
        st, b = self.c.api("POST", "waiting/%s/answer" % d1, {"text": "Is the store review done?"})
        self.assertEqual(st, 200, b)
        d2 = self.ask("Ship on Tuesday?", "")
        st, b = self.c.api("POST", "waiting/%s/answer" % d2, {"text": "Yes."})
        self.assertEqual(st, 200, b)
        show = lambda d: q.py(self.box, self.p, "print(json.dumps(state_cmds._asked(p, %r)))" % d).strip()
        self.assertEqual(show(d1).splitlines()[-1], "true")
        self.assertEqual(show(d2).splitlines()[-1], "false")
        for base, _d, files in os.walk(os.path.join(KIT, "ui")):
            for n in files:
                if n.endswith((".js", ".json", ".html")):
                    with open(os.path.join(base, n), encoding="utf-8") as f:
                        s = f.read()
                    self.assertNotIn("answer.asks", s, n)
                    self.assertNotIn("answer-asks", s, n)


# =============================================================== AC5: Live work only what is live; stage follows facts
class V2Work(Base):
    def setUp(self):
        super().setUp()
        self.c = self.console()
        settle_all(self.c)

    def feature(self, slug, title, plan=None, qa=None, request_status=None):
        wd = q.work_dir(self.p, slug)
        q.write(os.path.join(wd, "REQUEST.md"), "# Request: %s\n%s" % (title, ("\nStatus: %s\n" % request_status)
                                                                      if request_status else ""))
        if plan:
            q.write(os.path.join(wd, "PLAN.md"), plan)
        if qa:
            q.write(os.path.join(wd, "QA.md"), qa)
        for t in ("T01", "T02", "T03", "T04", "T05"):
            q.write(os.path.join(wd, "tasks", t + ".md"), "# %s: qa task %s\n\n%s\n" % (t, t, "QA-PROMPT-" + t))
        return "f-" + slug

    def task(self, slug, *args):
        return q.ok(self.co("task", *args, "--work", slug, "--as", "builder"))

    def status(self, iid):
        st, d = self.c.api("GET", "items/" + iid)
        self.assertEqual(st, 200, d)
        return d["status"]

    def merge_branch(self, name):
        q.write(os.path.join(self.p, "qa-%s.txt" % name.replace("/", "-")), "x\n")
        k.git("checkout", "-q", "-b", name, cwd=self.p, e=self.box.e)
        k.git("add", "-A", cwd=self.p, e=self.box.e)
        k.git("commit", "-q", "-m", "work on " + name, cwd=self.p, e=self.box.e)
        k.git("checkout", "-q", "main", cwd=self.p, e=self.box.e)
        r = k.git("merge", "-q", "--no-ff", "-m", "Merge " + name, name, cwd=self.p, e=self.box.e)
        self.assertEqual(r.returncode, 0, r.stderr)


class AC5StageFollowsFacts(V2Work):
    def test_ac5_merged_branch_then_qa_pass_moves_the_item_forward(self):
        """console-clarity AC5 — the stage follows the facts: the PLAN's branch merged → qa; QA.md PASS → done (`company item facts --apply`)"""
        fid = self.feature("2026-10-02-qa-merged", "merged", plan="# PLAN\nBranch: `task/qa-merged`.\n")
        self.task("2026-10-02-qa-merged", "start", "T01")
        self.assertEqual(self.status(fid), "in_progress")
        self.merge_branch("task/qa-merged")
        q.ok(self.co("item", "facts", fid, "--apply"))
        self.assertEqual(self.status(fid), "qa")
        q.write(os.path.join(q.work_dir(self.p, "2026-10-02-qa-merged"), "QA.md"), "# QA\n\nVerdict: PASS\n")
        q.ok(self.co("item", "facts", fid, "--apply"))
        self.assertEqual(self.status(fid), "done")
        st, d = self.c.api("GET", "items/" + fid)
        notes = json.dumps(d)
        self.assertIn("fact:", notes)

    def test_ac5_request_done_and_forward_only(self):
        """console-clarity AC5 — REQUEST `Status: done` closes an item; facts never move an item back or touch done/dropped"""
        f1 = self.feature("2026-10-03-qa-reqdone", "req done", request_status="done")
        self.task("2026-10-03-qa-reqdone", "start", "T01")
        f2 = self.feature("2026-10-04-qa-dropped", "dropped", qa="Verdict: PASS\n")
        self.task("2026-10-04-qa-dropped", "start", "T01")
        q.ok(self.co("item", "status", f2, "dropped", "--as", "ceo"))
        f3 = self.feature("2026-10-05-qa-ahead", "ahead", plan="# PLAN\n## Run log\n- x · status: ok\n")
        self.task("2026-10-05-qa-ahead", "start", "T01")
        q.ok(self.co("item", "status", f3, "qa", "--as", "lead"))
        q.ok(self.co("item", "facts", "--apply"))
        self.assertEqual(self.status(f1), "done")
        self.assertEqual(self.status(f2), "dropped")
        self.assertEqual(self.status(f3), "qa")

    def test_ac5_the_end_of_a_run_applies_the_facts(self):
        """console-clarity AC5 — with no command: a run on a feature whose QA.md says PASS ends and the feature is done"""
        slug = "2026-10-06-qa-runend"
        fid = self.feature(slug, "run end", qa="# QA\nVerdict: PASS\n")
        r = self.co("run", "builder", "--tier", "mid", "--task-file",
                    os.path.join("company", "work", slug, "tasks", "T01.md"), timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertEqual(self.status(fid), "done")

    def test_ac5_cleanup_table_and_suggestions(self):
        """console-clarity AC5 — the one-time cleanup: `company items cleanup --out` lists old open items; `--load` turns the owner's table into suggestions, nothing applied"""
        old = self.feature("2026-10-07-qa-old", "old work")
        self.task("2026-10-07-qa-old", "start", "T01")
        keep = self.feature("2026-10-08-qa-keep", "keep work")
        self.task("2026-10-08-qa-keep", "start", "T01")
        out = os.path.join(self.box.root, "cleanup.md")
        q.ok(self.co("items", "cleanup", "--out", out, "--older", "0"))
        table = q.read(out)
        self.assertIn(old, table)
        self.assertIn(keep, table)
        prop = os.path.join(self.box.root, "proposal.md")
        q.write(prop, "| id | action | why |\n|---|---|---|\n| %s | close | merged by hand in October |\n"
                      "| %s | keep | still wanted |\n" % (old, keep))
        q.ok(self.co("items", "cleanup", "--load", prop))
        self.assertEqual(self.status(old), "in_progress")          # a suggestion, not applied
        st, d = self.c.api("GET", "items/" + old)
        self.assertEqual((d.get("suggestion") or {}).get("status"), "dropped", d)
        self.assertIn("cleanup: merged by hand in October", json.dumps(d))
        st, d = self.c.api("GET", "items/" + keep)
        self.assertFalse((d.get("suggestion") or {}).get("status"), d)
        # the owner approves: the suggestion is applied (closed), the kept one stays open
        st, d = self.c.api("GET", "items/suggestions")
        self.assertEqual([x["id"] for x in d["items"]], [old], d)
        st, d = self.c.api("POST", "items/suggestions/approve", {})
        self.assertEqual((st, d["approved"]), (200, [old]), d)
        self.assertEqual(self.status(old), "dropped")
        self.assertEqual(self.status(keep), "in_progress")


class AC5LiveAndAC6SubTasks(V2Work):
    """One product: feature A (one task done, one running, one blocked, one never run, one failed), feature B waiting
    on the owner, feature C open since October with nothing live."""

    def setUp(self):
        super().setUp()
        self.A, self.B, self.C = "2026-12-01-qa-live-a", "2026-12-01-qa-live-b", "2026-10-01-qa-live-c"
        self.fa = self.feature(self.A, "Live A")
        self.fb = self.feature(self.B, "Live B")
        self.fc = self.feature(self.C, "Old C")
        self.task(self.A, "start", "T01")
        q.ok(self.co("task", "accept", "T01", "--work", self.A, "--as", "lead"))
        self.task(self.A, "start", "T03")
        q.ok(self.co("task", "block", "T03", "Which font?", "--work", self.A, "--as", "builder"))
        q.py(self.box, self.p, "state_cmds.ensure_task(p, %r, 'T04', 'lead')\n" % self.A)
        self.box.answer("claude", "error: something broke", rc=1, prompt="QA-PROMPT-T05")
        self.co("run", "builder", "--tier", "mid", "--no-fallback", "--task-file",
                os.path.join("company", "work", self.A, "tasks", "T05.md"))
        self.box.answer("claude", "done", prompt="QA-PROMPT-T02", sleep=90)
        self.box.bg(["run", "builder", "--tier", "mid", "--task-file",
                     os.path.join("company", "work", self.A, "tasks", "T02.md")], self.p,
                    os.path.join(self.box.root, "run-t02.log"))
        self.task(self.B, "start", "T01")
        q.ok(self.co("ask", "ceo", "Launch B now or after Eid?", "--item", "t-%s-T01" % self.B, "--as", "lead"))
        self.task(self.C, "start", "T01")
        got = q.wait_until(lambda: self._running(), secs=60)
        self.assertTrue(got, "the T02 run never showed as open")

    def _running(self):
        st, d = self.c.api("GET", "live")
        return st == 200 and any(x["id"] == self.fa for x in d.get("running") or [])

    def test_ac5_live_lists_only_running_and_waiting(self):
        """console-clarity AC5 — Live shows only what is live: a feature with an open run under running (role and model), one waiting on the owner under waiting, an October item in neither but in the Archive"""
        st, d = self.c.api("GET", "live")
        self.assertEqual(st, 200, d)
        run = {x["id"]: x for x in d["running"]}
        wait = {x["id"]: x for x in d["waiting"]}
        self.assertEqual(set(run), {self.fa}, list(run))
        self.assertEqual(set(wait), {self.fb}, list(wait))
        a = run[self.fa]
        self.assertEqual([(r["role"], r["task"] if "task" in r else None) for r in a["roles"]][0][0], "builder")
        self.assertIn("claude-sonnet-5-5", a["roles"][0]["model"])
        self.assertEqual(wait[self.fb]["waiting"], 1)
        st, arch = self.c.api("GET", "items?view=archive")
        self.assertEqual(st, 200, arch)
        ids = [x["id"] for x in arch["items"]]   # {items, counts}
        self.assertIn(self.fc, ids)
        self.assertNotIn(self.fa, ids)

    def test_ac5_close_with_one_button(self):
        """console-clarity AC5 — any open item closes with one button (status dropped, "closed by owner") and goes to the Archive"""
        st, d = self.c.api("POST", "items/%s/status" % self.fc, {"status": "dropped", "note": "closed by owner"})
        self.assertEqual(st, 200, d)
        self.assertEqual(d["status"], "dropped")
        st, arch = self.c.api("GET", "items?view=archive")
        self.assertIn(self.fc, [x["id"] for x in arch["items"]])

    def test_ac5_close_a_work_that_waits_on_the_owner(self):
        """console-clarity AC5 — Close on a work that waits on the owner: it leaves Live and goes to the Archive"""
        st, d = self.c.api("POST", "items/%s/status" % self.fb, {"status": "dropped", "note": "closed by owner"})
        self.assertEqual((st, d.get("status")), (200, "dropped"), d)
        st, live = self.c.api("GET", "live")
        self.assertNotIn(self.fb, [x["id"] for x in live["running"] + live["waiting"]], live)
        st, arch = self.c.api("GET", "items?view=archive")
        self.assertIn(self.fb, [x["id"] for x in arch["items"]])

    def test_ac6_sub_tasks_with_status_and_who(self):
        """console-clarity AC6 — a work's tasks each show done / running / not started / stopped and who did it (role · model)"""
        st, d = self.c.api("GET", "items/" + self.fa)
        self.assertEqual(st, 200, d)
        kids = {x["id"].rsplit("-", 1)[-1]: x for x in d["children"]}
        self.assertEqual({t: kids[t]["task_state"] for t in ("T01", "T02", "T03", "T04", "T05")},
                         {"T01": "done", "T02": "running", "T03": "stopped", "T04": "not_started", "T05": "stopped"})
        self.assertEqual(kids["T02"]["by"]["role"], "builder")
        self.assertIn("claude-sonnet-5-5", kids["T02"]["by"]["model"])
        self.assertIsNone(kids["T04"]["by"])
        st, live = self.c.api("GET", "live")
        a = next(x for x in live["running"] if x["id"] == self.fa)
        self.assertEqual(a["tasks"], {"done": 1, "running": 1, "not_started": 1, "stopped": 2, "total": 5})


# ======================================================================================= AC8: updates reach customers
class AC8UpdateGit(Base):
    def test_ac8_git_checkout_says_what_kind_it_is(self):
        """console-clarity AC8 — on a git checkout GET update answers (kind git, current version) and offers no Back"""
        c = self.console()
        st, d = c.api("GET", "update")
        self.assertEqual(st, 200, d)
        self.assertEqual(d["kind"], "git")
        self.assertTrue(d["current"])
        self.assertFalse(d.get("previous"))


if __name__ == "__main__":
    unittest.main()
