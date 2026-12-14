"""Detection for the console: which AI tools are installed and signed in (providers/<tool>.yml `check:`), and what a
repo is built with (for onboarding pre-fill). Commands run as argv lists, never through a shell, with a timeout."""
import glob
import json
import os
import re
import shutil
import subprocess

import compat

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TIMEOUT = 15
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "bin", "obj", "target", "venv", "__pycache__"}
MAX_ITEMS = 12


def installed(prov):
    """{"installed": bool, "path": str or None} for a provider dict (providers/<tool>.yml)."""
    b = (prov.get("check") or {}).get("bin")
    path = shutil.which(b) if b else None
    return {"installed": bool(path), "path": path}


def _run(argv):
    """(exit code, output with ANSI codes stripped). 127 when the program is missing, 124 on timeout."""
    env = dict(os.environ, NO_COLOR="1", TERM="dumb")
    try:
        p = subprocess.run(compat.resolve(argv), capture_output=True, text=True, errors="replace", timeout=TIMEOUT,
                           stdin=subprocess.DEVNULL, env=env)
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    return p.returncode, ANSI.sub("", (p.stdout or "") + (p.stderr or "")).strip()


def _lines(text):
    return [l.strip() for l in text.splitlines() if l.strip()]


def _detail(text):
    """The line of a failed sign-in check worth showing the CEO: the last line with a word in it, never JSON
    (`claude auth status` prints a JSON object, whose last line is `}`); "" when there is none."""
    s = text.strip()
    if s[:1] in "{[":
        try:
            json.loads(s)
            return ""
        except ValueError:
            pass
    words = [l for l in _lines(text) if re.search(r"[^\W\d_]{2}", l)]
    return words[-1][:160] if words else ""


def verify(prov):
    """Installed, version and sign-in state of one tool: {"installed", "path", "version" (str or None),
    "signed_in" (True, False, or None when unknown), "detail" (one short line when not signed in, else "")}."""
    out = dict(installed(prov), version=None, signed_in=None, detail="")
    if not out["installed"]:
        return out
    chk = prov.get("check") or {}
    if chk.get("version"):
        rc, text = _run(chk["version"])
        m = re.search(r"\d+\.\d+(?:\.\d+)?", text)
        out["version"] = m.group(0) if m else ((_lines(text) or [None])[0] or None)
        if out["version"]:
            out["version"] = out["version"][:80]
    if chk.get("signin"):
        rc, text = _run(chk["signin"])
        out["signed_in"] = rc == 0 and re.search(chk.get("signed_in") or "$^", text) is not None
        if not out["signed_in"]:
            out["detail"] = _detail(text)
    return out


