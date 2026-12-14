"""qa's kit for the dispatcher acceptance tests (work folder 2026-11-19-company-dispatcher, QA-PLAN.md).

A throwaway `state: v2` product in temp folders, and a stub folder put first on PATH so that every run the dispatcher
starts is a real `company run <role>` (this worktree's kit) whose agent is a stub: **no test here ever starts a real
model run.**
- `claude` (the only provider the test products have) is a Python stub: it records each call (role, run, argv,
  prompt, cwd, pid) in `$QA_STUB_DIR/calls.jsonl`, then runs `$QA_STUB_DIR/on-<role>-<n>.sh` (the role's n-th call,
  1-based) or `on-<role>.sh` with the prompt in `$QA_PROMPT`; with neither, it takes and finishes the hand-off the
  prompt names (`company handoff take|done h-…`), and exits 0.
- `opencode`, `agy`, `codex`, `gemini` (other families' tools, e.g. a backup seat) write `REAL MODEL CALLED` to
  `$QA_STUB_DIR/real.log` and exit 97: a test asserts that file never appears.
- `company` runs this worktree's kit, never the installed one (`company-stable` stays untouched).
Machine state is the temp `COMPANY_STATE_DIR` of `hermetic` (imported first by every test module).
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
COMPANY = os.path.join(KIT, "company", "bin", "company")
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import compat  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402
import winstub  # noqa: E402

WORK = "2026-11-19-demo"
FID = "f-" + WORK
ROLES = ("pm", "lead", "builder", "qa")
RUN_ENV = ("COMPANY_RUN", "COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK")   # a qa run's own leak into children
KEY_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ZHIPU_API_KEY",
           "GLM_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")

CLAUDE_STUB = r'''#!/usr/bin/env python3
"""qa stub for Claude Code (tests/qa_dispatch_kit.py): records the call, never calls a model."""
import json, os, re, subprocess, sys, time
d = os.environ["QA_STUB_DIR"]
if "-p" not in sys.argv[1:]:          # a version or sign-in check: answer it, record nothing
    print('{"loggedIn": true} 9.9.9 (qa stub)')
    sys.exit(0)
if os.name == "nt":                  # Windows: `company run` sends the prompt on stdin (providers' `windows:`)
    prompt, args = sys.stdin.read(), sys.argv[1:]
else:
    prompt, args = sys.argv[-1], sys.argv[1:-1]
role = os.environ.get("COMPANY_ROLE", "?")
log = os.path.join(d, "calls.jsonl")
n = 1
if os.path.exists(log):
    with open(log) as f:
        n += sum(1 for line in f if json.loads(line).get("role") == role)
with open(log, "a") as f:
    f.write(json.dumps({"role": role, "n": n, "run": os.environ.get("COMPANY_RUN"),
                        "work": os.environ.get("COMPANY_WORK"), "task": os.environ.get("COMPANY_TASK"),
                        "argv": args, "prompt": prompt, "cwd": os.getcwd(), "pid": os.getpid(),
                        "t": time.time()}) + "\n")
env = dict(os.environ, QA_PROMPT=prompt, QA_N=str(n))
for name in ("on-%s-%d.sh" % (role, n), "on-%s.sh" % role):
    script = os.path.join(d, name)
    if os.path.exists(script):
        sys.exit(subprocess.call(["sh", script], env=env))
m = re.search(r"company handoff take (h-[a-z0-9-]+)", prompt)
if m:
    nt = os.name == "nt"                # cmd.exe finds company.cmd (PATHEXT); CreateProcess only adds .exe
    subprocess.call(["company", "handoff", "take", m.group(1)], shell=nt)
    subprocess.call(["company", "handoff", "done", m.group(1)], shell=nt)
sys.exit(0)
'''

OTHER_STUB = '''#!/bin/sh
# qa stub for a non-Claude tool (tests/qa_dispatch_kit.py): a test product never reaches it.
echo "REAL MODEL CALLED: $(basename "$0") $*" >> "$QA_STUB_DIR/real.log"
exit 97
'''

OTHER_STUB_PY = '''import os, sys
with open(os.path.join(os.environ["QA_STUB_DIR"], "real.log"), "a") as f:
    f.write("REAL MODEL CALLED: %s %s\\n" % (os.path.basename(sys.argv[0]), " ".join(sys.argv[1:])))
sys.exit(97)
'''

COMPANY_STUB = '''#!/bin/sh
exec "%s" "%s" "$@"
''' % (sys.executable, COMPANY)

COMPANY_STUB_PY = '''import subprocess, sys
sys.exit(subprocess.call([%r, "-X", "utf8", %r] + sys.argv[1:]))
''' % (sys.executable, COMPANY)


def _exe(path, text, py=None):
    winstub.exe(path, text, py)


def yml_block(dispatcher):
    """The `dispatcher:` block of company.yml (D8) from a dict; "" for None (the key absent: Off)."""
    if dispatcher is None:
        return ""
    lines = ["dispatcher:"]
    for k, v in dispatcher.items():
        lines.append("  %s: %s" % (k, json.dumps(v)))
    return "\n".join(lines) + "\n"


class Product:
    """A throwaway product: git repo `root` (company/company.yml, company/work and company/handoffs linked to the
    data repo as in v2), data repo `data`, stub folder `stubs` first on PATH (set in os.environ until close())."""

    def __init__(self, v2=True, dispatcher=None, roles=ROLES, tag="qa"):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-qadisp-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="company-qadisp-data-"))
        self.stubs = os.path.realpath(tempfile.mkdtemp(prefix="company-qadisp-stubs-"))
        self.name = "Qadisp %s %s" % (tag, os.path.basename(self.root)[-8:])
        self.v2 = v2
        self.roles = roles
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True, stdin=subprocess.DEVNULL, timeout=120)
        subprocess.run(["git", "-C", self.root, "-c", "user.name=qa", "-c", "user.email=qa@example.invalid",
                        "commit", "-q", "--allow-empty", "-m", "init"], check=True, stdin=subprocess.DEVNULL, timeout=120)
        os.makedirs(os.path.join(self.root, "company"))
        for d in ("events", "work", "handoffs"):
            os.makedirs(os.path.join(self.data, d))
        if v2:
            for d in ("work", "handoffs"):
                compat.make_dir_link(os.path.join(self.data, d), os.path.join(self.root, "company", d))
        else:
            os.makedirs(os.path.join(self.root, "company", "work"))
        self.write_yml(dispatcher)
        state.set_data_dir(self.name, self.data)
        _exe(os.path.join(self.stubs, "claude"), CLAUDE_STUB)
        for tool in ("opencode", "agy", "codex", "gemini"):
            _exe(os.path.join(self.stubs, tool), OTHER_STUB, OTHER_STUB_PY)
        _exe(os.path.join(self.stubs, "company"), COMPANY_STUB, COMPANY_STUB_PY)
        self._env = {k: os.environ.get(k) for k in ("PATH", "QA_STUB_DIR", "QA_DATA", "COMPANY_PROGRESS",
                                                     "COMPANY_PROGRESS_OPEN") + RUN_ENV + KEY_ENV}
        os.environ["PATH"] = self.stubs + os.pathsep + os.environ.get("PATH", "")
        os.environ["QA_STUB_DIR"] = self.stubs
        os.environ["QA_DATA"] = self.data
        os.environ["COMPANY_PROGRESS"] = "0"
        os.environ["COMPANY_PROGRESS_OPEN"] = "0"
        for k in RUN_ENV + KEY_ENV:
            os.environ.pop(k, None)
        # the safety net itself: `claude` on PATH is the stub, whatever is installed on this machine
        assert winstub.which_is("claude", os.path.join(self.stubs, "claude")), shutil.which("claude")
        assert winstub.which_is("company", os.path.join(self.stubs, "company")), shutil.which("company")

    # ---------- files ----------
    def write_yml(self, dispatcher=None, extra=""):
        roles = ", ".join("%s: {}" % r if r != "builder" else "builder: {tier: [low, mid]}" for r in self.roles)
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {%s}\n%s%s%s"
                    % (self.name, roles, "state: v2\n" if self.v2 else "", yml_block(dispatcher), extra))

    def cfg(self):
        import yaml
        with open(os.path.join(self.root, "company", "company.yml")) as f:
            return yaml.safe_load(f)

    def set_dispatcher(self, **kw):
        """Merge `kw` into company.yml `dispatcher:` (keeps what the console wrote, e.g. since and machine)."""
        cfg = self.cfg()
        d = dict(cfg.get("dispatcher") or {})
        d.update(kw)
        self.write_yml(d)

    def on(self, role, script, n=None):
        """What the stub does on `role`'s n-th call (every call when n is None): a sh script; $QA_PROMPT holds the
        prompt, $QA_DATA the data repo, `company` is this kit."""
        name = "on-%s-%d.sh" % (role, n) if n else "on-%s.sh" % role
        with open(os.path.join(self.stubs, name), "w") as f:
            f.write("set -e\n" + script + "\n")

    def feature(self, status="approved", plan=None, title="Demo feature"):
        """Feature item f-<WORK> with a SPEC (and a PLAN.md when `plan` is text)."""
        folder = os.path.join(self.data, "work", WORK)
        os.makedirs(os.path.join(folder, "tasks"), exist_ok=True)
        with open(os.path.join(folder, "SPEC.md"), "w") as f:
            f.write("# SPEC: %s\n\nStatus: approved by the CEO (2026-11-19)\n" % title)
        if plan is not None:
            with open(os.path.join(folder, "PLAN.md"), "w") as f:
                f.write(plan)
        with self.open() as p:
            p.write("item.created", FID, {"kind": "feature", "title": title, "status": status,
                                          "path": "work/%s/SPEC.md" % WORK}, actor="pm")
        return FID

    def plan_path(self):
        return os.path.join(self.data, "work", WORK, "PLAN.md")

    # ---------- state ----------
    @contextlib.contextmanager
    def open(self):
        p = state.Product(self.name, self.cfg())
        try:
            yield p
        finally:
            p.close()

    def events(self, type_):
        with self.open() as p:
            return [dict(r, data=json.loads(r["data"])) for r in
                    p.cx.execute("SELECT id, ts, type, item, actor, data FROM events WHERE type = ? ORDER BY ts, id",
                                 (type_,))]

    def started(self):
        return self.events("dispatch.started")

    def ended(self):
        return self.events("dispatch.ended")

    def decisions(self, **where):
        with self.open() as p:
            rows = [dict(r) for r in p.cx.execute("SELECT * FROM decisions ORDER BY opened")]
        return [r for r in rows if all(r.get(k) == v for k, v in where.items())]

    def item(self, iid):
        with self.open() as p:
            return state_cmds.get(p, iid)

    def fake_open_run(self, role="qa", item=None, work=None, family="claude"):
        """A run.started (no finish) whose pid is this test process: watcher.run_states judges it running."""
        import events
        rid = events.ulid()
        with self.open() as p:
            p.write("run.started", item or "r-" + rid.lower(),
                    {"run": rid, "role": role, "label": "%s · fake · tier low" % family, "work": work, "task": None,
                     "seat": {"provider": "claude", "model_id": "fake", "tier": "low", "family": family},
                     "workdir": self.root, "pid": os.getpid(), "lstart": None, "host": "qa"}, actor=role)
        return rid

    # ---------- stubs ----------
    def calls(self, role=None):
        log = os.path.join(self.stubs, "calls.jsonl")
        if not os.path.exists(log):
            return []
        with open(log) as f:
            out = [json.loads(line) for line in f if line.strip()]
        return [c for c in out if role is None or c["role"] == role]

    def real_calls(self):
        log = os.path.join(self.stubs, "real.log")
        return open(log).read() if os.path.exists(log) else ""

    # ---------- CLI and API ----------
    def cli(self, *args, timeout=60):
        env = dict(os.environ)
        return subprocess.run([sys.executable, COMPANY, *args], cwd=self.root, capture_output=True, text=True,
                              env=env, timeout=timeout)

    def api(self, method, path, body=None, query=None):
        import api
        return api.handle(self.root, self.name, 8795, method, path, query or {},
                          json.dumps(body).encode() if body is not None else b"")

    def status_file(self):
        """D12: <state dir>/products/<slug>/dispatch/status.json, {} when not written yet."""
        f = os.path.join(state.products_dir(), state.slug(self.name), "dispatch", "status.json")
        try:
            with open(f) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    # ---------- the end ----------
    def kill_stub_runs(self):
        for c in self.calls():
            with contextlib.suppress(OSError):
                if compat.IS_WIN:
                    compat.terminate(c["pid"])
                else:
                    os.kill(c["pid"], signal.SIGKILL)

    def close(self):
        self.kill_stub_runs()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        with contextlib.suppress(OSError):
            os.remove(state.db_path(self.name))
        for d in (self.root, self.data, self.stubs):
            shutil.rmtree(d, ignore_errors=True)


def wait(pred, timeout=30, step=0.25, tick=None):
    """Call `tick()` (if given) then `pred()` until it is truthy; returns its value, None on timeout."""
    end = time.time() + timeout
    while True:
        if tick:
            tick()
        v = pred()
        if v or time.time() > end:
            return v
        time.sleep(step)
