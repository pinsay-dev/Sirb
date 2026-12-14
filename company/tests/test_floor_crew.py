"""The live floor lights the media agency's crew from the agency's own runs (work folder 2026-11-25-company-floor-crew).
`agency run` keeps `<agency home>/runs/<pid>.json` while its model works and removes it when it ends; /api/desks reads
those read-only (agency_live.crew_runs) and puts the live runs of this product's client on `crew:<role>` desks; the
floor shows them as rings and side-panel cards like a company role's. Never a real model: the model command is a
sleep."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import agency_live  # noqa: E402
import compat  # noqa: E402
import jobs  # noqa: E402
from test_desks import DeskBase  # noqa: E402

KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
UI = os.path.join(KIT, "ui")
SEAT = {"provider": "claude", "family": "claude", "model_id": "claude-haiku-5-5", "tier": "low"}


def sleeper(secs=60):
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%d)" % secs])


def record(home, proc, client="acme", role="motion-builder", task_file=None, started="2026-11-25T10:00:00.000Z",
           **over):
    rec = {"v": 1, "pid": proc.pid, "lstart": None if compat.IS_WIN else jobs.start_time(proc.pid),
           "ctime": compat.started_at(proc.pid), "boot": None if compat.IS_WIN else jobs.boot_id(), "role": role,
           "client": client, "task_file": task_file, "title": None, "workdir": home, "provider": "claude",
           "family": "claude", "model_id": "claude-haiku-5-5", "tier": "low", "started": started}
    rec.update(over)
    os.makedirs(agency_live.runs_dir(home), exist_ok=True)
    path = os.path.join(agency_live.runs_dir(home), "%d.json" % rec["pid"])
    with open(path, "w") as f:
        json.dump(rec, f)
    return path


class Agency:
    """A throwaway agency home and a client media repo with one work folder (brief + task)."""

    def make_agency(self, root):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="agency-home-"))
        self.media = os.path.realpath(tempfile.mkdtemp(prefix="agency-media-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(shutil.rmtree, self.media, True)
        wf = os.path.join(self.media, "agency", "work", "2026-11-25-clickup-howto")
        os.makedirs(os.path.join(wf, "tasks"))
        with open(os.path.join(wf, "BRIEF.md"), "w") as f:
            f.write("<!-- brief -->\n# Brief: ClickUp how-to video\n\nbody\n")
        self.task = os.path.join(wf, "tasks", "AS03.md")
        with open(self.task, "w") as f:
            f.write("Tier: low\n\n## AS03: build the hook scene ##\n")
        os.makedirs(os.path.join(root, "company", "contracts"), exist_ok=True)
        with open(os.path.join(root, "company", "contracts", "media.yml"), "w") as f:
            f.write("# contract\nrole: media\nagency: %s\nclient: acme\nmedia_repo: %s\n" % (self.home, self.media))
        self.procs = []

    def live(self, secs=60):
        p = sleeper(secs)
        self.procs.append(p)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p


def cfg(contract=True, modules=None):
    media = {"contract": "company/contracts/media.yml"} if contract else {"tier": "high"}
    c = {"product": "x", "roles": {"media": media}}
    if modules is not None:
        c["modules"] = modules
    return c


class CrewRunsTest(Agency, unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="crew-root-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.make_agency(self.root)

    def test_contract(self):
        self.assertEqual(agency_live.contract(cfg(), self.root), (self.home, "acme"))
        self.assertIsNone(agency_live.contract(cfg(contract=False), self.root))
        self.assertIsNone(agency_live.contract(cfg(modules={"agency": False}), self.root))  # the console's switch
        self.assertEqual(agency_live.contract(cfg(modules={"agency": True}), self.root), (self.home, "acme"))
        self.assertIsNone(agency_live.contract(cfg(), None))
        os.remove(os.path.join(self.root, "company", "contracts", "media.yml"))
        self.assertIsNone(agency_live.contract(cfg(), self.root))

    def test_live_run_row(self):
        p = self.live()
        record(self.home, p, task_file=self.task)
        rows = agency_live.crew_runs(cfg(), self.root)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual({k: r[k] for k in ("run", "role", "task", "title", "work", "brief", "seat", "family", "tier",
                                            "state", "started", "crew", "client", "item", "phase", "prepare")},
                         {"run": "crew-%d" % p.pid, "role": "crew:motion-builder", "task": "AS03",
                          "title": "AS03: build the hook scene", "work": "2026-11-25-clickup-howto",
                          "brief": "Brief: ClickUp how-to video", "seat": "claude · claude-haiku-5-5",
                          "family": "claude", "tier": "low", "state": "running", "started": "2026-11-25T10:00:00.000Z",
                          "crew": True, "client": "acme", "item": None, "phase": None, "prepare": False})

    def test_requester(self):
        """QA-BUG-01: who asked for the brief (its From:): media's line on the floor goes there. A role-shaped word
        ("Some Person" → "some") passes: the floor draws the line only to a role it shows."""
        rq = agency_live.requester
        ids = {"h-2026-11-25-qa-to-media-howto": "qa", "f-howto": "ceo", "h-2026-11-25-gone": None}
        self.assertEqual([rq("owner"), rq("CEO"), rq("you"), rq("pm"), rq("qa (hand-off)"), rq("media"), rq(""),
                          rq(None), rq("Some Person"), rq("qa (h-2026-11-25-qa-to-media-howto)", ids.get),
                          rq("lead (h-2026-11-25-qa-to-media-howto)", ids.get), rq("f-howto", ids.get),
                          rq("lead (h-2026-11-25-gone)", ids.get), rq("h-2026-11-25-gone", ids.get),
                          rq("pm (h-2026-11-25-x)", lambda i: 1 / 0)],
                         ["ceo", "ceo", "ceo", "pm", "qa", None, None, None, "some", "qa", "qa", "ceo", "lead", None,
                          "pm"])
        bf = os.path.join(os.path.dirname(os.path.dirname(self.task)), "BRIEF.md")
        self.assertIsNone(agency_live.brief_from(bf))                      # no From: line
        with open(bf, "w") as f:
            f.write("# Brief: ClickUp how-to video\n\nStatus: queued\nClient: acme · From: owner · Created: "
                    "2026-11-25 · Picked up:\n")
        self.assertEqual(agency_live.brief_from(bf), "owner")
        p = self.live()
        record(self.home, p, task_file=self.task)
        r = agency_live.crew_runs(cfg(), self.root)[0]
        self.assertEqual((r["brief_from"], r["requester"]), ("owner", "ceo"))

    def test_only_live_runs_of_this_client(self):
        a, b, c = self.live(), self.live(), self.live()
        record(self.home, a, task_file=self.task, started="2026-11-25T10:00:02.000Z")
        record(self.home, b, role="qc", started="2026-11-25T10:00:01.000Z", title="QC03: check the cut")
        record(self.home, c, client="globex")                            # another client
        dead = sleeper(0)
        dead.wait()
        record(self.home, dead)                                           # finished / killed: its pid is gone
        rows = agency_live.crew_runs(cfg(), self.root)
        self.assertEqual([(r["role"], r["title"]) for r in rows],
                         [("crew:qc", "QC03: check the cut"), ("crew:motion-builder", "AS03: build the hook scene")])
        self.assertEqual(agency_live.crew_runs(cfg(modules={"agency": False}), self.root), [])
        self.assertEqual(agency_live.crew_runs(cfg(contract=False), self.root), [])
        b.kill()
        b.wait()
        self.assertEqual([r["role"] for r in agency_live.crew_runs(cfg(), self.root)], ["crew:motion-builder"])

    def test_identity_and_bad_records(self):
        p = self.live()
        path = record(self.home, p)
        if not compat.IS_WIN:
            record(self.home, p, lstart="Thu Jan  1 00:00:00 2026")       # a reused pid: another start time
            self.assertEqual(agency_live.crew_runs(cfg(), self.root), [])
            record(self.home, p, boot="another-boot")                      # a record from an earlier boot
            self.assertEqual(agency_live.crew_runs(cfg(), self.root), [])
        record(self.home, p, role="../etc")                                # never a role id the floor cannot name
        self.assertEqual(agency_live.crew_runs(cfg(), self.root), [])
        with open(path, "w") as f:
            f.write("{not json")
        with open(os.path.join(agency_live.runs_dir(self.home), "notes.txt"), "w") as f:
            f.write("x")
        self.assertEqual(agency_live.crew_runs(cfg(), self.root), [])
        self.assertFalse(agency_live.alive({"pid": True}))
        self.assertFalse(agency_live.alive({"pid": "12"}))

    def test_start_end_record(self):
        path = agency_live.start(self.home, "motion-builder", "acme", SEAT, task_file=self.task, workdir=self.media)
        self.assertEqual(path, os.path.join(self.home, "runs", "%d.json" % os.getpid()))
        with open(path) as f:
            rec = json.load(f)
        self.assertEqual((rec["role"], rec["client"], rec["task_file"], rec["title"], rec["model_id"], rec["pid"]),
                         ("motion-builder", "acme", self.task, "AS03: build the hook scene", "claude-haiku-5-5",
                          os.getpid()))
        with open(os.path.join(self.home, "runs", ".gitignore")) as f:
            self.assertEqual(f.read(), "*\n")
        rows = agency_live.crew_runs(cfg(), self.root)                     # this very process is alive
        self.assertEqual([r["run"] for r in rows], ["crew-%d" % os.getpid()])
        agency_live.end(path)
        self.assertFalse(os.path.exists(path))
        agency_live.end(path)                                              # gone already: fine
        agency_live.end(None)
        p2 = agency_live.start(self.home, "writer", "acme", SEAT, task="Write the hook\nmore")
        with open(p2) as f:
            self.assertEqual(json.load(f)["title"], "Write the hook")
        agency_live.end(p2)

    def test_heading(self):
        # review finding 1: a '#' that ends the title stays; a closing run of '#'s (after a space) goes
        f = os.path.join(self.home, "h.md")
        for text, want in (("# Welcome to C#\n", "Welcome to C#"), ("## AS03: the hook ##\n", "AS03: the hook"),
                           ("intro\n   ### Q&A #\n", "Q&A"), ("####### seven\nno heading\n", None),
                           ("#no space\n", None)):
            with open(f, "w") as fh:
                fh.write(text)
            self.assertEqual(agency_live.heading(f), want, text)
        self.assertIsNone(agency_live.heading(os.path.join(self.home, "missing.md")))


DRIVER = textwrap.dedent("""
    import argparse, importlib.machinery, importlib.util, sys
    loader = importlib.machinery.SourceFileLoader("agency_cli_crew", {bin!r})
    agency = importlib.util.module_from_spec(importlib.util.spec_from_loader("agency_cli_crew", loader))
    loader.exec_module(agency)
    agency.resolve = lambda cfg, role, tier=None: dict({seat!r})
    agency.C.headless_cmd = lambda seat, pf, workdir, args="": {sleep!r}
    a = argparse.Namespace(home={home!r}, role="motion-builder", client="acme", task=None, task_file={task!r},
                           tier=None, workdir={media!r}, dry_run=False)
    agency.cmd_run(a)
