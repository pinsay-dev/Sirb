"""qa: browser acceptance checks for work folder 2026-11-30-company-start-ui (QA-PLAN.md AC10-AC11; AC12, AC14 at the re-check).

The console's "Start a company" wizard, walked one step at a time on a throwaway React Native repo (marks, Back /
Next / Skip, Edit from the review, a language switch that keeps the answers, Create → Get started), and the same
Create compared file by file with `company start --answers … --yes`; an empty repo in English and Arabic, light and
dark, at 900, 1440 and 1920x1080 and with reduced motion; and the hire wizard's marks (db-architect). Titles:
`start-ui AC<n> — <criterion>`.

Throwaway folders only, each served by `company serve` on a free port (never :8795), a PATH whose only AI tools are
qa's fakes (agy and opencode "installed"; no model is ever called), driven by Playwright for Node
(qa_start_ui_console.mjs). Screenshots go to $QA_EVIDENCE, else a temp folder. Skipped when Playwright for Node is
not found ($QA_PLAYWRIGHT = the `playwright` package folder; $QA_CHROMIUM = a Chromium binary).
One file: cd company/tests && python3 -m unittest test_qa_start_ui_console
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import subprocess
import shutil
import tempfile
import unittest

import yaml

import qa_windows_kit as k
from test_qa_one_family import Console
from test_qa_one_family_console import find_playwright
from test_qa_start_ui import RN_REPO, SYS_PATH, read

HERE = os.path.dirname(os.path.realpath(__file__))


def repo(box, name, files, e):
    p = os.path.join(box, name)
    os.makedirs(p)
    k.git("init", "-q", "-b", "main", p, e=e)
    for rel, text in files.items():
        f = os.path.join(p, rel)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(text)
    return p


def tree(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != ".git" and os.path.join(dp, d) != os.path.join(root, "company", ".dispatch")]
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, encoding="utf-8", errors="replace") as fh:
                out[os.path.relpath(p, root)] = fh.read().replace(root, "<ROOT>")
    return out


class ConsoleStartUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.box = os.path.realpath(k.tmp("qa-start-ui-console-"))
        cls.consoles = []
        try:
            home = os.path.join(cls.box, "home")
            os.makedirs(os.path.join(home, ".claude"))
            fakebin = k.fake_tools(os.path.join(cls.box, "fakebin"))
            for t in k.TOOLS:
                if t not in ("agy", "opencode"):
                    os.remove(os.path.join(fakebin, t))
            cls.e = k.env(home, extra={"PATH": fakebin + os.pathsep + SYS_PATH})
            cls.walk = repo(cls.box, "bakery", RN_REPO, cls.e)
            empty = repo(cls.box, "empty", {}, cls.e)
            hired = repo(cls.box, "hired", RN_REPO, cls.e)
            r = k.co(["start", "--yes"], hired, cls.e)
            assert r.returncode == 0, r.stdout + r.stderr
            bases = {}
            for name, p in (("walk", cls.walk), ("empty", empty), ("hired", hired)):
                c = Console(p, cls.e)
                cls.consoles.append(c)
                bases[name] = c.base
            # AC14: a machine whose owner ran `company fonts arabic <their folder>` (machine state, shared by every
            # product on it): two products, each with its own console on its own port. The "Thmanyah" files are
            # the kit's own Noto woff2 under Thmanyah's names (the real font is never copied into a test).
            noto = os.path.join(k.KIT, "ui", "assets", "noto-sans-arabic")
            fdir = os.path.join(cls.box, "thmanyah-woff2")
            os.makedirs(fdir)
            for w in ("Light", "Regular", "Medium", "Bold", "Black"):
                n = {"Medium": 500, "Bold": 700, "Black": 700}.get(w, 400)
                shutil.copy(os.path.join(noto, "noto-sans-arabic-%d.woff2" % n),
                            os.path.join(fdir, "thmanyahsans-%s.woff2" % w))
            fe = dict(cls.e, COMPANY_STATE_DIR=os.path.join(cls.box, "font-machine-state"))
            r = k.co(["fonts", "arabic", fdir], cls.box, fe)
            assert r.returncode == 0, r.stdout + r.stderr
            for name in ("font_first", "font_second"):
                p = repo(cls.box, name, RN_REPO, fe)
                r = k.co(["start", "--yes"], p, fe)
                assert r.returncode == 0, r.stdout + r.stderr
                c = Console(p, fe)
                cls.consoles.append(c)
                bases[name] = c.base
            cls.bases = bases
            cls.setup = cls.consoles[0].api("GET", "setup")[1]
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-start-ui-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            pf = os.path.join(cls.box, "params.json")
            with open(pf, "w") as f:
                json.dump(dict(bases, kit=k.KIT, evidence=cls.evidence, playwright=cls.pw,
                               chromium=os.environ.get("QA_CHROMIUM")), f)
            r = subprocess.run(["node", os.path.join(HERE, "qa_start_ui_console.mjs"), pf], capture_output=True,
                               text=True, encoding="utf-8", timeout=900)
            assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
            out = json.loads(r.stdout.strip().splitlines()[-1])
            cls.checks, cls.body = out["checks"], out["body"]
            with open(os.path.join(cls.evidence, "start-ui-console-checks.json"), "w", encoding="utf-8") as f:
                json.dump(out, f, indent=1, ensure_ascii=False)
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

    def failed(self, prefix):
        got = [c for c in self.checks if c["name"].startswith(prefix)]
        self.assertTrue(got, "no check named %s…" % prefix)
        return ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]

    def test_ac10_wizard_walk(self):
        """start-ui AC10 — the console walks the CEO through Start a company one step at a time, every answer marked, Back / Next / Skip / Edit, en↔ar keeps the answers, Create lands on Get started"""
        self.assertEqual(self.failed("ac10 opens"), [])
        self.assertEqual(self.failed("ac10 product"), [])
        self.assertEqual(self.failed("ac10 tools"), [])
        self.assertEqual(self.failed("ac10 lead step"), [])
        self.assertEqual(self.failed("ac10 one role"), [])
        self.assertEqual(self.failed("ac10 Skip"), [])
        self.assertEqual(self.failed("ac10 Arabic"), [])
        self.assertEqual(self.failed("ac10 nothing written"), [])

    def test_ac10_create_equals_cli(self):
        """start-ui AC10 — what the wizard's Create wrote equals company start --answers <the same answers> --yes, and PRODUCT.md is the draft it showed"""
        self.assertTrue(self.body, "the wizard sent no Create")
        b = self.body
        self.assertEqual((b["product"], b["providers"], b["lead_family"]), ("Bakery", ["opencode", "agy", "claude"],
                                                                          "claude"))
        self.assertEqual(b["roles"]["lead"]["3"], "auth, payments, the data layer")
        self.assertNotIn("qa", b["roles"])
        self.assertEqual(b["product_md"], self.setup["product_md"]["text"].replace("# Product: bakery",
                                                                                  "# Product: Bakery", 1))
        twin = repo(self.box, "twin", RN_REPO, self.e)
        ans = os.path.join(self.box, "answers.yml")
        with open(ans, "w", encoding="utf-8") as f:
            yaml.safe_dump({"product": b["product"], "providers": b["providers"], "lead_family": b["lead_family"],
                            "roles": {r: {int(n): v for n, v in a.items()} for r, a in b["roles"].items()}}, f,
                           allow_unicode=True)
        r = k.co(["start", "--answers", ans, "--yes"], twin, self.e)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a, c = tree(self.walk), tree(twin)
        self.assertEqual(sorted(a), sorted(c))
        for rel in a:
            if rel != "PRODUCT.md":
                self.assertEqual(a[rel], c[rel], rel)
        self.assertEqual(read(self.walk, "PRODUCT.md"), b["product_md"].rstrip("\n") + "\n")

    def test_ac10_empty_repo_looks(self):
        """start-ui AC10 — an empty repo: no guess shown as a fact, build/test say the lead sets them, en/ar × light/dark, 900 / 1440 / 1920x1080, reduced motion"""
        self.assertEqual(self.failed("ac10 empty repo"), [])
        self.assertEqual(self.failed("ac10 layout"), [])

    def test_ac11_hire_wizard_marks(self):
        """start-ui AC11 — the hire wizard marks every pre-filled answer and says Your answer once it is changed, en/ar"""
        self.assertEqual(self.failed("ac11 hire wizard"), [])


    def test_ac12_hire_wizard_arabic(self):
        """start-ui AC12 — in Arabic, the hire wizard shows every role's description and questions in Arabic"""
        self.assertEqual(self.failed("ac12 hire wizard in Arabic"), [])

    def test_ac12_no_agent_instructions(self):
        """start-ui AC12 — no wizard question carries the agents' notes ("(offer what you detect)", "(offer …)"), in English or Arabic, start or hire"""
        self.assertEqual(self.failed("ac12 no agent notes"), [])

    def test_ac12_team_cards_arabic(self):
        """start-ui AC12 — in Arabic, the Team page's role cards show every role's description in Arabic"""
        self.assertEqual(self.failed("ac12 team cards in Arabic"), [])

    def test_ac14_thmanyah_in_dialogs_every_console(self):
        """start-ui AC14 — with company fonts arabic set on the machine, Thmanyah Sans is the font of the hire dialog's labels, inputs, textareas and buttons on every product's console (a second product on its own port too)"""
        self.assertNotEqual(self.bases["font_first"], self.bases["font_second"])
        self.assertEqual(self.failed("ac14 Thmanyah"), [])

    def test_ac14_noto_without_setting(self):
        """start-ui AC14 — with no font set, the console loads the bundled Noto Sans Arabic from itself in the dialogs and inputs (no Thmanyah, no outside request)"""
        self.assertEqual(self.failed("ac14 Noto"), [])

if __name__ == "__main__":
    unittest.main()
