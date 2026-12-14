"""qa acceptance check of the console for "one family" (work folder 2026-11-22-company-windows, PLAN.md § One family,
D11): on a product whose only tool is Claude Code, Seats shows the top notice and the reviewer's check-cell note,
Suggest says a second family is recommended, and Get started shows the note under the Seats step; with two families
none of them. English and Arabic (RTL), light and dark, 1440 px, and Arabic at 900 px; no console errors.

Throwaway products (test_qa_one_family.product), each served by `company serve` on a free port (never :8795), driven
by Playwright for Node (qa_one_family_console.mjs). Screenshots go to $QA_EVIDENCE, else a temp folder.
Skipped when Playwright for Node is not found ($QA_PLAYWRIGHT = the `playwright` package folder overrides;
$QA_CHROMIUM = a Chromium binary when Playwright's own browser is not downloaded).
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import qa_windows_kit as k
from test_qa_one_family import Console, product

HERE = os.path.dirname(os.path.realpath(__file__))


def find_playwright():
    node = shutil.which("node")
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


class ConsoleOneFamily(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.root = k.tmp("qa-onefam-ui-")
        cls.consoles = []
        try:
            home = os.path.join(cls.root, "home")
            os.makedirs(os.path.join(home, ".claude"))
            fakebin = k.fake_tools(os.path.join(cls.root, "fakebin"))
            e = k.env(home, path_first=[fakebin])
            products = []
            for name, provs in (("one", ("claude",)), ("two", ("claude", "opencode"))):
                d = os.path.join(cls.root, name)
                os.makedirs(d)
                p, _ = product(d, e, provs)
                c = Console(p, e)
                cls.consoles.append(c)
                products.append({"name": name, "base": c.base, "one": name == "one"})
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-onefam-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            pf = os.path.join(cls.root, "params.json")
            with open(pf, "w") as f:
                json.dump({"products": products, "kit": k.KIT, "evidence": cls.evidence, "playwright": cls.pw,
                           "chromium": os.environ.get("QA_CHROMIUM")}, f)
            r = subprocess.run(["node", os.path.join(HERE, "qa_one_family_console.mjs"), pf], capture_output=True,
                               text=True, encoding="utf-8", timeout=600)
            assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
            cls.checks = json.loads(r.stdout.strip().splitlines()[-1])["checks"]
            with open(os.path.join(cls.evidence, "onefam-console-checks.json"), "w", encoding="utf-8") as f:
                json.dump(cls.checks, f, indent=1, ensure_ascii=False)
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _close(cls):
        for c in cls.consoles:
            c.close()
        k.rm(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._close()

    def failed(self, prefix):
        got = [c for c in self.checks if c["name"].startswith(prefix)]
        self.assertTrue(got, "no check named %s…" % prefix)
        return ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]

    def test_of7_seats_notice_and_check_cell(self):
        """one-family OF7 — Seats: the one-family notice and the reviewer's check-cell note, en/ar, light/dark; none with two families"""
        self.assertEqual(self.failed("seats "), [])
        self.assertEqual(self.failed("seats-900 "), [])

    def test_of7_suggest_recommends_a_second_family(self):
        """one-family OF7 — Suggest says the reviewer runs on the lead's family and a second family is recommended, en/ar"""
        self.assertEqual(self.failed("suggest "), [])

    def test_of7_get_started_note(self):
        """one-family OF7 — Get started: the note under the Seats step on one family, none with two, en/ar, light/dark"""
        self.assertEqual(self.failed("start "), [])


if __name__ == "__main__":
    unittest.main()