""")


class AgencyRunTest(Agency, unittest.TestCase):
    """`agency run` keeps its record while the model command runs and removes it when it ends."""

    def test_record_lives_with_the_run(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="crew-root-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.make_agency(self.root)
        with open(os.path.join(self.home, "agency.yml"), "w") as f:
            f.write("name: Test Agency\nlead_family: claude\nproviders: [claude]\nroles: {producer: {tier: high}, "
                    "motion-builder: {tier: [low, mid]}}\n")
        with open(os.path.join(self.home, "clients.yml"), "w") as f:
            f.write("clients:\n  acme: {name: P, repo: %s, contract: null}\n" % json.dumps(self.media))
        sleep = '"%s" -c "import time; time.sleep(2)"' % sys.executable
        script = DRIVER.format(bin=os.path.join(KIT, "agency", "bin", "agency"), seat=SEAT, sleep=sleep, home=self.home,
                               task=self.task, media=self.media)
        env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
        proc = subprocess.Popen([sys.executable, "-c", script], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: proc.poll() is None and (proc.kill(), proc.wait()))
        path = os.path.join(self.home, "runs", "%d.json" % proc.pid)
        t0 = time.time()
        while not os.path.exists(path) and time.time() - t0 < 10 and proc.poll() is None:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(path), proc.stderr.read() if proc.poll() is not None else "no record")
        rows = agency_live.crew_runs(cfg(), self.root)
        self.assertEqual([(r["role"], r["title"], r["seat"]) for r in rows],
                         [("crew:motion-builder", "AS03: build the hook scene", "claude · claude-haiku-5-5")])
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, err)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(agency_live.crew_runs(cfg(), self.root), [])

    @unittest.skipIf(compat.IS_WIN, "POSIX signals")
    def test_sigterm_removes_the_record(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="crew-root-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.make_agency(self.root)
        with open(os.path.join(self.home, "agency.yml"), "w") as f:
            f.write("name: Test Agency\nlead_family: claude\nproviders: [claude]\n"
                    "roles: {motion-builder: {tier: low}}\n")
        with open(os.path.join(self.home, "clients.yml"), "w") as f:
            f.write("clients:\n  acme: {name: P, repo: %s, contract: null}\n" % json.dumps(self.media))
        script = DRIVER.format(bin=os.path.join(KIT, "agency", "bin", "agency"), seat=SEAT, sleep="sleep 30",
                               home=self.home, task=self.task, media=self.media)
        proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: proc.poll() is None and (proc.kill(), proc.wait()))
        path = os.path.join(self.home, "runs", "%d.json" % proc.pid)
        t0 = time.time()
        while not os.path.exists(path) and time.time() - t0 < 10 and proc.poll() is None:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(path))
        proc.terminate()
        proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 128 + 15)
        self.assertFalse(os.path.exists(path))


class DesksCrewTest(Agency, DeskBase):
    """GET /api/desks: the crew's live runs on `crew:<role>` desks, next to the company's."""

    def write_cfg(self, extra=""):
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {pm: {}, lead: {}, builder: {}, "
                    "qa: {}, media: {tier: high, contract: company/contracts/media.yml}}\nstate: v2\n%s"
                    % (self.name, extra))

    def test_desks(self):
        self.make_agency(self.root)
        self.write_cfg()
        a, b = self.live(), self.live()
        record(self.home, a, task_file=self.task)
        record(self.home, b, task_file=self.task, started="2026-11-25T10:01:00.000Z")
        record(self.home, self.live(), role="designer")
        d = self.desks()
        mb = d["roles"]["crew:motion-builder"]
        self.assertEqual((mb["counts"]["runs"], [r["run"] for r in mb["runs"]]),
                         (2, ["crew-%d" % a.pid, "crew-%d" % b.pid]))
        self.assertTrue(all(r["crew"] and r["title"] == "AS03: build the hook scene" for r in mb["runs"]))
        self.assertEqual(d["roles"]["crew:designer"]["counts"]["runs"], 1)
        self.assertNotIn("motion-builder", d["roles"])
        a.kill()
        a.wait()
        self.assertEqual([r["run"] for r in self.desks()["roles"]["crew:motion-builder"]["runs"]], ["crew-%d" % b.pid])
        self.write_cfg("modules: {agency: false}\n")                       # the agency module off: no crew at all
        self.assertFalse([k for k in self.desks()["roles"] if k.startswith("crew:")])

    def test_desks_requester(self):
        """QA-BUG-01: each crew run carries who asked for its brief; a hand-off named in From: gives its from-role."""
        import state_cmds
        self.make_agency(self.root)
        self.write_cfg()
        bf = os.path.join(os.path.dirname(os.path.dirname(self.task)), "BRIEF.md")
        brief = "# Brief: ClickUp how-to video\n\nClient: acme · From: %s · Created: 2026-11-25\n"
        record(self.home, self.live(), task_file=self.task)
        run = lambda: self.desks()["roles"]["crew:motion-builder"]["runs"][0]  # noqa: E731
        self.assertIsNone(run()["requester"])                              # no From: → unknown (org-chart line)
        self.assertNotIn("brief_from", run())
        with open(bf, "w") as f:
            f.write(brief % "owner")
        self.assertEqual(run()["requester"], "ceo")
        h = state_cmds.handoff(self.p, "lead", "A how-to video", "qa")  # (to: any hired role)
        with open(bf, "w") as f:
            f.write(brief % ("pm (%s)" % h["id"]))
        self.assertEqual(run()["requester"], "qa")                         # the hand-off's from-role wins

    def test_no_agency(self):
        d = self.desks()                                                   # no contract: the desks as before
        self.assertFalse([k for k in d["roles"] if k.startswith("crew:")])


SCRIPT = r"""
const m = await import(`file://${process.argv[1]}/lib/crew.js`);
const holo = await import(`file://${process.argv[1]}/lib/holo.js`);
const nodes = new Set(["ceo", "lead", "designer", "crew:motion-builder", "crew:qc", "crew:creative-director",
  "crew:publisher", "crew:writer"]);
