"""T05: a real limit moves the role to its backup, marks that model down with the tool's own words and records the
move; an overload does neither. GET moves / dismiss / back. Tools are stubs on PATH; machine state is hermetic."""
import hermetic  # noqa: F401  (first: isolates machine state)
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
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
_loader = importlib.machinery.SourceFileLoader("company_cli_limit", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_limit", _loader))
_loader.exec_module(company)
import api  # noqa: E402
import moves  # noqa: E402

PRIMARY = {"provider": "claude", "model_id": "claude-sonnet-5-5", "tier": "mid", "family": "claude", "ids": {}}
BACKUP = {"provider": "codex", "model_id": "gpt-5-codex", "tier": "mid", "family": "gpt", "ids": {}}
LIMIT = "You've hit your usage limit · resets 7pm"
CFG_YML = "product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {builder: {tier: mid}}\n"


def stub(directory, name, body):
    p = os.path.join(directory, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


class LimitMoveTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-limit-"))
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(CFG_YML)
        self.bindir = tempfile.mkdtemp(prefix="company-stub-")
        env = mock.patch.dict(os.environ, {"PATH": self.bindir + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.bindir, ignore_errors=True)
        for f in (company.DOWN_FILE, moves._file()):
            self.addCleanup(lambda f=f: os.path.exists(f) and os.remove(f))
        self.saved = {k: getattr(company, k) for k in ("resolve", "try_backups", "alt_route", "headless_cmd",
                                                        "session_read_back", "run_tokens", "progress_hook",
                                                        "progress_refresh", "repo_root", "key_env")}
        company.resolve = lambda cfg, role, tier=None, **k: dict(PRIMARY)
        company.try_backups = lambda *a, **k: [dict(BACKUP)]
        company.alt_route = lambda cfg, s: None
        company.headless_cmd = lambda seat, pf, wd, args="": "primary" if seat is not BACKUP and seat["provider"] == "claude" else "backup"
        company.session_read_back = lambda prov, wd, sid: sid
        company.run_tokens = lambda provider, sid, start: None
        company.progress_hook = lambda *a, **k: None
        company.progress_refresh = lambda *a, **k: None
        company.key_env = lambda provider: (None, ())
        company.repo_root = lambda: self.root
        self.addCleanup(lambda: [setattr(company, k, v) for k, v in self.saved.items()])
        stub(self.bindir, "backup", "echo done")
        if os.path.exists(company.DOWN_FILE):
            os.remove(company.DOWN_FILE)

    def run_cmd(self):
        a = argparse.Namespace(role="builder", task="do it", task_file=None, tier="mid", workdir=self.root,
                               family=None, backup=False, no_fallback=False, avoid=None, provider=None,
                               dry_run=False, resume=False)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                company.cmd_run(a)
        return cm.exception.code, out.getvalue(), err.getvalue()

    def test_a_a_limit_moves_the_role_and_is_recorded(self):
        stub(self.bindir, "primary", f"echo \"{LIMIT}\"; exit 1")
        rc, out, err = self.run_cmd()
        self.assertEqual(rc, 0, err)
        self.assertIn("done", out)
        e = company.down_models()["claude-sonnet-5-5"]
        self.assertTrue(e["reason"].startswith("limit: You've hit your usage limit"), e)
        ms = moves.recent(self.root)
        self.assertEqual(len(ms), 1)
        m = ms[0]
        self.assertEqual((m["role"], m["from"]["model_id"], m["from"]["provider"], m["to"]["model_id"],
                          m["to"]["provider"]), ("builder", "claude-sonnet-5-5", "claude", "gpt-5-codex", "codex"))
        self.assertIn("usage limit", m["said"])

    def test_b_an_overload_marks_nothing_and_records_no_move(self):
        stub(self.bindir, "primary", "echo '529 overloaded'; exit 1")
        rc, out, err = self.run_cmd()
        self.assertEqual(rc, 0, err)
        self.assertIn("done", out)
        self.assertEqual(company.down_models(), {})
        self.assertEqual(moves.recent(self.root), [])

    def test_weekly_limit_alone_moves(self):
        for word in ("weekly", "daily", "session"):
            with self.subTest(word=word):
                if os.path.exists(company.DOWN_FILE):
                    os.remove(company.DOWN_FILE)
                if os.path.exists(moves._file()):
                    os.remove(moves._file())
                line = f"You've hit your {word} limit"
                stub(self.bindir, "primary", f"echo \"{line}\"; exit 1")
                rc, out, err = self.run_cmd()
                self.assertEqual(rc, 0, err)
                self.assertIn("done", out)
                e = company.down_models()["claude-sonnet-5-5"]
                self.assertIn(line, e["reason"])
                self.assertEqual(len(moves.recent(self.root)), 1)

    def test_c_the_api_lists_dismisses_and_switches_back(self):
        stub(self.bindir, "primary", f"echo \"{LIMIT}\"; exit 1")
        self.run_cmd()
        call = lambda m, p: api.handle(self.root, "Demo", 8795, m, p, {}, b"")
        status, out = call("GET", "/api/moves")
        self.assertEqual((status, len(out["moves"])), (200, 1))
        mid = out["moves"][0]["id"]
        # back while the tool still says its limit: still down, move kept
        stub(self.bindir, "claude", f"echo \"{LIMIT}\"; exit 1")
        with mock.patch.object(api.cli(), "cmd_refresh", lambda root: None):
            status, r = call("POST", f"/api/moves/{mid}/back")
            self.assertEqual(status, 200)
            self.assertFalse(r["ok"], r)
            self.assertIn("claude-sonnet-5-5", company.down_models())
            self.assertEqual(len(call("GET", "/api/moves")[1]["moves"]), 1)
            # the tool answers again
            stub(self.bindir, "claude", "echo OK")
            status, r = call("POST", f"/api/moves/{mid}/back")
        self.assertTrue(r["ok"], r)
        self.assertNotIn("claude-sonnet-5-5", company.down_models())
        self.assertEqual(call("GET", "/api/moves")[1]["moves"], [])

    def test_d_dismiss_hides_it(self):
        stub(self.bindir, "primary", f"echo \"{LIMIT}\"; exit 1")
        self.run_cmd()
        call = lambda m, p: api.handle(self.root, "Demo", 8795, m, p, {}, b"")
        mid = call("GET", "/api/moves")[1]["moves"][0]["id"]
        self.assertEqual(call("POST", f"/api/moves/{mid}/dismiss"), (200, {"ok": True}))
        self.assertEqual(call("GET", "/api/moves")[1]["moves"], [])
        self.assertEqual(call("POST", "/api/moves/abcdef0123456789/dismiss")[0], 404)


if __name__ == "__main__":
    unittest.main()
