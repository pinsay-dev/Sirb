"""qa: acceptance tests for work folder 2026-11-30-company-start-ui (REQUEST.md is the contract; PLAN.md D1-D6).

Start a company from the console, one role at a time, every pre-filled answer marked. The criteria are numbered in
QA-PLAN.md (AC1-AC9; AC10-AC11 are the browser checks in test_qa_start_ui_console.py). Titles:
`start-ui AC<n> — <criterion>` (each test's first docstring line).

Every test runs `company` as the CEO would, as a child process, on throwaway repos in temp folders: its own HOME and
COMPANY_STATE_DIR (qa_windows_kit.env), a PATH whose only AI tools are qa's fakes (they never call a model), and
consoles on free ports found at run time (never :8795; COMPANY_PORT is always set). Servers a test starts are stopped
by pid. Never company-stable or the CEO's ~/.claude.
One file: cd company/tests && python3 -m unittest test_qa_start_ui
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.server
import json
import os
import re
import signal
import socket
import threading
import unittest
import urllib.parse
import urllib.request

import yaml

import qa_windows_kit as k
from test_qa_one_family import Console

KIT = k.KIT
CORE = ["pm", "lead", "builder", "reviewer", "qa", "devops"]
MARKS = ("(from your files: ", "(suggestion: a guess, confirm or change it)",
         "(empty; set by the lead when the project is scaffolded)", "(empty)")
GUESSES = re.compile(r"\b(npm|yarn|pnpm|jest|vitest|playwright|cypress|pytest|unittest|gradle|mvn|cargo|go test|"
                     r"make|dotnet|detox|xcodebuild)\b", re.I)
SYS_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"

README = "# Bakery\n\n[![ci](x)](y)\n\nA small ordering app for local bakeries: customers order, bakers confirm.\n"
RN_PKG = {"name": "bakery", "scripts": {"start": "expo start", "android": "expo run:android", "ios": "expo run:ios",
                                        "test": "jest", "lint": "eslint ."},
          "dependencies": {"react": "19.0.0", "react-native": "0.80.0", "expo": "53.0.0"}}
RN_REPO = {"README.md": README, "package.json": json.dumps(RN_PKG), "app.json": '{"expo": {"name": "Bakery"}}',
           ".github/workflows/ci.yml": "on: push\n"}
FIXTURES = {
    "empty": {},
    "readme-only": {"README.md": README},
    "react-native": RN_REPO,
    "python": {"pyproject.toml": "[project]\nname='x'\n[tool.pytest.ini_options]\n", "tests/test_x.py": "",
               ".gitlab-ci.yml": "x: 1\n"},
    "go": {"go.mod": "module x\n"},
    "monorepo": {"web/package.json": json.dumps({"scripts": {"build": "vite build", "e2e": "playwright test"}}),
                 "api/requirements.txt": "flask\n", "api/tests/test_a.py": "", "Makefile": "test:\n\ttrue\n"},
}


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def free_run(n):
    """A port p where p..p+n-1 are all free now (never 8795..8815, default console range)."""
    import progress_serve
    for _ in range(80):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        if p + n >= 65000 or not (p + n < 8795 or p > 8815 + 20):
            continue
        if all(progress_serve.probe(p + i, 0.2) is None for i in range(n)):
            return p
    raise unittest.SkipTest("no run of %d free ports" % n)


class Holder:
    """A server on 127.0.0.1:port that is not this product's console: `root` set → it answers /__company like another
    product's console; None → a plain program (404 everywhere). It records every request it gets."""

    def __init__(self, port, root=None):
        self.requests = []
        holder = self

        class H(http.server.BaseHTTPRequestHandler):
            def _any(self):
                holder.requests.append((self.command, self.path))
                if root and self.path == "/__company":
                    body = json.dumps({"root": root, "product": "Other", "pid": 1, "port": port}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                else:
                    body = b"not here"
                    self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = _any

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    TOOLS = ("agy", "opencode")  # the AI tools "installed" on this throwaway machine (fakes)

    def setUp(self):
        self.box = os.path.realpath(k.tmp("qa-start-ui-"))
        self.addCleanup(k.rm, self.box)
        self.home = os.path.join(self.box, "home")
        os.makedirs(os.path.join(self.home, ".claude"))
        fakebin = k.fake_tools(os.path.join(self.box, "fakebin"))
        for t in k.TOOLS:
            if t not in self.TOOLS:
                os.remove(os.path.join(fakebin, t))
        self.e = k.env(self.home, extra={"PATH": fakebin + os.pathsep + SYS_PATH})
        self.pids = []
        self.addCleanup(self._stop)

    def _stop(self):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    def repo(self, files=None, name="bakery"):
        p = os.path.join(self.box, name)
        os.makedirs(p)
        k.git("init", "-q", "-b", "main", p, e=self.e)
        for rel, text in (files or {}).items():
            f = os.path.join(p, rel)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(text)
        return p

    def co(self, root, *args, env=None, timeout=180):
        return k.co(list(args), root, env or self.e, timeout=timeout)

    def open_env(self, port):
        """The environment `company open` needs to start a console: the page server on, no browser, COMPANY_PORT."""
        e = dict(self.e, COMPANY_PORT=str(port), COMPANY_PROGRESS_OPEN="0")
        e.pop("COMPANY_PROGRESS")
        return e

    def served(self, port):
        """(pid, /__company) of the company server on `port`, remembered so the test stops it."""
        import progress_serve
        found = progress_serve.probe(port, 2)
        self.assertTrue(found and found.get("root"), "no company console on :%d" % port)
        self.pids.append(int(found["pid"]))
        return found

    def console(self, root):
        c = Console(root, self.e)
        self.addCleanup(c.close)
        return c

    def written(self, root):
        """Paths in `root` outside .git and company/.dispatch (the page server's own log and pid file)."""
        out = []
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d != ".git" and os.path.join(dp, d) != os.path.join(root, "company", ".dispatch")]
            out += [os.path.relpath(os.path.join(dp, f), root) for f in fn]
        return sorted(out)

    def tree(self, root):
        """{relative path: text with the repo's own path replaced} for every file `company start` wrote."""
        out = {}
        for rel in self.written(root):
            with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as f:
                out[rel] = f.read().replace(root, "<ROOT>")
        return out