def _add(lst, item, src=None, scan=None, key=None, guess=False):
    """Add `item` to `lst` (at most MAX_ITEMS, no repeats). With `scan`, `key` and `src` (the repo-relative file the
    item was read from), that file is also listed once in scan["sources"][key], and the item's own file in
    sources["items"] (when the scan keeps sources). `guess`: a command the file does not name but its tool's
    convention suggests (e.g. `./gradlew test` from build.gradle): listed in sources["guessed"]."""
    if item not in lst and len(lst) < MAX_ITEMS:
        lst.append(item)
        srcs = (scan or {}).get("sources")
        if srcs is not None and src:
            if src not in srcs[key]:
                srcs[key].append(src)
            srcs["items"][item] = src
            if guess:
                srcs["guessed"].append(item)


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _scan_dir(d, rel, scan):
    """Add what folder `d` (shown as `rel`, "" for the repo root) is built with to `scan`."""
    pre = rel + "/" if rel else ""
    cd = f"cd {rel} && " if rel else ""
    st, cm = scan["stack"], scan["commands"]
    pj = os.path.join(d, "package.json")
    if os.path.isfile(pj):
        _add(st, f"Node.js ({pre}package.json)", pre + "package.json", scan, "stack")
        try:
            import json
            scripts = (json.loads(_read(pj)) or {}).get("scripts") or {}
        except ValueError:
            scripts = {}
        for s in ("build", "test", "lint", "typecheck", "e2e"):
            if s in scripts:
                _add(cm, f"{cd}npm run {s}", pre + "package.json", scan, "commands")
    for fn in ("pyproject.toml", "requirements.txt", "setup.py"):
        if os.path.isfile(os.path.join(d, fn)):
            _add(st, f"Python ({pre}{fn})", pre + fn, scan, "stack")
            if os.path.isdir(os.path.join(d, "tests")):
                txt = _read(os.path.join(d, "pyproject.toml")) + _read(os.path.join(d, "requirements.txt"))
                _add(cm, f"{cd}python3 -m pytest" if "pytest" in txt else f"{cd}python3 -m unittest discover",
                     pre + "tests/", scan, "commands", guess=True)
            break
    dotnet = sorted(glob.glob(os.path.join(d, "*.sln")) + glob.glob(os.path.join(d, "*.csproj")))
    if dotnet:
        net = pre + os.path.basename(dotnet[0])
        _add(st, f".NET ({net})", net, scan, "stack")
        _add(cm, f"{cd}dotnet build", net, scan, "commands", guess=True)
        _add(cm, f"{cd}dotnet test", net, scan, "commands", guess=True)
    simple = [("go.mod", "Go", ["go build ./...", "go test ./..."]), ("Cargo.toml", "Rust", ["cargo build", "cargo test"]),
              ("pom.xml", "Java (Maven)", ["mvn test"]), ("build.gradle", "Java/Kotlin (Gradle)", ["./gradlew test"]),
              ("build.gradle.kts", "Java/Kotlin (Gradle)", ["./gradlew test"]), ("Gemfile", "Ruby", []),
              ("composer.json", "PHP", []), ("Dockerfile", "Docker", [])]
    for fn, name, cmds in simple:
        if os.path.isfile(os.path.join(d, fn)):
            _add(st, f"{name} ({pre}{fn})", pre + fn, scan, "stack")
            for c in cmds:
                _add(cm, cd + c, pre + fn, scan, "commands", guess=True)
    mk = os.path.join(d, "Makefile")
    if os.path.isfile(mk):
        for t in re.findall(r"^(build|test|lint|check):", _read(mk), re.M):
            _add(cm, f"{cd}make {t}", pre + "Makefile", scan, "commands")


def repo_scan(root, sources=None):
    """What the repo at `root` is built with: {"stack": [...], "commands": [...], "ci": [...]} (each at most 12,
    in discovery order). Looks at the root and its direct sub-folders (not hidden, not build/vendor folders).
    `sources`: a dict that gets {"stack": [...], "commands": [...], "ci": [...]}, the repo-relative files each
    list was read from (for the "from your files" label of a pre-filled answer), plus "items" ({item: its file})
    and "guessed" (commands taken from a tool's convention, not named in a file: shown as a suggestion)."""
    scan = {"stack": [], "commands": [], "ci": []}
    if sources is not None:
        sources.update(stack=[], commands=[], ci=[], items={}, guessed=[])
        scan["sources"] = sources
    _scan_dir(root, "", scan)
    try:
        subs = sorted(n for n in os.listdir(root) if not n.startswith(".") and n not in SKIP_DIRS
                      and os.path.isdir(os.path.join(root, n)))[:40]
    except OSError:
        subs = []
    for n in subs:
        _scan_dir(os.path.join(root, n), n, scan)
    for p in sorted(glob.glob(os.path.join(root, ".github", "workflows", "*.y*ml"))):
        _add(scan["ci"], f"GitHub Actions: {os.path.basename(p)}", os.path.relpath(p, root).replace(os.sep, "/"),
             scan, "ci")
    for fn, name in ((".gitlab-ci.yml", "GitLab CI"), (os.path.join(".circleci", "config.yml"), "CircleCI"),
                     ("bitbucket-pipelines.yml", "Bitbucket Pipelines"), ("Jenkinsfile", "Jenkins")):
        if os.path.isfile(os.path.join(root, fn)):
            _add(scan["ci"], name, fn.replace(os.sep, "/"), scan, "ci")
    scan.pop("sources", None)
    return scan


