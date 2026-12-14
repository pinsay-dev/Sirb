"""T04: ensure(), pick_port(), company open, /__company products, and / default redirect."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.client
import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import progress_serve  # noqa: E402
import registry  # noqa: E402

COMPANY_BIN = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "bin", "company"))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def make_repo(product):
    root = os.path.realpath(tempfile.mkdtemp(prefix="company-t04-"))
    subprocess.run(["git", "init", "-q", root], check=True)
    os.makedirs(os.path.join(root, "company"))
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {}\n" % product)
    return root


class OneConsoleEnsureTest(unittest.TestCase):
    def setUp(self):
        self.a = make_repo("Alpha Test")
        self.b = make_repo("Beta Test")
        self.addCleanup(shutil.rmtree, self.a, True)
        self.addCleanup(shutil.rmtree, self.b, True)
        self.assertEqual(registry.remember(self.a), "alpha-test")
        self.assertEqual(registry.remember(self.b), "beta-test")
        registry.set_default(None)
        self.addCleanup(registry.set_default, None)
        self.port = free_port()
        self.env = dict(os.environ, COMPANY_PROGRESS_OPEN="0")
        self.proc = subprocess.Popen(
            [sys.executable, COMPANY_BIN, "serve", "--port", str(self.port)],
            cwd=self.a,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self._stop_proc)
        deadline = time.time() + 10
        while time.time() < deadline:
            if progress_serve.probe(self.port, 0.3) is not None:
                return
            time.sleep(0.05)
        self.fail("company serve did not answer on port %d" % self.port)

    def _stop_proc(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)

    def _get_location(self, path="/"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.port})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status, r.getheader("Location")

    def test_products_ensure_pick_port_and_open(self):
        found = progress_serve.probe(self.port)
        self.assertIsNotNone(found)
        products = found.get("products") or []
        by_slug = {p["slug"]: os.path.realpath(p["root"]) for p in products}
        self.assertEqual(by_slug.get("alpha-test"), self.a)
        self.assertEqual(by_slug.get("beta-test"), self.b)

        pid_before = found["pid"]
        url = progress_serve.ensure(self.b, "never", port=self.port)
        self.assertEqual(url, "http://127.0.0.1:%d/p/beta-test/app/" % self.port)
        self.assertEqual(progress_serve.probe(self.port)["pid"], pid_before)

        picked_port, picked_found = progress_serve.pick_port(self.b, self.port)
        self.assertEqual(picked_port, self.port)
        self.assertEqual(picked_found["pid"], pid_before)

        r = subprocess.run(
            [COMPANY_BIN, "open", "--no-browser"],
            cwd=self.b,
            env=dict(self.env, COMPANY_PORT=str(self.port)),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(r.stdout.strip(), "http://127.0.0.1:%d/p/beta-test/app/" % self.port)

    def test_old_style_server_rejected(self):
        q = free_port()

        class OldHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/__company":
                    body = json.dumps({"root": "/elsewhere", "product": "X", "pid": 1, "port": q}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", q), OldHandler)
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        err = io.StringIO()
        with redirect_stderr(err):
            got = progress_serve.ensure(self.b, "never", port=q)
        self.assertTrue(got.endswith(os.path.join("company", "progress.html")))
        self.assertTrue(os.path.isfile(got))
        self.assertIn("is used by", err.getvalue())

    def test_root_follows_default(self):
        self.assertEqual(self._get_location("/"), (302, "/app/"))

        registry.set_default("beta-test")
        self.assertEqual(self._get_location("/"), (302, "/p/beta-test/app/"))

        registry.set_default("alpha-test")
        self.assertEqual(self._get_location("/"), (302, "/app/"))


if __name__ == "__main__":
    unittest.main()
