"""qa acceptance checks of the floor talk (work folder 2026-11-23-company-floor-talk, REQUEST.md items 1 and 2): a
throwaway v2 product (qa_dispatch_kit.Product: temp folders, stub tools, no model ever called) served by its own
`company serve` on a free port (never :8795), with fake hand-offs, asks and answers recorded while the page is open
(qa_floor_talk_fire.py) and the floor watched frame by frame by Playwright (qa_floor_talk_console.mjs):
- AC1 both ends glow: sender and receiver get is-on + is-talk while the arc flies and holds, and go dark in the same
  frame as the arc starts to fade; an open ask about running work keeps both lit until answered; reduced motion: no
  arc, the ends still glow.
- AC2 the toast: the bottom talk line is gone; a toast says who → who (both symbols, names, the kind, the title), sits
  at the stage's start side (full view: bottom, above the bar; inline: top), lives ~6 s + 0.3 s fade, hover and focus
  hold it, Escape and the close button dismiss it, at most 3 at once (the oldest goes), aria-live polite, no slide
  under reduced motion; QA-BUG-01: three held two-line toasts cover no role (pad, name, symbol, shown ring) and take
  none of its clicks, the empty region takes no clicks, and each title's lang follows its own script.
English and Arabic (RTL), light and dark, inline and full view, 900 / 1440 px and 1920x1080. Screenshots go to
$QA_EVIDENCE (the work folder's qa-evidence/ when the runner runs it), else a temp folder.
Skipped when Playwright for Node is not found ($QA_PLAYWRIGHT = the `playwright` package folder overrides).
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import subprocess
import tempfile
import unittest

import qa_dispatch_kit as kit
from test_qa_dispatcher_console import find_playwright
from test_qa_dispatcher_serve import Console, free_port

HERE = os.path.dirname(os.path.realpath(__file__))


class FloorTalkConsole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.prod = prod = kit.Product(tag="floortalk")
        cls.console = None
        try:
            fid = prod.feature()
            prod.fake_open_run(role="pm", work=kit.WORK)   # running work, so an ask about it stays lit until answered
            cls.console = Console(prod, free_port(), os.path.join(prod.stubs, "serve.log"))
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="company-floortalk-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            params = {"base": "http://127.0.0.1:%d" % cls.console.port, "product": prod.name, "root": prod.root,
                      "kit": kit.KIT, "evidence": cls.evidence, "playwright": cls.pw, "fid": fid,
                      "chromium": os.environ.get("QA_CHROMIUM")}
            pf = os.path.join(prod.stubs, "params.json")
            with open(pf, "w") as f:
                json.dump(params, f)
            r = subprocess.run(["node", os.path.join(HERE, "qa_floor_talk_console.mjs"), pf], capture_output=True,
                               text=True, timeout=900)
            assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
            cls.checks = json.loads(r.stdout.strip().splitlines()[-1])["checks"]
            with open(os.path.join(cls.evidence, "floor-talk-checks.json"), "w") as f:
                json.dump(cls.checks, f, indent=1)
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _close(cls):
        if getattr(cls, "console", None):
            cls.console.stop()
        cls.prod.close()

    @classmethod
    def tearDownClass(cls):
        cls._close()

    def results(self, prefix):
        got = [c for c in self.checks if c["name"].startswith(prefix)]
        self.assertTrue(got, "no browser check named %s*" % prefix)
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)

    def test_ac1_both_ends_glow(self):
        """floor-talk AC1 — sender and receiver glow for the arc's life and fade together (en/ar, light/dark, inline/full, 900/1440/1920, reduced motion)"""
        self.results("glow ")

    def test_ac1_open_ask(self):
        """floor-talk AC1 — an open ask about running work keeps both ends lit until answered"""
        self.results("open ask")

    def test_ac2_toast_looks(self):
        """floor-talk AC2 — the toast: who → who, both symbols, kind, title, dismiss, polite region, start side, no slide under reduced motion"""
        self.results("toast ")

    def test_ac2_toasts_clear_of_roles(self):
        """floor-talk AC2 — QA-BUG-01: 3 held two-line toasts cover no role's pad, name, symbol or ring and take none of its clicks (1920/1440/900, inline/full, en/ar)"""
        self.results("cover ")

    def test_ac2_title_lang(self):
        """floor-talk AC2 — the toast title's lang follows its own script (an Arabic title in the English console is lang=ar, and the reverse)"""
        self.results("lang ")

    def test_ac2_toast_life(self):
        """floor-talk AC2 — ~6 s then a 0.3 s fade; hover and focus hold it; Escape and close dismiss; at most 3"""
        for p in ("life 6s", "hover pauses", "focus pauses", "click dismisses", "max 3"):
            self.results(p)


if __name__ == "__main__":
    unittest.main()
