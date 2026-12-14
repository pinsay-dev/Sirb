"""The console API's server side (progress_serve + api.handle): token, Origin, content type, size, routing, /app."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import api  # noqa: E402
import progress_serve  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@api.route("POST", "test/echo")
def _echo(ctx):
    return {"got": ctx.body}


@api.route("POST", "test/die")
def _die(ctx):
    api.cli().die("role x is not hired")


@api.route("GET", "test/boom")
def _boom(ctx):
    raise RuntimeError("kaput")


class ApiServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="company-api-")
        subprocess.run(["git", "init", "-q", cls.root], check=True)
        os.makedirs(os.path.join(cls.root, "company"))
        with open(os.path.join(cls.root, "company", "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {}\n")
        cls.port = free_port()
        cls.srv = progress_serve._Server(cls.root, "Demo", cls.port)
        cls.t = threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.root, ignore_errors=True)

    def req(self, method, path, body=None, token=True, origin=True, ctype="application/json", host=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if token:
            h["X-Company-Token"] = self.srv.token if token is True else token
        if origin and method != "GET":
            h["Origin"] = f"http://127.0.0.1:{self.port}" if origin is True else origin
        if ctype and method != "GET":
            h["Content-Type"] = ctype
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        try:
            return r.status, json.loads(text), r
        except ValueError:
            return r.status, text, r

    def test_meta_needs_the_token(self):
        self.assertEqual(self.req("GET", "/api/meta", token=False)[0], 403)
        self.assertEqual(self.req("GET", "/api/meta", token="wrong")[0], 403)
        st, body, r = self.req("GET", "/api/meta")
        self.assertEqual(st, 200)
        self.assertEqual((body["product"], body["lead_family"], body["modules"]), ("Demo", "claude", {"agency": False}))
        self.assertEqual(r.getheader("Cache-Control"), "no-store")

    def test_foreign_host_is_refused(self):
        self.assertEqual(self.req("GET", "/api/meta", host=f"evil.example:{self.port}")[0], 403)

    def test_writes_need_origin_and_json(self):
        self.assertEqual(self.req("POST", "/api/test/echo", {"a": 1}, origin=False)[0], 403)
        self.assertEqual(self.req("POST", "/api/test/echo", {"a": 1}, origin="http://evil.example")[0], 403)
        self.assertEqual(self.req("POST", "/api/test/echo", {"a": 1}, ctype="text/plain")[0], 415)
        self.assertEqual(self.req("POST", "/api/test/echo", raw=b"x" * (api.MAX_BODY + 1))[0], 413)
        self.assertEqual(self.req("POST", "/api/test/echo", raw=b"[1]")[0], 400)
        st, body, _ = self.req("POST", "/api/test/echo", {"a": 1})
        self.assertEqual((st, body), (200, {"got": {"a": 1}}))

    def test_errors_are_json(self):
        st, body, _ = self.req("GET", "/api/nope")
        self.assertEqual((st, body["error"]["code"]), (404, "not_found"))
        st, body, _ = self.req("GET", "/api/test/echo")
        self.assertEqual(st, 405)
        st, body, _ = self.req("POST", "/api/test/die", {})
        self.assertEqual((st, body["error"]["message"]), (409, "role x is not hired"))
        st, body, _ = self.req("GET", "/api/test/boom")
        self.assertEqual((st, body["error"]["message"]), (500, "RuntimeError: kaput"))

    def test_post_outside_api_is_refused(self):
        self.assertEqual(self.req("POST", "/company/progress.html", {})[0], 405)

    def test_app_serves_index_with_the_token_and_csp(self):
        st, text, r = self.req("GET", "/app/", token=False)
        self.assertEqual(st, 200)
        self.assertIn(self.srv.token.encode(), text)
        self.assertNotIn(b"{{TOKEN}}", text)
        self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
        self.assertEqual(self.req("GET", "/app", token=False)[0], 302)
        self.assertEqual(self.req("GET", "/app/../company/company.yml", token=False)[0], 404)
        self.assertEqual(self.req("GET", "/app/nope.js", token=False)[0], 404)
        self.assertIn("no-store", r.getheader("Cache-Control"))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(self.req("GET", "/app/app.js", token=False)[2].getheader("Cache-Control"), "no-cache")

    def test_chunked_writes_are_refused(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/echo", body=iter([b'{"a": 1}']), encode_chunked=True,
                  headers={"Host": f"127.0.0.1:{self.port}", "X-Company-Token": self.srv.token,
                           "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse()
        self.assertEqual((r.status, json.loads(r.read())["error"]["code"]), (411, "length_required"))
        c.close()


if __name__ == "__main__":
    unittest.main()