const has = (id) => nodes.has(id);
const out = {};
out.agents = Object.fromEntries(["crew:motion-builder", "motion-builder", "crew:static-designer", "crew:designer",
  "designer", "crew:brand-designer", "crew:social", "crew:nobody", "writer", "lead", "", null]
  .map((r) => [String(r), m.agentFor(r, has)]));
out.fields = [m.crewFields({ crew: true, brief: "Brief: X", work: "2026-11-25-a" }),
  m.crewFields({ crew: true, work: "2026-11-25-clickup-howto" }), m.crewFields({ run: "r1" }), m.crewFields(null)];
// the CEO (2026-11-25): a crew line ends at media, never past it, even while media is idle
const on = (ids) => (x) => ids.includes(x);
out.managers = [holo.managerOf("crew:qc", on(["ceo"])), holo.managerOf("crew:qc", on(["ceo", "lead", "media"])),
  holo.managerOf("builder", on(["ceo"])), holo.managerOf("builder", on(["ceo", "lead"])), holo.managerOf("media", on(["ceo", "lead"]))];
// …and a talk between a crew role and you is drawn to media instead
const agentOf = (r) => m.agentFor(r, has);
out.via = [m.viaMedia("motion-builder", "ceo", agentOf), m.viaMedia("ceo", "crew:qc", agentOf),
  m.viaMedia("lead", "ceo", agentOf), m.viaMedia("lead", "qa", agentOf), m.viaMedia("crew:designer", "ceo", agentOf),
  m.viaMedia("motion-builder", "crew:qc", agentOf)];
