"""qa: re-check of work folder 2026-11-30-company-waiting-answered, item 3 (the CEO: "Yes, make it default") and
QA-BUG-01, on main.

Item 3: a new company starts on recorded state (v2): `company start` and the console's Create make the product's
local data repo (default ~/company-data/<slug>, `git init`, no remote), record `state: v2`, link company/work and
company/handoffs, add data access, so the dispatcher, the live floor and the live console work from the first minute.
The files-only opt-out stays (`company start --files`, the Advanced checkbox on Review). Existing v1 products are
untouched; the console shows v1 owners one line on how to switch (`company state import`, then
`company state switch --yes`).
QA-BUG-01: `company state switch --yes` never stops halfway on a product made by `company start` with no tracked
company/handoffs.

Throwaway HOME, state dir and folders only; COMPANY_DATA_HOME is unset so the real default (~/company-data under the
throwaway HOME) is what is checked. Consoles on free ports (never :8795); PATH's only AI tools are qa's fakes; no
model is ever called. The browser part (qa_start_v2_console.mjs, Playwright for Node) is skipped when Playwright is
not found ($QA_PLAYWRIGHT = the `playwright` package folder; $QA_CHROMIUM = a Chromium binary); screenshots go to
$QA_EVIDENCE, else a temp folder.
One file: cd company/tests && python3 -m unittest test_qa_start_v2_default
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import subprocess
import tempfile
import time
import unittest
import http.client

import yaml

import qa_windows_kit as k
from test_qa_one_family import Console
from test_qa_one_family_console import find_playwright
from test_qa_start_ui import SYS_PATH

HERE = os.path.dirname(os.path.realpath(__file__))
HINT_EN = "company state import, then company state switch --yes"


def make_env(box):
    home = os.path.join(box, "home")
    os.makedirs(os.path.join(home, ".claude"), exist_ok=True)
    fakebin = k.fake_tools(os.path.join(box, "fakebin"))
    e = k.env(home, extra={"PATH": fakebin + os.pathsep + SYS_PATH, "COMPANY_DISPATCH_TICK_S": "1"})
    e.pop("COMPANY_DATA_HOME", None)   # the real default: ~/company-data under the throwaway HOME
    return home, e


def repo(box, name, e):
    p = os.path.join(box, name)
    os.makedirs(p)
    k.git("init", "-q", "-b", "main", p, e=e)
    k.git("commit", "-q", "--allow-empty", "-m", "init", cwd=p, e=e)
    return p


def answers(box, product, **extra):
    f = os.path.join(box, "answers-%s.yml" % product.replace(" ", "-"))
    with open(f, "w", encoding="utf-8") as fh:
        yaml.safe_dump(dict({"product": product, "providers": ["claude"], "lead_family": "claude", "roles": {}},
                            **extra), fh, allow_unicode=True)
    return f


def cfg(p):
    with open(os.path.join(p, "company", "company.yml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def ok(r):
    assert r.returncode == 0, "exit %d\n%s\n%s" % (r.returncode, r.stdout[-2000:], r.stderr[-2000:])
    return r


def stream_status(c):
    """GET /api/stream on console `c` with its token: 200 (the live stream) or 204 (this server has none)."""
    h = http.client.HTTPConnection("127.0.0.1", c.port, timeout=10)
    try:
        h.request("GET", "/api/stream", headers={"X-Company-Token": c.token, "Origin": c.base})
        return h.getresponse().status
    finally:
        h.close()


class StartV2Cli(unittest.TestCase):
    """CLI and API: what `company start` makes, and the v1 products it leaves alone."""

    def setUp(self):
        self.box = os.path.realpath(k.tmp("qa-start-v2-"))
        self.addCleanup(k.rm, self.box)
        self.home, self.e = make_env(self.box)
        self.data_home = os.path.join(self.home, "company-data")

    def co(self, args, cwd):
        return k.co(args, cwd, self.e)

    def test_item3_start_makes_a_v2_company(self):
        """waiting-answered item3 — company start: data repo ~/company-data/<slug> (git, no remote), state: v2, links, data access, board = decisions, doctor + sync ok"""
        p = repo(self.box, "shop", self.e)
        r = ok(self.co(["start", "--answers", answers(self.box, "Nova Shop"), "--yes"], p))
        data = os.path.join(self.data_home, "nova-shop")
        self.assertIn("state: recorded (v2)", r.stdout)
        c = cfg(p)
        self.assertEqual(c.get("state"), "v2")
        self.assertNotIn("data_repo", c)
        self.assertTrue(os.path.isdir(os.path.join(data, ".git")))
        for sub in ("events", "work", "handoffs", "views"):
            self.assertTrue(os.path.isdir(os.path.join(data, sub)), sub)
        self.assertEqual(k.git("remote", cwd=data, e=self.e).stdout.strip(), "")
        self.assertTrue(k.git("log", "--oneline", cwd=data, e=self.e).stdout.strip(), "no first commit in the data repo")
        for rel in ("company/work", "company/handoffs", "company/STATUS.md"):
            self.assertTrue(os.path.islink(os.path.join(p, rel)), rel)
            self.assertTrue(os.path.realpath(os.path.join(p, rel)).startswith(os.path.realpath(data) + os.sep), rel)
        gi = read(os.path.join(p, ".gitignore"))
        for line in ("/company/work", "/company/handoffs", "/company/STATUS.md"):
            self.assertIn(line + "\n", gi)
        board = read(os.path.join(p, "company", "STATUS.md"))
        self.assertIn("## Waiting for you", board)
        self.assertIn("generated", board.lower())
        dirs = json.loads(read(os.path.join(p, ".claude", "settings.local.json")))["permissions"]["additionalDirectories"]
        self.assertEqual([os.path.realpath(d) for d in dirs], [os.path.realpath(data)])
        self.assertIn("/.claude/settings.local.json", read(os.path.join(p, ".git", "info", "exclude")))
        self.assertIn("data access: on", ok(self.co(["data-access"], p)).stdout)
        show = ok(self.co(["state", "show"], p)).stdout
        self.assertIn("state: v2", show)
        self.assertIn("remote: none", show)
        self.assertIn(os.path.realpath(data), os.path.realpath(show.split("data: ", 1)[1].split("\n", 1)[0]))
        self.assertIn("open decisions: ", show)
        self.assertNotIn("open decisions: 0", show)
        self.assertIn("doctor: OK", ok(self.co(["state", "doctor"], p)).stdout)
        self.assertIn("sync: ok", ok(self.co(["sync"], p)).stdout)
        # every agent file the v2 kit writes, and nothing outside the throwaway folders
        self.assertTrue(os.path.isfile(os.path.join(p, ".claude", "agents", "lead.md")))
        self.assertEqual(sorted(os.listdir(self.data_home)), ["nova-shop"])

    def test_item3_dispatcher_and_decisions_work_on_a_new_company(self):
        """waiting-answered item3 — a new company's dispatcher works (CLI + API on/off), its decisions reach Waiting for you and an answer closes one"""
        p = repo(self.box, "shop", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Nova Shop"), "--yes"], p))
        out = ok(self.co(["dispatch"], p)).stdout
        self.assertIn("dispatcher: off", out)
        self.assertNotIn("needs the recorded state", out)
        ok(self.co(["ask", "ceo", "qa: pick the icon set (A or B)?", "--as", "lead"], p))
        ok(self.co(["handoff", "qa", "qa: seed hand-off", "--as", "lead"], p))
        c = Console(p, self.e)
        try:
            st, d = c.api("GET", "dispatch")
            self.assertEqual((st, d["mode"]), (200, "off"), d)
            for mode in ("on", "pause", "off"):
                st, d = c.api("PUT", "dispatch", {"mode": mode})
                self.assertEqual((st, d["mode"]), (200, mode), d)
            self.assertEqual(cfg(p).get("state"), "v2")
            st, w = c.api("GET", "waiting")
            self.assertEqual(st, 200, w)
            mine = [x for x in w if "pick the icon set" in json.dumps(x, ensure_ascii=False)]
            self.assertEqual(len(mine), 1, json.dumps(w, ensure_ascii=False)[:1500])
            self.assertTrue(any("Approve PRODUCT.md" in json.dumps(x) for x in w))
            n = len(w)
            st, a = c.api("POST", "waiting/%s/answer" % mine[0]["id"], {"text": "A"})
            self.assertEqual(st, 200, a)
            st, w = c.api("GET", "waiting")
            open_ = [x for x in w if "pick the icon set" in json.dumps(x, ensure_ascii=False)
                     and not x.get("answered") and x.get("status") not in ("answered", "done")]
            self.assertEqual(open_, [], json.dumps(w, ensure_ascii=False)[:1500])
            self.assertLessEqual(len([x for x in w if not x.get("answered")]), n)
        finally:
            c.close()
        self.assertIn("doctor: OK", ok(self.co(["state", "doctor"], p)).stdout)

    def test_item3_no_data_access_flag(self):
        """waiting-answered item3 — company start --no-data-access: still v2, no settings entry"""
        p = repo(self.box, "shop", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Nova Shop"), "--yes", "--no-data-access"], p))
        self.assertEqual(cfg(p).get("state"), "v2")
        s = os.path.join(p, ".claude", "settings.local.json")
        dirs = json.loads(read(s)).get("permissions", {}).get("additionalDirectories", []) if os.path.exists(s) else []
        self.assertEqual(dirs, [])

    def test_item3_files_opt_out(self):
        """waiting-answered item3 — opt-out: company start --files (and `state: files` in answers) keeps files only; no data repo; dispatcher says how to switch"""
        p = repo(self.box, "shop", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Nova Shop"), "--yes", "--files"], p))
        self.assertNotIn("state", cfg(p))
        self.assertFalse(os.path.exists(os.path.join(self.data_home, "nova-shop")))
        for rel in ("company/STATUS.md",):
            self.assertFalse(os.path.islink(os.path.join(p, rel)))
        self.assertIn("## Waiting for CEO", read(os.path.join(p, "company", "STATUS.md")))
        self.assertFalse(os.path.exists(os.path.join(p, ".claude", "settings.local.json")))
        self.assertIn("state: off", ok(self.co(["state", "show"], p)).stdout)
        q = repo(self.box, "shop2", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Nova Two", state="files"), "--yes"], q))
        self.assertNotIn("state", cfg(q))
        self.assertFalse(os.path.exists(os.path.join(self.data_home, "nova-two")))
        c = Console(p, self.e)
        try:
            st, d = c.api("GET", "dispatch")
            self.assertEqual((st, d["mode"]), (200, "file"), d)
            st, d = c.api("PUT", "dispatch", {"mode": "on"})
            self.assertEqual(st, 409, d)
        finally:
            c.close()

    def test_item3_forced_files_with_a_note(self):
        """waiting-answered item3 — a repo already tracking company/work, or a name with no Latin letters, starts on files with a note"""
        p = repo(self.box, "tracked", self.e)
        f = os.path.join(p, "company", "work", "2026-11-30-x", "REQUEST.md")
        os.makedirs(os.path.dirname(f))
        with open(f, "w") as fh:
            fh.write("# x\n")
        k.git("add", "-A", cwd=p, e=self.e)
        k.git("commit", "-qm", "work", cwd=p, e=self.e)
        r = ok(self.co(["start", "--answers", answers(self.box, "Tracked One"), "--yes"], p))
        self.assertNotIn("state", cfg(p))
        self.assertIn("company state import", r.stdout)
        q = repo(self.box, "arabic", self.e)
        r = ok(self.co(["start", "--answers", answers(self.box, "متجر"), "--yes"], q))
        self.assertNotIn("state", cfg(q))
        self.assertFalse(os.path.exists(self.data_home) and os.listdir(self.data_home))

    def test_item3_existing_v1_untouched(self):
        """waiting-answered item3 — an existing v1 product (work and hand-offs in git) is untouched by refresh, status, start and serve on the new kit"""
        p = repo(self.box, "labshop", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "Lab Shop"), "--yes", "--files"], p))
        for rel in ("company/work/2026-11-30-seed/REQUEST.md", "company/handoffs/2026-11-30-seed.md"):
            f = os.path.join(p, rel)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as fh:
                fh.write("# Seed\n\nStatus: done\n")
        k.git("add", "-A", cwd=p, e=self.e)
        k.git("commit", "-qm", "v1 product", cwd=p, e=self.e)
        yml = read(os.path.join(p, "company", "company.yml"))
        tracked = k.git("ls-files", cwd=p, e=self.e).stdout
        ok(self.co(["refresh"], p))
        ok(self.co(["status"], p))
        ok(self.co(["start", "--answers", answers(self.box, "Lab Shop"), "--yes"], p))
        c = Console(p, self.e)
        try:
            st, d = c.api("GET", "dispatch")
            self.assertEqual((st, d["mode"]), (200, "file"), d)
            st, m = c.api("GET", "meta")
            self.assertEqual(st, 200, m)
        finally:
            c.close()
        self.assertEqual(read(os.path.join(p, "company", "company.yml")), yml)
        self.assertEqual(k.git("ls-files", cwd=p, e=self.e).stdout, tracked)
        for rel in ("company/work", "company/handoffs", "company/STATUS.md"):
            self.assertFalse(os.path.islink(os.path.join(p, rel)), rel)
        self.assertFalse(os.path.exists(os.path.join(self.data_home, "lab-shop")))
        self.assertIn("state: off", ok(self.co(["state", "show"], p)).stdout)

    def test_item3_switch_hint_strings(self):
        """waiting-answered item3 — the v1 dispatcher line tells the owner how to switch, en and ar"""
        for lang in ("en", "ar"):
            with open(os.path.join(k.KIT, "ui", "i18n", "%s.json" % lang), encoding="utf-8") as f:
                s = json.load(f)["dispatch.state.file"]
            self.assertIn("company state import", s, lang)
            self.assertIn("company state switch --yes", s, lang)
        with open(os.path.join(k.KIT, "ui", "i18n", "en.json"), encoding="utf-8") as f:
            self.assertIn(HINT_EN, json.load(f)["dispatch.state.file"])

    def test_bug01_literal_repro_on_a_new_company(self):
        """waiting-answered QA-BUG-01 — the filed repro on main (start, seed work, import, switch): never stops halfway; state stays consistent"""
        p = repo(self.box, "wans", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "WansTwo"), "--yes"], p))
        f = os.path.join(p, "company", "work", "2026-11-30-seed", "REQUEST.md")
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write("# seed\n")
        k.git("add", "-A", cwd=p, e=self.e)
        k.git("commit", "-qm", "seed", cwd=p, e=self.e)
        ok(self.co(["state", "import"], p))
        r = self.co(["state", "switch", "--yes"], p)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertNotIn("git rm", r.stdout + r.stderr)
        if r.returncode != 0:
            self.assertIn("already on `state: v2`", r.stdout + r.stderr)
        self.assertEqual(cfg(p).get("state"), "v2")
        self.assertIn("state: v2", ok(self.co(["state", "show"], p)).stdout)
        self.assertIn("doctor: OK", ok(self.co(["state", "doctor"], p)).stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.data_home, "wanstwo", "work", "2026-11-30-seed", "REQUEST.md")))

    def test_bug01_switch_with_no_handoffs_completes(self):
        """waiting-answered QA-BUG-01 — a files product with tracked work and no company/handoffs: import + switch --yes completes (no work-around)"""
        p = repo(self.box, "wans", self.e)
        ok(self.co(["start", "--answers", answers(self.box, "WansTwo"), "--yes", "--files"], p))
        f = os.path.join(p, "company", "work", "2026-11-30-seed", "REQUEST.md")
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write("# seed\n")
        self.assertFalse(os.path.exists(os.path.join(p, "company", "handoffs")))
        k.git("add", "-A", cwd=p, e=self.e)
        k.git("commit", "-qm", "seed", cwd=p, e=self.e)
        self.assertIn("events:", ok(self.co(["state", "import"], p)).stdout)
        r = ok(self.co(["state", "switch", "--yes"], p))
        self.assertIn("switched: commit", r.stdout)
        self.assertEqual(cfg(p).get("state"), "v2")
        self.assertIn("state: v2", ok(self.co(["state", "show"], p)).stdout)
        self.assertIn("doctor: OK", ok(self.co(["state", "doctor"], p)).stdout)
        data = os.path.join(self.data_home, "wanstwo")
        self.assertTrue(os.path.isfile(os.path.join(data, "work", "2026-11-30-seed", "REQUEST.md")))
        self.assertEqual(k.git("ls-files", "company/work", cwd=p, e=self.e).stdout.strip(), "")
        self.assertEqual(k.git("status", "--porcelain", "--", "company/company.yml", cwd=p, e=self.e).stdout.strip(), "")
        self.assertIn("state: v2", k.git("show", "HEAD:company/company.yml", cwd=p, e=self.e).stdout)


