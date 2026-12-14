"""`company run` in a `state: v2` product (lib/run_state.py): run.started / run.finished events, the task to
in_progress, the agent's COMPANY_* environment, the heartbeat; and a legacy product recorded exactly as before."""
import hermetic  # noqa: F401  (first: isolates machine state)
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli_v2", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_v2", _loader))
_loader.exec_module(company)

import state  # noqa: E402  (the script put lib on sys.path)
import compat  # noqa: E402  (the script put lib on sys.path)

WORK = "2026-11-18-demo"
SEAT = {"provider": "claude", "model_id": "claude-haiku-5-5", "tier": "low", "family": "claude"}
TOK = {"input": 10, "cache_write": 1, "cache_read": 2, "output": 3, "usd": 0.5, "models": ["claude-haiku-5-5"],
       "source": "session"}
CHILD = 'echo "env:$COMPANY_ROLE:$COMPANY_WORK:$COMPANY_TASK:${COMPANY_RUN:+set}"; sleep 0.4; echo bye'
# its Windows twin (D4: an Argv, no shell): the same env: line, sleep and bye
CHILD_WIN = [sys.executable, "-X", "utf8", "-c",
             "import os, time\n"
             "g = os.environ.get\n"
             "print('env:%s:%s:%s:%s' % (g('COMPANY_ROLE', ''), g('COMPANY_WORK', ''), g('COMPANY_TASK', ''), "
             "'set' if g('COMPANY_RUN') else ''))\n"
             "time.sleep(0.4)\n"
             "print('bye')\n"]


def make_product(v2, name):
    root = os.path.realpath(tempfile.mkdtemp(prefix="company-runv2-"))
    subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
    os.makedirs(os.path.join(root, "company", "work", WORK, "tasks"))
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {builder: {tier: [low, mid]}}\n%s"
                % (name, "state: v2\n" if v2 else ""))
    with open(os.path.join(root, "company", "work", WORK, "tasks", "T01.md"), "w") as f:
        f.write("# T01: make the thing\n")
    return root