def kit_questions(role):
    text = read(KIT, "company", "roles", role + ".md")
    m = re.search(r"^## Onboarding questions\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return re.findall(r"^\d+\. ", m.group(1), re.M) if m else []


class StartFromConsole(Base):
    def test_open_with_no_company(self):
        """start-ui AC1 — company open in a folder with no company starts a console that opens on Start a company"""
        root = self.repo(RN_REPO)
        port = free_run(1)
        r = self.co(root, "open", "--no-browser", env=self.open_env(port))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("http://127.0.0.1:%d/" % port, r.stdout)
        found = self.served(port)
        self.assertEqual(found["root"], root)
        c = Console.__new__(Console)  # talk to the console `company open` started (its token from /app/)
        c.base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(c.base + "/app/", timeout=10) as resp:
            c.token = re.search(rb'name="company-token" content="([^"]*)"', resp.read()).group(1).decode()
        st, meta = c.api("GET", "meta")
        self.assertEqual((st, meta["setup"]), (200, True))
        st, setup = c.api("GET", "setup")
        self.assertEqual((st, setup["setup"]), (200, True), setup)
        self.assertEqual(self.written(root), sorted(RN_REPO), "something was written before Create")

    def test_serve_with_no_company(self):
        """start-ui AC1 — company serve in a folder with no company serves the console in setup mode"""
        root = self.repo()
        c = self.console(root)
        st, meta = c.api("GET", "meta")
        self.assertEqual((st, meta["setup"]), (200, True), meta)
        with urllib.request.urlopen(c.base + "/app/views/setup.js", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
        st, s = c.api("GET", "setup")
        self.assertEqual((st, s["setup"], s["root"]), (200, True, root))
        self.assertEqual(self.written(root), [])

    def test_start_with_nothing_given(self):
        """start-ui AC2 — company start with nothing given says so in one line, opens the console and writes nothing"""
        root = self.repo(RN_REPO)
        port = free_run(1)
        r = self.co(root, "start", "--no-browser", env=self.open_env(port))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = [x for x in r.stdout.splitlines() if x.strip()]
        self.assertIn("start it in the console", lines[0])
        self.assertIn("company start --terminal", lines[0])
        self.assertIn("nothing is written until you press Create", lines[0])
        self.assertTrue(any(x.startswith("http://127.0.0.1:%d/" % port) for x in lines), r.stdout)
        self.assertEqual(self.served(port)["root"], root)
        self.assertEqual(self.written(root), sorted(RN_REPO))

    def test_start_terminal_and_yes_keep_the_old_start(self):
        """start-ui AC2 — company start --terminal and --yes start in the terminal as before, no console"""
        for flag in ("--terminal", "--yes"):
            root = self.repo(name="t" + flag.strip("-"))
            r = self.co(root, "start", flag)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("start it in the console", r.stdout)
            self.assertNotIn("http://127.0.0.1", r.stdout)
            cfg = yaml.safe_load(read(root, "company", "company.yml"))
            self.assertEqual(cfg["product"], os.path.basename(root))
            self.assertEqual(sorted(cfg["roles"]), sorted(CORE))


class FreePort(Base):
    def open_once(self, port):
        r = self.co(self.root, "open", "--no-browser", env=self.open_env(port))
        m = re.search(r"http://127\.0\.0\.1:(\d+)/", r.stdout)
        return r, int(m.group(1)) if m else None

    def setUp(self):
        super().setUp()
        self.root = self.repo()

    def test_hops_past_another_products_console(self):
        """start-ui AC3 — company open takes the next free port when another product's console holds COMPANY_PORT, and never touches it"""
        p = free_run(4)
        other = Holder(p, root="/somewhere/another-product")
        self.addCleanup(other.close)
        r, got = self.open_once(p)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(got, p + 1, r.stdout)
        self.assertEqual(self.served(got)["root"], self.root)
        self.assertTrue(other.requests, "the held port was not even probed")
        self.assertEqual({x for x in other.requests}, {("GET", "/__company")}, "the other console got more than a probe")
        # again: this product's console is reused on its own port, nothing new starts
        pid = self.served(got)["pid"]
        r, again = self.open_once(p)
        self.assertEqual((r.returncode, again), (0, got), r.stdout + r.stderr)
        self.assertEqual(self.served(got)["pid"], pid)
        self.assertEqual({x for x in other.requests}, {("GET", "/__company")})

    def test_hops_past_another_program(self):
        """start-ui AC3 — company open takes the next free port when a program that is not a console holds COMPANY_PORT"""
        p = free_run(3)
        other = Holder(p)
        self.addCleanup(other.close)
        r, got = self.open_once(p)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(got, p + 1)
        self.served(got)
        self.assertEqual({x[1] for x in other.requests}, {"/__company"})

    def test_every_port_held(self):
        """start-ui AC3 — company open says so and starts nothing when COMPANY_PORT and the 20 ports after it are all held"""
        p = free_run(21)
        held = [Holder(p + i, root="/other/%d" % i) for i in range(21)]
        for h in held:
            self.addCleanup(h.close)
        r, got = self.open_once(p)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIsNone(got)
        self.assertIn("could not start", r.stderr)
        self.assertIn(str(p), r.stderr)
        for h in held:
            self.assertEqual({x for x in h.requests} - {("GET", "/__company")}, set())


class SetupData(Base):
    def test_setup_from_a_react_native_repo(self):
        """start-ui AC4 — the wizard gets the folder's name, a PRODUCT.md draft naming what it read, the tools installed first, the lead families and the core roles"""
        root = self.repo(RN_REPO)
        c = self.console(root)
        st, s = c.api("GET", "setup")
        self.assertEqual(st, 200, s)
        self.assertEqual((s["setup"], s["product"]), (True, "bakery"))
        md = s["product_md"]
        self.assertFalse(md["exists"])
        self.assertIn("A small ordering app for local bakeries: customers order, bakers confirm.", md["text"])
        self.assertNotIn("[![ci]", md["text"])  # a badge line is not the README's paragraph
        self.assertEqual(md["files"], ["README.md", "package.json"])
        self.assertIn("Node.js", md["text"])
        self.assertNotRegex(md["text"], re.compile("playwright|cypress", re.I))
        self.assertEqual([t["name"] for t in s["tools"]], ["agy", "opencode", "claude", "codex"])
        self.assertEqual([t["installed"] for t in s["tools"]], [True, True, False, False])
        self.assertEqual(s["families"], ["claude", "gemini", "glm", "gpt"])  # the planning families, sorted by name
        self.assertEqual([r["role"] for r in s["roles"]], CORE)
        for r in s["roles"]:
            self.assertEqual(len(r["questions"]), len(kit_questions(r["role"])), r["role"])
            self.assertTrue(r["description"], r["role"])
        self.assertEqual(self.written(root), sorted(RN_REPO))

    def test_setup_product_md_template_and_kept(self):
        """start-ui AC4 — with nothing to draft from the PRODUCT.md draft is the kit's template; an existing PRODUCT.md is kept"""
        root = self.repo()
        c = self.console(root)
        md = c.api("GET", "setup")[1]["product_md"]
        tpl = read(KIT, "company", "templates", "PRODUCT.md")
        self.assertEqual((md["exists"], md["files"], md["text"]), (False, [], tpl.replace("<name>", "bakery")))
        mine = self.repo({"PRODUCT.md": "# Mine\n"}, name="mine")
        c2 = self.console(mine)
        md = c2.api("GET", "setup")[1]["product_md"]
        self.assertEqual((md["exists"], md["text"]), (True, ""))


class Create(Base):
    BODY = {"product": "Bakery", "providers": ["opencode", "claude"], "lead_family": "claude", "product_md": None,
            "roles": {"pm": {"1": "  "}, "lead": {"1": "React Native (Expo), TypeScript", "3": "auth, payments"},
                      "reviewer": {"1": "correctness"}, "devops": {}}}  # qa skipped: not in roles

    def test_create_equals_cli_start(self):
        """start-ui AC5 — Create writes exactly what company start --answers <file> --yes writes"""
        root = self.repo(RN_REPO)
        c = self.console(root)
        st, out = c.api("POST", "setup/create", self.BODY)
        self.assertEqual(st, 200, out)
        self.assertEqual((out["created"], out["product"]), (True, "Bakery"))
        twin = self.repo(RN_REPO, name="twin")
        ans = os.path.join(self.box, "answers.yml")
        with open(ans, "w") as f:
            yaml.safe_dump({"product": "Bakery", "providers": ["opencode", "claude"], "lead_family": "claude",
                            "roles": {"lead": {1: "React Native (Expo), TypeScript", 3: "auth, payments"},
                                      "reviewer": {1: "correctness"}}}, f)
        r = self.co(twin, "start", "--answers", ans, "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a, b = self.tree(root), self.tree(twin)
        self.assertEqual(sorted(a), sorted(b))
        for rel in a:
            self.assertEqual(a[rel], b[rel], rel)

    def test_after_create(self):
        """start-ui AC5 — after Create the folder is a company: setup ends, a skipped role's questions wait on the board, a second Create is refused"""
        root = self.repo(RN_REPO)
        c = self.console(root)
        self.assertEqual(c.api("POST", "setup/create", self.BODY)[0], 200)
        st, meta = c.api("GET", "meta")
        self.assertEqual((meta["setup"], meta["product"], meta["lead_family"]), (False, "Bakery", "claude"))
        self.assertEqual(c.api("GET", "setup")[1], {"setup": False})
        self.assertEqual(c.api("GET", "team")[0], 200)
        board = read(root, "company", "STATUS.md")
        nq = len(kit_questions("qa"))
        for i in range(1, nq + 1):
            self.assertIn("qa onboarding Q%d unanswered" % i, board)
        self.assertIn("pm onboarding Q1 unanswered", board)  # a blank answer is no answer
        self.assertNotIn("lead onboarding Q1 unanswered", board)
        qa = read(root, "company", "roles", "qa.md")
        self.assertRegex(qa, r"## Onboarding answers \([0-9-]+\)\n\(none yet\)")
        st, again = c.api("POST", "setup/create", self.BODY)
        self.assertEqual(st, 409, again)

    def test_create_edited_and_kept_product_md(self):
        """start-ui AC5 — Create writes the CEO's edited PRODUCT.md, and never overwrites one the repo already has"""
        root = self.repo(RN_REPO)
        c = self.console(root)
        body = dict(self.BODY, product_md="# Product: Bakery\n\nOrders for local bakeries.\n\n\n")
        self.assertEqual(c.api("POST", "setup/create", body)[0], 200)
        self.assertEqual(read(root, "PRODUCT.md"),
                         "# Product: Bakery\n\nOrders for local bakeries.\n")
        mine = self.repo({"PRODUCT.md": "# Mine, by hand\n"}, name="mine")
        c2 = self.console(mine)
        self.assertEqual(c2.api("POST", "setup/create", dict(body, product="Mine"))[0], 200)
        self.assertEqual(read(mine, "PRODUCT.md"), "# Mine, by hand\n")

    def test_create_refuses_bad_bodies(self):
        """start-ui AC5 — Create refuses a bad body with 400 and writes nothing"""
        root = self.repo(RN_REPO)
        c = self.console(root)
        bad = [dict(self.BODY, product=" "), dict(self.BODY, product="x" * 81), dict(self.BODY, product="a\nb"),
               dict(self.BODY, providers=[]), dict(self.BODY, providers="claude"),
               dict(self.BODY, providers=["claude", "claude"]), dict(self.BODY, providers=["nope"]),
               dict(self.BODY, lead_family="opus"), dict(self.BODY, lead_family=None),
               dict(self.BODY, product_md=["x"]), dict(self.BODY, product_md="x" * 20001),
               dict(self.BODY, roles={"designer": {"1": "x"}}), dict(self.BODY, roles={"lead": {"one": "x"}}),
               dict(self.BODY, roles={"lead": {"1": 5}}), dict(self.BODY, roles={"lead": {"1": "x" * 5000}}),
               dict(self.BODY, roles={"lead": {"0": "x"}}), dict(self.BODY, roles={"lead": {"99": "x"}}),
               dict(self.BODY, roles={"builder": {"1": "x"}}), dict(self.BODY, roles=None),
               dict(self.BODY, roles=["lead"]), dict(self.BODY, providers=[1])]
        for b in bad:
            st, out = c.api("POST", "setup/create", b)
            self.assertEqual(st, 400, (b, out))
        self.assertEqual(self.written(root), sorted(RN_REPO))


class Marks(Base):
    def rows(self, root, role):
        r = self.co(root, "onboarding", role, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_every_prefill_is_marked(self):
        """start-ui AC6 — every pre-filled answer of every role is marked: from your files (naming files that exist), suggestion, or empty"""
        roles = sorted(yaml.safe_load(read(KIT, "company", "roles", "index.yml"))["roles"])
        for name, files in FIXTURES.items():
            root = self.repo(files, name=name)
            for role in roles:
                for x in self.rows(root, role):
                    where = (name, role, x["n"])
                    self.assertIn(x["source"], ("files", "suggestion", ""), where)
                    self.assertIn(x["note"], ("", "scaffold"), where)
                    if x["source"] == "files":
                        self.assertTrue(x["value"] and x["files"], where)
                        for f in x["files"]:
                            self.assertTrue(os.path.exists(os.path.join(root, f)), (where, f))
                    elif x["source"] == "suggestion":
                        self.assertTrue(x["value"], where)
                        for f in x["files"]:  # a tool's convention (go.mod → go test) names the file it came from
                            self.assertTrue(os.path.exists(os.path.join(root, f)), (where, f))
                        if not x["files"]:  # a flow default names no tool
                            self.assertIsNone(GUESSES.search(x["value"]), (where, x["value"]))
                    else:
                        self.assertEqual((x["value"], x["files"]), ("", []), where)
                    if x["note"] == "scaffold":
                        self.assertEqual(x["source"], "", where)

    def test_empty_repo_guesses_nothing(self):
        """start-ui AC6 — in an empty repo no command or framework is guessed; build and test answers say the lead sets them at scaffolding"""
        root = self.repo()
        for role in CORE:
            for x in self.rows(root, role):
                self.assertNotEqual(x["source"], "files", (role, x))
                self.assertIsNone(GUESSES.search(x["value"]), (role, x["value"]))
        lead = self.rows(root, "lead")
        self.assertEqual((lead[1]["value"], lead[1]["note"]), ("", "scaffold"))  # how things are built and tested
        self.assertEqual((lead[0]["value"], lead[0]["source"]), ("", ""))  # stack: nothing to read, nothing guessed
        qa = self.rows(root, "qa")
        self.assertEqual((qa[0]["value"], qa[0]["note"]), ("", "scaffold"))  # which test suites exist

    def test_react_native_repo_from_files(self):
        """start-ui AC6 — a React Native repo gets its commands from package.json, named, and no Playwright"""
        root = self.repo(RN_REPO)
        lead = self.rows(root, "lead")
        self.assertEqual((lead[0]["source"], lead[0]["files"]), ("files", ["package.json"]))
        self.assertEqual((lead[1]["value"], lead[1]["source"], lead[1]["files"]),
                         ("npm run test; npm run lint", "files", ["package.json"]))
        for role in CORE:
            for x in self.rows(root, role):
                self.assertNotRegex(x["value"], re.compile("playwright|cypress|detox", re.I), (role, x))
        devops = self.rows(root, "devops")
        ci = [x for x in devops if x["source"] == "files" and "GitHub Actions" in x["value"]]
        for x in ci:
            self.assertEqual(x["files"], [".github/workflows/ci.yml"])

    def test_convention_commands_are_suggestions(self):
        """start-ui AC6 — a command only a tool's convention gives (go test, pytest from tests/) is a suggestion naming its file, never from your files"""
        for name, value, files in (("go", "go build ./...; go test ./...", ["go.mod"]),
                                   ("python", "python3 -m pytest", ["tests/"])):
            lead = self.rows(self.repo(FIXTURES[name], name=name), "lead")
            self.assertEqual((lead[1]["value"], lead[1]["source"], lead[1]["files"]), (value, "suggestion", files),
                             name)
        mono = self.rows(self.repo(FIXTURES["monorepo"], name="monorepo"), "lead")[1]
        self.assertEqual(mono["source"], "files", mono)  # package.json scripts and Makefile targets are named
        self.assertNotIn("unittest", mono["value"], mono)

    def test_questions_read_for_a_person(self):
        """start-ui AC12 — every role's questions show without the agents' "(offer …)" note, in English and Arabic, and every role has an Arabic description"""
        root = self.repo(RN_REPO)
        self.assertEqual(self.co(root, "start", "--yes").returncode, 0)
        c = self.console(root)
        idx = yaml.safe_load(read(KIT, "company", "roles", "index.yml"))["roles"]
        missing = []
        for role in sorted(idx):
            st, b = c.api("GET", "roles/%s/onboarding" % role)
            self.assertEqual(st, 200, b)
            for q in b["questions"]:
                self.assertNotRegex(q["label"], re.compile(r"\(offer|detect\)", re.I), (role, q["n"]))
                if not re.search("[\u0600-\u06ff]", q.get("label_ar") or "") or "(offer" in q["label_ar"]:
                    missing.append("%s Q%d" % (role, q["n"]))
            if b["questions"] and not re.search("[\u0600-\u06ff]", b.get("description_ar") or ""):
                missing.append("%s description" % role)
        self.assertEqual(missing, [], "shown in English on the Arabic console")

    def test_hire_wizard_marks(self):
        """start-ui AC6 — the hire wizard's questions (an existing company) carry the same marks as company onboarding"""
        root = self.repo(RN_REPO)
        self.assertEqual(self.co(root, "start", "--yes").returncode, 0)
        c = self.console(root)
        for role in ("db-architect", "security", "designer"):
            st, b = c.api("GET", "roles/%s/onboarding" % role)
            self.assertEqual(st, 200, b)
            rows = self.rows(root, role)
            self.assertEqual([(q["n"], q["default"], q["source"], q["files"], q["note"]) for q in b["questions"]],
                             [(x["n"], x["value"], x["source"], x["files"], x["note"]) for x in rows], role)
            self.assertEqual(set(b["detected"]), {"stack", "commands", "ci"})


class ArabicFont(Base):
    def get(self, c, url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Origin": c.base}), timeout=30) as r:
            return r.status, r.read()

    def test_noto_sans_arabic_ships_and_is_served(self):
        """start-ui AC13 — the kit ships Noto Sans Arabic (400/500/700 woff2 + OFL.txt) and every console serves it itself, after Thmanyah Sans"""
        import glob
        woff = [f for f in glob.glob(os.path.join(KIT, "ui", "**", "*.woff2"), recursive=True)
                if re.search(r"noto.*arab", os.path.basename(f), re.I)]
        self.assertGreaterEqual(len(woff), 3, "no Noto Sans Arabic woff2 in the kit's ui/")
        for f in woff:
            with open(f, "rb") as fh:
                self.assertEqual(fh.read(4), b"wOF2", f)
            ofl = os.path.join(os.path.dirname(f), "OFL.txt")
            self.assertIn("SIL Open Font License", read(ofl), ofl)
        tokens = read(KIT, "ui", "styles", "tokens.css")
        far = re.search(r"--font-ar:\s*([^;]+);", tokens).group(1)
        self.assertLess(far.index("Thmanyah Sans"), far.index("Noto Sans Arabic"), far)
        # served by the console itself (no CDN), on a folder with no company and with no font set on this machine
        c = self.console(self.repo(name="fonts"))
        st, page = self.get(c, c.base + "/app/")
        css, seen = [], set()
        todo = [urllib.parse.urljoin(c.base + "/app/", h.decode())
                for h in re.findall(rb'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', page)]
        while todo:
            u = todo.pop()
            if u in seen:
                continue
            seen.add(u)
            st, body = self.get(c, u)
            text = body.decode("utf-8", "replace")
            css.append((u, text))
            todo += [urllib.parse.urljoin(u, m) for m in re.findall(r'@import\s+(?:url\()?["\']?([^"\')\s;]+)', text)]
        faces = [(u, b) for u, t in css for b in re.findall(r"@font-face\s*\{[^}]*\}", t) if "Noto Sans Arabic" in b]
        weights = set()
        for u, b in faces:
            self.assertNotRegex(b, r"https?://", b)  # never a CDN
            for src in re.findall(r'url\(["\']?([^"\')]+)', b):
                st, data = self.get(c, urllib.parse.urljoin(u, src))
                self.assertEqual((st, data[:4]), (200, b"wOF2"), src)
            weights |= set(re.findall(r"font-weight:\s*(\d+)", b))
        self.assertTrue({"400", "500", "700"} <= weights, ("Noto Sans Arabic @font-face weights served", weights))


class OnboardingCommand(Base):
    def test_text_marks(self):
        """start-ui AC7 — company onboarding <role> prints every question with its pre-fill and its mark, before a company exists"""
        root = self.repo(RN_REPO)
        r = self.co(root, "onboarding", "lead")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = re.split(r"\n(?=\d+\. )", r.stdout.strip())
        self.assertEqual(len(blocks), len(kit_questions("lead")), r.stdout)
        for b in blocks:
            answer = b.split("\n   → ", 1)[1]
            self.assertTrue(any(m in answer for m in MARKS), b)
        self.assertIn("→ npm run test; npm run lint (from your files: package.json)", r.stdout)
        self.assertIn("(suggestion: a guess, confirm or change it)", r.stdout)
        empty = self.repo(name="empty")
        r = self.co(empty, "onboarding", "qa")
        self.assertIn("1. ", r.stdout)
        self.assertIn("→ (empty; set by the lead when the project is scaffolded)", r.stdout)
        self.assertEqual(self.written(root), sorted(RN_REPO))
        self.assertEqual(self.written(empty), [])

    def test_json_and_unknown_role(self):
        """start-ui AC7 — company onboarding --json gives n, question, value, source, files, note; an unknown role exits 2"""
        root = self.repo(RN_REPO)
        r = self.co(root, "onboarding", "builder", "--json")
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, []))
        rows = json.loads(self.co(root, "onboarding", "reviewer", "--json").stdout)
        self.assertEqual(len(rows), len(kit_questions("reviewer")))
        for x in rows:
            self.assertEqual(set(x), {"n", "question", "value", "source", "files", "note"})
        r = self.co(root, "onboarding", "nobody")
        self.assertEqual(r.returncode, 2)
        self.assertIn("lead", r.stderr)


class SkillAndDocs(unittest.TestCase):
    def text(self, *rel):
        return re.sub(r"\s+", " ", read(KIT, *rel))

    def test_skill_one_role_per_step_marked(self):
        """start-ui AC8 — the skill's start and hire steps prefer the console, ask one role per message and mark every pre-fill"""
        s = self.text("company", "SKILL.md")
        start = s.split("## start company", 1)[1].split("## fire", 1)[0]
        for phrase in ("Prefer the console", "one step per message", "one core role per message",
                       "(from your files: <file>)", "(suggestion)", "Never present a guess as a fact",
                       "set by the lead when the project is scaffolded", "company onboarding <role>",
                       "company start --answers <file> --yes"):
            self.assertIn(phrase, start, phrase)
        hire = start.split("## hire <role>", 1)[1]
        self.assertIn("each pre-fill marked", hire)

    def test_readme_says_console(self):
        """start-ui AC8 — the README's start step says the console opens on Start a company, and how to stay in the terminal"""
        r = self.text("README.md")
        self.assertIn('opens the console on "Start a company"', r)
        self.assertIn("company start --terminal", r)
        self.assertIn("from your files", r)
        self.assertIn("company onboarding <role>", r)


class Locales(unittest.TestCase):
    def test_setup_strings_in_both_languages(self):
        """start-ui AC9 — every Start a company and answer-mark string exists in English and Arabic, translated, with the same placeholders"""
        loc = {lang: json.loads(read(KIT, "ui", "i18n", lang + ".json")) for lang in ("en", "ar")}
        keys = [x for x in loc["en"] if x.startswith(("setup.", "onboard.")) or x == "nav.setup"]
        self.assertGreaterEqual(len(keys), 40)
        for key in keys:
            self.assertIn(key, loc["ar"], key)
            ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))  # noqa: E731
            self.assertEqual(ph(loc["ar"][key]), ph(loc["en"][key]), key)
            self.assertRegex(loc["ar"][key], "[؀-ۿ]", key)


if __name__ == "__main__":
    unittest.main()