class StartV2Console(unittest.TestCase):
    """Browser: the wizard's Review step, Create → a live v2 console, the files opt-out, a v1 product's switch line."""

    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.box = os.path.realpath(k.tmp("qa-start-v2-console-"))
        cls.consoles = []
        try:
            cls.home, cls.e = make_env(cls.box)
            for t in k.TOOLS:   # agy and opencode "installed", as in the start-ui checks
                if t not in ("agy", "opencode"):
                    os.remove(os.path.join(cls.box, "fakebin", t))
            cls.data_home = os.path.join(cls.home, "company-data")
            cls.roots = {}
            bases = {}
            for name in ("wiz_en", "wiz_ar", "wiz_files"):
                cls.roots[name] = repo(cls.box, name.replace("_", "-"), cls.e)
            v1 = repo(cls.box, "lab-v1", cls.e)
            ok(k.co(["start", "--answers", answers(cls.box, "Lab One"), "--yes", "--files"], v1, cls.e))
            cls.roots["v1"] = v1
            for name, p in cls.roots.items():
                c = Console(p, cls.e)
                cls.consoles.append(c)
                bases[name] = c.base
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-start-v2-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            names = {"wiz_en": "Nova En", "wiz_ar": "Nova Ar", "wiz_files": "Nova Files"}
            params = dict(bases=bases, kit=k.KIT, evidence=cls.evidence, playwright=cls.pw,
                          chromium=os.environ.get("QA_CHROMIUM") or None, names=names,
                          data={n: os.path.join(cls.data_home, v.lower().replace(" ", "-")) for n, v in names.items()},
                          roots=cls.roots, python=k.python_cmd(), company=k.COMPANY_BIN, env=cls.e)
            pf = os.path.join(cls.box, "params.json")
            with open(pf, "w", encoding="utf-8") as f:
                json.dump(params, f, ensure_ascii=False)
            r = subprocess.run(["node", os.path.join(HERE, "qa_start_v2_console.mjs"), pf], capture_output=True,
                               text=True, encoding="utf-8", timeout=900)
            assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
            cls.checks = json.loads(r.stdout.strip().splitlines()[-1])["checks"]
            # control: the same product under a `company serve` started after Create (triage of the live checks)
            c = Console(cls.roots["wiz_en"], cls.e)
            cls.consoles.append(c)
            cls.control = {"stream": stream_status(c)}
            st, d = c.api("PUT", "dispatch", {"mode": "on"})
            t0 = time.time()
            while time.time() - t0 < 12 and not d.get("alive"):
                time.sleep(0.5)
                st, d = c.api("GET", "dispatch")
            cls.control["dispatcher_alive"] = bool(d.get("alive"))
            c.api("PUT", "dispatch", {"mode": "off"})
            cls.checks.append({"name": "control: a serve started after Create", "ok": True, "detail": json.dumps(cls.control)})
            with open(os.path.join(cls.evidence, "start-v2-console-checks.json"), "w", encoding="utf-8") as f:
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

    def failed(self, prefix):
        got = [c for c in self.checks if c["name"].startswith(prefix)]
        self.assertTrue(got, "no browser check named %s…" % prefix)
        return ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]

    def test_item3_wizard_review_shows_the_data_folder(self):
        """waiting-answered item3 — wizard Review: the data repo folder (default ~/company-data/<slug>), change it, refused folders with a reason, Advanced files checkbox; en + ar"""
        self.assertEqual(self.failed("review"), [], "screenshots in " + self.evidence)

    def test_item3_wizard_create_makes_v2(self):
        """waiting-answered item3 — wizard Create: data repo made, state: v2, links, data access"""
        self.assertEqual(self.failed("create"), [])
        for name in ("wiz_en", "wiz_ar"):
            p = self.roots[name]
            self.assertEqual(cfg(p).get("state"), "v2", name)
            self.assertNotIn("data_repo", cfg(p))
            slug = cfg(p)["product"].lower().replace(" ", "-")
            data = os.path.join(self.data_home, slug)
            self.assertTrue(os.path.isdir(os.path.join(data, ".git")), name)
            self.assertEqual(k.git("remote", cwd=data, e=self.e).stdout.strip(), "")
            self.assertTrue(os.path.islink(os.path.join(p, "company", "work")))
            dirs = json.loads(read(os.path.join(p, ".claude", "settings.local.json")))["permissions"]["additionalDirectories"]
            self.assertEqual([os.path.realpath(d) for d in dirs], [os.path.realpath(data)])

    def test_item3_dispatcher_section_after_create(self):
        """waiting-answered item3 — Command center after Create: the dispatcher switch (Off), not "needs v2", and it turns On/Off"""
        self.assertEqual(self.failed("dispatcher"), [])

    def test_item3_live_floor_after_create(self):
        """waiting-answered item3 — the live floor says live and a new decision appears with no reload, right after Create"""
        self.assertEqual(self.failed("live"), [], "screenshots in " + self.evidence)

    def test_item3_control_serve_started_after_create_is_live(self):
        """waiting-answered item3 — control: a `company serve` started after Create has the stream and a ticking dispatcher"""
        self.assertEqual(self.control, {"stream": 200, "dispatcher_alive": True})

    def test_item3_files_opt_out_in_the_wizard(self):
        """waiting-answered item3 — Advanced "files only" in the wizard makes a v1 company and its console says how to switch"""
        self.assertEqual(self.failed("files"), [])
        p = self.roots["wiz_files"]
        self.assertNotIn("state", cfg(p))
        self.assertFalse(os.path.exists(os.path.join(self.data_home, "nova-files")))

    def test_item3_v1_switch_line(self):
        """waiting-answered item3 — an existing v1 product's Command center shows the how-to-switch line (en + ar), no switch control"""
        self.assertEqual(self.failed("v1"), [])

    def test_item3_no_console_errors(self):
        """waiting-answered item3 — no console errors and no sideways scroll on any pass"""
        self.assertEqual(self.failed("pass"), [])


if __name__ == "__main__":
    unittest.main()
