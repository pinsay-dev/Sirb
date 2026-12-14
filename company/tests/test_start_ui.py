"""Start a company from the console, one role at a time, every pre-filled answer marked (work folder
2026-11-30-company-start-ui): detect.prefill_marked and the scan's sources, the API's setup mode (meta, GET setup,
POST setup/create = `company start --answers … --yes`), the marked onboarding endpoint, `company onboarding`,
`company start` with nothing given, and the free port for `company open`. Throwaway folders only; no model runs."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import detect  # noqa: E402
import progress_serve  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")
LEAD_QS = api.cli().questions("lead")
QA_QS = api.cli().questions("qa")


def run(root, *args, **env_extra):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0", **env_extra)
    for k in ("COMPANY_RUN", "COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK"):
        env.pop(k, None)
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env,
                          stdin=subprocess.DEVNULL)


def call(root, method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b""
    return api.handle(root, os.path.basename(root), 8899, method, path, {}, raw)


def repo(files=None):
    root = tempfile.mkdtemp(prefix="company-start-ui-")
    subprocess.run(["git", "init", "-q", root], check=True)
    for rel, text in (files or {}).items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    return root


def marked(qs, root):
    sources = {}
    scan = detect.repo_scan(root, sources)
    return detect.prefill_marked(qs, scan, sources)


class MarkedPrefillTest(unittest.TestCase):
    def setUp(self):
        self.roots = []

    def tearDown(self):
        for r in self.roots:
            shutil.rmtree(r, ignore_errors=True)

    def mk(self, files=None):
        r = repo(files)
        self.roots.append(r)
        return r

    def test_empty_repo_no_guess_as_fact(self):
        m = marked(LEAD_QS, self.mk())
        self.assertEqual(m[0], {"value": "", "source": "", "files": [], "note": ""})  # stack: empty, no guess
        self.assertEqual(m[1], {"value": "", "source": "", "files": [], "note": "scaffold"})  # build/test
        for x in m:
            self.assertNotEqual(x["source"], "files")
            if x["source"] == "suggestion":
                self.assertTrue(x["value"])
        q = marked(QA_QS, self.mk())
        self.assertEqual((q[0]["value"], q[0]["note"]), ("", "scaffold"))
        self.assertFalse(any("npm" in x["value"] or "playwright" in x["value"].lower() for x in m + q))

    def test_from_files_names_the_files(self):
        root = self.mk({"app/package.json": json.dumps({"scripts": {"test": "jest", "build": "tsc"}}),
                        ".github/workflows/ci.yml": "on: push\n"})
        m = marked(LEAD_QS, root)
        self.assertEqual((m[0]["source"], m[0]["files"]), ("files", ["app/package.json"]))
        self.assertEqual(m[1], {"value": "cd app && npm run build; cd app && npm run test", "source": "files",
                                "files": ["app/package.json"], "note": ""})
        self.assertEqual(m[2]["source"], "suggestion")  # lead-only areas: a guess, said so
        sources = {}
        scan = detect.repo_scan(root, sources)
        self.assertEqual(sources["ci"], [".github/workflows/ci.yml"])
        self.assertEqual(set(scan), {"stack", "commands", "ci"})  # the scan's shape is unchanged
        self.assertEqual(detect.prefill(LEAD_QS[:2], scan), [m[0]["value"], m[1]["value"]])  # same answers as before

    def test_stack_without_commands_is_not_scaffold(self):
        m = marked(LEAD_QS, self.mk({"go.mod": "module x\n"}))
        self.assertEqual(m[1]["source"], "suggestion")  # go test: the convention of go.mod, not a named command
        m = marked(LEAD_QS, self.mk({"Gemfile": "source 'x'\n"}))
        self.assertEqual((m[1]["value"], m[1]["note"]), ("", ""))  # a repo with code: empty, no scaffold note

    def test_convention_commands_are_suggestions(self):
        # review finding 1: a command no file names (only the tool's convention) is a suggestion, naming its file
        m = marked(LEAD_QS, self.mk({"build.gradle": 'plugins { id "java" }\n'}))
        self.assertEqual(m[1], {"value": "./gradlew test", "source": "suggestion", "files": ["build.gradle"], "note": ""})
        m = marked(LEAD_QS, self.mk({"requirements.txt": "requests\n", "tests/test_x.py": ""}))
        self.assertEqual((m[1]["value"], m[1]["source"], m[1]["files"]),
                         ("python3 -m unittest discover", "suggestion", ["tests/"]))
        m = marked(LEAD_QS, self.mk({"pyproject.toml": "", "tests/t.py": "", "Makefile": "test:\n\ttrue\n"}))
        self.assertEqual((m[1]["value"], m[1]["source"], m[1]["files"]), ("make test", "files", ["Makefile"]))
        self.assertEqual(m[0]["source"], "files")  # the stack is read from the file's presence: a fact

    def test_labels_and_arabic(self):
        # review finding 2: the CEO reads the question without the agents' instruction, in Arabic when the kit has it
        root = self.mk()
        for role in api.cli().index()["core"] + ["db-architect", "security"]:
            st, b = call(root, "GET", f"/api/roles/{role}/onboarding")
            self.assertEqual(st, 200, b)
            for q in b["questions"]:
                self.assertNotIn("offer", q["label"].lower())
                self.assertTrue(q["label_ar"], (role, q["label"]))
            self.assertTrue(b["description_ar"], role)

    def test_onboarding_endpoint_marks(self):
        root = self.mk({"package.json": json.dumps({"scripts": {"test": "jest"}})})
        st, b = call(root, "GET", "/api/roles/lead/onboarding")
        self.assertEqual(st, 200, b)
        q = {x["n"]: x for x in b["questions"]}
        self.assertEqual((q[2]["default"], q[2]["source"], q[2]["files"]), ("npm run test", "files", ["package.json"]))
        self.assertEqual(q[3]["source"], "suggestion")
        self.assertEqual(set(b["detected"]), {"stack", "commands", "ci"})
        self.assertEqual(b["sources"]["commands"], ["package.json"])

    def test_cli_onboarding(self):
        r = run(self.mk(), "onboarding", "lead")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(empty; set by the lead when the project is scaffolded)", r.stdout)
        self.assertIn("(suggestion: a guess, confirm or change it)", r.stdout)
        r = run(self.mk({"package.json": json.dumps({"scripts": {"test": "jest"}})}), "onboarding", "qa", "--json")
        rows = json.loads(r.stdout)
        self.assertEqual((rows[0]["value"], rows[0]["files"]), ("npm run test", ["package.json"]))
        self.assertEqual(run(self.mk(), "onboarding", "nobody").returncode, 2)


class SetupApiTest(unittest.TestCase):
    def setUp(self):
        self.root = repo({"README.md": "# Shop\n\nA small shop app for local bakeries.\n",
                          "package.json": json.dumps({"scripts": {"test": "jest"}})})
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def body(self, **kw):
        b = {"product": "Shop", "providers": ["claude", "opencode"], "lead_family": "claude", "product_md": None,
             "roles": {"lead": {"1": "Node.js", "2": "  "}, "reviewer": {"1": "correctness"}}}
        b.update(kw)
        return b

    def test_meta_and_get_setup(self):
        st, m = call(self.root, "GET", "/api/meta")
        self.assertEqual((st, m["setup"]), (200, True))
        st, s = call(self.root, "GET", "/api/setup")
        self.assertEqual(st, 200, s)
        self.assertTrue(s["setup"])
        self.assertEqual(s["product"], os.path.basename(self.root))
        md = s["product_md"]
        self.assertFalse(md["exists"])
        self.assertIn("A small shop app for local bakeries.", md["text"])
        self.assertEqual(md["files"], ["README.md", "package.json"])
        names = [t["name"] for t in s["tools"]]
        self.assertEqual(sorted(names), sorted(api.cli().providers_all()))
        inst = [t["installed"] for t in s["tools"]]
        self.assertEqual(inst, sorted(inst, reverse=True))  # installed ones first
        self.assertNotIn("planning_order", s)
        self.assertIn("research", s)
        self.assertEqual([r["role"] for r in s["roles"]], api.cli().index()["core"])
        builder = next(r for r in s["roles"] if r["role"] == "builder")
        self.assertEqual(builder["questions"], [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "company", "company.yml")))  # nothing written

    def test_create_equals_cli_start(self):
        st, out = call(self.root, "POST", "/api/setup/create", self.body())
        self.assertEqual(st, 200, out)
        self.assertTrue(out["created"])
        self.assertEqual(call(self.root, "GET", "/api/meta")[1]["setup"], False)
        self.assertEqual(call(self.root, "GET", "/api/meta")[1]["product"], "Shop")
        twin = repo({"README.md": "x\n", "package.json": "{}"})
        self.addCleanup(shutil.rmtree, twin, ignore_errors=True)
        ans = os.path.join(twin, "answers.yml")
        with open(ans, "w") as f:
            yaml.safe_dump({"product": "Shop", "providers": ["claude", "opencode"], "lead_family": "claude",
                            "roles": {"lead": {1: "Node.js"}, "reviewer": {1: "correctness"}}}, f)
        r = run(twin, "start", "--answers", ans, "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        for rel in ("company/company.yml", "company/STATUS.md", "company/roles/lead.md", "company/roles/reviewer.md",
                    "company/roles/pm.md", "company/roles/devops.md"):
            with open(os.path.join(self.root, rel)) as a, open(os.path.join(twin, rel)) as b:
                self.assertEqual(a.read().replace(self.root, "R"), b.read().replace(twin, "R"), rel)
        with open(os.path.join(self.root, "PRODUCT.md")) as a, open(os.path.join(twin, "PRODUCT.md")) as b:
            self.assertEqual(a.read(), b.read())  # product_md null: the kit's template, as `company start`

    def test_create_writes_edited_product_md(self):
        st, out = call(self.root, "POST", "/api/setup/create", self.body(product_md="# Product: Shop\n\nMine."))
        self.assertEqual(st, 200, out)
        with open(os.path.join(self.root, "PRODUCT.md")) as f:
            self.assertEqual(f.read(), "# Product: Shop\n\nMine.\n")

    def test_create_refuses(self):
        bad = [self.body(product=""), self.body(product="a\nb"), self.body(providers=[]),
               self.body(providers=["claude", "claude"]), self.body(providers=["nope"]), self.body(lead_family="x"),
               self.body(roles={"designer": {}}), self.body(roles={"lead": {"one": "x"}}),
               self.body(product_md=5), self.body(providers=[{}]), self.body(providers=[["claude"]]),
               self.body(roles=False), self.body(roles=[]), self.body(roles=None),
               self.body(roles={"lead": {"\u00b2": "x"}}), self.body(roles={"lead": {"999": "x"}}),
               self.body(roles={"builder": {"1": "x"}})]
        for b in bad:
            st, out = call(self.root, "POST", "/api/setup/create", b)
            self.assertEqual(st, 400, (b, out))
        self.assertFalse(os.path.exists(os.path.join(self.root, "company", "company.yml")))
        self.assertEqual(call(self.root, "POST", "/api/setup/create", self.body())[0], 200)
        st, out = call(self.root, "POST", "/api/setup/create", self.body())
        self.assertEqual((st, out["error"]["code"]), (409, "exists"))
        self.assertEqual(call(self.root, "GET", "/api/setup")[1], {"setup": False})

    def test_start_with_nothing_given_opens_the_console(self):
        r = run(self.root, "start")  # COMPANY_PROGRESS=0: the console cannot start here, so it says so
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("start it in the console", r.stdout)
        self.assertIn("COMPANY_PROGRESS=0", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, "company", "company.yml")))
        r = run(self.root, "start", "--yes")  # --yes keeps the old non-interactive start
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.root, "company", "company.yml")))


class _Fake(http.server.BaseHTTPRequestHandler):
    root = "/somewhere/else"

    def do_GET(self):
        body = json.dumps({"root": self.root, "pid": 1, "port": 0}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def free_run(n):
    """A port p where p..p+n-1 are all free now."""
    for _ in range(50):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        if p + n < 65000 and all(progress_serve.probe(p + i, 0.2) is None for i in range(n)):
            return p
    raise unittest.SkipTest("no free port run")


class PickPortTest(unittest.TestCase):
    def serve(self, port, root):
        h = type("H", (_Fake,), {"root": root})
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), h)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def test_hops_past_another_products_console(self):
        main = tempfile.mkdtemp(prefix="company-start-ui-port-")
        self.addCleanup(shutil.rmtree, main, ignore_errors=True)
        p = free_run(4)
        self.serve(p, "/another/product")
        self.assertEqual(progress_serve.pick_port(main, p, hop=3), (p + 1, None))
        self.serve(p + 2, main)  # this product is already served after the hop: reuse it
        got = progress_serve.pick_port(main, p, hop=3)
        self.assertEqual((got[0], got[1]["root"]), (p + 2, main))
        self.assertIsNone(progress_serve.pick_port(main, p, hop=0))  # every port held by others: none


if __name__ == "__main__":
    unittest.main()
