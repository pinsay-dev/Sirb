"""qa acceptance checks of the floor crew (work folder 2026-11-25-company-floor-crew, REQUEST.md): a throwaway v2
product (qa_dispatch_kit.Product: temp folders, stub tools, no model ever called) whose media seat is under contract
to a throwaway agency home, served by its own `company serve` on a free port (never :8795). The agency's live runs are
fake: `sleep` processes with run records written the way `agency run` writes them (`<home>/runs/<pid>.json`); no
`agency run` and no model. Four runs for this product's client (motion-builder ×2, qc, designer → the creative
director's pad), one for another client, one finished. Playwright (qa_floor_crew_console.mjs) watches the floor:
- AC1 rings: each crew role running for this client glows, one ring per live run; other clients' runs never show.
- AC2 no task names under the roles: a role's name carries only `· N`; no drawn text holds a task title.
- AC3 click: clicking a crew icon lists its tasks (full view: the side panel; inline: the info card) with the task
  heading, the agency brief, the elapsed time and the model; a hosted role's card names the real role.
- AC4 Tasks · N and the Follow picker count and list the crew runs.
- AC5 a finished run (its process ends) drops off within one desks poll.
- AC6 the agency module off: no crew pad, no crew row, nothing lit.
- AC7 the agency is separate: a crew line ends at MEDIA, never at YOU; MEDIA is lit while its crew works, holds their
  cards, and its line goes to whoever asked for the brief (REQUEST.md, the CEO's later must-haves): the brief's
  `From: owner` → YOU; a brief naming a hand-off → that hand-off's from-role (qa), even with lead (MEDIA's org-chart
  manager) working; no `From:` → the org-chart line (lead) only (re-check of QA-BUG-01).
English and Arabic (RTL), light and dark, inline and full view, 1440 and 900 px. Screenshots go to $QA_EVIDENCE (the
work folder's qa-evidence/ when the runner runs it), else a temp folder.
Skipped when Playwright for Node is not found ($QA_PLAYWRIGHT = the `playwright` package folder overrides).
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

import qa_dispatch_kit as kit
from test_floor_crew import record, sleeper
from test_qa_dispatcher_console import find_playwright
from test_qa_dispatcher_serve import Console, free_port

HERE = os.path.dirname(os.path.realpath(__file__))
CLIENT = "qaclient"
WF = "2026-11-25-clickup-howto"
TASKS = {"AS03": "AS03: build the hook scene", "AS04": "AS04: build the outro", "QC03": "QC03: check the cut",
         "CD01": "CD01: pick the look", "AU01": "AU01: other client's mix", "AS09": "AS09: finished render"}
BRIEF = "Brief: ClickUp how-to video"
BRIEF_HEAD = "Status: in progress\nClient: %s · From: %%s · Created: 2026-11-25 · Picked up: 2026-11-25\n" % CLIENT


class FloorCrewConsole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = find_playwright()
        if not cls.pw:
            raise unittest.SkipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        cls.prod = prod = kit.Product(tag="floorcrew")
        cls.console = None
        cls.procs = []
        cls.home = os.path.realpath(tempfile.mkdtemp(prefix="qa-agency-home-"))
        cls.media = os.path.realpath(tempfile.mkdtemp(prefix="qa-agency-media-"))
        try:
            cls._agency()
            cls.console = Console(prod, free_port(), os.path.join(prod.stubs, "serve.log"))
            cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="company-floorcrew-evidence-")
            os.makedirs(cls.evidence, exist_ok=True)
            cls.desks_on = cls.console.get("/api/desks")
            cls.checks = cls._browser("on")
            cls.console.call("PUT", "/api/settings", {"modules": {"agency": False}})
            cls.desks_off = cls.console.get("/api/desks")
            cls.checks += cls._browser("off")
            cls._asker()
            with open(os.path.join(cls.evidence, "floor-crew-checks.json"), "w") as f:
                json.dump(cls.checks, f, indent=1, ensure_ascii=False)
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _agency(cls):
        wf = os.path.join(cls.media, "agency", "work", WF, "tasks")
        os.makedirs(wf)
        with open(os.path.join(os.path.dirname(wf), "BRIEF.md"), "w") as f:
            f.write("<!-- brief -->\n# %s\n\n%s\nbody\n" % (BRIEF, BRIEF_HEAD % "owner"))
        for tid, title in TASKS.items():
            with open(os.path.join(wf, tid + ".md"), "w") as f:
                f.write("Tier: low\n\n# %s\n" % title)
        os.makedirs(os.path.join(cls.prod.root, "company", "contracts"))
        with open(os.path.join(cls.prod.root, "company", "contracts", "media.yml"), "w") as f:
            f.write("role: media\nagency: %s\nclient: %s\nmedia_repo: %s\n" % (cls.home, CLIENT, cls.media))
        cfg = cls.prod.cfg()
        cfg["roles"]["media"] = {"contract": "company/contracts/media.yml"}
        with open(os.path.join(cls.prod.root, "company", "company.yml"), "w") as f:
            yaml.safe_dump(cfg, f, sort_keys=False)
        tf = lambda tid: os.path.join(wf, tid + ".md")  # noqa: E731
        cls.pids = {}
        for i, (tid, role, client) in enumerate((("AS03", "motion-builder", CLIENT), ("AS04", "motion-builder", CLIENT),
                                                 ("QC03", "qc", CLIENT), ("CD01", "designer", CLIENT),
                                                 ("AU01", "audio", "otherco"))):
            p = sleeper(900)
            cls.procs.append(p)
            record(cls.home, p, client=client, role=role, task_file=tf(tid), started="2026-11-25T10:0%d:00.000Z" % i)
            cls.pids[tid] = p.pid
        done = sleeper(0)
        done.wait()
        record(cls.home, done, client=CLIENT, role="writer", task_file=tf("AS09"))   # finished: its record stayed

    @classmethod
    def _brief(cls, head):
        with open(os.path.join(cls.media, "agency", "work", WF, "BRIEF.md"), "w") as f:
            f.write("<!-- brief -->\n# %s\n\n%sbody\n" % (BRIEF, head))

    @classmethod
    def _asker(cls):
        """The agency module on again, lead (MEDIA's org-chart manager) working, and a brief that names a hand-off
        from qa; then the same brief with no From: line (requester unknown → the org-chart line)."""
        import state_cmds
        cls.console.call("PUT", "/api/settings", {"modules": {"agency": True}})
        cls.prod.fake_open_run(role="lead")
        with cls.prod.open() as p:
            cls.handoff = state_cmds.handoff(p, "lead", "A ClickUp how-to video for the help pages", "qa")["id"]
        cls._brief(BRIEF_HEAD % ("pm (%s)" % cls.handoff))
        cls.desks_asker = cls.console.get("/api/desks")
        cls.checks += cls._browser("asker", want="qa|media", asker="qa")
        cls._brief("Client: %s · Created: 2026-11-25\n" % CLIENT)
        cls.desks_unknown = cls.console.get("/api/desks")
        cls.checks += cls._browser("unknown", want="lead|media", asker=None)

    @classmethod
    def _browser(cls, phase, want="ceo|media", asker="ceo"):
        params = {"base": "http://127.0.0.1:%d" % cls.console.port, "product": cls.prod.name, "kit": kit.KIT,
                  "evidence": cls.evidence, "playwright": cls.pw, "phase": phase, "tasks": TASKS, "brief": BRIEF,
                  "pids": cls.pids, "chromium": os.environ.get("QA_CHROMIUM"),
                  "want": want, "asker": asker}
        pf = os.path.join(cls.prod.stubs, "params-%s.json" % phase)
        with open(pf, "w") as f:
            json.dump(params, f)
        r = subprocess.run(["node", os.path.join(HERE, "qa_floor_crew_console.mjs"), pf], capture_output=True,
                           text=True, timeout=900)
        assert r.returncode == 0, "the browser script failed:\n" + r.stderr[-3000:]
        return json.loads(r.stdout.strip().splitlines()[-1])["checks"]

    @classmethod
    def _close(cls):
        for p in cls.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        if getattr(cls, "console", None):
            cls.console.stop()
        cls.prod.close()
        shutil.rmtree(cls.home, True)
        shutil.rmtree(cls.media, True)

    @classmethod
    def tearDownClass(cls):
        cls._close()

    def results(self, prefix):
        got = [c for c in self.checks if c["name"].startswith(prefix)]
        self.assertTrue(got, "no browser check named %s*" % prefix)
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)

    def test_ac1_api_only_live_runs_of_this_client(self):
        """floor-crew AC1 — /api/desks: this client's live crew runs on crew:<role> desks; other client and finished runs absent"""
        crew = {k: [r["title"] for r in v.get("runs", [])] for k, v in self.desks_on["roles"].items()
                if k.startswith("crew:")}
        self.assertEqual({k: sorted(v) for k, v in crew.items() if v},
                         {"crew:motion-builder": [TASKS["AS03"], TASKS["AS04"]], "crew:qc": [TASKS["QC03"]],
                          "crew:designer": [TASKS["CD01"]]})
        for r in sum((v.get("runs", []) for v in self.desks_on["roles"].values()), []):
            self.assertNotEqual(r.get("client"), "otherco")
            self.assertNotEqual(r.get("title"), TASKS["AS09"])

    def test_ac1_rings(self):
        """floor-crew AC1 — each crew role running for this client glows with one ring per run; other clients' runs stay dark"""
        self.results("rings ")

    def test_ac2_no_task_names(self):
        """floor-crew AC2 — no task names written under the roles: only `· N` after the name"""
        self.results("names ")

    def test_ac3_click_lists_tasks(self):
        """floor-crew AC3 — clicking a crew icon lists its tasks (panel in full view, info card inline): heading, brief, elapsed, model"""
        self.results("click ")

    def test_ac4_tasks_count_and_picker(self):
        """floor-crew AC4 — Tasks · N counts the crew runs and the Follow picker lists them"""
        self.results("count ")

    def test_ac5_finished_run_drops_off(self):
        """floor-crew AC5 — a crew run whose process ends drops its ring within one desks poll"""
        self.results("drop ")

    def test_ac6_module_off(self):
        """floor-crew AC6 — the agency module off: no crew rows in /api/desks, no crew pad lit or drawn"""
        self.assertFalse([k for k, v in self.desks_off["roles"].items() if k.startswith("crew:") and v.get("runs")])
        self.results("off ")

    def test_ac7_crew_lines_end_at_media(self):
        """floor-crew AC7 — a crew line ends at MEDIA, never at YOU, lead or pm"""
        self.results("lines ")

    def test_ac7_media_lit_shows_requester(self):
        """floor-crew AC7 — MEDIA is lit as working while its crew runs, with a line to whoever asked (REQUEST.md, the CEO's later must-have)"""
        self.results("media ")

    def test_ac7_media_holds_crew_cards(self):
        """floor-crew AC7 — clicking MEDIA lists its crew's tasks, each naming its crew role and who asked"""
        self.results("mediaclick ")

    def test_ac7_requester_api(self):
        """floor-crew AC7 — /api/desks: each crew run carries who asked (From: owner → ceo; a hand-off → its from-role; none → unknown)"""
        def req(d):
            return sorted({r.get("requester") for k, v in d["roles"].items() if k.startswith("crew:")
                           for r in v.get("runs", [])}, key=str)
        self.assertEqual(req(self.desks_on), ["ceo"])
        self.assertEqual(req(self.desks_asker), ["qa"])
        self.assertEqual(req(self.desks_unknown), [None])

    def test_ac7_line_to_handoff_sender(self):
        """floor-crew AC7 — a brief naming a hand-off: MEDIA's line goes to its sender (qa), not to working lead"""
        self.results("asker ")

    def test_ac7_org_chart_fallback(self):
        """floor-crew AC7 — requester unknown: MEDIA's line falls back to the org chart (lead) only"""
        self.results("unknown ")


if __name__ == "__main__":
    unittest.main()
