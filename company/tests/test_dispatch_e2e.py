"""End-to-end proof of the dispatcher (company-hq work folder 2026-11-19-company-dispatcher, PLAN.md verification 5
and 7): a throwaway v2 product, `company serve` from this kit with the dispatcher On, and a fake seat: `claude` is a
stub first on PATH that records its call and takes and closes the hand-off named in its prompt; every other model
tool is a stub that writes REAL MODEL CALLED and fails. A hand-off starts one run; a console restart and a second
console at the same time start nothing again. Nothing here can reach a real model."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.realpath(os.path.join(HERE, "..", "bin", "company"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import compat  # noqa: E402
import state  # noqa: E402
import winstub  # noqa: E402
import yaml  # noqa: E402

YAML_DIR = os.path.dirname(os.path.dirname(os.path.realpath(yaml.__file__)))   # a --user PyYAML under the real HOME

CLAUDE_STUB = """#!/bin/sh
echo "claude called" >> "{calls}"; printf '%s\\n' "$*" >> "{calls}.args"
h=$(printf '%s' "$*" | grep -o 'company handoff take h-[a-z0-9-]*' | head -1 | sed 's/company handoff take //')
if [ -n "$h" ]; then
  "{py}" "{bin}" handoff take "$h" && "{py}" "{bin}" handoff done "$h"
fi
exit 0
"""
CLAUDE_STUB_PY = """import re, subprocess, sys
args = " ".join(sys.argv[1:]) + (" " + sys.stdin.read() if "-p" in sys.argv else "")   # Windows: prompt on stdin
with open({calls!r}, "a") as f:
    f.write("claude called\\n")
with open({calls!r} + ".args", "a") as f:
    f.write(args + "\\n")
m = re.search(r"company handoff take (h-[a-z0-9-]+)", args)
if m:
    h = m.group(1)
    if subprocess.call([{py!r}, {bin!r}, "handoff", "take", h]) == 0:
        subprocess.call([{py!r}, {bin!r}, "handoff", "done", h])
sys.exit(0)
"""
REAL_STUB_PY = """import sys
with open({real!r}, "a") as f:
    f.write("REAL MODEL CALLED: " + sys.argv[0] + "\\n")
sys.exit(97)
"""
REAL_STUB = """#!/bin/sh
echo "REAL MODEL CALLED: $0" >> "{real}"
exit 97
"""

CHAIN_STUB = """#!{py}
# The fake seat of the chain test: plays each role's run from its brief (argv) and $COMPANY_ROLE; no model.
import json, os, re, subprocess, sys
T, BIN, PY, W = {t!r}, {bin!r}, {py!r}, "2026-01-01-demo"
role, prompt = os.environ.get("COMPANY_ROLE", "?"), " ".join(sys.argv[1:])
if os.name == "nt" and "-p" in sys.argv:   # Windows: `company run` sends the prompt on stdin
    prompt += " " + sys.stdin.read()
with open(os.path.join(T, "calls.txt"), "a") as f:
    f.write(role + "\\n")
with open(os.path.join(T, "calls.txt.args"), "a") as f:
    f.write(json.dumps([role, prompt]) + "\\n")
def co(*a):
    subprocess.run([PY, BIN] + list(a), check=True)
def put(name, text, mode="w"):
    d = os.path.join(T, "data", "work", W)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), mode) as f:
        f.write(text)
idea = open(os.path.join(T, "idea.txt")).read().strip()
m = re.search(r"company handoff take (h-[a-z0-9-]+)", prompt)
h = m.group(1) if m else None
if h:
    co("handoff", "take", h)
if role == "pm" and "Questions: " in prompt:
    co("ask", "ceo", "Who uses it?", "--why", "It sets the scope", "--option", "Only the CEO", "--option",
       "Everyone", "--item", idea)
    co("ask", "ceo", "Which screen first?", "--why", "It sets the order", "--item", idea)
elif role == "pm" and "The CEO's answer" in prompt:
    put("SPEC.md", "# SPEC: demo\\n\\nStatus: draft\\n\\n## CEO's answers\\n- answered\\n")
    sys.path.insert(0, os.path.join(os.path.dirname(BIN), "..", "lib"))
    import state, state_cmds, yaml
    root = os.path.join(T, "root")
    cfg = yaml.safe_load(open(os.path.join(root, "company", "company.yml")))
    p = state.for_root(root, cfg)
    p.ingest()
    state_cmds.ensure_feature(p, W, "pm")
    state_cmds.set_status(p, "f-" + W, "spec", "pm")
    p.close()
    co("ask", "ceo", "Approve the SPEC of demo", "--kind", "spec", "--item", "f-" + W)
elif role == "lead" and "SPEC approved" in prompt:
    put("PLAN.md", "# PLAN: demo\\n\\n## Run log\\n- 2026-01-01 plan run: done · next: phase 1 · status: ok\\n")
