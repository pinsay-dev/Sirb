"""The console's write endpoints (api.py, T09), called through api.handle() on a throwaway product. Keys go to the
owner-only file store (COMPANY_KEYSTORE=file under the hermetic state dir); the real keychain is never touched."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402

SECRET = "sk-ant-api03-TESTtestTEST1234567890abcd"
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


def call(root, method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b""
    return api.handle(root, "Demo", 8795, method, path, {}, raw)


class ApiWriteTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-api-write-")
        subprocess.run(["git", "init", "-q", self.root], check=True)
        c = os.path.join(self.root, "company")
        os.makedirs(os.path.join(c, ".dispatch"))
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write(CFG)
        with open(os.path.join(c, "STATUS.md"), "w") as f:
            f.write("# Status\n\n## Waiting for CEO\n\n## Roles\n| role | doing | blocked | done |\n|---|---|---|---|\n| lead | | | |\n")
        env = mock.patch.dict(os.environ, {"COMPANY_KEYSTORE": "file"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, hermetic.STATE_DIR + "/secrets", ignore_errors=True)
        self.addCleanup(lambda: os.path.exists(os.path.join(hermetic.STATE_DIR, "credentials.yml"))
                        and os.remove(os.path.join(hermetic.STATE_DIR, "credentials.yml")))

    def cfg(self):
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            return yaml.safe_load(f)

    def test_hire_then_fire(self):
        st, body = call(self.root, "POST", "/api/roles/security/hire", {"answers": {"1": "weekly"}})
        self.assertEqual(st, 200, body)
        self.assertEqual(body["hired"], "security")
        self.assertIn("security", self.cfg()["roles"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "company", "roles", "security.md")))
        self.assertEqual(call(self.root, "POST", "/api/roles/security/hire", {})[0], 409)
        self.assertEqual(call(self.root, "POST", "/api/roles/nobody/hire", {})[0], 404)
        self.assertEqual(call(self.root, "POST", "/api/roles/security/hire", {"answers": {"x": 1}})[0], 400)
        st, body = call(self.root, "POST", "/api/roles/security/fire", {"confirm": "secur"})
        self.assertEqual((st, body["error"]["code"]), (422, "confirm"))
        st, body = call(self.root, "POST", "/api/roles/security/fire", {"confirm": "security"})
        self.assertEqual(st, 200, body)
        self.assertTrue(body["archive"].startswith("company/archive/security-"))
        self.assertNotIn("security", self.cfg()["roles"])

    def test_core_fire_needs_force(self):
        st, body = call(self.root, "POST", "/api/roles/devops/fire", {"confirm": "devops"})
        self.assertEqual(st, 409, body)
        self.assertIn("core role", body["error"]["message"])
        st, body = call(self.root, "POST", "/api/roles/devops/fire", {"confirm": "devops", "force": True})
        self.assertEqual(st, 200, body)

    def test_enable_and_disable_a_tool(self):
        st, body = call(self.root, "POST", "/api/providers/codex/enable", {"enabled": True})
        self.assertEqual(st, 200, body)
        self.assertIn("codex", self.cfg()["providers"])
        st, body = call(self.root, "POST", "/api/providers/claude/enable", {"enabled": False})
        self.assertEqual(st, 409, body)
        self.assertIn("lead", body["error"]["details"]["used_by"])
        self.assertEqual(call(self.root, "POST", "/api/providers/nope/enable", {"enabled": True})[0], 404)
        self.assertEqual(call(self.root, "POST", "/api/providers/codex/enable", {"enabled": "yes"})[0], 400)

    def test_keys_signin_and_delete(self):
        st, body = call(self.root, "POST", "/api/providers/claude/signin", {"mode": "api_key"})
        self.assertEqual(st, 409, body)
        st, body = call(self.root, "PUT", "/api/keys/anthropic", {"secret": SECRET})
        self.assertEqual(st, 200, body)
        self.assertEqual((body["masked"], body["backend"]), ("••••abcd", "file"))
        self.assertNotIn(SECRET, json.dumps(body))
        self.assertEqual(call(self.root, "PUT", "/api/keys/anthropic", {"secret": "has space in it"})[0], 422)
        self.assertEqual(call(self.root, "PUT", "/api/keys/nope", {"secret": SECRET})[0], 404)
        st, body = call(self.root, "POST", "/api/providers/claude/signin", {"mode": "api_key"})
        self.assertEqual(st, 200, body)
        self.assertEqual(next(t for t in body["tools"] if t["name"] == "claude")["signin"], "api_key")
        self.assertNotIn(SECRET, json.dumps(body))
        st, body = call(self.root, "DELETE", "/api/keys/anthropic")
        self.assertEqual((st, body["error"]["details"]), (409, {"tools": ["claude"]}))
        call(self.root, "POST", "/api/providers/claude/signin", {"mode": "subscription"})
        st, body = call(self.root, "DELETE", "/api/keys/anthropic")
        self.assertEqual(st, 200, body)
        self.assertIsNone(next(k for k in body["keys"] if k["id"] == "anthropic")["saved"])
        self.assertEqual(call(self.root, "POST", "/api/providers/claude/signin", {"mode": "both"})[0], 400)

    def test_key_test_without_a_saved_key(self):
        st, body = call(self.root, "POST", "/api/keys/anthropic/test", {})
        self.assertEqual((st, body["ok"], body["error"]), (200, False, "not_saved"))

    def test_suggest_and_apply_seats(self):
        st, body = call(self.root, "POST", "/api/seats/suggest", {})
        self.assertEqual(st, 200, body)
        self.assertEqual(set(body), {"proposal", "rationale", "warnings", "changes"})
        self.assertEqual(body["proposal"]["lead_family"], "claude")
        st, body = call(self.root, "POST", "/api/seats/apply",
                        {"roles": {"reviewer": {"seat_family": "claude"}}})
        self.assertEqual(st, 422, body)
        self.assertEqual(body["error"]["details"]["violations"][0]["key"], "seat.violation_lead_family")
        st, body = call(self.root, "POST", "/api/seats/apply", {"roles": {"security": {"seat_family": "glm"}}})
        self.assertEqual((st, body["error"]["code"]), (422, "not_hired"))
        st, body = call(self.root, "POST", "/api/seats/apply", {"roles": {"pm": {"variant": "nope"}}})
        self.assertEqual(body["error"]["details"]["violations"][0]["key"], "seat.unknown_variant")
        st, body = call(self.root, "POST", "/api/seats/apply",
                        {"lead_family": "claude", "roles": {"qa": {"seat_family": "glm", "backup": ["gemini"]},
                                                            "pm": {"variant": "pro"}}})
        self.assertEqual(st, 200, body)
        cfg = self.cfg()
        self.assertEqual(cfg["roles"]["qa"], {"tier": "high", "seat_family": "glm", "backup": ["gemini"]})
        self.assertEqual(cfg["roles"]["pm"]["variant"], "pro")
        qa = next(r for r in body["rows"] if r["role"] == "qa")
        self.assertEqual(qa["seats"][0]["family"], "glm")
        st, body = call(self.root, "POST", "/api/seats/apply", {"roles": {"qa": {"seat_family": None, "backup": []}}})
        self.assertEqual(st, 200, body)
        self.assertEqual(self.cfg()["roles"]["qa"], {"tier": "high"})

    def test_reconcile(self):
        st, body = call(self.root, "POST", "/api/runs/reconcile", {})
        self.assertEqual(st, 200, body)
        self.assertEqual(body["closed"], 0)

    def test_usage_refresh_writes_the_status(self):
        with mock.patch("usage.collect", return_value=([], {}, None)):
            st, body = call(self.root, "POST", "/api/usage/refresh", {})
        self.assertEqual(st, 200, body)
        self.assertIsNotNone(body["updated"])
        self.assertNotIn("usd", json.dumps(body).lower())

    def test_settings(self):
        st, body = call(self.root, "PUT", "/api/settings", {"modules": {"agency": True}})
        self.assertEqual((st, body["modules"]), (200, {"agency": True}))
        self.assertEqual(self.cfg()["modules"], {"agency": True})
        self.assertEqual(call(self.root, "PUT", "/api/settings", {"modules": {"agency": "on"}})[0], 400)


if __name__ == "__main__":
    unittest.main()
