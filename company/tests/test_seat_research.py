"""T09: seat research (lib/seatsearch.py): one researcher per family, Borda ranking, the top model writes the
suggestion, checked and stored; the API and the CLI. Two stub tools (`toola`, `toolb`) on a PATH with no real tool;
the model call is a fake: never a real model."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import catalog  # noqa: E402
import seatsearch  # noqa: E402

BIN = os.path.join(HERE, "..", "bin", "company")
CFG = """product: secretname
lead_family: alpha
providers: [toola, toolb]
roles:
  lead: {tier: high}
  builder: {tier: [low, mid]}
  reviewer: {tier: high, family: not-lead}
"""
RESEARCH = {"alpha": {"overall": ["alpha-2", "beta-1", "alpha-1"], "planning": ["beta-1"]},
            "beta": {"overall": ["beta-1", "alpha-2", "nope-9"], "planning": ["beta-1"]}}
SRC = [{"title": "t", "url": "https://x.example", "date": "2026-11-01"}]


def writer(reviewer_family="beta", reviewer_model="beta-1", one=False):
    p = {"lead_family": "alpha",
         "roles": {"lead": {"family": "alpha", "model": "alpha-2", "backup_family": None if one else "beta",
                            "backup_model": None if one else "beta-1", "why": "w", "sources": SRC},
                   "reviewer": {"family": reviewer_family, "model": reviewer_model, "backup_family": None,
                                "backup_model": None, "why": "w", "sources": SRC},
                   "builder": {"family": "alpha" if one else "beta", "model": "alpha-1" if one else "beta-2",
                               "backup_family": None if one else "alpha",
                               "backup_model": None if one else "alpha-1", "why": "w", "sources": SRC}},
         "seats": {"alpha": {"planning": "alpha-2", "mid": "alpha-1", "low": "alpha-1"}},
         "order": {"planning": ["alpha", "beta"], "implementation": ["beta", "alpha"]}}
    if one:
        p["order"] = {"planning": ["alpha"], "implementation": ["alpha"]}
    if not one:
        p["seats"]["beta"] = {"planning": "beta-1", "mid": "beta-2", "low": "beta-2"}
    if one:
        p["roles"]["reviewer"] = dict(p["roles"]["reviewer"], family="alpha", model="alpha-2")
    return p


def fenced(d):
    return "Here is my answer.\n```json\n" + json.dumps(d) + "\n```\n"


def stub(d, name, body):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


def provider(name, fam, headless):
    return (f"name: {name}\nenabled: true\nfamilies: [{fam}]\nheadless: '{headless}'\n"
            f"check: {{bin: {name}}}\nmodels: {{list: [{name}, models], pattern: '^(?P<id>\\S+)$'}}\n")


class Fake:
    def __init__(self, writer_answer=None, research=RESEARCH):
        self.calls, self.writer_answer, self.research = [], writer_answer or fenced(writer()), research

    def __call__(self, cli, seat, prompt, timeout=120):
        self.calls.append((seat, prompt))
        if "Write the seat suggestion" in prompt:
            return {"rc": 0, "out": self.writer_answer}
        d = self.research.get(seat["family"])
        return {"rc": 0, "out": fenced(d) if d is not None else "no idea"}


class SeatResearchTest(unittest.TestCase):
    def setUp(self):
        self.bin = tempfile.mkdtemp(prefix="company-sr-bin-")
        self.root = tempfile.mkdtemp(prefix="company-sr-")
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company", ".dispatch"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(CFG)
        os.makedirs(catalog.prov_dir(), exist_ok=True)
        self.files = [catalog.catalog_file(), catalog.seats_file()]
        for tool, fam in (("toola", "alpha"), ("toolb", "beta")):
            stub(self.bin, tool, f'[ "$1" = models ] && printf "{fam}-1\\n{fam}-2\\n"\nexit 0\n')
            with open(os.path.join(catalog.prov_dir(), tool + ".yml"), "w") as f:
                f.write(provider(tool, fam, f"{tool} {{model}} {{prompt_file}}"))
        catalog.save({"tools": {t: {"listed": True, "models": [
            {"id": f"{f}-{n}", "cli": f"{f}-{n}", "family": f} for n in (1, 2)]}
            for t, f in (("toola", "alpha"), ("toolb", "beta"))}})
        env = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin"})
        env.start()
        self.addCleanup(env.stop)
        self.cli = api.cli()
        self.cfg = self.cli.load_company(self.root)
        self.addCleanup(shutil.rmtree, self.bin, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(self._clean)

    def _clean(self):
        for p in self.files + [seatsearch.research_dir(), os.path.join(catalog.prov_dir(), "toola.yml"),
                               os.path.join(catalog.prov_dir(), "toolb.yml")]:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.remove(p)

    def run_job(self, fake, name="r.json"):
        path = os.path.join(seatsearch.research_dir(), name)
        return seatsearch.run(self.cli, self.cfg, path, ask=fake)

    def test_a_one_researcher_per_family(self):
        mach = seatsearch.machine(self.cli)
        self.assertEqual({r["family"] for r in mach}, {"alpha", "beta"})
        parts = seatsearch.participants(self.cli, mach)
        self.assertEqual([p["family"] for p in parts], ["alpha", "beta"])
        self.assertEqual([p["tool"] for p in parts], ["toola", "toolb"])

    def test_b_borda(self):
        known = {"alpha-1", "alpha-2", "beta-1", "beta-2"}
        self.assertEqual(seatsearch.borda(RESEARCH, known), [("beta-1", 4), ("alpha-2", 4), ("alpha-1", 1)])
        plain = {f: {"overall": d["overall"]} for f, d in RESEARCH.items()}
        self.assertEqual(seatsearch.borda(plain, known), [("alpha-2", 4), ("beta-1", 4), ("alpha-1", 1)])

    def test_c_run_done(self):
        fake = Fake()
        st = self.run_job(fake)
        self.assertEqual((st["status"], st["problems"]), ("done", []))
        self.assertEqual(st["writer"]["model"], "beta-1")
        research = [c for c in fake.calls if "Write the seat suggestion" not in c[1]]
        write = [c for c in fake.calls if "Write the seat suggestion" in c[1]]
        self.assertEqual(sorted(c[0]["family"] for c in research), ["alpha", "beta"])
        self.assertEqual(len(write), 1)
        self.assertEqual(write[0][0]["model_id"], "beta-1")
        for _s, prompt in fake.calls:
            self.assertNotIn("secretname", prompt)
            self.assertNotIn(self.root, prompt)
        with open(os.path.join(seatsearch.research_dir(), "r.json")) as f:
            self.assertEqual(json.load(f)["status"], "done")

    def test_d_rule_and_unknown_model(self):
        st = self.run_job(Fake(fenced(writer("alpha", "alpha-2"))))
        self.assertEqual(st["status"], "failed")
        self.assertIn("seat.violation_lead_family", [p["key"] for p in st["problems"]])
        self.assertIsNotNone(st["proposal"])
        st = self.run_job(Fake(fenced(writer("beta", "nope-1"))), "s.json")
        self.assertEqual(st["status"], "failed")
        self.assertIn("research.unknown_model", [p["key"] for p in st["problems"]])

    def test_e_one_family(self):
        os.remove(os.path.join(self.bin, "toolb"))
        research = {"alpha": RESEARCH["alpha"]}
        fake = Fake(fenced(writer(one=True)), research)
        st = self.run_job(fake)
        self.assertEqual((st["status"], st["problems"]), ("done", []))
        self.assertEqual(list(st["families"]), ["alpha"])
        self.assertEqual(st["writer"]["family"], "alpha")

    def test_f_garbage_researcher(self):
        fake = Fake(research={"alpha": RESEARCH["alpha"]})
        st = self.run_job(fake)
        self.assertEqual(st["families"]["beta"]["state"], "failed")
        self.assertEqual(st["families"]["alpha"]["state"], "done")
        self.assertEqual(st["status"], "done", st["problems"])

    def test_g_api(self):
        def call(method, path, body=None):
            raw = json.dumps(body).encode() if body is not None else b""
            return api.handle(self.root, "secretname", 8795, method, path, {}, raw)
        path = os.path.join(seatsearch.research_dir(), "20261201-100000-abcdef.json")
        st = seatsearch.run(self.cli, self.cfg, path, ask=Fake())
        self.assertEqual(st["status"], "done")
        code, body = call("GET", "/api/seats/research")
        self.assertEqual((code, body["research"]["id"]), (200, "20261201-100000-abcdef"))
        code, body = call("POST", "/api/seats/research/apply", {"id": "20261201-100000-abcdef"})
        self.assertEqual(code, 200, body)
        with open(catalog.seats_file()) as f:
            text = f.read()
        self.assertIn("toola_cli: alpha-2", text)
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            self.assertIn("lead_family: alpha", f.read())
        bad = os.path.join(seatsearch.research_dir(), "20261201-100001-abcdef.json")
        seatsearch.run(self.cli, self.cfg, bad, ask=Fake(fenced(writer("alpha", "alpha-1"))))
        code, body = call("POST", "/api/seats/research/apply", {"id": "20261201-100001-abcdef"})
        self.assertEqual((code, body["error"]["code"]), (409, "not_done"))

    def test_h_cli_json(self):
        for tool in ("toola", "toolb"):
            body = ('if grep -q "Write the seat suggestion" "$2"; then cat <<\'EOF\'\n%s\nEOF\n'
                    'else cat <<\'EOF\'\n%s\nEOF\nfi\n')
            stub(self.bin, tool, body % (fenced(writer()), fenced(RESEARCH["alpha" if tool == "toola" else "beta"])))
        out = os.path.join(seatsearch.research_dir(), "cli.json")
        r = subprocess.run([sys.executable, BIN, "seats", "research", "--json", "--out", out], cwd=self.root,
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "done")

    # ---- T18 (review 1, 3, 4, 5, 6, 7): nothing refused is written; the suggestion is what Apply resolves ----
    def _call(self, method, path, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        return api.handle(self.root, "secretname", 8795, method, path, {}, raw)

    def _seats_text(self):
        catalog.write_seat("alpha", "mid", "alpha-1", {"toola_cli": "alpha-1"})
        with open(catalog.seats_file(), "rb") as f:
            return f.read()

    def test_t18_model_only_under_its_own_family(self):
        before = self._seats_text()
        code, body = self._call("POST", "/api/seats/model", {"family": "alpha", "seat": "mid", "model": "beta-1"})
        self.assertEqual((code, body["error"]["code"]), (400, "unknown_model"))
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_t18_refused_apply_writes_nothing(self):
        before = self._seats_text()
        with open(os.path.join(self.root, "company", "company.yml"), "rb") as f:
            cfg_before = f.read()
        rid = "20261201-100002-abcdef"
        st = seatsearch.run(self.cli, self.cfg, os.path.join(seatsearch.research_dir(), rid + ".json"), ask=Fake())
        self.assertEqual(st["status"], "done", st["problems"])
        # the machine changed since: toolb is gone, so the reviewer can only sit on the lead's family
        st["proposal"]["roles"]["reviewer"] = dict(st["proposal"]["roles"]["reviewer"], family="alpha",
                                                   model="alpha-2")
        with open(os.path.join(seatsearch.research_dir(), rid + ".json"), "w") as f:
            json.dump(st, f)
        code, body = self._call("POST", "/api/seats/research/apply", {"id": rid})
        self.assertEqual(code, 422, body)
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)
        with open(os.path.join(self.root, "company", "company.yml"), "rb") as f:
            self.assertEqual(f.read(), cfg_before)

    def test_t18_nested_shape(self):
        for change in (lambda p: p["roles"]["lead"].update(sources=[{"title": "t", "url": "javascript:x",
                                                                          "date": "d"}]),
                       lambda p: p["roles"]["lead"].update(why="x" * 301),
                       lambda p: p["roles"]["lead"].update(model=["alpha-2"]),
                       lambda p: p["seats"]["alpha"].update(extra="alpha-1"),
                       lambda p: p["seats"]["alpha"].update(mid="alpha-1; rm -rf ~"),
                       lambda p: p.update(order={"planning": ["zeta"]})):
            w = writer()
            change(w)
            st = self.run_job(Fake(fenced(w)), "n.json")
            self.assertEqual((st["status"], st["problems"]), ("failed", [{"key": "research.bad_answer",
                                                                          "params": {}}]))

    def test_t18_role_model_is_what_its_tier_resolves_to(self):
        w = writer()
        w["roles"]["lead"]["model"] = "alpha-1"  # a real alpha model, but the planning seat is alpha-2
        st = self.run_job(Fake(fenced(w)), "x.json")
        self.assertEqual(st["status"], "failed")
        self.assertIn("research.unknown_model", [p["key"] for p in st["problems"]])

    def test_t18_real_routes(self):
        cfg = dict(self.cfg, providers=["toola"])  # toolb is installed but not one of the product's tools
        st = seatsearch.run(self.cli, cfg, os.path.join(seatsearch.research_dir(), "r5.json"), ask=Fake())
        self.assertEqual(st["status"], "failed", st)

    def test_t18_refresh_first_and_list_failure_kept(self):
        stub(self.bin, "toola", 'printf "alpha-1\\nalpha-2\\nalpha-3\\n"\nexit 0\n')
        stub(self.bin, "toolb", '[ "$1" = models ] && exit 3\nexit 0\n')
        fake = Fake()
        st = self.run_job(fake, "f.json")
        self.assertEqual(st["status"], "done", st["problems"])
        self.assertIn({"key": "research.list_failed", "params": {"tool": "toolb"}}, st["problems"])
        self.assertIn("alpha-3", [m["id"] for m in catalog.load()["tools"]["toola"]["models"]])
        wprompt = [p for _, p in fake.calls if "Write the seat suggestion" in p][0]
        self.assertNotIn("nope-9", wprompt)  # findings keep only known model ids

    def test_t18_exception_ends_failed(self):
        with mock.patch.object(seatsearch.recommend, "validate", side_effect=RuntimeError("boom")):
            st = self.run_job(Fake(), "e.json")
        self.assertEqual((st["status"], st["problems"]), ("failed", [{"key": "research.bad_answer", "params": {}}]))

    def _done(self, name, finished=None, ans=None):
        path = os.path.join(seatsearch.research_dir(), name + ".json")
        st = seatsearch.run(self.cli, self.cfg, path, ask=Fake(ans) if ans else Fake())
        self.assertEqual(st["status"], "done", st["problems"])
        if finished:
            st["finished"] = finished
            with open(path, "w") as f:
                json.dump(st, f)
        return st

    def _fresh_root(self):
        root = tempfile.mkdtemp(prefix="company-sr-new-")
        subprocess.run(["git", "init", "-q", root], check=True)
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return root

    def test_i_get_setup_research_fresh(self):
        import datetime
        now = datetime.datetime.now().astimezone()
        root = self._fresh_root()
        call = lambda m, p, b=None: api.handle(root, "x", 8795, m, p, {}, json.dumps(b).encode() if b else b"")
        self._done("20261201-100000-abcdef", (now - datetime.timedelta(days=2)).isoformat(timespec="seconds"))
        code, s = call("GET", "/api/setup")
        self.assertEqual(code, 200, s)
        self.assertEqual(s["research"]["id"], "20261201-100000-abcdef")
        self.assertNotIn("planning_order", s)
        self._done("20261201-100001-abcdef", (now - datetime.timedelta(days=8)).isoformat(timespec="seconds"))
        self.assertIsNone(call("GET", "/api/setup")[1]["research"])

    def test_j_setup_create_with_research(self):
        rid = "20261201-100000-abcdef"
        self._done(rid)
        root = self._fresh_root()
        call = lambda m, p, b=None: api.handle(root, "x", 8795, m, p, {}, json.dumps(b).encode() if b else b"")
        body = {"product": "Shop", "providers": ["toola", "toolb"], "lead_family": "alpha", "product_md": None,
                "roles": {}, "files": True}
        code, out = call("POST", "/api/setup/create", dict(body, research="20261201-999999-ffffff"))
        self.assertEqual((code, out["error"]["code"]), (400, "bad_request"))
        os.remove(catalog.seats_file()) if os.path.exists(catalog.seats_file()) else None
        code, out = call("POST", "/api/setup/create", dict(body, research=rid))
        self.assertEqual(code, 200, out)
        self.assertTrue(out["research_applied"])
        import yaml
        with open(os.path.join(root, "company", "company.yml")) as f:
            cfg = yaml.safe_load(f)
        self.assertEqual(cfg["lead_family"], "alpha")
        self.assertEqual(cfg["roles"]["reviewer"]["seat_family"], "beta")
        with open(catalog.seats_file()) as f:
            self.assertIn("alpha", yaml.safe_load(f)["families"])

    def test_k_other_lead_keeps_do_start_roles(self):
        rid = "20261201-100000-abcdef"
        self._done(rid)
        root = self._fresh_root()
        call = lambda m, p, b=None: api.handle(root, "x", 8795, m, p, {}, json.dumps(b).encode() if b else b"")
        code, out = call("POST", "/api/setup/create", {
            "product": "Shop", "providers": ["toola", "toolb"], "lead_family": "beta", "product_md": None,
            "roles": {}, "files": True, "research": rid})
        self.assertEqual(code, 200, out)
        self.assertFalse(out["research_applied"])
        import yaml
        with open(os.path.join(root, "company", "company.yml")) as f:
            cfg = yaml.safe_load(f)
        self.assertEqual(cfg["lead_family"], "beta")
        self.assertNotEqual(cfg["roles"]["reviewer"].get("seat_family"), "beta")
        self.assertNotIn("backup", cfg["roles"]["builder"])

    # ---- fix pass (REVIEW-fix-gpt.md 3, 5, 6, N1) ----
    def _cfg_bytes(self, root=None):
        with open(os.path.join(root or self.root, "company", "company.yml"), "rb") as f:
            return f.read()

    def test_fix_apply_refused_after_the_tools_changed(self):
        rid = "20261201-100003-abcdef"
        self._done(rid)
        before = self._seats_text()
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(CFG.replace("[toola, toolb]", "[toola]"))
        cfg_before = self._cfg_bytes()
        code, body = self._call("POST", "/api/seats/research/apply", {"id": rid})
        self.assertEqual((code, body["error"]["code"]), (422, "research_stale"), body)
        self.assertIn("research.unreachable", [p["key"] for p in body["error"]["details"]["problems"]])
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self._cfg_bytes(), cfg_before)

    def test_fix_setup_refused_when_research_does_not_fit_the_tools(self):
        rid = "20261201-100004-abcdef"
        self._done(rid)
        before = self._seats_text()
        root = self._fresh_root()
        call = lambda m, p, b=None: api.handle(root, "x", 8795, m, p, {}, json.dumps(b).encode() if b else b"")
        code, out = call("POST", "/api/setup/create", {
            "product": "Shop", "providers": ["toola"], "lead_family": "alpha", "product_md": None,
            "roles": {}, "files": True, "research": rid})
        self.assertEqual((code, out["error"]["code"]), (422, "research_stale"), out)
        self.assertFalse(os.path.exists(os.path.join(root, "company", "company.yml")))
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_fix_builder_shows_every_tier(self):
        w = writer()
        w["seats"]["beta"] = {"planning": "beta-1", "mid": "beta-2", "low": "beta-1"}
        st = self.run_job(Fake(fenced(w)), "t.json")
        self.assertEqual(st["status"], "done", st["problems"])
        self.assertEqual(st["proposal"]["roles"]["builder"]["tier_models"], {"low": "beta-1", "mid": "beta-2"})
        self.assertEqual(st["proposal"]["roles"]["builder"]["backup_tier_models"], {"low": "alpha-1", "mid": "alpha-1"})
        w["roles"]["builder"]["model"] = "beta-1"  # only the low tier runs it: the row would hide mid's model
        st = self.run_job(Fake(fenced(w)), "t2.json")
        self.assertEqual(st["status"], "failed")
        self.assertIn("research.unknown_model", [p["key"] for p in st["problems"]])

    def test_fix_refresh_failure_keeps_the_new_pair(self):
        rid = "20261201-100005-abcdef"
        self._done(rid)
        self._seats_text()
        with mock.patch.object(self.cli, "cmd_refresh", side_effect=OSError("cannot write generated wrapper")):
            code, body = self._call("POST", "/api/seats/research/apply", {"id": rid})
        self.assertEqual(code, 200, body)
        self.assertIn("cannot write generated wrapper", body["refresh_failed"])
        import yaml
        with open(catalog.seats_file()) as f:
            self.assertEqual(yaml.safe_load(f)["families"]["beta"]["mid"]["id"], "beta-2")
        self.assertEqual(yaml.safe_load(self._cfg_bytes())["roles"]["reviewer"]["seat_family"], "beta")

    def test_fix_failed_product_write_restores_both(self):
        rid = "20261201-100006-abcdef"
        self._done(rid)
        before = self._seats_text()
        cfg_before = self._cfg_bytes()
        with mock.patch.object(self.cli, "save_company", side_effect=OSError("disk full")):
            code, body = self._call("POST", "/api/seats/research/apply", {"id": rid})
        self.assertEqual(code, 500, body)
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self._cfg_bytes(), cfg_before)

    # ---- fix pass 2 (REVIEW-fix2-gpt.md 3, 5, 6, new 1) ----
    def _setup_body(self, rid, provs=("toola", "toolb")):
        return {"product": "Shop", "providers": list(provs), "lead_family": "alpha", "product_md": None,
                "roles": {}, "files": True, "research": rid}

    def _researched(self, root):
        import yaml
        p = os.path.join(root, "company", "company.yml")
        if not os.path.exists(p):
            return False
        with open(p) as f:
            return ((yaml.safe_load(f).get("roles") or {}).get("reviewer") or {}).get("seat_family") == "beta"

    def test_fix2_apply_refused_when_tiers_changed(self):
        rid = "20261201-100007-abcdef"
        self._done(rid)
        before = self._seats_text()
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(CFG.replace("builder: {tier: [low, mid]}", "builder: {tier: [low, high]}"))
        cfg_before = self._cfg_bytes()
        code, body = self._call("POST", "/api/seats/research/apply", {"id": rid})
        self.assertEqual((code, body["error"]["code"]), (422, "research_stale"), body)
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self._cfg_bytes(), cfg_before)

    def test_fix2_setup_refused_when_a_new_tier_has_no_seat(self):
        self.cfg["roles"]["builder"]["tier"] = "mid"  # research made for a mid-only builder
        w = writer()
        w["seats"]["beta"] = {"planning": "beta-1", "mid": "beta-2"}
        rid = "20261201-100008-abcdef"
        self._done(rid, ans=fenced(w))
        before = self._seats_text()
        root = self._fresh_root()
        code, out = api.handle(root, "x", 8795, "POST", "/api/setup/create", {},
                               json.dumps(self._setup_body(rid)).encode())
        self.assertEqual((code, out["error"]["code"]), (422, "research_stale"), out)
        self.assertFalse(os.path.exists(os.path.join(root, "company", "company.yml")))
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_fix3_apply_refused_when_a_lower_tier_was_added(self):
        self.cfg["roles"]["builder"]["tier"] = "mid"  # research made for a mid-only builder; the product has [low, mid]
        w = writer()
        w["seats"]["beta"] = {"planning": "beta-1", "mid": "beta-2", "low": "beta-1"}  # top model unchanged
        rid = "20261201-100011-abcdef"
        self._done(rid, ans=fenced(w))
        before, cfg_before = self._seats_text(), self._cfg_bytes()
        code, body = self._call("POST", "/api/seats/research/apply", {"id": rid})
        self.assertEqual((code, body["error"]["code"]), (422, "research_stale"), body)
        self.assertIn("research.tiers_changed", json.dumps(body))
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self._cfg_bytes(), cfg_before)

    def test_fix3_setup_refused_when_a_lower_tier_was_added(self):
        self.cfg["roles"]["builder"]["tier"] = "mid"
        w = writer()
        w["seats"]["beta"] = {"planning": "beta-1", "mid": "beta-2", "low": "beta-1"}
        rid = "20261201-100012-abcdef"
        self._done(rid, ans=fenced(w))
        before = self._seats_text()
        root = self._fresh_root()
        code, out = api.handle(root, "x", 8795, "POST", "/api/setup/create", {},
                               json.dumps(self._setup_body(rid)).encode())
        self.assertEqual((code, out["error"]["code"]), (422, "research_stale"), out)
        self.assertIn("research.tiers_changed", json.dumps(out))
        self.assertFalse(os.path.exists(os.path.join(root, "company", "company.yml")))
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_fix2_setup_failed_final_save_restores_both(self):
        rid = "20261201-100009-abcdef"
        self._done(rid)
        before = self._seats_text()
        root = self._fresh_root()
        real = self.cli.save_company

        def save(r, cfg):
            if ((cfg.get("roles") or {}).get("reviewer") or {}).get("seat_family") == "beta":
                with open(os.path.join(r, "company", "company.yml"), "w") as f:
                    f.write("partial: [")
                raise OSError("disk full")
            return real(r, cfg)
        with mock.patch.object(self.cli, "save_company", side_effect=save):
            code, out = api.handle(root, "x", 8795, "POST", "/api/setup/create", {},
                                   json.dumps(self._setup_body(rid)).encode())
        self.assertEqual(code, 500, out)
        with open(catalog.seats_file(), "rb") as f:
            self.assertEqual(f.read(), before)
        import yaml
        with open(os.path.join(root, "company", "company.yml")) as f:
            self.assertEqual(yaml.safe_load(f)["lead_family"], "alpha")  # do_start's file, whole again
        self.assertFalse(self._researched(root))

    def test_fix2_setup_reports_a_failed_final_refresh(self):
        rid = "20261201-100010-abcdef"
        self._done(rid)
        root = self._fresh_root()
        real = self.cli.cmd_refresh

        def refresh(r, *a, **k):
            if self._researched(r):
                raise OSError("cannot write researched wrapper")
            return real(r, *a, **k)
        with mock.patch.object(self.cli, "cmd_refresh", side_effect=refresh):
            code, out = api.handle(root, "x", 8795, "POST", "/api/setup/create", {},
                                   json.dumps(self._setup_body(rid)).encode())
        self.assertEqual(code, 200, out)
        self.assertTrue(out["research_applied"])
        self.assertTrue(any("cannot write researched wrapper" in p for p in out["problems"]), out["problems"])
        self.assertTrue(self._researched(root))


if __name__ == "__main__":
    unittest.main()