elif role == "lead" and "phase 1 run" in prompt:
    put("PLAN.md", "- 2026-01-01 phase 1 run: done, merged at abc1234 · status: done\\n", "a")
    co("handoff", "qa", "check: demo merged at abc1234", "--item", "f-" + W)
elif role == "qa":
    co("handoff", "lead", "QA-BUG-01: demo breaks on an empty list", "--item", "f-" + W)
if h:
    co("handoff", "done", h)
sys.exit(0)
"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class E2E(unittest.TestCase):
    NAME = "DispE2E"

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="company-disp-e2e-"))
        self.root, self.data = os.path.join(self.t, "root"), os.path.join(self.t, "data")
        self.calls, self.real = os.path.join(self.t, "calls.txt"), os.path.join(self.t, "real.txt")
        for d in ("home", "tmp", "stub", "root/company"):
            os.makedirs(os.path.join(self.t, d))
        for d in ("events", "work", "handoffs", "views"):
            os.makedirs(os.path.join(self.data, d))
        compat.make_dir_link(os.path.join(self.data, "work"), os.path.join(self.root, "company", "work"))
        compat.make_dir_link(os.path.join(self.data, "handoffs"), os.path.join(self.root, "company", "handoffs"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nstate: v2\n"
                    "roles: {pm: {tier: high}, lead: {tier: high}, builder: {tier: [low, mid]}, qa: {tier: high}}\n"
                    "dispatcher: {mode: on}\n" % self.NAME)
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A"], check=True)
        subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m",
                        "init"], check=True)
        state.set_data_dir(self.NAME, self.data)
        stub = os.path.join(self.t, "stub")
        for tool, text, twin in ([("claude", CLAUDE_STUB, CLAUDE_STUB_PY)]
                                 + [(x, REAL_STUB, REAL_STUB_PY) for x in ("opencode", "agy", "codex", "gemini")]):
            fmt = dict(calls=self.calls, real=self.real, py=sys.executable, bin=BIN)
            winstub.exe(os.path.join(stub, tool), text.format(**fmt), twin.format(**fmt))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        self.env.update({"PATH": stub + os.pathsep + os.environ.get("PATH", ""), "HOME": os.path.join(self.t, "home"),
                         "TMPDIR": os.path.join(self.t, "tmp"), "COMPANY_STATE_DIR": os.environ["COMPANY_STATE_DIR"],
                         "COMPANY_PROGRESS": "0", "COMPANY_PROGRESS_OPEN": "0", "COMPANY_DISPATCH_TICK_S": "1",
                         "COMPANY_DISPATCH_SETTLE_S": "1", "COMPANY_BG_DIR": os.path.join(self.t, "bg"),
                         "PYTHONPATH": YAML_DIR})
        self.servers = []
        self.real_tmp = self.listing(os.path.expanduser("~/tmp"))

    def tearDown(self):
        for s in self.servers:
            self.stop(s)
        try:
            os.remove(state.db_path(self.NAME))
        except OSError:
            pass
        shutil.rmtree(os.path.join(state.products_dir(), state.slug(self.NAME)), ignore_errors=True)
        shutil.rmtree(self.t, ignore_errors=True)

    @staticmethod
    def listing(d):
        try:
            return set(os.listdir(d))
        except OSError:
            return set()

    def company(self, *args):
        r = subprocess.run([sys.executable, BIN, *args], cwd=self.root, env=self.env, capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def serve(self):
        port = free_port()
        with open(os.path.join(self.t, "serve-%d.log" % port), "w") as log:
            s = subprocess.Popen([sys.executable, BIN, "serve", "--port", str(port)], cwd=self.root, env=self.env,
                                 stdout=log, stderr=subprocess.STDOUT)
        self.servers.append(s)
        return s

    @staticmethod
    def stop(s):
        if s.poll() is None:
            s.terminate()
            try:
                s.wait(10)
            except subprocess.TimeoutExpired:
                s.kill()
                s.wait()

    def rows(self, type_):
        p = state.Product(self.NAME, {"product": self.NAME, "state": "v2"})
        try:
            p.ingest()
            return [dict(json.loads(r["data"]), _item=r["item"]) for r in p.cx.execute(
                "SELECT item, data FROM events WHERE type = ? ORDER BY seq", (type_,))]
        finally:
            p.close()

    def lines(self, path):
        try:
            with open(path) as f:
                return [x for x in f.read().splitlines() if x.strip()]
        except OSError:
            return []

    def logs(self):
        """The consoles' logs, the dispatcher's status and its runs' logs (for a failure message)."""
        out = []
        ddir = os.path.join(state.products_dir(), state.slug(self.NAME), "dispatch")
        for d in (self.t, ddir):
            for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                if n.endswith((".log", ".json")):
                    with open(os.path.join(d, n), errors="replace") as f:
                        out.append("== %s\n%s" % (n, f.read()[-3000:]))
        return "\n".join(out)

    def wait_for(self, fn, max_s=90):
        end = time.time() + max_s
        while time.time() < end:
            if fn():
                return True
            time.sleep(0.5)
        return False

    def test_handoff_starts_one_run_and_restarts_start_nothing(self):
        self.serve()
        self.company("handoff", "qa", "check: demo merged", "--as", "lead")
        ok = self.wait_for(lambda: any(e.get("outcome") for e in self.rows("dispatch.ended")))
        logs = self.logs()
        self.assertTrue(ok, "no dispatch.ended within 90 s\n" + logs)
        started = self.rows("dispatch.started")
        self.assertEqual(len(started), 1)
        self.assertEqual((started[0]["rule"], started[0]["role"]), ("handoff", "qa"))
        runs = self.rows("run.started")
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["dispatch"]["rule"], "handoff")
        self.assertEqual(self.rows("dispatch.ended")[0]["outcome"], "ok")
        self.assertEqual(len(self.lines(self.calls)), 1)
        self.assertIn("done", self.company("item", "show", started[0]["_item"]))
        # the console stops; it and a second one on another port start again: nothing starts twice
        for s in list(self.servers):
            self.stop(s)
        self.serve()
        self.serve()
        time.sleep(5)
        self.assertEqual(len(self.rows("dispatch.started")), 1)
        self.assertEqual(len(self.lines(self.calls)), 1)
        self.assertEqual(self.lines(self.real), [])
        self.assertEqual(self.listing(os.path.expanduser("~/tmp")) - self.real_tmp, set())

    def test_chain_from_an_idea_to_a_qa_bug_needs_no_session(self):
        """PLAN verification 8 and 9: Send to pm (questions first) → pm asks 2 → the CEO answers both → pm once →
        SPEC approved → lead plan run → lead phase 1 run (Run log next:) → qa → a bug hand-off → lead. Six runs,
        each started by the dispatcher, all on the stub seat."""
        import api
        chain = CHAIN_STUB.format(t=self.t, bin=BIN, py=sys.executable)
        winstub.exe(os.path.join(self.t, "stub", "claude"), chain, chain.split("\n", 1)[1])

        def call(method, path, body=None):
            st, obj = api.handle(self.root, self.NAME, 8795, method, "/api/" + path, {},
                                 json.dumps(body).encode() if body is not None else b"")
            self.assertEqual(st, 200, obj)
            return obj

        def ceo_open(kind=None):
            p = state.Product(self.NAME, {"product": self.NAME, "state": "v2"})
            try:
                p.ingest()
                return [r[0] for r in p.cx.execute(
                    "SELECT id FROM decisions WHERE state = 'open' AND to_role = 'ceo' AND (? IS NULL OR dkind = ?)"
                    " ORDER BY opened, id", (kind, kind))]
            finally:
                p.close()

        def ended(n):
            return lambda: len([e for e in self.rows("dispatch.ended") if e.get("outcome")]) >= n

        idea = call("POST", "ideas", {"text": "A demo screen"})["id"]
        with open(os.path.join(self.t, "idea.txt"), "w") as f:
            f.write(idea)
        self.serve()
        call("POST", "items/%s/to-pm" % idea, {})
        self.assertTrue(self.wait_for(lambda: len(ceo_open()) == 2), "the pm asked no questions\n" + self.logs())
        first, second = ceo_open()
        call("POST", "waiting/%s/answer" % first, {"text": "Only the CEO"})
        time.sleep(5)
        self.assertEqual(len(self.rows("dispatch.started")), 1, "started before the round was answered")
        call("POST", "waiting/%s/answer" % second, {"text": "The list first"})
        self.assertTrue(self.wait_for(lambda: len(ceo_open("spec")) == 1), "no SPEC to approve\n" + self.logs())
        call("POST", "waiting/%s/approve" % ceo_open("spec")[0], {})
        self.assertTrue(self.wait_for(ended(6), 150), "the chain stopped\n" + self.company("dispatch", "plan") + self.logs())
        time.sleep(4)
        started = self.rows("dispatch.started")
        self.assertEqual([(e["rule"], e["role"]) for e in started],
                         [("handoff", "pm"), ("answer", "pm"), ("handoff", "lead"), ("runlog", "lead"),
                          ("handoff", "qa"), ("handoff", "lead")])
        self.assertEqual([e["outcome"] for e in self.rows("dispatch.ended")], ["ok"] * 6)
        self.assertEqual(self.lines(self.calls), ["pm", "pm", "lead", "lead", "qa", "lead"])
        pm2 = json.loads(self.lines(self.calls + ".args")[1])[1]
        self.assertIn("Only the CEO", pm2)
        self.assertIn("The list first", pm2)
        runs = self.rows("run.started")
        self.assertEqual(len(runs), 6)
        self.assertTrue(all(r.get("dispatch", {}).get("rule") for r in runs))
        self.assertEqual(self.lines(self.real), [])
        self.assertEqual(self.listing(os.path.expanduser("~/tmp")) - self.real_tmp, set())


if __name__ == "__main__":
    unittest.main()
