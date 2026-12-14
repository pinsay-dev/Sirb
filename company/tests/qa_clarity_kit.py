"""qa's helpers for work folder 2026-12-01-company-console-clarity (QA-PLAN.md): a console a non-technical owner can
live in.

A throwaway HOME / state dir / product per test, and *scripted* fake AI CLIs (claude, codex, opencode, agy) that never
call a model: what each one lists (`agy models`, `opencode models`, `opencode auth list`) and how it answers a prompt
(by model and by a regex on the prompt) come from one JSON file the test writes and may change mid-test
($QA_CLARITY_FAKE). Every prompt run is recorded (argv, cwd, prompt text) in $QA_FAKE_RECORD. Consoles are `company
serve` on free ports (never :8795). Nothing here touches the real ~/.config/company, any real product or
company-stable.
"""
import json
import os
import subprocess
import sys
import time

import yaml

import qa_windows_kit as k
from test_qa_one_family import Console  # noqa: F401  (re-exported for the test files)
from test_qa_start_ui import SYS_PATH

KIT = k.KIT
LIB = k.LIB
TOOLS = ("claude", "codex", "opencode", "agy")
SLUG_PRODUCT = "QaClarity Shop"     # a product name no prompt sent to a model may carry (REQUEST: names only)

# the scripted fake AI CLI. Config: {"<tool>": {"models": "<stdout of `<tool> models`>", "auth": "<stdout of
# `<tool> auth list`>", "answers": [{"model": "<substring>", "prompt": "<regex>", "out": "...", "rc": 0,
# "sleep": 0}]}}; the first answer whose model and prompt match wins; none → prints "OK" (a connection test passes).
FAKE_CLI = r'''
import json, os, re, sys, time
name, args = sys.argv[1], sys.argv[2:]
cfg = {}
f = os.environ.get("QA_CLARITY_FAKE")
if f and os.path.isfile(f):
    with open(f, encoding="utf-8") as fh:
        cfg = (json.load(fh) or {}).get(name) or {}
if args[:1] == ["--version"]:
    print(name + " 0.0.0-qa"); sys.exit(0)
if args[:2] == ["auth", "list"]:
    print(cfg.get("auth", "Credentials\n* Z.AI Coding Plan api\n1 credentials")); sys.exit(0)
if args[:2] in (["auth", "status"], ["login", "status"]):
    print('{"loggedIn": true} Logged in api'); sys.exit(0)
if args[:2] == ["session", "list"]:
    print("[]"); sys.exit(0)
if args[:1] == ["models"]:
    if "models" not in cfg:
        print("gemini-4-neon-high\tGemini 4 Neon (High)") if name == "agy" else print("unknown command: models")
        sys.exit(0 if name == "agy" else 1)
    print(cfg["models"]); sys.exit(cfg.get("models_rc", 0))
data = b"" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.buffer.read()
prompt = data.decode("utf-8", "replace") + "\n" + "\n".join(args)
model = ""
for i, a in enumerate(args):
    if a in ("--model", "-m") and i + 1 < len(args):
        model = args[i + 1]
rec = {"tool": name, "model": model, "argv": args, "cwd": os.getcwd(), "prompt": prompt, "at": time.time()}
out = os.environ.get("QA_FAKE_RECORD")
if out:
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "%s-%d.json" % (name, time.time_ns())), "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
for a in cfg.get("answers") or []:
    if a.get("model") and a["model"] not in model:
        continue
    if a.get("prompt") and not re.search(a["prompt"], prompt, re.S):
        continue
    if a.get("sleep"):
        time.sleep(a["sleep"])
    sys.stdout.write(a.get("out", "") + "\n")
    sys.exit(a.get("rc", 0))
print("OK")
'''