// QA-BUG-01: media holds its crew's runs (lit, in its panel) and its line goes to whoever asked
const T = (o) => ({ status: "working", agent: "crew:qc", crew: true, requester: "", ...o });
const nodes2 = new Set(["ceo", "pm", "lead", "qa", "media"]);
const has2 = (id) => nodes2.has(id);
out.holds = [m.holds(T({}), "media"), m.holds(T({}), "crew:qc"), m.holds(T({}), "lead"),
  m.holds({ agent: "lead", crew: false }, "media"), m.holds({ agent: "media", crew: false }, "media"), m.holds(null, "media")];
out.up = [
  m.mediaUp([T({ requester: "ceo" }), T({ requester: "ceo" })], has2, () => "lead"),
  m.mediaUp([T({ requester: "qa" }), T({ requester: "ceo" })], has2, () => "lead"),
  m.mediaUp([T({})], has2, () => "lead"),
  m.mediaUp([T({ requester: "growth" })], has2, () => "pm"),
  m.mediaUp([T({ requester: "ceo" }), { status: "working", agent: "media", crew: false }], has2, () => "lead"),
  m.mediaUp([T({ requester: "ceo", status: "lost" })], has2, () => "lead"),
  m.mediaUp([T({ requester: "media" }), T({ requester: "crew:qc" })], has2, () => null),
  m.mediaUp([{ status: "working", agent: "lead", crew: false }], has2, () => "lead"),
];
out.fields2 = m.crewFields({ crew: true, brief: "B", requester: "qa" });
console.log(JSON.stringify(out));
"""


def read(*p):
    with open(os.path.join(UI, *p), encoding="utf-8") as f:
        return f.read()


class FloorCrewUiTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_crew_js(self):
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, UI], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["agents"], {
            "crew:motion-builder": "crew:motion-builder", "motion-builder": "crew:motion-builder",
            "crew:static-designer": "crew:motion-builder", "crew:designer": "crew:creative-director",
            "designer": "designer", "crew:brand-designer": "crew:creative-director", "crew:social": "crew:publisher",
            "crew:nobody": None, "writer": "crew:writer", "lead": "lead", "": None, "null": None})
        self.assertEqual(out["fields"], [{"crew": True, "brief": "Brief: X", "requester": ""},
                                         {"crew": True, "brief": "clickup-howto", "requester": ""},
                                         {"crew": False, "brief": "", "requester": ""},
                                         {"crew": False, "brief": "", "requester": ""}])
        self.assertEqual(out["fields2"], {"crew": True, "brief": "B", "requester": "qa"})
        self.assertEqual(out["holds"], [True, True, False, False, True, False])
        self.assertEqual(out["up"], [["ceo"], ["qa", "ceo"], ["lead"], ["pm"], ["ceo", "lead"], [], [], []])
        self.assertEqual(out["managers"], ["media", "media", "ceo", "lead", "lead"])
        self.assertEqual(out["via"], [["motion-builder", "media"], ["media", "crew:qc"], ["lead", "ceo"], ["lead", "qa"],
                                      ["crew:designer", "media"], ["motion-builder", "crew:qc"]])

    def test_floor_reads_crew_runs(self):
        src = read("views", "floor.js")
        self.assertIn('import { agentFor, crewFields, viaMedia, holds, mediaUp } from "../lib/crew.js";', src)
        # QA-BUG-01: media is lit while its crew works, holds their cards, and its line goes to whoever asked
        self.assertIn('if (x.crew && fig && fig.nodes.has("media")) s.add("media");', src)
        self.assertIn("const tasksOf = (id) => st.tasks.filter((x) => holds(x, id));", src)
        self.assertIn("mediaUp(st.tasks, (x) => fig.nodes.has(x), () => managerOf(id, isOn))", src)
        self.assertIn('t("floor.card.for", { who: nameOf(x.requester) })', src)
        self.assertIn("agentFor(role, (id) => fig.nodes.has(id))", src)
        self.assertIn("...crewFields(r),", src)                            # v2 desks rows
        self.assertIn("if (m && fig.nodes.has(m)) pairs.push([m, id]);", src)
        self.assertIn("const [from, to] = viaMedia(c.from, c.to, agentOf);", src)   # arcs and toasts
        self.assertIn("openAsks(st.desks).map(([a, b]) => viaMedia(a, b, agentOf))", src)  # open asks' glow
        # QA-BUG-02: the panel re-fits its cards when its own box changes size (the open transition) and at its end
        self.assertIn("panelObs?.observe(el.panel);", src)
        self.assertIn('listen(el.main, "transitionend", (e) => { if (e.target === el.main) refit(); });', src)
        self.assertIn("panelObs?.disconnect();", src)
        self.assertIn("crew: false, brief: \"\", requester: \"\",", src)     # file mode: no crew
        self.assertIn("if (!v2() || x.crew) return \"\";", src)            # no trail for a crew run
        self.assertIn("!followed() || followed().crew) return;", src)      # …and none fetched
        self.assertEqual(src.count("${briefOf(x)}"), 2)                    # side panel card + inline info card
        self.assertEqual(src.count("whoOf("), 4)                        # card, Follow picker, info card, caption
        # the CEO: no task names under the roles; only the ring and the count
        self.assertNotIn("holo-task", src)
        self.assertIn(".fcard__brief {", read("styles", "floor.css"))
        for lang in ("en", "ar"):
            keys = json.loads(read("i18n", lang + ".json"))
            for k in ("crew.designer", "crew.static-designer", "crew.brand-designer", "crew.social",
                      "crew.motion-builder", "floor.card.for"):
                self.assertTrue(keys.get(k), (lang, k))


if __name__ == "__main__":
    unittest.main()
