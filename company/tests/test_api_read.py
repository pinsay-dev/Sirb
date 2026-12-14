"""The console's read endpoints (api.py, T08), called through api.handle() on a throwaway product."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402

CFG = """product: Demo
lead_family: claude
providers: [claude, agy, opencode]
roles:
  pm: {tier: high, family: not-lead}
  lead: {tier: high}
  builder: {tier: [low, mid]}
  reviewer: {tier: high, family: not-lead}
  qa: {tier: high}
  devops: {tier: mid}
"""
RUNS = """# Company runs

| when | role | seat | work | workdir | result | tokens |
|---|---|---|---|---|---|---|
| 2026-11-18 11:12 | builder | opencode · glm-5.3-flash · tier low | 2026-11-18-demo | `/tmp/x` | started | – |
| 2026-11-18 11:16 | builder | opencode · glm-5.3-flash · tier low | 2026-11-18-demo | `/tmp/x` | exit 0, 4 min | 1.1M tok · $0.03 |
| 2026-11-18 11:20 | reviewer | agy · gemini-4-neon-high · tier high · backup | 2026-11-18-demo | `/tmp/x` | exit 1, 2 min | 250.8k tok · $0.21 |
"""
LEDGER = [
    {"role": "builder", "seat": "opencode · glm-5.3-flash · tier low", "work": "2026-11-18-demo", "end": "2026-11-18 11:16",
     "input": 1000000, "output": 100000, "usd": 0.03, "source": "session"},
    {"role": "reviewer", "seat": "agy · gemini-4-neon-high · tier high", "work": "2026-11-18-demo",
     "end": "2026-11-18 11:20", "input": 200000, "output": 50800, "usd": 0.21, "source": "session"},
    {"role": "lead", "seat": "claude · claude-opus-5-5 · tier high", "work": "2026-11-18-demo", "end": "2026-11-18 11:30",
     "source": "unknown"},
]


def get(root, path):
    return api.handle(root, "Demo", 8795, "GET", path, {}, b"")


def money_free(test, obj):
    text = json.dumps(obj)
    test.assertNotIn("usd", text.lower())
    test.assertNotIn("$", text)
    test.assertNotIn('"share"', text)


class ApiReadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="company-api-read-")
        subprocess.run(["git", "init", "-q", cls.root], check=True)
        c = os.path.join(cls.root, "company")
        os.makedirs(os.path.join(c, ".dispatch"))
        os.makedirs(os.path.join(c, "work", "2026-11-18-demo"))
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write(CFG)
        with open(os.path.join(c, "STATUS.md"), "w") as f:
            f.write("# Status\n\n## Waiting for CEO\n- 2026-11-18 lead · decide X\n\n## Roles\n| role | doing | blocked | done |\n|---|---|---|---|\n| lead | | | |\n")
        with open(os.path.join(c, ".dispatch", "RUNS.md"), "w") as f:
            f.write(RUNS)
        with open(os.path.join(c, ".dispatch", "tokens.jsonl"), "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in LEDGER))
        with open(os.path.join(c, "work", "2026-11-18-demo", "REQUEST.md"), "w") as f:
            f.write("# Request\n\nTo: devops\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_team_lists_every_kit_role_with_seats_for_the_hired(self):
        st, body = get(self.root, "/api/team")
        self.assertEqual(st, 200, body)
        roles = {r["role"]: r for r in body["roles"]}
        self.assertIn("security", roles)
        self.assertFalse(roles["security"]["hired"])
        self.assertTrue(roles["security"]["first_optional"])
        self.assertIsNone(roles["security"]["seat"])
        b = roles["builder"]
        self.assertTrue(b["hired"] and b["core"])
        self.assertEqual((b["dept"], b["tier"]), ("build", ["low", "mid"]))
        self.assertEqual([s["tier"] for s in b["seat"]], ["low", "mid"])
        self.assertEqual(roles["lead"]["seat"][0]["family"], "claude")
        self.assertNotEqual(roles["reviewer"]["seat"][0]["family"], "claude")
        self.assertEqual(roles["devops"]["open_work"], ["work/2026-11-18-demo/REQUEST.md"])
        self.assertEqual(roles["media"]["module"], "agency")

    def test_open_work_map_matches_open_work(self):
        c = api.cli()
        roles = ["devops", "lead", "qa", "builder"]
        self.assertEqual(api.open_work_map(c, self.root, roles), {r: c.open_work(self.root, r) for r in roles})
        self.assertEqual(api.open_work_map(c, self.root, []), {})

    def test_onboarding_has_questions_and_prefill(self):
        st, body = get(self.root, "/api/roles/lead/onboarding")
        self.assertEqual(st, 200, body)
        self.assertGreaterEqual(len(body["questions"]), 3)
        self.assertEqual(body["questions"][0]["n"], 1)
        self.assertEqual(set(body["detected"]), {"stack", "commands", "ci"})
        self.assertEqual(get(self.root, "/api/roles/nobody/onboarding")[0], 404)

    def test_fire_check(self):
        st, body = get(self.root, "/api/roles/devops/fire-check")
        self.assertEqual((st, body["core"], body["hired"]), (200, True, True))
        self.assertEqual(body["open_work"], ["work/2026-11-18-demo/REQUEST.md"])
        st, body = get(self.root, "/api/roles/security/fire-check")
        self.assertEqual((body["core"], body["hired"]), (False, False))

    def test_providers(self):
        st, body = get(self.root, "/api/providers")
        self.assertEqual(st, 200, body)
        tools = {t["name"]: t for t in body["tools"]}
        self.assertTrue(tools["claude"]["enabled"])
        self.assertFalse(tools["codex"]["enabled"])
        self.assertIn("lead", tools["claude"]["used_by"])
        self.assertEqual(tools["claude"]["signin"], "subscription")
        keys = {k["id"]: k for k in body["keys"]}
        self.assertIsNone(keys["anthropic"]["saved"])
        self.assertTrue(keys["anthropic"]["testable"])
        self.assertIn("backend", body["storage"])
        self.assertTrue(body["starter"]["planning"])

    def test_seats(self):
        st, body = get(self.root, "/api/seats")
        self.assertEqual(st, 200, body)
        self.assertEqual(body["lead_family"], "claude")
        self.assertIn("claude", body["families"])
        self.assertIn("planning", body["families"]["claude"]["seats"])
        rows = {r["role"]: r for r in body["rows"]}
        self.assertEqual(set(rows), {"pm", "lead", "builder", "reviewer", "qa", "devops"})
        self.assertTrue(rows["reviewer"]["not_lead"])
        self.assertEqual(body["violations"], [])

    def test_runs_newest_first_with_tokens_and_no_money(self):
        st, body = get(self.root, "/api/runs")
        self.assertEqual(st, 200, body)
        self.assertEqual(body["total"], 3)
        r0, r1 = body["rows"][0], body["rows"][1]
        self.assertEqual((r0["role"], r0["status"], r0["kind"], r0["minutes"], r0["tokens"]),
                         ("reviewer", "failed", "backup", 2, 250800))
        self.assertEqual((r1["family"], r1["model_id"], r1["tier"], r1["tokens"]), ("opencode", "glm-5.3-flash", "low", 1100000))
        self.assertEqual(body["rows"][2]["status"], "started")
        self.assertEqual(set(body["open"]), {"running", "stopped"})
        money_free(self, body)

    def test_usage_has_tokens_and_quotas_but_no_money(self):
        st, body = get(self.root, "/api/usage")
        self.assertEqual(st, 200, body)
        self.assertEqual(body["runs"], 3)
        self.assertEqual(body["tokens"], 1350800)
        self.assertEqual(body["by_role"][0], {"role": "builder", "runs": 1, "tokens": 1100000, "unknown": 0})
        self.assertEqual({r["family"] for r in body["by_family"]}, {"opencode", "agy", "claude"})
        self.assertTrue(all({"family", "plan", "percent", "resets", "down"} <= set(q) for q in body["quotas"]))
        money_free(self, body)

    def test_overview_has_no_money(self):
        st, body = get(self.root, "/api/overview")
        self.assertEqual(st, 200, body)
        self.assertEqual(body["tokens"]["tokens"], 1350800)
        self.assertEqual(set(body["quick"]), {"running", "stopped", "quota"})
        money_free(self, body)

    def test_run_family_from_the_seat(self):
        c = api.cli()
        self.assertEqual(api.run_family(c, "claude · claude-opus-5-5 · tier high"), "claude")
        self.assertEqual(api.run_family(c, "agy · gemini-4-neon-high · tier high · backup"), "gemini")
        self.assertEqual(api.run_family(c, "agy · gemini · gemini-4-neon-low · tier low"), "gemini")
        self.assertEqual(api.run_family(c, "opencode · glm-5.3-flash · tier low"), "glm")
        self.assertEqual(api.run_family(c, "agy · gemini-4-argon-high · tier high"), "gemini")  # a variant id
        self.assertIsNone(api.run_family(c, "claude · some-unknown-model · tier high"))
        self.assertIsNone(api.run_family(c, ""))
        self.assertIsNone(api.run_family(c, None))

    def test_overview_running_rows_carry_the_family(self):
        import dashboard
        real = dashboard.data
        fake = {"running": [{"slug": "2026-11-18-demo", "role": "builder", "task": "T01",
                             "seat": "opencode · glm-5.3-flash · tier low", "since": "11:12", "minutes": 3},
                            {"slug": "2026-11-18-demo", "role": "lead", "task": None, "seat": "", "since": "11:00",
                             "minutes": 15}],
                "stopped": [], "items": [], "waiting": [], "seats": {"roles": {}, "down": []}}
        dashboard.data = lambda root, product=None, **kw: json.loads(json.dumps(fake))
        try:
            st, body = get(self.root, "/api/overview")
        finally:
            dashboard.data = real
        self.assertEqual(st, 200, body)
        self.assertEqual([r["family"] for r in body["running"]], ["glm", None])
        self.assertEqual(body["quick"]["running"], 2)

    def test_settings(self):
        st, body = get(self.root, "/api/settings")
        self.assertEqual((st, body["modules"]), (200, {"agency": False}))
        self.assertEqual(body["fonts"]["arabic"]["on"], False)  # T20: off until `company fonts arabic <folder>`


if __name__ == "__main__":
    unittest.main()
