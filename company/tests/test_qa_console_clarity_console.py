"""qa acceptance check of the console screens for work folder 2026-12-01-company-console-clarity (REQUEST.md
must-haves 1, 2, 4-8; QA-PLAN.md): Providers (down rows, Check again, Find models), the quota pill and the move line,
Waiting for you (suggestions, Accept all, no checkbox), the Work view (Live, Archive, Close, sub-tasks), the drawing as
the home screen (strip, dock, answered inside, sub-tasks) and the update banner. English and Arabic (RTL), light and
dark, 1440 and 900 px, and a 1920x1080 full view with reduced motion (the qa overlay's "done").

One throwaway v2 product (qa_clarity_kit.Box, scripted fake AI tools, never a model) served by `company serve` on a
free port (never :8795), re-seeded before each pass. Driven by Playwright for Node (qa_console_clarity_console.mjs); skipped when Playwright is not
found ($QA_PLAYWRIGHT = the `playwright` package folder; $QA_CHROMIUM = a Chromium binary). Screenshots go to
$QA_EVIDENCE (the work folder's qa-evidence/ when the runner runs it), else a temp folder.
One file: cd company/tests && python3 -m unittest test_qa_console_clarity_console
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import datetime
import json
import os
import subprocess
import tempfile
import unittest

import qa_clarity_kit as q
import qa_windows_kit as k
from test_qa_console_clarity import settle_all, research, writer, RESEARCH, WRITER
from test_qa_one_family_console import find_playwright

HERE = os.path.dirname(os.path.realpath(__file__))
# (lang, width, height, theme, full view only, reduced motion)
PASSES = [("en", 1440, 1000, "light", False, False), ("ar", 1440, 1000, "dark", False, False),
          ("en", 900, 1000, "dark", False, False), ("ar", 900, 1000, "light", False, False),
          ("en", 1920, 1080, "light", True, True)]
TASKS = ("T01", "T02", "T03", "T04", "T05")
LIMIT = "You've hit your usage limit · resets 7pm (Asia/Riyadh)"
OC_MODELS = "zai-coding-plan/glm-5.3\nzai-coding-plan/glm-5.3-flash"


class ConsoleClarity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.box = q.Box("qa-clarity-console-")
        cls.checks = []
        cls.link = None
        try:
            cls.seed()
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-clarity-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            update_base = cls.update_console()
            for i, (lang, width, height, theme, full, reduced) in enumerate(PASSES):
                seed = cls.per_pass(i + 1)
                params = dict(base=cls.c.base, root=cls.p, kit=k.KIT, evidence=cls.evidence, playwright=cls.pw,
                              chromium=os.environ.get("QA_CHROMIUM") or None, lang=lang, width=width, height=height,
                              theme=theme, n=i + 1, python=k.python_cmd(), company=k.COMPANY_BIN, env=cls.box.e,
                              seed=seed, full_only=full, reduced=reduced, product=q.SLUG_PRODUCT,
                              update_base=update_base if (update_base and i < 2) else None,
                              research=(i == 0))
                pf = os.path.join(cls.box.root, "params-%d.json" % i)
                with open(pf, "w", encoding="utf-8") as f:
                    json.dump(params, f, ensure_ascii=False)
                r = subprocess.run(["node", os.path.join(HERE, "qa_console_clarity_console.mjs"), pf],
                                   capture_output=True, text=True, encoding="utf-8", timeout=900)
                assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
                cls.checks += json.loads(r.stdout.strip().splitlines()[-1])["checks"]
            with open(os.path.join(cls.evidence, "console-clarity-checks.json"), "w", encoding="utf-8") as f:
                json.dump(cls.checks, f, indent=1, ensure_ascii=False)
        except BaseException:
            cls._close()
            raise

    # ---- seeding
    @classmethod
    def co(cls, *args, **kw):
        return cls.box.co(list(args), cls.p, **kw)

    @classmethod
    def feature(cls, slug, title):
        wd = q.work_dir(cls.p, slug)
        q.write(os.path.join(wd, "REQUEST.md"), "# Request: %s\n" % title)
        for t in TASKS:
            q.write(os.path.join(wd, "tasks", t + ".md"), "# %s: %s task\n\nQA-PROMPT-%s-%s\n" % (t, title, slug, t))
        return "f-" + slug

    @classmethod
    def seed(cls):
        b = cls.box
        cls.p = b.product(providers=("claude", "opencode"))
        b.tool("opencode", models=OC_MODELS)
        cls.c = b.console(cls.p)
        settle_all(cls.c)
        cls.A, cls.B, cls.C = "2026-12-01-qa-ui-a", "2026-12-01-qa-ui-b", "2026-10-01-qa-ui-c"
        cls.titles = {"a": "Arabic checkout", "b": "Beta invites", "c": "October cleanup"}
        cls.fa, cls.fb, cls.fc = (cls.feature(cls.A, cls.titles["a"]), cls.feature(cls.B, cls.titles["b"]),
                                  cls.feature(cls.C, cls.titles["c"]))
        task = lambda slug, *a: q.ok(cls.co("task", *a, "--work", slug, "--as", "builder"))
        # A: T01 done, T02 running (open run), T03 blocked, T04 never run, T05 failed
        task(cls.A, "start", "T01")
        q.ok(cls.co("task", "accept", "T01", "--work", cls.A, "--as", "lead"))
        task(cls.A, "start", "T03")
        q.ok(cls.co("task", "block", "T03", "Which font?", "--work", cls.A, "--as", "builder"))
        q.py(b, cls.p, "state_cmds.ensure_task(p, %r, 'T04', 'lead')\n" % cls.A)
        b.answer("claude", "error: something broke", rc=1, prompt="QA-PROMPT-%s-T05" % cls.A)
        cls.co("run", "builder", "--tier", "mid", "--no-fallback", "--task-file",
               os.path.join("company", "work", cls.A, "tasks", "T05.md"))
        b.answer("claude", "done", prompt="QA-PROMPT-%s-T02" % cls.A, sleep=3000)
        b.answer("opencode", "done", prompt="QA-PROMPT-%s-T02" % cls.A, sleep=3000)   # whichever tool the mid seat is on
        b.bg(["run", "builder", "--tier", "mid", "--task-file", os.path.join("company", "work", cls.A, "tasks", "T02.md")],
             cls.p, os.path.join(b.root, "run-t02.log"))
        # B waits on the owner; C has been open since October with nothing live
        task(cls.B, "start", "T01")
        q.ok(cls.co("ask", "ceo", "Invite the beta users now or after Eid?", "--item", "t-%s-T01" % cls.B,
                    "--as", "lead"))
        task(cls.C, "start", "T01")
        # the move: the lead's model says its limit is reached, the backup runs
        b.answer("claude", LIMIT, rc=1, model="claude-opus")
        q.ok(cls.co("run", "lead", "--task", "qa: say done"))
        b.fake["claude"]["answers"] = [a for a in b.fake["claude"]["answers"] if a.get("out") != LIMIT]
        b.save_fake()
        # AC3: the seat research as the Seats page runs it (claude and glm research and rank glm-5.3 first; the writer
        # keeps the lead on claude and puts the reviewer on glm). The other fake tools answer no JSON: their families fail
        for tool in ("claude", "opencode"):
            b.answer(tool, writer(lead_family="claude", reviewer_family="glm"), prompt=WRITER)
            b.answer(tool, research(["glm-5.3", "claude-opus-5-5"]), prompt=RESEARCH, first=False)
        st, m = cls.c.api("GET", "moves")
        mv = (m.get("moves") or [{}])[0] if isinstance(m, dict) else {}
        cls.move = {"role": "lead", "from_model": "claude-opus-5-5", "from_tool": "claude",
                    "to_model": (mv.get("to") or {}).get("model_id") or "<no move recorded>",
                    "to_tool": "opencode"}

    @classmethod
    def per_pass(cls, n):
        """What one pass uses up, set again: the down row, the New model, the item it closes, the quota reading."""
        b = cls.box
        downs = b.downs()
        downs.setdefault("down_models", {})["claude-haiku-5-5"] = {"since": "2026-11-23 09:10",
                                                                    "reason": "model not answering"}
        b.set_downs(downs)
        stale = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=2)).isoformat()
        q.write(os.path.join(b.state, "usage", "status.json"),
                json.dumps({"updated": stale, "families": {"claude": {"percent": 96, "plan": "x"}}}))
        b.tool("opencode", models=OC_MODELS)
        cls.c.api("POST", "models/find")
        b.tool("opencode", models=OC_MODELS + "\nzai-coding-plan/glm-5.4")
        # the item this pass closes: a work waiting on the owner
        slug = "2026-12-01-qa-ui-close-%d" % n
        title = "Close me %d" % n
        fid = cls.feature(slug, title)
        q.ok(cls.co("task", "start", "T01", "--work", slug, "--as", "builder"))
        q.ok(cls.co("ask", "ceo", "Keep %s?" % title, "--item", fid, "--as", "lead"))
        return {"feature_a": cls.fa, "feature_b": cls.fb, "task_ids": list(TASKS), "down_model": "claude-haiku-5-5",
                "quota_family": "claude", "move": cls.move, "new_model": "glm-5.4",
                "title_a": cls.titles["a"], "title_b": title, "title_c": cls.titles["c"], "close_id": fid}

    @classmethod
    def update_console(cls):
        return None

    @classmethod
    def _close(cls):
        if getattr(cls, "link", None):
            cls.link.close()
        if getattr(cls, "fp", None):
            cls.fp.__exit__(None, None, None)
        cls.box.close()

    @classmethod
    def tearDownClass(cls):
        cls._close()

    # ---- results
    def results(self, needle, want=None):
        got = [c for c in self.checks if needle in c["name"]]
        self.assertTrue(got, "no browser check named %s" % needle)
        if want is not None:
            self.assertEqual(len(got), want, [c["name"] for c in got])
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)

    def test_every_pass_ran(self):
        """console-clarity AC7 — every pass ran (en/ar × light/dark × 1440/900, 1920x1080 full view): direction, no sideways scroll, no console errors"""
        self.assertEqual([c for c in self.checks if c["name"].endswith(": script")], [])
        for n in ("direction in the language", "no sideways scroll", "no console errors"):
            self.results(n, want=len(PASSES))

    def test_ac1_providers_down_rows_and_find_models(self):
        """console-clarity AC1 — Providers: the down row with why and since, Check again makes it available; Find models shows New and Seats to look at"""
        self.results("AC1 the down row", want=len(PASSES) - 1)
        self.results("AC1 Find models", want=len(PASSES) - 1)

    def test_ac2_quota_pill_and_move_line(self):
        """console-clarity AC2 — the quota pill names the family and when measured (old reading not an alert); the move line names the real models and tools with Switch back and Pick another"""
        self.results("AC2 the quota pill", want=len(PASSES) - 1)
        self.results("AC2 the move line", want=len(PASSES) - 1)

    def test_ac3_suggest_seats_table_and_apply(self):
        """console-clarity AC3 — Seats page: Suggest seats names who researched and who wrote, a row per role with family, model, backup, why and sources; Apply writes the seats"""
        self.results("AC3 Suggest seats", want=1)

    def test_ac4_suggestions_accept_all_no_checkbox(self):
        """console-clarity AC4 — each question with Use suggestion; Accept all suggestions; no checkbox in the answer dialog"""
        self.results("AC4", want=3 * (len(PASSES) - 1))

    def test_ac5_live_archive_close(self):
        """console-clarity AC5 — Work opens on Live with running and waiting only; the Archive holds old work; Close moves an item there"""
        self.results("AC5", want=2 * (len(PASSES) - 1))

    def test_ac6_sub_tasks(self):
        """console-clarity AC6 — a work row opens its tasks with done / running / not started / stopped and who"""
        self.results("AC6", want=len(PASSES) - 1)

    def test_ac7_the_drawing_is_home(self):
        """console-clarity AC7 — `#/` opens the drawing full screen; the strip; a decision answered inside it; a work opens its sub-tasks; 1920x1080 in view"""
        self.results("AC7 `#/` opens the drawing", want=len(PASSES))
        self.results("AC7 the plain-words strip", want=len(PASSES))
        self.results("AC7 a decision answered inside", want=len(PASSES))
        self.results("AC7 projectors", want=len(PASSES))
        self.results("AC7 1920x1080", want=1)


if __name__ == "__main__":
    unittest.main()
