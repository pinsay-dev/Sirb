"""qa's helpers for the Windows acceptance tests (work folder 2026-11-22-company-windows, QA-PLAN.md).

A throwaway home / state dir / product per test, fake AI CLIs that never call a model (they record how they were
called and the prompt bytes they got), and `company` run the way the installed shims run it (this Python, `-X utf8`
on Windows). Nothing here touches the real ~/.config/company, the registry (unless a test says so), any real product or
company-stable.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
LIB = os.path.join(KIT, "company", "lib")
COMPANY_BIN = os.path.join(KIT, "company", "bin", "company")
IS_WIN = os.name == "nt"
TOOLS = ("claude", "codex", "opencode", "agy")
BASE = "f57e5de"  # main when the feature started (PLAN.md)
if LIB not in sys.path:
    sys.path.insert(0, LIB)

# the fake AI CLI: reports `--version` / auth checks like a signed-in tool, otherwise records argv, cwd and the
# prompt bytes on stdin (and the text of a prompt file named in its last argument) as JSON in $QA_FAKE_RECORD
FAKE_CLI = r'''
import json, os, sys, time
name, args = sys.argv[1], sys.argv[2:]
if args[:1] == ["--version"]:
    print(name + " 0.0.0-qa"); sys.exit(0)
if args[:2] in (["auth", "status"], ["login", "status"], ["auth", "list"]):
    print('{"loggedIn": true} Logged in api'); sys.exit(0)
if args[:2] == ["session", "list"]:
    print("[]"); sys.exit(0)
data = b"" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.buffer.read()
rec = {"tool": name, "argv": args, "cwd": os.getcwd(), "stdin": data.decode("utf-8", "replace"),
       "stdin_bytes": len(data)}
last = args[-1] if args else ""
for word in last.split():
    w = word.strip("\"'.,:")
    if os.path.isfile(w):
        with open(w, encoding="utf-8") as f:
            rec["prompt_file"] = w
            rec["prompt_file_text"] = f.read()
out = os.environ.get("QA_FAKE_RECORD")
if out:
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "%s-%d.json" % (name, time.time_ns())), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
print("qa: fake %s ran, %d prompt bytes on stdin" % (name, len(data)))
'''


def tmp(prefix="qa-win-"):
    return tempfile.mkdtemp(prefix=prefix)


def python_cmd():
    return [sys.executable, "-X", "utf8"] if IS_WIN else [sys.executable]


def env(home, state=None, extra=None, path_first=()):
    """A clean environment for a `company` child: no COMPANY_RUN/ROLE/WORK/TASK from a run this test may sit in,
    a throwaway HOME/USERPROFILE and state dir, no browser, git identity set."""
    e = {k: v for k, v in os.environ.items()
         if k not in ("COMPANY_RUN", "COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_KIT", "COMPANY_PORT",
                      "COMPANY_DOWN_FILE", "COMPANY_KEYSTORE", "COMPANY_KEYSTORE_SERVICE")}
    e.update({"HOME": home, "USERPROFILE": home, "COMPANY_STATE_DIR": state or os.path.join(home, "state"),
              "COMPANY_PROGRESS": "0", "COMPANY_PROGRESS_OPEN": "0", "PYTHONUTF8": "1", "CI": "1",
              "GIT_AUTHOR_NAME": "qa", "GIT_AUTHOR_EMAIL": "qa@example.invalid",
              "GIT_COMMITTER_NAME": "qa", "GIT_COMMITTER_EMAIL": "qa@example.invalid"})
    try:  # PyYAML may sit in the real user's site-packages, which a throwaway HOME hides (as smoke.sh does)
        import yaml
        yd = os.path.dirname(os.path.dirname(os.path.abspath(yaml.__file__)))
        e["PYTHONPATH"] = os.pathsep.join([yd] + [x for x in [e.get("PYTHONPATH")] if x])
    except ImportError:
        pass
    if path_first:
        e["PATH"] = os.pathsep.join(list(path_first) + [e.get("PATH", "")])
    if extra:
        e.update(extra)
    return e


def co(args, cwd, e, stdin=None, timeout=180):
    """`company <args>` as the installed shim runs it; text in UTF-8."""
    return subprocess.run(python_cmd() + [COMPANY_BIN] + list(args), cwd=cwd, env=e, input=stdin,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def fake_tools(bindir):
    """claude / codex / opencode / agy in `bindir`: `.cmd` shims on Windows (like npm's), sh scripts elsewhere."""
    os.makedirs(bindir, exist_ok=True)
    script = os.path.join(bindir, "fake_ai.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(FAKE_CLI)
    for t in TOOLS:
        if IS_WIN:
            with open(os.path.join(bindir, t + ".cmd"), "w", encoding="ascii", newline="\r\n") as f:
                f.write('@"%s" -X utf8 "%s" %s %%*\n' % (sys.executable, script, t))
        else:
            p = os.path.join(bindir, t)
            with open(p, "w") as f:
                f.write('#!/bin/sh\nexec "%s" "%s" %s "$@"\n' % (sys.executable, script, t))
            os.chmod(p, 0o755)
    return bindir


def records(d):
    if not os.path.isdir(d):
        return []
    out = []
    for n in sorted(os.listdir(d)):
        with open(os.path.join(d, n), encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def git(*args, cwd=None, e=None):
    return subprocess.run(["git"] + list(args), cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


def product(root, e, name="QaWin", providers=("claude", "opencode")):
    """A git repo with `company start --files` done (answers file, no questions): state in files, as the tests that
    turn on `state: v2` by hand expect (a new company starts on v2 by default since 2026-11-30)."""
    p = os.path.join(root, "product")
    os.makedirs(p)
    git("init", "-q", "-b", "main", p, e=e)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=p, e=e)
    ans = os.path.join(root, "answers.yml")
    with open(ans, "w", encoding="utf-8") as f:
        f.write("{product: %s, providers: [%s], lead_family: claude, roles: {}}\n" % (name, ", ".join(providers)))
    r = co(["start", "--answers", ans, "--yes", "--files"], p, e)
    if r.returncode != 0:
        raise AssertionError("company start failed: " + r.stdout + r.stderr)
    return p


def files_holding(roots, needle):
    """Every file under `roots` whose bytes contain `needle` (UTF-8 and UTF-16-LE, as Windows tools write)."""
    pats = (needle.encode("utf-8"), needle.encode("utf-16-le"))
    hits = []
    for r in roots:
        for dp, _dn, fn in os.walk(r):
            for n in fn:
                p = os.path.join(dp, n)
                try:
                    with open(p, "rb") as f:
                        b = f.read()
                except OSError:
                    continue
                if any(x in b for x in pats):
                    hits.append(p)
    return hits


def rm(p):
    shutil.rmtree(p, ignore_errors=True)
