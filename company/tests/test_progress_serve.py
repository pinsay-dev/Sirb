"""Tests for the progress page server and auto-start (progress_serve.py): identity, hardening, ensure()."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import progress  # noqa: E402
import progress_serve  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t"] + list(args),
                          capture_output=True, text=True, check=True).stdout


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return p


def make_repo(tmp, name):
    root = os.path.join(tmp, name)
    os.makedirs(root)
    git(root, "init", "-q", "-b", "main")
    write(root, "company/company.yml", "product: X\n")
    write(root, "company/work/2026-01-01-a/REQUEST.md", "# Request: a\n")
    write(root, ".env", "SECRET=1\n")
    write(root, "docs/readme.txt", "docs\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "c")
    return root


def log_tail(root, n=40):
    """The last `n` lines of the spawned console's log, for a failure message."""
    try:
        with open(os.path.join(root, "company", ".dispatch", "serve.log"), errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError as e:
        return "(no log: %s)" % e


class ProgressServeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = make_repo(self.tmp, "repo-a")
        self.port = free_port()
        t = threading.Thread(target=progress_serve.serve, args=(self.root, "X", self.port, 2), daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        deadline = time.time() + 3
        while time.time() < deadline:
            if progress_serve.probe(self.port, 0.3) is not None:
                return
            time.sleep(0.05)
        self.fail("progress server did not come up within 3 s")

    def scrub_env(self, *keys):
        patcher = mock.patch.dict(os.environ)
        env = patcher.start()
        self.addCleanup(patcher.stop)
        for k in keys:
            env.pop(k, None)
        return env

    def get(self, path, host=None, port=None):
        c = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=5)
        c.request("GET", path, headers={"Host": host} if host else {})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, r.headers, body

    def test_identity(self):
        status, headers, body = self.get("/__company")
        self.assertEqual(status, 200)
        data = json.loads(body.decode())
        self.assertEqual(os.path.realpath(self.root), os.path.realpath(data["root"]))

    def test_root_redirect(self):
        status, headers, _ = self.get("/")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/app/")

    def test_app_url(self):
        self.assertEqual(progress_serve.app_url(8795), "http://127.0.0.1:8795/app/")

    def test_dashboard_served(self):
        status, _, body = self.get("/company/dashboard.json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode())["schema"], 1)
        status, _, body = self.get("/company/dashboard.html")
        self.assertEqual(status, 200)
        self.assertIn(b'id="company-data">{"', body)

    def test_page(self):
        status, _, body = self.get("/company/progress.html")
        self.assertEqual(status, 200)
        self.assertIn(b"X progress", body)

    def test_dot_paths_hidden(self):
        for path in ("/.env", "/company/.dispatch/serve.json", "/%2eenv"):
            status, _, _ = self.get(path)
            self.assertEqual(status, 404, path)

    def test_no_listing(self):
        self.assertEqual(self.get("/docs/")[0], 404)
        self.assertEqual(self.get("/docs/readme.txt")[0], 200)

    def test_host_check(self):
        status, _, _ = self.get("/", host=f"evil.test:{self.port}")
        self.assertEqual(status, 403)

    def test_markdown_plain(self):
        status, headers, _ = self.get("/company/work/2026-01-01-a/REQUEST.md")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")

    def test_idle_exit(self):
        port = free_port()
        t = threading.Thread(target=progress_serve.serve, args=(self.root, "X", port, 2), daemon=True)
        t.start()
        deadline = time.time() + 3
        while time.time() < deadline and progress_serve.probe(port, 0.3) is None:
            time.sleep(0.05)
        self.assertIsNotNone(progress_serve.probe(port, 0.3))
        t.join(8)
        self.assertFalse(t.is_alive())

    def test_ensure_other_root(self):
        b = make_repo(self.tmp, "repo-b")
        path = progress_serve.ensure(b, "never", port=self.port)
        self.assertTrue(path.endswith(os.path.join("company", "progress.html")))
        self.assertTrue(os.path.isfile(path))

    def test_ensure_same_root_no_open(self):
        self.scrub_env("COMPANY_PROGRESS")
        url = progress_serve.ensure(self.root, "auto", port=self.port)
        self.assertEqual(url, progress_serve.app_url(self.port))
        self.assertFalse(os.path.exists(os.path.join(self.root, "company", ".dispatch", "progress-opened")))

    def test_turned_off(self):
        env = self.scrub_env("COMPANY_PROGRESS")
        env["COMPANY_PROGRESS"] = "0"
        self.assertIsNone(progress_serve.ensure(self.root, "never", port=self.port))

    def test_may_open_once(self):
        self.scrub_env("CI", "COMPANY_PROGRESS_OPEN")
        self.assertTrue(progress_serve.may_open(self.root))
        self.assertFalse(progress_serve.may_open(self.root))
        os.environ["CI"] = "1"
        self.assertFalse(progress_serve.may_open(self.root))

    def test_serve_binds_first(self):
        port = free_port()
        with mock.patch.object(progress_serve.progress, "collect", side_effect=AssertionError):
            t = threading.Thread(target=progress_serve.serve, args=(self.root, "X", port, 2), daemon=True)
            t.start()
            deadline = time.time() + 1
            while time.time() < deadline and progress_serve.probe(port, 0.3) is None:
                time.sleep(0.05)
            self.assertIsNotNone(progress_serve.probe(port, 0.3))
            t.join(5)

    def test_write_page_uses_model(self):
        m = progress.collect(self.root, "X")
        with mock.patch.object(progress_serve.progress, "collect", side_effect=AssertionError):
            _, path = progress_serve.write_page(self.root, model=m)
            self.assertTrue(os.path.isfile(path))
            with open(path) as f:
                self.assertIn("X progress", f.read())

    def test_spawn(self):
        self.scrub_env("COMPANY_PROGRESS")
        port2 = free_port()
        company_bin = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..",
                                                    "company", "bin", "company"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            url = progress_serve.ensure(self.root, "never", company_bin=company_bin, port=port2)
        self.assertEqual(url, progress_serve.app_url(port2))
        found = progress_serve.probe(port2)
        self.assertIsNotNone(found, "console on %d did not start; serve.log:\n%s" % (port2, log_tail(self.root)))
        self.assertEqual(os.path.realpath(found["root"]), os.path.realpath(self.root))
        os.kill(found["pid"], signal.SIGTERM)

    def test_update_restarts_this_kits_console_on_the_same_port(self):
        self.scrub_env("COMPANY_PROGRESS")
        port2 = free_port()
        company_bin = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..",
                                                    "company", "bin", "company"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            progress_serve.ensure(self.root, "never", company_bin=company_bin, port=port2)
            first = progress_serve.probe(port2)
            self.assertIsNotNone(first, "console on %d did not start; serve.log:\n%s" % (port2, log_tail(self.root)))
            old = first["pid"]
            self.addCleanup(lambda: [os.kill(x["pid"], signal.SIGTERM) for x in [progress_serve.probe(port2)] if x])
            self.assertEqual(progress_serve.restart_consoles([self.root], "/elsewhere/company/bin/company"), [])
            self.assertEqual(progress_serve.probe(port2)["pid"], old)       # another kit's update leaves it alone
            got = progress_serve.restart_consoles([self.root, self.root], company_bin)
        self.assertEqual(got, [(os.path.realpath(self.root), port2, "restarted")])
        new = progress_serve.probe(port2)
        self.assertNotEqual(new["pid"], old)
        self.assertEqual(os.path.realpath(new["root"]), os.path.realpath(self.root))

    def test_update_leaves_a_console_that_is_not_a_company_serve(self):
        write(self.root, "company/.dispatch/serve.json", json.dumps({"pid": os.getpid(), "port": self.port}))
        self.assertEqual(progress_serve.restart_consoles([self.root], sys.argv[0]), [])
        self.assertIsNotNone(progress_serve.probe(self.port))


if __name__ == "__main__":
    unittest.main()