class RunTest(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(company, k) for k in ("resolve", "headless_cmd", "session_read_back", "run_tokens",
                                                        "progress_hook", "progress_refresh", "repo_root", "key_env")}
        company.resolve = lambda cfg, role, tier=None, **k: dict(SEAT)
        company.headless_cmd = lambda seat, pf, workdir, args="": CHILD if not compat.IS_WIN \
            else company.Argv(list(CHILD_WIN))
        company.session_read_back = lambda prov, wd, sid: sid
        company.run_tokens = lambda provider, sid, start: dict(TOK)
        company.progress_hook = lambda *a, **k: None
        company.progress_refresh = lambda *a, **k: None
        company.key_env = lambda provider: (None, ())
        self.dirs = []

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(company, k, v)
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def product(self, v2, name):
        root = make_product(v2, name)
        self.dirs.append(root)
        data = tempfile.mkdtemp(prefix="company-runv2-data-")
        self.dirs.append(data)
        state.set_data_dir(name, data)
        company.repo_root = lambda: root
        return root, data

    def run_cmd(self, root):
        a = argparse.Namespace(role="builder", task=None, task_file=os.path.join(root, "company", "work", WORK, "tasks",
                                                                                 "T01.md"),
                               tier="low", workdir=root, family=None, backup=False, no_fallback=True, avoid=None,
                               provider=None, dry_run=False, resume=False)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                company.cmd_run(a)
        return cm.exception.code, out.getvalue(), err.getvalue()

    def test_v2_records_events(self):
        root, data = self.product(True, "Run Vtwo")
        rc, out, err = self.run_cmd(root)
        self.assertEqual(rc, 0, err)
        self.assertIn("env:builder:%s:T01:set" % WORK, out)
        self.assertIn("recorded as events in " + data, err)
        self.assertFalse(os.path.exists(os.path.join(root, "company", "work", WORK, "RUNS.md")))
        self.assertFalse(os.path.exists(os.path.join(root, "company", ".dispatch", "RUNS.md")))
        p = state.Product("Run Vtwo", {"state": "v2"}, data=data)
        try:
            evs = [(r["type"], r["item"], r["actor"], json.loads(r["data"]))
                   for r in p.cx.execute("SELECT * FROM events ORDER BY ts, id")]
            types = [(t, i) for t, i, _, _ in evs]
            item = "t-%s-T01" % WORK
            self.assertEqual(types, [("item.created", "f-" + WORK), ("item.created", item), ("item.status", item),
                                     ("item.status", "f-" + WORK), ("run.started", item), ("run.finished", item)])
            started, finished = evs[4][3], evs[5][3]
            self.assertEqual(evs[4][2], "builder")
            self.assertEqual((started["role"], started["work"], started["task"], started["workdir"], started["pid"]),
                             ("builder", WORK, "T01", root, os.getpid()))
            self.assertEqual(started["seat"], SEAT)
            self.assertEqual(started["label"], "claude · claude-haiku-5-5 · tier low")
            self.assertEqual(finished["run"], started["run"])
            self.assertEqual((finished["exit"], finished["outage"]), (0, False))
            self.assertEqual(finished["tokens"], {"input": 10, "cache_write": 1, "cache_read": 2, "output": 3,
                                                  "source": "session", "models": ["claude-haiku-5-5"]})
            self.assertNotIn("usd", json.dumps(finished))
            run = p.cx.execute("SELECT * FROM runs").fetchone()
            self.assertEqual((run["id"], run["task"], run["item"], run["exit"]), (started["run"], "T01", item, 0))
            hb = p.cx.execute("SELECT * FROM heartbeats WHERE run = ?", (started["run"],)).fetchone()
            self.assertEqual(hb["pid"], os.getpid())
            self.assertIsNotNone(hb["output"])
            self.assertEqual(p.cx.execute("SELECT status FROM items WHERE id = ?", (item,)).fetchone()[0],
                             "in_progress")
        finally:
            p.close()

    def test_v2_interrupt_still_records_run_finished(self):
        root, data = self.product(True, "Run Vintr")
        real = company.run_streaming

        def interrupted(*a, **k):
            raise KeyboardInterrupt
        company.run_streaming = interrupted
        try:
            a = argparse.Namespace(role="builder", task=None, task_file=os.path.join(root, "company", "work", WORK,
                                                                                     "tasks", "T01.md"),
                                   tier="low", workdir=root, family=None, backup=False, no_fallback=True, avoid=None,
                                   provider=None, dry_run=False, resume=False)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(KeyboardInterrupt):
                    company.cmd_run(a)
        finally:
            company.run_streaming = real
        p = state.Product("Run Vintr", {"state": "v2"}, data=data)
        try:
            fin = [json.loads(r["data"]) for r in p.cx.execute("SELECT data FROM events WHERE type = 'run.finished'")]
            self.assertEqual(len(fin), 1)
            self.assertEqual(fin[0]["exit"], 130)
            self.assertIsNotNone(p.cx.execute("SELECT ended FROM runs").fetchone()[0])
        finally:
            p.close()

    def run_dispatched(self, root, task, dispatch, brief=None, dry=False):
        a = argparse.Namespace(role="qa", task=task, task_file=None, tier=None, workdir=root, family=None,
                               backup=False, no_fallback=True, avoid=None, provider=None, dry_run=dry, resume=False,
                               brief=brief, dispatch=dispatch)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if dry:
                company.cmd_run(a)
                return 0, out.getvalue(), err.getvalue()
            with self.assertRaises(SystemExit) as cm:
                company.cmd_run(a)
        return cm.exception.code, out.getvalue(), err.getvalue()

    def test_v2_dispatched_run_records_its_starter(self):
        """`--dispatch <id>`: run.started carries {id, rule, why} from the dispatch.started event, and a run with no
        task or work folder takes that event's item (the hand-off)."""
        root, data = self.product(True, "Run Vdisp")
        p = state.Product("Run Vdisp", {"state": "v2"}, data=data)
        try:
            p.write("item.created", "h-2026-11-19-lead-to-qa-check", {"kind": "handoff", "title": "check", "status":
                                                                      "backlog", "owner": "qa", "from": "lead"},
                    actor="lead")
            ev = p.write("dispatch.started", "h-2026-11-19-lead-to-qa-check",
                         {"rule": "handoff", "role": "qa", "why": "hand-off from lead"}, actor="system")
        finally:
            p.close()
        rc, out, err = self.run_dispatched(root, "check the hand-off", ev["id"])
        self.assertEqual(rc, 0, err)
        p = state.Product("Run Vdisp", {"state": "v2"}, data=data)
        try:
            r = p.cx.execute("SELECT item, data FROM events WHERE type = 'run.started'").fetchone()
            self.assertEqual(r["item"], "h-2026-11-19-lead-to-qa-check")
            self.assertEqual(json.loads(r["data"])["dispatch"],
                             {"id": ev["id"], "rule": "handoff", "why": "hand-off from lead"})
            run = p.cx.execute("SELECT role, item FROM runs").fetchone()
            self.assertEqual((run["role"], run["item"]), ("qa", "h-2026-11-19-lead-to-qa-check"))
        finally:
            p.close()

    def test_v2_dispatch_unknown_id_and_plain_run(self):
        """An id with no dispatch.started event is still recorded as {"id"}; a run without --dispatch has none."""
        root, data = self.product(True, "Run Vdisp2")
        rc, _, err = self.run_dispatched(root, "work on company/work/%s" % WORK, "01JD0000000000000000000000")
        self.assertEqual(rc, 0, err)
        rc, _, err = self.run_cmd(root)
        self.assertEqual(rc, 0, err)
        p = state.Product("Run Vdisp2", {"state": "v2"}, data=data)
        try:
            got = [(r["item"], json.loads(r["data"]).get("dispatch"))
                   for r in p.cx.execute("SELECT item, data FROM events WHERE type = 'run.started' ORDER BY seq")]
            self.assertEqual(got, [("f-" + WORK, {"id": "01JD0000000000000000000000"}),
                                   ("t-%s-T01" % WORK, None)])
        finally:
            p.close()

    def test_brief_goes_before_the_task(self):
        root, _ = self.product(True, "Run Vbrief")
        bf = os.path.join(root, "brief.md")
        with open(bf, "w") as f:
            f.write("# Dispatched run: qa\nWhy: hand-off from lead\n")
        _, out, _ = self.run_dispatched(root, "check the hand-off", None, brief=bf, dry=True)
        self.assertIn("Task:\n# Dispatched run: qa\nWhy: hand-off from lead\n\ncheck the hand-off\n", out)

    def test_legacy_unchanged(self):
        root, data = self.product(False, "Run Legacy")
        rc, out, err = self.run_cmd(root)
        self.assertEqual(rc, 0, err)
        self.assertIn("env::::", out)                      # nothing exported to the agent
        self.assertIn("recorded in company/work/%s/RUNS.md, company/.dispatch/RUNS.md" % WORK,
                      err.replace("\\", "/"))
        for rel in ("company/work/%s/RUNS.md" % WORK, "company/.dispatch/RUNS.md"):
            with open(os.path.join(root, rel)) as f:
                text = f.read()
            self.assertTrue(text.startswith(company.RUNS_HEADER), rel)
            rows = text[len(company.RUNS_HEADER):].splitlines()
            self.assertEqual(len(rows), 2)
            self.assertRegex(rows[0], r"^\| \d{4}-\d\d-\d\d \d\d:\d\d \| builder \| claude · claude-haiku-5-5 · tier low "
                                      r"\| %s \| `%s` \| started \| – \|$" % (WORK, re.escape(root)))
            self.assertRegex(rows[1], r"^\| \d{4}-\d\d-\d\d \d\d:\d\d \| builder \| claude · claude-haiku-5-5 · tier low "
                                      r"\| %s \| `%s` \| exit 0, 0 min \| 16 tok · \$0\.50 \|$" % (WORK, re.escape(root)))
        self.assertEqual(os.listdir(data), [])
        self.assertFalse(os.path.exists(state.db_path("Run Legacy")))


if __name__ == "__main__":
    unittest.main()
