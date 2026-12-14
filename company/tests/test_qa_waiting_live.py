"""qa: re-check of work folder 2026-11-30-company-waiting-answered, the bug+change run (REQUEST.md items 4-6), on main.

Item 4: after answering (and when the lead acts) the Waiting list, its counts and the cards update by themselves, on
v1 and v2, never only after a page reload.
Item 5: an answer can be a question: it is not settled; the lead (the asker) gets it, replies in the same thread
(`company reply`), and the item comes back to Waiting for you as "the lead replied" with the thread until the CEO
settles it. From the console and from `company answer`; the roles' files say how to reply.
Item 6: a decision with several questions lists each on the card (text, the default that stands, its own answer box);
roles ask through `company ask ceo` with the full questions, never "explained in chat".

Throwaway HOME, state dir and folders only (COMPANY_DATA_HOME unset: the data repos go to ~/company-data under the
throwaway HOME). Consoles on free ports (never :8795); PATH's only AI tools are qa's fakes; no model is ever called.
The browser part (qa_waiting_live_console.mjs, Playwright for Node) is skipped when Playwright is not found
($QA_PLAYWRIGHT = the `playwright` package folder; $QA_CHROMIUM = a Chromium binary); screenshots go to $QA_EVIDENCE,
else a temp folder.
One file: cd company/tests && python3 -m unittest test_qa_waiting_live
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import subprocess
import tempfile
import unittest

import qa_windows_kit as k
from test_qa_one_family import Console
from test_qa_one_family_console import find_playwright
from test_qa_start_v2_default import make_env, repo, answers, ok, read

HERE = os.path.dirname(os.path.realpath(__file__))
PASSES = [("en", 1440, "light"), ("ar", 900, "dark")]


def did(out):
    return out.strip().split()[0]


def clear_v1_board(p):
    f = os.path.join(p, "company", "STATUS.md")
    t = re.sub(r"(## Waiting for CEO[^\n]*\n)(.*?)(?=^## |\Z)", r"\1\n", read(f), flags=re.M | re.S)
    with open(f, "w", encoding="utf-8") as fh:
        fh.write(t)


def settle_all(c):
    """Answer every onboarding decision a new v2 company starts with, so only the test's decisions wait."""
    st, w = c.api("GET", "waiting")
    assert st == 200, w
    for x in w:
        st, b = c.api("POST", "waiting/%s/answer" % x["id"], {"text": "ok", "asks": False})
        assert st == 200, b


