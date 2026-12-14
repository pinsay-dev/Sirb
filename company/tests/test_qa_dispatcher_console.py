"""qa acceptance checks of the dispatcher's console screens (work folder 2026-11-19-company-dispatcher; REQUEST.md
must-haves 4, 6 and 9 = AC4, AC6, AC9): a throwaway v2 product with one dispatched run open (a stub that sleeps), one
held start, a pm round of 2 questions and an idea in the backlog, served by `company serve` and driven by Playwright
(qa_dispatcher_console.mjs): Command center and full view switch, "started:" chip, held line, Settings limits,
question cards (why, options, pick, round, Enough), "Send, no questions"; English and Arabic, light and dark,
900 / 1440 px, 1920x1080 full view, reduced motion. Screenshots go to $QA_EVIDENCE (the work folder's qa-evidence/
when the runner runs it), else a temp folder. No model is ever called (qa_dispatch_kit stubs).
Skipped when Playwright for Node is not found ($QA_PLAYWRIGHT = the `playwright` package folder overrides).
Prepared before the build: expected to fail until the feature lands.
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import signal
import os
import shutil
import subprocess
import tempfile
import time
import unittest

import qa_dispatch_kit as kit
from qa_dispatch_kit import wait
from test_qa_dispatcher import new_dispatcher, stop
from test_qa_dispatcher_serve import Console, free_port

import state_cmds  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
ENOUGH = "Enough questions: write the SPEC now, with your pick for anything still open."
ROUND = {"title": "A weekly digest email", "questions": ["Which day does it go out?", "Email or console?"],
         "options": ["Monday", "Friday"]}


def find_playwright():
    node = shutil.which("node")   # the script runs on node: no node, no check (also with QA_PLAYWRIGHT set)
    if not node:
        return None
    if os.environ.get("QA_PLAYWRIGHT"):
        return os.environ["QA_PLAYWRIGHT"]
    for base in (HERE, "/opt/homebrew/lib/node_modules/@playwright/cli", "/usr/local/lib/node_modules/@playwright/cli",
                 "/opt/homebrew/lib/node_modules", "/usr/local/lib/node_modules"):
        r = subprocess.run([node, "-e", "console.log(require.resolve('playwright', {paths: [%s]}))" % json.dumps(base)],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return os.path.dirname(r.stdout.strip())
    return None


class ConsoleChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.prod = prod = kit.Product(tag="console")
        cls.console = None
        try:
            cls._seed()
            cls.console = Console(prod, free_port(), os.path.join(prod.stubs, "serve.log"))
            # the console's own dispatcher holds the lead hand-off (never: lead) within its settle + tick
            ok = wait(lambda: prod.status_file().get("held"), 90)
            assert ok, "the console's dispatcher wrote no held start: %r" % prod.status_file()
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="company-qadisp-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            params = {"base": "http://127.0.0.1:%d" % cls.console.port, "product": prod.name, "kit": kit.KIT,
                      "evidence": cls.evidence, "playwright": cls.pw, "chromium": os.environ.get("QA_CHROMIUM") or None,
                      "ideaBacklog": cls.backlog_idea, "round": dict(ROUND, ids=cls.round_ids)}
            pf = os.path.join(prod.stubs, "params.json")
            with open(pf, "w") as f:
                json.dump(params, f)
            r = subprocess.run(["node", os.path.join(HERE, "qa_dispatcher_console.mjs"), pf], capture_output=True,
                               text=True, timeout=600)
            assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
            cls.checks = json.loads(r.stdout.strip().splitlines()[-1])["checks"]
            with open(os.path.join(cls.evidence, "console-checks.json"), "w") as f:
                json.dump(cls.checks, f, indent=1)
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _seed(cls):
        prod = cls.prod
        st, obj = prod.api("PUT", "/api/dispatch", {"mode": "on"})
        assert st == 200, obj
        time.sleep(0.05)
        # one dispatched run that stays open: its card and trail say "started: a hand-off"
        prod.on("qa", "sleep 600")
        with prod.open() as p:
            state_cmds.handoff(p, "qa", "check: demo merged at abc123", "lead")
        d = new_dispatcher(prod)
        try:
            assert wait(lambda: prod.events("run.started"), 45, step=0.5, tick=d.tick), "no dispatched run"
        finally:
            stop(d)
        # one held start: the lead is a never-role
        prod.set_dispatcher(never=["lead"])
        with prod.open() as p:
            state_cmds.handoff(p, "lead", "please plan the export", "pm")
            # a pm round of 2 questions about an idea, with why and options
            idea = state_cmds.add_idea(p, ROUND["title"], "ceo")
            qs = [state_cmds.ask(p, "ceo", ROUND["questions"][0], "pm", about=idea["id"],
                                 why="it sets when the job runs", options=ROUND["options"]),
                  state_cmds.ask(p, "ceo", ROUND["questions"][1], "pm", about=idea["id"],
                                 why="it decides where the CEO reads it", options=["Email", "Console"])]
            cls.round_ids = [q["id"] for q in qs]
            cls.backlog_idea = state_cmds.add_idea(p, "Fix the footer typo", "ceo")["id"]

    @classmethod
    def _close(cls):
        if getattr(cls, "console", None):
            cls.console.stop()
        # the dispatched stub run (sleep 600) outlives the console by design (AC7): end it with the test
        r = subprocess.run(["pgrep", "-f", cls.prod.stubs], capture_output=True, text=True)
        for pid in {int(x) for x in r.stdout.split()}:
            try:
                g = os.getpgid(pid)
                if g != os.getpgid(0):   # the job's own session (jobs.start), never this test's group
                    os.killpg(g, signal.SIGTERM)
            except OSError:
                pass
        cls.prod.close()

    @classmethod
    def tearDownClass(cls):
        cls._close()

    def results(self, prefix):
        got = [c for c in self.checks if c["name"].startswith(prefix)]
        self.assertTrue(got, "no browser check named %s*" % prefix)
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)

    def test_ac6_console_switch(self):
        """dispatcher AC6 — the Off / On / Pause switch on the Command center and the full view, en/ar, light/dark"""
        for prefix in ("ac6 switch", "ac6 full view switch", "ac6 direction", "ac6 reduced motion"):
            self.results(prefix)

    def test_ac6_console_cards(self):
        """dispatcher AC6 — the floor says a run was started by the dispatcher and why; a held start shows held"""
        self.results("ac6 started chip")
        self.results("ac6 held line")

    def test_ac4_console_settings(self):
        """dispatcher AC4 — the limits are editable in Settings"""
        self.results("ac4 settings limits save")
        self.assertEqual(self.prod.cfg()["dispatcher"]["max_runs"], 2)

    def test_ac9_console_round(self):
        """dispatcher AC9 — a questions round shows as the pm asking, grouped under its idea, with options and Enough"""
        self.results("ac9 round")
        self.results("ac9 option answers")
        self.results("ac9 enough")
        d1, d2 = (self.prod.decisions(id=i)[0] for i in self.round_ids)
        self.assertEqual((d1["state"], d1["by"]), ("answered", "ceo"))
        self.assertEqual((d2["state"], d2["by"]), ("answered", "ceo"))
        answers = {e["item"]: e["data"]["text"] for e in self.prod.events("waiting.answered")
                   if e["item"] in self.round_ids}
        self.assertEqual(answers[self.round_ids[0]], ROUND["options"][0])
        self.assertEqual(answers[self.round_ids[1]], ENOUGH)

    def test_ac9_console_send_no_questions(self):
        """dispatcher AC9 — the backlog's "Send, no questions" skips the round"""
        self.results("ac9 send no questions")
        with self.prod.open() as p:
            hs = [dict(r) for r in p.cx.execute("SELECT * FROM items WHERE kind = 'handoff' AND parent = ?",
                                                (self.backlog_idea,))]
        self.assertEqual(len(hs), 1, hs)
        self.assertTrue(hs[0]["title"].startswith("Write the SPEC (no questions"), hs[0]["title"])


if __name__ == "__main__":
    unittest.main()
