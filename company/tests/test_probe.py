"""T02: set_down, the list of downs, `Check again` (probe.check), POST downs/check and `company check`. Tool scripts are
stubs on PATH; no real AI runs and the real down.yml is never touched (hermetic COMPANY_STATE_DIR)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import probe  # noqa: E402

BIN = os.path.join(HERE, "..", "bin", "company")
_loader = importlib.machinery.SourceFileLoader("company_cli_probe", BIN)
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_probe", _loader))
_loader.exec_module(company)

CFG = {"product": "T", "lead_family": "claude", "providers": ["claude"], "roles": {"lead": {"tier": "high"}}}
CFG_YML = "product: Demo\nlead_family: claude\nproviders: [claude]\nroles:\n  lead: {tier: high}\n"
MODEL = "claude-sonnet-5-5"


def stub(directory, body):
    p = os.path.join(directory, "claude")
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.bindir = tempfile.mkdtemp(prefix="company-stub-")
        env = mock.patch.dict(os.environ, {"PATH": self.bindir + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(shutil.rmtree, self.bindir, ignore_errors=True)
        self.addCleanup(lambda: os.path.exists(company.DOWN_FILE) and os.remove(company.DOWN_FILE))

    def mark(self, key, name, **kw):
        company.set_down(key, name, dict({"since": "2026-12-01 08:00", "reason": "weekly limit"}, **kw))

    def test_a_set_down_round_trip(self):
        self.mark("down_models", MODEL)
        self.assertEqual(company.down_models()[MODEL]["reason"], "weekly limit")
        company.set_down("down_models", MODEL, None)
        self.assertEqual(company.down_models(), {})

    def test_b_downs_fields_and_auto(self):
        self.mark("down_models", MODEL, checked="2026-12-01 09:00", check_detail="x")
        self.mark("down", "gemini", reason="auto-quota 90%", since="2026-11-30 01:00")
        self.mark("down_providers", "agy")
        d = probe.downs(company)
        self.assertEqual(d[0]["name"], "gemini")  # oldest first
        self.assertTrue(d[0]["auto"] and d[0]["kind"] == "family")
        m = next(x for x in d if x["name"] == MODEL)
        self.assertEqual((m["kind"], m["auto"], m["checked"], m["check_detail"], m["reason"]),
                         ("model", False, "2026-12-01 09:00", "x", "weekly limit"))

    def test_c_a_passing_check_makes_it_available(self):
        stub(self.bindir, "echo OK")
        self.mark("down_models", MODEL)
        r = probe.check(company, CFG, MODEL, "model")
        self.assertTrue(r["ok"], r)
        self.assertNotIn(MODEL, company.down_models())

    def test_d_an_unrecognised_model_stays_down_with_the_line(self):
        stub(self.bindir, "echo 'error: model x is not recognized'; exit 1")
        self.mark("down_models", MODEL)
        r = probe.check(company, CFG, MODEL, "model")
        self.assertFalse(r["ok"])
        e = company.down_models()[MODEL]
        self.assertEqual(e["check_detail"], "error: model x is not recognized")
        self.assertEqual(r["detail"], e["check_detail"])
        self.assertTrue(e["checked"] and e["since"] == "2026-12-01 08:00")

    def test_e_a_usage_limit_is_not_ok(self):
        stub(self.bindir, "echo 'usage limit reached'; exit 1")
        self.mark("down_models", MODEL)
        self.assertFalse(probe.check(company, CFG, MODEL, "model")["ok"])
        self.assertIn(MODEL, company.down_models())

    def test_no_enabled_tool_is_reported_as_no_tool(self):
        self.mark("down_models", MODEL)
        r = probe.check(company, dict(CFG, providers=[]), MODEL, "model")
        self.assertEqual((r["ok"], r["detail"], r["still_down"]), (False, "no_tool", True))


class ApiAndCliTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-probe-api-")
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company", ".dispatch"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(CFG_YML)
        self.bindir = tempfile.mkdtemp(prefix="company-stub-")
        stub(self.bindir, "echo OK")
        env = mock.patch.dict(os.environ, {"PATH": self.bindir + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.bindir, ignore_errors=True)
        self.addCleanup(lambda: os.path.exists(company.DOWN_FILE) and os.remove(company.DOWN_FILE))

    def call(self, path, body):
        return api.handle(self.root, "Demo", 8795, "POST", path, {}, json.dumps(body).encode())

    def test_f_post_downs_check(self):
        status, out = self.call("/api/downs/check", {"name": MODEL, "kind": "model"})
        self.assertEqual((status, out["error"]["code"]), (404, "not_down"))
        company.set_down("down_models", MODEL, {"since": "2026-12-01 08:00", "reason": "x"})
        with mock.patch.object(api.cli(), "cmd_refresh", lambda root: None):
            status, out = self.call("/api/downs/check", {"name": MODEL, "kind": "model"})
        self.assertEqual(status, 200)
        self.assertTrue(out["ok"], out)
        self.assertNotIn(MODEL, company.down_models())

    def test_g_company_check_exit_codes(self):
        env = dict(os.environ, NO_COLOR="1")
        run = lambda: subprocess.run([sys.executable, BIN, "check", MODEL, "--model"], cwd=self.root, env=env,
                                     capture_output=True, text=True)
        company.set_down("down_models", MODEL, {"since": "2026-12-01 08:00", "reason": "x"})
        r = run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"{MODEL}: available again", r.stdout)
        stub(self.bindir, "echo 'error: model x is not recognized'; exit 1")
        company.set_down("down_models", MODEL, {"since": "2026-12-01 08:00", "reason": "x"})
        r = run()
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"{MODEL}: still down: error: model x is not recognized", r.stdout)


if __name__ == "__main__":
    unittest.main()