class WaitingLiveCli(unittest.TestCase):
    """CLI and API: `company answer --question|--settled`, `company reply`, the thread, the v1 hand-off, the kit."""

    def setUp(self):
        self.box = os.path.realpath(k.tmp("qa-wlive-"))
        self.addCleanup(k.rm, self.box)
        self.home, self.e = make_env(self.box)

    def co(self, args, cwd):
        return k.co(args, cwd, self.e)

    def v2(self):
        p = repo(self.box, "shop", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Live Shop"), "--yes"], p))
        self.assertEqual(k.co(["state", "show"], p, self.e).stdout.count("state: v2"), 1)
        return p

    def test_item5_cli_question_reply_thread_settle(self):
        """waiting-answered item5 — CLI: an answer ending in ? is a question back, `company reply` brings it back with the thread, --question / --settled, the dispatcher tells the lead to reply"""
        p = self.v2()
        d1 = did(ok(self.co(["ask", "ceo", "Launch city: Riyadh or Jeddah?", "--as", "lead"], p)).stdout)
        out = ok(self.co(["answer", d1, "Which has more beta users?", "--as", "ceo"], p)).stdout
        self.assertIn("a question back", out)
        c = Console(p, self.e)
        try:
            settle_all(c)
            st, w = c.api("GET", "waiting")
            self.assertEqual(w, [])
            r1 = did(ok(self.co(["reply", d1, "Riyadh: 60% of the waitlist. Riyadh then?", "--as", "lead"], p)).stdout)
            st, w = c.api("GET", "waiting")
            self.assertEqual([x["id"] for x in w], [r1])
            self.assertTrue(w[0]["reply"])
            self.assertEqual(w[0]["role"] if w[0].get("role") else "lead", "lead")
            self.assertEqual([(x["who"], x["turn"], x["text"]) for x in w[0]["thread"]],
                             [("lead", "question", "Launch city: Riyadh or Jeddah?"),
                              ("ceo", "answer", "Which has more beta users?")])
            # a question without "?" with --question; the lead replies again: four turns
            ok(self.co(["answer", r1, "Send me the waitlist numbers per city first", "--question", "--as", "ceo"], p))
            r2 = did(ok(self.co(["reply", r1, "Riyadh 612, Jeddah 398. Riyadh?", "--as", "lead"], p)).stdout)
            st, w = c.api("GET", "waiting")
            self.assertEqual([x["id"] for x in w], [r2])
            self.assertEqual([x["text"] for x in w[0]["thread"]],
                             ["Launch city: Riyadh or Jeddah?", "Which has more beta users?",
                              "Riyadh: 60% of the waitlist. Riyadh then?", "Send me the waitlist numbers per city first"])
            # --settled settles even when it ends in "?"
            out = ok(self.co(["answer", r2, "Riyadh, why not?", "--settled", "--as", "ceo"], p)).stdout
            self.assertNotIn("a question back", out)
            st, w = c.api("GET", "waiting")
            self.assertEqual(w, [])
            # Arabic question mark counts too
            d3 = did(ok(self.co(["ask", "ceo", "Ship the Arabic copy?", "--as", "lead"], p)).stdout)
            self.assertIn("a question back", ok(self.co(["answer", d3, "من راجعه؟", "--as", "ceo"], p)).stdout)
        finally:
            c.close()
        # a reply to an open decision is refused, nothing written
        d4 = did(ok(self.co(["ask", "ceo", "Open one?", "--as", "lead"], p)).stdout)
        r = self.co(["reply", d4, "more", "--as", "lead"], p)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertIn("doctor: OK", ok(self.co(["state", "doctor"], p)).stdout)

    def test_item5_dispatcher_brief_says_reply(self):
        """waiting-answered item5 — the dispatcher starts the lead on a question back with `company reply <d-id>` in its brief"""
        p = self.v2()
        d1 = did(ok(self.co(["ask", "ceo", "Launch city: Riyadh or Jeddah?", "--as", "lead"], p)).stdout)
        ok(self.co(["answer", d1, "Which has more beta users?", "--as", "ceo"], p))
        import sys
        code = ("import sys, json; sys.path.insert(0, %r); import dispatch, state, yaml\n"
                "cfg = yaml.safe_load(open('company/company.yml'))\n"
                "p = state.Product(cfg['product'], cfg)\n"
                "print(json.dumps([t for t in dispatch.rules(p, %r, cfg) if t['rule'] == 'answer'], default=str))\n"
                % (os.path.join(k.KIT, "company", "lib"), p))
        r = subprocess.run([sys.executable, "-c", code], cwd=p, env=self.e, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        trig = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(len(trig), 1, trig)
        self.assertEqual(trig[0].get("role"), "lead", trig[0])
        self.assertIn('company reply', trig[0]["what"])
        self.assertIn(d1, trig[0]["what"])
        self.assertIn("a question back", trig[0]["what"])

    def test_item5_v1_answer_question_goes_back_to_the_lead(self):
        """waiting-answered item5 — v1: an answer that is a question leaves the board and the lead's hand-off says to reply with a new board line"""
        p = repo(self.box, "files", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Files Shop"), "--yes", "--files"], p))
        clear_v1_board(p)
        with open(os.path.join(p, "company", "STATUS.md"), encoding="utf-8") as f:
            s = f.read()
        s = s.replace("## Waiting for CEO\n", "## Waiting for CEO\n- 2026-11-30 lead · Font: Thmanyah or Noto?\n", 1)
        with open(os.path.join(p, "company", "STATUS.md"), "w", encoding="utf-8") as f:
            f.write(s)
        c = Console(p, self.e)
        try:
            st, w = c.api("GET", "waiting")
            self.assertEqual(len(w), 1, w)
            st, b = c.api("POST", "waiting/%s/answer" % w[0]["id"], {"text": "أيهما أرخص؟"})
            self.assertEqual(st, 200, b)
            h = read(os.path.join(p, "company", b["handoff"]))
            self.assertIn("CEO question", h)
            self.assertIn("question back", h)
            self.assertIn("أيهما أرخص؟", h)
            st, w = c.api("GET", "waiting")
            self.assertEqual(w, [])
            # a plain answer on v1 stays a plain answer
            with open(os.path.join(p, "company", "STATUS.md"), encoding="utf-8") as f:
                s = f.read()
            with open(os.path.join(p, "company", "STATUS.md"), "w", encoding="utf-8") as f:
                f.write(s.replace("## Waiting for CEO\n", "## Waiting for CEO\n- 2026-11-30 lead · Ship it?\n", 1))
            st, w = c.api("GET", "waiting")
            st, b = c.api("POST", "waiting/%s/answer" % w[0]["id"], {"text": "Yes."})
            self.assertEqual(st, 200, b)
            self.assertNotIn("question back", read(os.path.join(p, "company", b["handoff"])))
        finally:
            c.close()

    def test_item6_kit_tells_roles_to_ask_with_full_questions(self):
        """waiting-answered item6 — COMPANY.md, roles lead + pm, DISPATCH.md and the generated agent files: ask with the full questions (numbered, defaults), never "explained in chat"; reply with company reply"""
        for rel in ("company/COMPANY.md", "company/roles/lead.md", "company/roles/pm.md", "company/templates/DISPATCH.md"):
            s = re.sub(r"\s+", " ", read(os.path.join(k.KIT, rel)))
            self.assertIn("company ask ceo", s, rel)
            self.assertIn("explained in chat", s, rel)
            self.assertIn("company reply", s, rel)
        for rel in ("company/COMPANY.md", "company/roles/lead.md", "company/templates/DISPATCH.md"):
            s = re.sub(r"\s+", " ", read(os.path.join(k.KIT, rel)))
            self.assertRegex(s, r"numbered", rel)
            self.assertRegex(s, r"default", rel)
        p = self.v2()
        for role in ("lead", "pm"):
            f = os.path.join(p, ".claude", "agents", "%s.md" % role)
            s = re.sub(r"\s+", " ", read(f))
            # the generated agent points at the kit's role file, or carries its text
            self.assertTrue("company reply" in s or "roles/%s.md" % role in s, f)


class WaitingLiveConsole(unittest.TestCase):
    """Browser: items 4-6 on a v1 and a v2 product, en 1440 light and ar 900 dark."""

    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.box = os.path.realpath(k.tmp("qa-wlive-console-"))
        cls.consoles = []
        cls.checks = []
        try:
            cls.home, cls.e = make_env(cls.box)
            roots = {"v1": repo(cls.box, "live-v1", cls.e), "v2": repo(cls.box, "live-v2", cls.e)}
            ok(k.co(["start", "--answers", answers(cls.box, "Live One"), "--yes", "--files"], roots["v1"], cls.e))
            clear_v1_board(roots["v1"])
            ok(k.co(["start", "--answers", answers(cls.box, "Live Two"), "--yes"], roots["v2"], cls.e))
            bases = {}
            for mode, p in roots.items():
                c = Console(p, cls.e)
                cls.consoles.append(c)
                bases[mode] = c.base
                if mode == "v2":
                    settle_all(c)
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-wlive-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            for i, (lang, width, theme) in enumerate(PASSES):
                params = dict(bases=bases, roots=roots, kit=k.KIT, evidence=cls.evidence, playwright=cls.pw,
                              chromium=os.environ.get("QA_CHROMIUM") or None, lang=lang, width=width, theme=theme,
                              n=i + 1, python=k.python_cmd(), company=k.COMPANY_BIN, env=cls.e)
                pf = os.path.join(cls.box, "params-%d.json" % i)
                with open(pf, "w", encoding="utf-8") as f:
                    json.dump(params, f, ensure_ascii=False)
                r = subprocess.run(["node", os.path.join(HERE, "qa_waiting_live_console.mjs"), pf], capture_output=True,
                                   text=True, encoding="utf-8", timeout=900)
                assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
                cls.checks += json.loads(r.stdout.strip().splitlines()[-1])["checks"]
            with open(os.path.join(cls.evidence, "waiting-live-checks.json"), "w", encoding="utf-8") as f:
                json.dump(cls.checks, f, indent=1, ensure_ascii=False)
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _close(cls):
        for c in getattr(cls, "consoles", []):
            c.close()
        k.rm(cls.box)

    @classmethod
    def tearDownClass(cls):
        cls._close()

    def results(self, needle, mode=None, want=None):
        got = [c for c in self.checks if needle in c["name"]
               and (mode is None or c["name"].startswith("waiting-live %s " % mode))]
        self.assertTrue(got, "no browser check named %s" % needle)
        if want is not None:
            self.assertEqual(len(got), want, [c["name"] for c in got])
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)

    def test_every_pass_ran(self):
        """waiting-answered items4-6 — every pass ran (v1 + v2 × en 1440 light, ar 900 dark): direction, no sideways scroll, no console errors, never reloaded"""
        self.assertEqual([c for c in self.checks if c["name"].endswith(": script")], [])
        names = {c["name"].split(":")[0] for c in self.checks}
        self.assertEqual(len(names), 2 * len(PASSES), sorted(names))
        for n in ("direction in the language", "no sideways scroll", "no console errors", "never reloaded"):
            self.results(n, want=2 * len(PASSES))

    def test_item4_v1_no_refresh(self):
        """waiting-answered item4 — v1: a decision the lead adds or takes off the board shows and leaves by itself (card + count), no reload"""
        self.results("item4", mode="v1", want=2 * len(PASSES))

    def test_item4_v2_no_refresh(self):
        """waiting-answered item4 — v2: a decision asked or settled from the CLI shows and leaves by itself (card + count), no reload"""
        self.results("item4", mode="v2", want=2 * len(PASSES))

    def test_item5_v2_answer_is_a_question_thread(self):
        """waiting-answered item5 — v2 console: answer with a question (by ? or the checkbox), the lead's reply comes back as "the lead replied" with the thread (2 then 4 turns), until settled"""
        self.results("item5", mode="v2", want=4 * len(PASSES))

    def test_item5_v1_answer_is_a_question_handoff(self):
        """waiting-answered item5 — v1 console: an answer that is a question reaches the lead as a question back with how to reply"""
        self.results("item5", mode="v1", want=len(PASSES))

    def test_item6_every_question_on_the_card(self):
        """waiting-answered item6 — every question on the card with its default and its own box; drafts survive re-reads; Send N answers sends one numbered answer, empty keeps the default (v1 inline, v2 lines)"""
        self.results("item6", want=3 * 2 * len(PASSES))


if __name__ == "__main__":
    unittest.main()
