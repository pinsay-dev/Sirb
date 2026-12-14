"""qa: browser acceptance checks for work folder 2026-11-30-company-waiting-answered (REQUEST.md bugs 1-2).

Bug 1: an answered item leaves "Waiting for you" at once, into a quieter Answered strip; the title count and the
filter counts always match what still waits (also while a re-read still returns the answered items: the CEO's case).
Bug 2: long card text is cut at a word with "…", never mid-phrase ("… ML Kit /", "… phase 8;"); the full text is the
hover title and opens with "Show all text".

Two throwaway products made by `company start --answers … --yes` in a temp HOME: one keeps its state in files (v1, the
way a real product was made), one switched to recorded state (v2, `company state switch --yes`). Each is seeded with
three lead decisions (two long, one short) before every pass and served by `company serve` on a free port (never
:8795). Passes: en and ar, 1440 and 900 px, light and dark, half of them with a stale GET /api/waiting (it keeps the
first list). Driven by Playwright for Node (qa_waiting_answered_console.mjs); screenshots go to $QA_EVIDENCE, else a
temp folder. Skipped when Playwright for Node is not found ($QA_PLAYWRIGHT = the `playwright` package folder;
$QA_CHROMIUM = a Chromium binary). No model is ever called.
One file: cd company/tests && python3 -m unittest test_qa_waiting_answered_console
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import qa_windows_kit as k
from test_qa_one_family import Console
from test_qa_one_family_console import find_playwright

HERE = os.path.dirname(os.path.realpath(__file__))
PASSES = [("en", 1440, "light", False), ("ar", 900, "dark", False), ("en", 900, "light", True), ("ar", 1440, "dark", True)]


def texts(n):
    """Pass n's three decisions: the CEO's two cut cards (punctuation and a code span around the 220-character cut)
    and a short one."""
    long1 = ("(pass %d) Pick the font licence for the Arabic glyphs in the try-on screen: Thmanyah (custom, paid) or "
             "Noto Sans Arabic, and which text recognition the camera flow uses for size labels: OFL / ML Kit / "
             "Tesseract / on-device / cloud / none; phase 8; phase 9; the lead holds phase 7 until you answer, then "
             "plans the font swap and the OCR spike together." % n)
    long2 = ("(pass %d) Move the size-chart import to phase 8; it touches the catalog sync, the admin upload and the "
             "nightly job; the plan keeps one builder on it for two days; the change goes in "
             "`apps/admin/src/features/size-chart/import_size_chart_from_csv.ts` and its tests; "
             "or keep it in phase 7 and drop the CSV preview; your call decides the next run." % n)
    short = "(pass %d) Ship the Arabic onboarding copy as written?" % n
    return long1, long2, short


def clear_waiting(status_md):
    with open(status_md, encoding="utf-8") as f:
        t = f.read()
    t = re.sub(r"(## Waiting for CEO[^\n]*\n)(.*?)(?=^## |\Z)", r"\1\n", t, flags=re.M | re.S)
    with open(status_md, "w", encoding="utf-8") as f:
        f.write(t)


class WaitingAnsweredConsole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.box = os.path.realpath(k.tmp("qa-waiting-answered-"))
        cls.consoles = []
        cls.checks = []
        try:
            home = os.path.join(cls.box, "home")
            os.makedirs(home)
            e = cls.e = k.env(home)
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-waiting-answered-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            v1 = cls._product("v1", "WaitOne")
            v2 = cls._product("v2", "WaitTwo")
            cls._to_v2(v2)
            n = 0
            for mode, p in (("v1", v1), ("v2", v2)):
                c = Console(p, e)
                cls.consoles.append(c)
                for lang, width, theme, stale in PASSES:
                    n += 1
                    long1, long2, short = texts(n)
                    cls._seed(mode, p, [long1, short, long2])
                    cls._run(dict(base=c.base, kit=k.KIT, evidence=cls.evidence, playwright=cls.pw,
                                  chromium=os.environ.get("QA_CHROMIUM") or None, mode=mode, lang=lang, width=width,
                                  theme=theme, stale=stale, long=[long1, long2], short=short))
            with open(os.path.join(cls.evidence, "waiting-answered-checks.json"), "w") as f:
                json.dump(cls.checks, f, indent=1, ensure_ascii=False)
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _product(cls, sub, name):
        root = os.path.join(cls.box, sub)
        os.makedirs(root)
        p = k.product(root, cls.e, name=name, providers=("claude",))
        clear_waiting(os.path.join(p, "company", "STATUS.md"))   # only the seeded decisions wait
        k.git("commit", "-qam", "qa: empty Waiting for CEO", cwd=p, e=cls.e)
        return p

    @classmethod
    def _to_v2(cls, p):
        # the switch needs tracked work and hand-offs to move (a fresh start has neither)
        for rel in ("company/work/2026-11-30-seed/REQUEST.md", "company/handoffs/2026-11-30-seed.md"):
            f = os.path.join(p, rel)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as fh:
                fh.write("# Seed\n\nStatus: done\n")
        k.git("add", "-A", cwd=p, e=cls.e)
        k.git("commit", "-qm", "qa: seed", cwd=p, e=cls.e)
        for args in (["state", "import"], ["state", "switch", "--yes"]):
            r = k.co(args, p, cls.e)
            assert r.returncode == 0, "company %s: %s%s" % (" ".join(args), r.stdout[-1500:], r.stderr[-1500:])
        r = k.co(["state", "show"], p, cls.e)
        assert "state: v2" in r.stdout, r.stdout

    @classmethod
    def _seed(cls, mode, p, lines):
        if mode == "v1":
            sp = os.path.join(p, "company", "STATUS.md")
            with open(sp, encoding="utf-8") as f:
                t = f.read()
            add = "".join("- 2026-11-30 lead · %s\n" % s for s in lines)
            t = re.sub(r"(## Waiting for CEO[^\n]*\n)\s*", lambda m: m.group(1) + add + "\n", t, count=1)
            with open(sp, "w", encoding="utf-8") as f:
                f.write(t)
        else:
            for s in lines:
                r = k.co(["ask", "ceo", s, "--as", "lead"], p, cls.e)
                assert r.returncode == 0, r.stdout + r.stderr

    @classmethod
    def _run(cls, params):
        pf = os.path.join(cls.box, "params-%s-%s-%d.json" % (params["mode"], params["lang"], params["width"]))
        with open(pf, "w") as f:
            json.dump(params, f, ensure_ascii=False)
        r = subprocess.run(["node", os.path.join(HERE, "qa_waiting_answered_console.mjs"), pf], capture_output=True,
                           text=True, timeout=300)
        assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
        cls.checks += json.loads(r.stdout.strip().splitlines()[-1])["checks"]

    @classmethod
    def _close(cls):
        for c in getattr(cls, "consoles", []):
            c.close()
        shutil.rmtree(cls.box, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._close()

    def results(self, *needles, mode=None):
        got = [c for c in self.checks if all(n in c["name"] for n in needles)
               and (mode is None or c["name"].startswith("waiting-answered %s " % mode))]
        self.assertTrue(got, "no browser check named %s" % (needles,))
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)
        return got

    def test_every_pass_ran(self):
        """waiting-answered — every pass ran: v1 and v2, en and ar, 1440 and 900, light and dark, stale and live"""
        names = {c["name"].split(":")[0] for c in self.checks}
        self.assertEqual(len(names), 2 * len(PASSES), sorted(names))
        self.assertEqual([c for c in self.checks if c["name"].endswith(": script")], [])
        self.results("direction and labels")
        self.results("no console errors")
        self.results("no sideways scroll")

    def test_bug1_v1_answered_leaves_waiting_at_once(self):
        """waiting-answered bug1 — v1: each answer leaves Waiting for you at once, counts match, Answered strip"""
        self.results("bug1", mode="v1")

    def test_bug1_v2_answered_leaves_waiting_at_once(self):
        """waiting-answered bug1 — v2: each answer leaves Waiting for you at once, counts match, Answered strip"""
        self.results("bug1", mode="v2")

    def test_bug1_stale_reread_keeps_the_count(self):
        """waiting-answered bug1 — the CEO's case: a re-read that still returns answered items never brings them back"""
        self.assertEqual(len(self.results("bug1 stale")), 2 * 2 * 2)

    def test_bug2_cut_at_a_word_full_text_on_hover_and_open(self):
        """waiting-answered bug2 — long card text cut at a word with "…", full text as title and via Show all text"""
        got = self.results("bug2")
        self.assertEqual(len(got), 2 * len(PASSES) * 5)


if __name__ == "__main__":
    unittest.main()