def fake_tools(bindir):
    os.makedirs(bindir, exist_ok=True)
    script = os.path.join(bindir, "fake_ai.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(FAKE_CLI)
    for t in TOOLS:
        p = os.path.join(bindir, t)
        with open(p, "w") as f:
            f.write('#!/bin/sh\nexec "%s" "%s" %s "$@"\n' % (sys.executable, script, t))
        os.chmod(p, 0o755)
    return bindir


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def ok(r):
    assert r.returncode == 0, "exit %d\n%s\n%s" % (r.returncode, r.stdout[-2000:], r.stderr[-2000:])
    return r


class Box:
    """One throwaway machine: HOME, state dir, scripted fake tools first on PATH, a records folder."""

    def __init__(self, prefix="qa-clarity-"):
        self.root = os.path.realpath(k.tmp(prefix))
        self.home = os.path.join(self.root, "home")
        os.makedirs(os.path.join(self.home, ".claude"))
        self.bin = fake_tools(os.path.join(self.root, "fakebin"))
        self.rec = os.path.join(self.root, "records")
        self.fake_file = os.path.join(self.root, "fake.json")
        self.fake = {}
        self.save_fake()
        self.e = k.env(self.home, extra={"PATH": self.bin + os.pathsep + SYS_PATH, "QA_FAKE_RECORD": self.rec,
                                         "QA_CLARITY_FAKE": self.fake_file, "COMPANY_DISPATCH_TICK_S": "1"})
        self.e.pop("COMPANY_DATA_HOME", None)   # data repos under the throwaway HOME (~/company-data)
        self.state = self.e["COMPANY_STATE_DIR"]
        os.makedirs(self.state, exist_ok=True)
        self.consoles = []

    # ---- the fake tools
    def save_fake(self):
        with open(self.fake_file, "w", encoding="utf-8") as f:
            json.dump(self.fake, f, ensure_ascii=False)

    def tool(self, name, **kw):
        """Set (merge) the fake config of one tool and save it."""
        self.fake.setdefault(name, {}).update(kw)
        self.save_fake()

    def answer(self, tool, out, rc=0, model=None, prompt=None, sleep=0, first=True):
        a = {"out": out, "rc": rc}
        if model:
            a["model"] = model
        if prompt:
            a["prompt"] = prompt
        if sleep:
            a["sleep"] = sleep
        lst = self.fake.setdefault(tool, {}).setdefault("answers", [])
        lst.insert(0, a) if first else lst.append(a)
        self.save_fake()

    def records(self, tool=None):
        out = [r for r in k.records(self.rec) if tool is None or r["tool"] == tool]
        return sorted(out, key=lambda r: r["at"])

    # ---- products
    def product(self, name="shop", providers=("claude",), lead_family="claude", files=False, title=SLUG_PRODUCT):
        p = os.path.join(self.root, name)
        os.makedirs(p)
        k.git("init", "-q", "-b", "main", p, e=self.e)
        k.git("commit", "-q", "--allow-empty", "-m", "init", cwd=p, e=self.e)
        ans = os.path.join(self.root, "answers-%s.yml" % name)
        with open(ans, "w", encoding="utf-8") as f:
            yaml.safe_dump({"product": title, "providers": list(providers), "lead_family": lead_family, "roles": {}},
                           f, allow_unicode=True)
        ok(self.co(["start", "--answers", ans, "--yes"] + (["--files"] if files else []), p))
        return p

    def co(self, args, cwd, timeout=300, env=None):
        return k.co(list(args), cwd, env or self.e, timeout=timeout)

    def bg(self, args, cwd, log):
        """`company <args>` in the background (a run that must stay open while the test looks)."""
        f = open(log, "ab")
        pr = subprocess.Popen(k.python_cmd() + [k.COMPANY_BIN] + list(args), cwd=cwd, env=self.e, stdout=f,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        self.consoles.append(_Proc(pr, f))
        return pr

    def console(self, p):
        c = Console(p, self.e)
        self.consoles.append(c)
        return c

    def close(self):
        for c in self.consoles:
            try:
                c.close()
            except Exception:
                pass
        k.rm(self.root)

    # ---- machine state
    def down_file(self):
        return os.path.join(self.state, "down.yml")

    def set_downs(self, data):
        write(self.down_file(), yaml.safe_dump(data, sort_keys=False, allow_unicode=True))

    def downs(self):
        try:
            return yaml.safe_load(read(self.down_file())) or {}
        except OSError:
            return {}

    def seat(self, p, role, tier=None):
        r = ok(self.co(["seat", role] + (["--tier", tier] if tier else []), p))
        return r.stdout.strip()


class _Proc:
    def __init__(self, pr, f):
        self.pr, self.f = pr, f

    def close(self):
        try:
            os.killpg(self.pr.pid, 15)
        except Exception:
            pass
        try:
            self.pr.wait(10)
        except Exception:
            self.pr.kill()
        self.f.close()


def data_dir(p):
    """The product's data repo folder (company/work is a link into it on v2)."""
    return os.path.realpath(os.path.join(p, "company", "work", ".."))


def work_dir(p, slug):
    return os.path.join(p, "company", "work", slug)


def py(box, p, code, timeout=120):
    """Run Python against the kit's lib in the product folder (to seed v2 state the CLI has no command for)."""
    pre = ("import sys, json; sys.path.insert(0, %r)\nimport yaml, state, state_cmds\n"
           "cfg = yaml.safe_load(open('company/company.yml'))\np = state.for_root(%r, cfg)\n" % (LIB, p))
    r = subprocess.run([sys.executable, "-c", pre + code], cwd=p, env=box.e, capture_output=True, text=True,
                       timeout=timeout)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    return r.stdout


def wait_until(fn, secs=30, step=0.3):
    t0 = time.time()
    last = None
    while time.time() - t0 < secs:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last