def prefill(questions, scan):
    """A default answer per onboarding question: only questions that end in "(offer what you detect)" get one, by
    topic: stack/languages/frameworks → the stack; build/test/commands → the commands; CI/deploy/pipeline/release →
    the CI. Others get ""."""
    out = []
    for q in questions:
        ql = q.lower()
        if "(offer what you detect)" not in ql:
            out.append("")
        elif any(w in ql for w in ("stack", "language", "framework")):
            out.append("; ".join(scan["stack"]))
        elif any(w in ql for w in ("built", "build", "test", "command")):
            out.append("; ".join(scan["commands"]))
        elif any(w in ql for w in (" ci", "ci/", "deploy", "pipeline", "release")):
            out.append("; ".join(scan["ci"]))
        else:
            out.append("")
    return out


# Suggestions: a plain default for a question the repo cannot answer, shown as "suggestion" (a guess the CEO
# confirms or edits), never as a fact. Matched by a phrase of the question (lower case), so a reworded question just
# loses its suggestion. Only answers that follow the company's own flow or a safe default; nothing about the product.
SUGGEST = (
    ("lead-only", "auth, permissions, billing, the data layer (migrations), production"),
    ("branch and merge rules", "Work on task/<slug> branches in worktrees; the lead merges to main with --no-ff "
                               "after the review; never force-push"),
    ("dependencies policy", "Ask the CEO before adding a dependency with a licence limit or a cost"),
    ("review priorities", "correctness, security, data safety, accessibility, performance"),
    ("what may run without asking on production", "Read-only checks only"),
)
SCAFFOLD_TOPICS = ("built", "build", "test", "command")


def _topic(ql):
    if any(w in ql for w in ("stack", "language", "framework")):
        return "stack"
    if any(w in ql for w in SCAFFOLD_TOPICS):
        return "commands"
    if any(w in ql for w in (" ci", "ci/", "deploy", "pipeline", "release")):
        return "ci"
    return None


def prefill_marked(questions, scan, sources=None):
    """One marked default per onboarding question: {"value", "source", "files", "note"}.
    - source "files": read from the repo (only questions that end in "(offer what you detect)", by the same topics as
      prefill()); `files` names the repo files it came from. For commands only the ones a file names (package.json
      scripts, Makefile targets).
    - source "suggestion": a guess, shown as one: commands only a tool's convention gives (`files`: the file that
      suggested them, e.g. build.gradle → ./gradlew test), or a flow default from SUGGEST (`files` []).
    - source "": empty. `note` "scaffold" when a build/test question gets no command and the repo has no stack yet
      (an empty repo): the lead sets it when the project is scaffolded.
    Never a guess presented as a fact."""
    sources = sources or {}
    items, guessed = sources.get("items") or {}, set(sources.get("guessed") or [])
    empty_repo = not scan.get("stack") and not scan.get("commands")
    out = []
    for q in questions:
        ql = q.lower()
        item = {"value": "", "source": "", "files": [], "note": ""}
        topic = _topic(ql) if "(offer what you detect)" in ql else None
        found = list(scan.get(topic) or []) if topic else []
        if topic == "commands" and found:
            named = [c for c in found if c not in guessed]
            pick, src = (named, "files") if named else (found, "suggestion")
            files = list(dict.fromkeys(items[c] for c in pick if c in items)) if items else \
                list(sources.get("commands") or [])
            item.update(value="; ".join(pick), source=src, files=files)
        elif found:
            item.update(value="; ".join(found), source="files", files=list(sources.get(topic) or []))
        else:
            hit = next((text for phrase, text in SUGGEST if phrase in ql), None)
            if hit:
                item.update(value=hit, source="suggestion")
            elif empty_repo and "(offer what you detect)" in ql and any(w in ql for w in SCAFFOLD_TOPICS):
                item["note"] = "scaffold"
        out.append(item)
    return out


OFFER = re.compile(r"\s*\(offer\b[^)]*(?:\)|$)", re.I)


def label(question):
    """The question as the CEO reads it: without the agents' "(offer what you detect)" instruction."""
    return OFFER.sub("", question).strip()
