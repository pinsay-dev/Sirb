"""One server, every listed company (kit work folder 2026-12-07-company-one-console, PLAN D1, D3, D4): the home company
at /, /app/, /api/ as before, and each listed company at /p/<slug>/ with its own token, cookie and data."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import progress_serve  # noqa: E402
import registry  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def make_repo(product, roles):
    root = os.path.realpath(tempfile.mkdtemp(prefix="company-one-"))
    subprocess.run(["git", "init", "-q", root], check=True)
    os.makedirs(os.path.join(root, "company"))
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: %s\n" % (product, roles))
    return root


def read_cfg(root):
    with open(os.path.join(root, "company", "company.yml")) as f:
        return f.read()


class OneConsoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = make_repo("Alpha Test", "{pm: {}, lead: {}}")
        cls.b = make_repo("Beta Test", "{pm: {}, lead: {}, builder: {tier: [low, mid]}, qa: {}}")
        cls.c = make_repo("Gamma Test", "{pm: {}}")
        assert registry.remember(cls.b) == "beta-test"
        assert registry.remember(cls.a) == "alpha-test"
        assert registry.remember(cls.c) == "gamma-test"
        with open(os.path.join(cls.c, "company", "company.yml"), "w") as f:  # broken after it was listed
            f.write("product: Gamma Test\nroles: [unclosed\n")
        cls.port = free_port()
        cls.srv = progress_serve._Server(cls.a, "Alpha Test", cls.port)
        cls.t = threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for r in (cls.a, cls.b, cls.c):
            shutil.rmtree(r, ignore_errors=True)

    def btoken(self):
        return self.srv.site("beta-test").token

    def req(self, method, path, body=None, token=True, origin=True, ctype="application/json"):
        """`path` may start with /p/<slug>/; token True is the home company's."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.port}"}
        if token:
            h["X-Company-Token"] = self.srv.token if token is True else token
        if origin and method != "GET":
            h["Origin"] = f"http://127.0.0.1:{self.port}"
        if ctype and method != "GET":
            h["Content-Type"] = ctype
        data = json.dumps(body).encode() if body is not None else None
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        try:
            return r.status, json.loads(text), r
        except ValueError:
            return r.status, text, r

    def meta(self, html, name):
        m = re.search(rb'<meta name="%s" content="([^"]*)">' % name.encode(), html)
        return m.group(1).decode() if m else None

    # ---------------------------------------------------------------- pages, tokens, cookies

    def test_index_tokens_base_and_cookie(self):
        st, html, r = self.req("GET", "/app/", token=False)
        self.assertEqual(st, 200)
        self.assertEqual(self.meta(html, "company-token"), self.srv.token)
        self.assertEqual(self.meta(html, "company-base"), "")
        self.assertTrue(r.getheader("Set-Cookie").startswith("company_token_%d=%s; Path=/api/stream;"
                                                             % (self.port, self.srv.token)))
        st, html, r = self.req("GET", "/p/beta-test/app/", token=False)
        self.assertEqual(st, 200)
        bt = self.meta(html, "company-token")
        self.assertTrue(bt)
        self.assertNotEqual(bt, self.srv.token)
        self.assertEqual(bt, self.btoken())
        self.assertEqual(self.meta(html, "company-base"), "/p/beta-test")
        self.assertEqual(r.getheader("Set-Cookie"), "company_token_%d_beta-test=%s; Path=/p/beta-test/api/stream; "
                                                    "HttpOnly; SameSite=Strict" % (self.port, bt))

    def test_home_under_its_slug_has_the_home_token(self):
        st, html, _ = self.req("GET", "/p/alpha-test/app/", token=False)
        self.assertEqual(st, 200)
        self.assertEqual(self.meta(html, "company-token"), self.srv.token)
        self.assertIs(self.srv.site("alpha-test"), self.srv.home)

    def test_redirects_and_404s(self):
        for p in ("/p/beta-test", "/p/beta-test/", "/p/beta-test/app"):
            st, _, r = self.req("GET", p, token=False)
            self.assertEqual((st, r.getheader("Location")), (302, "/p/beta-test/app/"), p)
        self.assertEqual(self.req("GET", "/p/nope/app/", token=False)[0], 404)
        self.assertEqual(self.req("GET", "/p/nope/api/meta", token=self.btoken())[0], 404)
        self.assertEqual(self.req("GET", "/p/beta-test/README.md", token=False)[0], 404)
        self.assertEqual(self.req("GET", "/p/beta-test/company/company.yml", token=False)[0], 404)
        self.assertEqual(self.req("GET", "/p/beta-test/.git/config", token=False)[0], 404)
        st, _, r = self.req("GET", "/p/beta-test/app/app.js", token=False)
        self.assertEqual(st, 200)
        self.assertIn("javascript", r.getheader("Content-Type"))
        st, api_js, _ = self.req("GET", "/p/beta-test/app/lib/api.js", token=False)
        self.assertEqual(st, 200)
        self.assertIn(b"company-base", api_js)
        st, ar, _ = self.req("GET", "/p/beta-test/app/i18n/ar.json", token=False)
        self.assertEqual(st, 200)
        self.assertIn("shell.company", ar)

    def test_generated_page_is_that_company_s(self):
        st, html, _ = self.req("GET", "/p/beta-test/company/progress.html", token=False)
        self.assertEqual(st, 200)
        self.assertTrue(os.path.isfile(os.path.join(self.b, "company", "progress.html")))
        self.assertIn(b"Beta Test", html)
        self.assertNotIn(b"Alpha Test", html)

    def test_stream_per_company(self):
        # no threads for a /p/ company yet (T03): its stream answers 204 with its own token, 403 with another's
        self.assertEqual(self.req("GET", "/p/beta-test/api/stream", token=self.btoken())[0], 204)
        self.assertEqual(self.req("GET", "/p/beta-test/api/stream", token=True)[0], 403)
        self.assertEqual(self.req("GET", "/api/stream", token=self.btoken())[0], 403)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/p/beta-test/api/stream", headers={
            "Host": f"127.0.0.1:{self.port}",
            "Cookie": "company_token_%d=%s" % (self.port, self.srv.token)})  # the home cookie is not B's
        self.assertEqual(c.getresponse().status, 403)
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/p/beta-test/api/stream", headers={
            "Host": f"127.0.0.1:{self.port}",
            "Cookie": "company_token_%d_beta-test=%s" % (self.port, self.btoken())})
        self.assertEqual(c.getresponse().status, 204)
        c.close()

    # ---------------------------------------------------------------- API: tokens and data per company

    def test_meta_per_company(self):
        st, body, _ = self.req("GET", "/p/beta-test/api/meta", token=self.btoken())
        self.assertEqual(st, 200, body)
        self.assertEqual(body["product"], "Beta Test")
        self.assertEqual((body["console"]["slug"], body["console"]["base"]), ("beta-test", "/p/beta-test"))
        self.assertEqual(self.req("GET", "/p/beta-test/api/meta", token=True)[0], 403)
        self.assertEqual(self.req("GET", "/api/meta", token=self.btoken())[0], 403)
        st, body, _ = self.req("GET", "/api/meta")
        self.assertEqual(st, 200, body)
        self.assertEqual(body["product"], "Alpha Test")
        self.assertEqual((body["console"]["slug"], body["console"]["base"]), ("alpha-test", ""))

    def test_read_routes_differ_by_company(self):
        st, ta, _ = self.req("GET", "/api/team")
        self.assertEqual(st, 200, ta)
        st, tb, _ = self.req("GET", "/p/beta-test/api/team", token=self.btoken())
        self.assertEqual(st, 200, tb)
        hired = lambda t: sorted(r["role"] for r in t["roles"] if r["hired"])  # noqa: E731
        self.assertEqual(hired(ta), ["lead", "pm"])
        self.assertEqual(hired(tb), ["builder", "lead", "pm", "qa"])
        st, sa, _ = self.req("GET", "/api/settings")
        self.assertEqual((st, sa["roles"]), (200, ["lead", "pm"]))
        st, sb, _ = self.req("GET", "/p/beta-test/api/settings", token=self.btoken())
        self.assertEqual((st, sb["roles"]), (200, ["builder", "lead", "pm", "qa"]))

    def test_consoles(self):
        st, body, _ = self.req("GET", "/p/beta-test/api/consoles", token=self.btoken())
        self.assertEqual(st, 200, body)
        self.assertEqual(body["current"], "beta-test")
        slugs = {i["slug"] for i in body["items"]}
        self.assertTrue({"alpha-test", "beta-test"} <= slugs, slugs)
        for i in body["items"]:
            self.assertEqual(i["url"], "/p/%s/app/" % i["slug"])
        st, body, _ = self.req("GET", "/api/consoles")
        self.assertEqual((st, body["current"]), (200, "alpha-test"))
        self.assertEqual(self.req("GET", "/api/consoles", token=self.btoken())[0], 403)
        st, body, _ = self.req("POST", "/api/consoles", {})
        self.assertEqual((st, body["error"]["code"]), (405, "method_not_allowed"))

    def test_setup_create_refused_under_p(self):
        st, body, _ = self.req("POST", "/p/beta-test/api/setup/create", {"product": "X"}, token=self.btoken())
        self.assertEqual((st, body["error"]["code"]), (409, "refused"))

    def test_write_goes_to_that_company(self):
        before_a = read_cfg(self.a)
        self.assertEqual(self.req("PUT", "/p/beta-test/api/settings", {"modules": {"agency": True}})[0], 403)
        st, body, _ = self.req("PUT", "/p/beta-test/api/settings", {"modules": {"agency": True}},
                               token=self.btoken())
        self.assertEqual((st, body["modules"]), (200, {"agency": True}), body)
        self.assertIn("agency: true", read_cfg(self.b))
        self.assertEqual(read_cfg(self.a), before_a)

    def test_write_with_unknown_company_is_404(self):
        st, body, _ = self.req("PUT", "/p/nope/api/settings", {"modules": {"agency": True}}, token=self.btoken())
        self.assertEqual((st, body["error"]["code"]), (404, "not_found"))

    def test_broken_company_is_listed_with_its_error(self):
        st, body, _ = self.req("GET", "/api/consoles")
        self.assertEqual(st, 200, body)
        g = [i for i in body["items"] if i["slug"] == "gamma-test"]
        self.assertEqual(len(g), 1, body)
        self.assertTrue(g[0]["error"])
        site = self.srv.site("gamma-test")
        self.assertIsNotNone(site)
        # api.handle's usual JSON error (PLAN D7: die() → 409, an exception such as this YAML error → 500)
        st, body, _ = self.req("GET", "/p/gamma-test/api/meta", token=site.token)
        self.assertIn(st, (409, 500), body)
        self.assertIn("error", body)
        self.assertEqual(self.req("GET", "/api/meta")[0], 200)


if __name__ == "__main__":
    unittest.main()
