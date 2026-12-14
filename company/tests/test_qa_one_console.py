"""qa acceptance tests for work folder 2026-12-07-company-one-console (PLAN.md § QA script, steps 1–9; QA-PLAN.md):
one `company serve` on one port serves every company on the machine at /p/<slug>/, with a header switcher, its own
token, live stream and dispatcher per company, error isolation, the old links and the change-over from two servers.

One machine for the whole class: a throwaway HOME whose `state/` is COMPANY_STATE_DIR (hermetic imported first), the
fake AI tools of qa_windows_kit first on PATH (no model is ever called),
never external product data or company-stable. Three companies made with the real CLI: Alpha Test (home), Beta Test (pm,
lead, builder, qa) and Gamma Broken (company.yml made invalid after its refresh). Consoles on free ports only, never
8795. Slow on purpose (dispatcher ticks, the 60 s elsewhere re-check): the runner runs it.
The browser steps (qa_one_console_console.mjs, Playwright for Node) skip when Playwright is not found
($QA_PLAYWRIGHT = the `playwright` package folder; $QA_CHROMIUM = a Chromium binary); screenshots go to $QA_EVIDENCE,
else a temp folder.

Prepared before the build: every test skips while company/lib/registry.py (T01) is missing, so this file passes on
main and becomes real once the build is merged into task/one-console-qa.
One file: cd company/tests && python3 -m unittest test_qa_one_console
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import contextlib
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest

import qa_windows_kit as k

HERE = os.path.dirname(os.path.realpath(__file__))
FEATURE = os.path.exists(os.path.join(k.LIB, "registry.py"))
SKIP_WHY = "one-console not built yet (company/lib/registry.py is missing; PLAN.md T01)"
SYS_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"

ALPHA, BETA, GAMMA = "Alpha Test", "Beta Test", "Gamma Broken"
A, B, G = "alpha-test", "beta-test", "gamma-broken"
BETA_ROLES = {"pm", "lead", "builder", "qa"}
BROKEN_YML = "product: [Gamma Broken\nroles: {pm: {}\n  : : :\n"   # not YAML: an unclosed flow list
CONSOLES = "consoles"   # the consoles list: GET {prefix}/api/consoles (progress_serve.py, confirmed at the hand-off)
WAKE_S = 30             # step 5: the wake after a restart (PLAN QA script)
ELSEWHERE_S = 75        # step 9: LIVE_RECHECK_S 60 + a tick, with margin
BACK_S = 90             # step 9: "within about 70 s" after the second server stops, with margin


def free_port():
    while True:
        with contextlib.closing(socket.socket()) as s:
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
        if p != 8795:
            return p


def wait(pred, timeout, step=0.5):
    end = time.time() + timeout
    while True:
        v = pred()
        if v or time.time() > end:
            return v
        time.sleep(step)


def ok(r):
    assert r.returncode == 0, "exit %d\n%s\n%s" % (r.returncode, r.stdout[-2000:], r.stderr[-2000:])
    return r


def find_playwright():
    from test_qa_one_family_console import find_playwright as find
    return find()


class Http:
    """Plain HTTP to 127.0.0.1:<port>, no redirects followed (the tests look at them)."""

    def __init__(self, port):
        self.port = port
        self.base = "http://127.0.0.1:%d" % port

    def raw(self, method, path, token=None, body=None):
        h = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            hdr = {"Accept": "application/json", "Origin": self.base}
            if token:
                hdr["X-Company-Token"] = token
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                hdr["Content-Type"] = "application/json"
            h.request(method, path, body=data, headers=hdr)
            r = h.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            h.close()

    def json(self, method, path, token=None, body=None):
        st, _, data = self.raw(method, path, token, body)
        try:
            return st, json.loads(data or b"null")
        except ValueError:
            return st, data.decode("utf-8", "replace")

    def token(self, app_path):
        """The token in a console page's index.html (company-token meta); None while nothing answers."""
        try:
            st, _, data = self.raw("GET", app_path)
        except OSError:
            return None
        if st != 200:
            return None
        m = re.search(rb'name="company-token" content="([^"]*)"', data)
        return m.group(1).decode() if m else None

    def who(self):
        """/__company, or None when nothing answers."""
        try:
            st, obj = self.json("GET", "/__company")
            return obj if st == 200 else None
        except OSError:
            return None


class Serve:
    """`company serve --port <port>` in `cwd`, in its own session; `.http`, `.pid` (from /__company)."""

    def __init__(self, cwd, env, port, log):
        self.port, self.http = port, Http(port)
        self.log = open(log, "ab")
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if k.IS_WIN else {"start_new_session": True}
        self.proc = subprocess.Popen(k.python_cmd() + [k.COMPANY_BIN, "serve", "--port", str(port)], cwd=cwd, env=env,
                                     stdout=self.log, stderr=subprocess.STDOUT, **kw)
        got = wait(lambda: self.proc.poll() is not None or self.http.token("/app/"), 60, 0.3)
        if self.proc.poll() is not None or not got:
            self.stop()
            raise AssertionError("company serve on %d did not start; log %s" % (port, log))
        self.pid = (self.http.who() or {}).get("pid")

    def stop(self):
        if self.proc.poll() is None:
            with contextlib.suppress(OSError):
                if k.IS_WIN:
                    import compat
                    compat.terminate(self.proc.pid)
                else:
                    os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait(5)
        self.log.close()


@unittest.skipUnless(FEATURE, SKIP_WHY)
class OneConsole(unittest.TestCase):
    """PLAN.md § QA script, in order (test names sort as the steps run: s1 … s9)."""

    @classmethod
    def setUpClass(cls):
        cls.box = os.path.realpath(tempfile.mkdtemp(prefix="qa-one-console-"))
        cls.servers = []
        try:
            cls._machine()
        except BaseException:
            cls._close()
            raise

    @classmethod
    def _machine(cls):
        cls.home = os.path.join(cls.box, "home")
        os.makedirs(os.path.join(cls.home, ".claude"))
        fakebin = k.fake_tools(os.path.join(cls.box, "fakebin"))
        cls.env = k.env(cls.home, extra={
            "PATH": fakebin + os.pathsep + SYS_PATH, "QA_FAKE_RECORD": os.path.join(cls.box, "fake-calls"),
            "COMPANY_DATA_HOME": os.path.join(cls.home, "company-data"),
            "COMPANY_DISPATCH_TICK_S": "2", "COMPANY_COMEBACK_S": "5"})
        cls.state = cls.env["COMPANY_STATE_DIR"]
        assert os.path.realpath(cls.state).startswith(cls.box), cls.state   # never the real ~/.config/company
        cls.roots = {}
        for slug, name in ((A, ALPHA), (B, BETA), (G, GAMMA)):
            cls.roots[slug] = cls._company(slug, name)
        ok(cls.co(["fire", "reviewer", "--force"], B))   # core roles: fire needs --force
        ok(cls.co(["fire", "devops", "--force"], B))
        ok(cls.co(["refresh"], B))
        ok(cls.co(["refresh"], G))
        with open(os.path.join(cls.roots[G], "company", "company.yml"), "w", encoding="utf-8") as f:
            f.write(BROKEN_YML)
        cls.evidence = os.environ.get("QA_EVIDENCE") or tempfile.mkdtemp(prefix="qa-one-console-evidence-")
        os.makedirs(cls.evidence, exist_ok=True)
        cls.port = free_port()
        cls.srv = cls.serve(A, cls.port, "p")
        cls.ta = cls.srv.http.token("/app/")
        cls.pw = find_playwright()
        cls._browser = None

    @classmethod
    def _company(cls, slug, name):
        p = os.path.join(cls.box, slug)
        os.makedirs(p)
        k.git("init", "-q", "-b", "main", p, e=cls.env)
        k.git("commit", "-q", "--allow-empty", "-m", "init", cwd=p, e=cls.env)
        ans = os.path.join(cls.box, "answers-%s.yml" % slug)
        with open(ans, "w", encoding="utf-8") as f:
            f.write("{product: %s, providers: [claude], lead_family: claude, roles: {}}\n" % name)
        r = ok(k.co(["start", "--answers", ans, "--yes"], p, cls.env))
        assert "v2" in r.stdout, r.stdout[-800:]
        return os.path.realpath(p)

    @classmethod
    def co(cls, args, slug, extra=None, timeout=180):
        e = dict(cls.env, **(extra or {}))
        return k.co(args, cls.roots[slug], e, timeout=timeout)

    @classmethod
    def serve(cls, slug, port, tag):
        s = Serve(cls.roots[slug], cls.env, port, os.path.join(cls.box, "serve-%s-%d.log" % (tag, port)))
        cls.servers.append(s)
        return s

    @classmethod
    def _close(cls):
        for s in getattr(cls, "servers", []):
            with contextlib.suppress(Exception):
                s.stop()
        shutil.rmtree(cls.box, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._close()

    # ---------- helpers ----------
    def h(self):
        return self.srv.http

    def tb(self):
        return self.h().token("/p/%s/app/" % B)

    def consoles(self, prefix="", token=None):
        st, obj = self.h().json("GET", prefix + "/api/" + CONSOLES, token or self.ta)
        self.assertEqual(st, 200, obj)
        return obj

    def status_file(self, slug):
        return os.path.join(self.state, "products", slug, "dispatch", "status.json")

    def mtime(self, path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0

    def lock_holders(self, slug):
        """pids that hold the product's dispatch lock file open (a loser closes it at once: dispatch.holds_lock)."""
        lsof = shutil.which("lsof") or "/usr/sbin/lsof"
        if not os.path.exists(lsof):
            self.skipTest("lsof not found: cannot tell which process dispatches")
        r = subprocess.run([lsof, "-t", os.path.join(self.state, "products", slug, "dispatch", "lock")],
                           capture_output=True, text=True)
        return {int(x) for x in r.stdout.split()}

    def browser(self, phase, **extra):
        """Run qa_one_console_console.mjs for one phase; returns its checks. Skips without Playwright."""
        if not self.pw:
            self.skipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        params = {"phase": phase, "port": self.port, "kit": k.KIT, "evidence": self.evidence,
                  "playwright": self.pw, "chromium": os.environ.get("QA_CHROMIUM") or None,
                  "roots": self.roots, "slugs": {"alpha": A, "beta": B, "gamma": G},
                  "names": {"alpha": ALPHA, "beta": BETA, "gamma": GAMMA},
                  "python": k.python_cmd(), "company": k.COMPANY_BIN, "env": self.env}
        params.update(extra)
        pf = os.path.join(self.box, "params-%s.json" % phase)
        with open(pf, "w", encoding="utf-8") as f:
            json.dump(params, f)
        r = subprocess.run(["node", os.path.join(HERE, "qa_one_console_console.mjs"), pf], capture_output=True,
                           text=True, timeout=900)
        self.assertEqual(r.returncode, 0, "the browser script failed:\n" + r.stderr[-3000:])
        out = json.loads(r.stdout.strip().splitlines()[-1])
        with open(os.path.join(self.evidence, "console-checks-%s.json" % phase), "w") as f:
            json.dump(out, f, indent=1)
        return out

    def main_phase(self):
        """Steps 1–4 and 6 in the browser run once (before step 5 restarts the server); cached for the class."""
        if not self.pw:
            self.skipTest("Playwright for Node not found (set QA_PLAYWRIGHT)")
        if type(self)._browser is None:
            type(self)._browser = self.browser("main")
        return type(self)._browser

    def assert_checks(self, out, prefix):
        got = [c for c in out["checks"] if c["name"].startswith(prefix)]
        self.assertTrue(got, "no browser check named %s*" % prefix)
        bad = ["%s: %s" % (c["name"], c["detail"]) for c in got if not c["ok"]]
        self.assertEqual(bad, [], "screenshots in " + self.evidence)

    # ---------- step 1 ----------
    def test_s1_api(self):
        """one-console S1 — the consoles list: Alpha current, Beta, Gamma with its error"""
        st, meta = self.h().json("GET", "/api/meta", self.ta)
        self.assertEqual(st, 200, meta)
        self.assertEqual(meta["product"], ALPHA)
        c = self.consoles()
        self.assertEqual(c["current"], A, c)
        items = {i["slug"]: i for i in c["items"]}
        self.assertEqual(set(items), {A, B, G}, c)   # the leftover/test entries of a real machine never appear
        self.assertEqual(items[A]["name"], ALPHA)
        self.assertEqual(items[B]["name"], BETA)
        self.assertEqual(items[B]["url"], "/p/%s/app/" % B)
        self.assertTrue(items[G].get("error"), "Gamma's broken company.yml is not reported: %r" % items[G])
        self.assertFalse(items[A].get("error") or items[B].get("error"), c)

    def test_s1_browser(self):
        """one-console S1 — header switcher en/ar × light/dark × 390/1280"""
        self.assert_checks(self.main_phase(), "s1 ")

    # ---------- step 2 ----------
    def test_s2_api(self):
        """one-console S2 — /p/beta-test/: redirect, own token, Alpha's token refused, 4 roles"""
        for path in ("/p/%s" % B, "/p/%s/" % B):
            st, hdr, _ = self.h().raw("GET", path)
            self.assertEqual(st, 302, path)
            self.assertEqual(hdr.get("Location"), "/p/%s/app/" % B, path)
        tb = self.tb()
        self.assertTrue(tb)
        self.assertNotEqual(tb, self.ta, "Beta's page carries Alpha's token")
        st, _ = self.h().json("GET", "/p/%s/api/meta" % B, self.ta)
        self.assertEqual(st, 403, "Beta's API took Alpha's token")
        st, _ = self.h().json("GET", "/api/meta", tb)
        self.assertEqual(st, 403, "Alpha's API took Beta's token")
        st, meta = self.h().json("GET", "/p/%s/api/meta" % B, tb)
        self.assertEqual(st, 200, meta)
        self.assertEqual(meta["product"], BETA)
        self.assertEqual((meta.get("console") or {}).get("slug"), B, meta)
        self.assertEqual((meta.get("console") or {}).get("base"), "/p/%s" % B, meta)
        st, team = self.h().json("GET", "/p/%s/api/team" % B, tb)
        self.assertEqual(st, 200, team)
        self.assertEqual({r["role"] for r in team["roles"] if r["hired"]}, BETA_ROLES)
        st, team = self.h().json("GET", "/api/team", self.ta)
        self.assertGreater({r["role"] for r in team["roles"] if r["hired"]}, BETA_ROLES, "Alpha shows Beta's team")
        st, _ = self.h().json("GET", "/p/no-such-company/api/meta", self.ta)
        self.assertEqual(st, 404)

    def test_s2_browser(self):
        """one-console S2 — picking Beta keeps the screen and shows Beta's team"""
        self.assert_checks(self.main_phase(), "s2 ")

    # ---------- step 3 ----------
    def test_s3_browser(self):
        """one-console S3 — two tabs, one idea each, each company keeps its own"""
        out = self.main_phase()
        self.assert_checks(out, "s3 ")
        ids = out.get("ideas") or {}
        self.assertTrue(ids.get("alpha") and ids.get("beta"), ids)
        for own, other in (("alpha", "beta"), ("beta", "alpha")):
            slug_own, slug_other = {"alpha": A, "beta": B}[own], {"alpha": A, "beta": B}[other]
            r = self.co(["item", "show", ids[own]], slug_own)
            self.assertEqual(r.returncode, 0, "%s's idea not in %s: %s" % (own, own, r.stdout + r.stderr))
            r = self.co(["item", "show", ids[own]], slug_other)
            self.assertNotEqual(r.returncode, 0, "%s's idea shows in %s: %s" % (own, other, r.stdout))

    # ---------- step 4 ----------
    def test_s4_browser(self):
        """one-console S4 — a question in Beta appears live in Beta only"""
        out = self.main_phase()
        self.assert_checks(out, "s4 ")
        q = out.get("question")
        self.assertTrue(q, out)
        st, w = self.h().json("GET", "/api/waiting", self.ta)
        self.assertEqual(st, 200, w)
        self.assertNotIn(q, json.dumps(w, ensure_ascii=False), "Beta's question is in Alpha's Waiting")
        st, w = self.h().json("GET", "/p/%s/api/waiting" % B, self.tb())
        self.assertEqual(st, 200, w)
        self.assertIn(q, json.dumps(w, ensure_ascii=False), "Beta's question is not in Beta's Waiting")

    # ---------- step 5 ----------
    def test_s5_dispatcher(self):
        """one-console S5 — Beta's own dispatcher, and the wake after a restart"""
        tb = self.tb()
        st, view = self.h().json("PUT", "/p/%s/api/dispatch" % B, tb, {"mode": "on"})
        self.assertEqual(st, 200, view)
        self.assertEqual(view["mode"], "on")
        self.assertIn("dispatcher: on", ok(self.co(["dispatch"], B)).stdout)
        self.assertIn("dispatcher: off", ok(self.co(["dispatch"], A)).stdout)
        sb = self.status_file(B)
        t0 = time.time()
        self.assertTrue(wait(lambda: self.mtime(sb) > t0, 15), "Beta's dispatcher does not tick (%s)" % sb)
        with contextlib.suppress(OSError, ValueError):
            with open(self.status_file(A)) as f:
                self.assertNotEqual(json.load(f).get("mode"), "on", "Alpha's dispatcher went on")
        # restart the shared server in Alpha; nothing opens Beta's page
        self.srv.stop()
        self.servers.remove(self.srv)
        type(self).srv = self.serve(A, self.port, "p-restart")
        type(self).ta = self.srv.http.token("/app/")
        restarted = time.time()
        self.assertTrue(wait(lambda: self.mtime(sb) > restarted, WAKE_S),
                        "Beta's dispatcher did not wake within %d s of the restart" % WAKE_S)
        self.assertEqual(self.lock_holders(B), {self.srv.pid}, "Beta is not dispatched by the shared server")

    # ---------- step 6 ----------
    def test_s6_api(self):
        """one-console S6 — Gamma's error stays on Gamma"""
        for path, tok in (("/api/meta", self.ta), ("/p/%s/api/meta" % B, self.tb())):
            self.assertEqual(self.h().json("GET", path, tok)[0], 200, path)
        tg = self.h().token("/p/%s/app/" % G)
        self.assertTrue(tg, "Gamma's page did not load")
        self.assertNotIn(tg, (self.ta, self.tb()))
        st, err = self.h().json("GET", "/p/%s/api/meta" % G, tg)
        self.assertGreaterEqual(st, 400, err)
        self.assertIsInstance(err, dict, err)
        self.assertTrue(err.get("error") or err.get("message"), err)
        c = self.consoles("/p/%s" % G, tg)
        self.assertEqual({i["slug"] for i in c["items"]}, {A, B, G})
        self.assertEqual(c["current"], G)
        for path, tok in (("/api/meta", self.ta), ("/p/%s/api/meta" % B, self.tb())):
            self.assertEqual(self.h().json("GET", path, tok)[0], 200, "after Gamma's error: " + path)

    def test_s6_browser(self):
        """one-console S6 — Gamma's page: the error and links to the others"""
        self.assert_checks(self.main_phase(), "s6 ")

    # ---------- step 7 ----------
    def test_s7_old_links(self):
        """one-console S7 — old links stay Alpha's; the default company owns /"""
        h = self.h()
        self.assertEqual(h.token("/app/"), self.ta)
        for page in ("/company/progress.html", "/company/dashboard.html"):
            st, _, body = h.raw("GET", page)
            self.assertEqual(st, 200, page)
            text = body.decode("utf-8", "replace")
            self.assertIn(ALPHA, text, page)
            self.assertNotIn(BETA, text, page)
        st, hdr, _ = h.raw("GET", "/")
        self.assertEqual((st, hdr.get("Location")), (302, "/app/"))
        try:
            ok(self.co(["console", "default", B], A))
            self.assertIn(B, ok(self.co(["console", "list"], A)).stdout)
            st, hdr, _ = h.raw("GET", "/")
            self.assertEqual((st, hdr.get("Location")), (302, "/p/%s/app/" % B))
            c = self.consoles()
            self.assertEqual(c["default"], B)
            self.assertEqual(c["items"][0]["slug"], B, "the default company is not first in the switcher")
            self.assertEqual(h.token("/app/"), self.ta, "/app/ left the home company")
            self.assertNotEqual(self.co(["console", "default", "no-such-company"], A).returncode, 0)
        finally:
            ok(self.co(["console", "default", "none"], A))
        st, hdr, _ = h.raw("GET", "/")
        self.assertEqual((st, hdr.get("Location")), (302, "/app/"))

    # ---------- step 8 ----------
    def test_s8_open_and_run(self):
        """one-console S8 — open and run in Beta reuse the shared server"""
        on = {"COMPANY_PORT": str(self.port), "COMPANY_PROGRESS_OPEN": "0"}
        before = self.h().who()
        self.assertTrue(before)
        r = ok(self.co(["open", "--no-browser"], B, dict(on, COMPANY_PROGRESS="1")))
        self.assertIn("http://127.0.0.1:%d/p/%s/app/" % (self.port, B), r.stdout)
        who = self.h().who()
        self.assertIn(self.roots[B], [os.path.realpath(p["root"]) for p in who.get("products") or []], who)
        r = self.co(["run", "pm", "--task", "qa stub: say hello and stop"], B, dict(on, COMPANY_PROGRESS="1"))
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertNotIn("is used by", r.stderr)
        self.assertEqual(self.h().who()["pid"], before["pid"], "the shared server was replaced")
        self.assertFalse(os.path.exists(os.path.join(self.roots[B], "company", ".dispatch", "serve.json")),
                         "a second server was started for Beta")

    # ---------- step 9 ----------
    def test_s9_changeover(self):
        """one-console S9 — a second server for Beta: the notice, one dispatcher, and back"""
        tb = self.tb()
        self.h().json("GET", "/p/%s/api/meta" % B, tb)   # Beta live on the shared server (and dispatching, step 5)
        st, view = self.h().json("PUT", "/p/%s/api/dispatch" % B, tb, {"mode": "on"})
        self.assertEqual(st, 200, view)
        p2 = free_port()
        second = self.serve(B, p2, "p2")

        def elsewhere():
            st, meta = self.h().json("GET", "/p/%s/api/meta" % B, tb)
            return st == 200 and (meta.get("console") or {}).get("elsewhere")

        got = wait(elsewhere, ELSEWHERE_S, 1)
        self.assertTrue(got, "no elsewhere notice for Beta within %d s" % ELSEWHERE_S)
        self.assertEqual(int(got["port"]), p2, got)
        self.assertTrue(wait(lambda: self.lock_holders(B) == {second.pid}, 30, 1),
                        "Beta's dispatch lock: %r (second server %r, shared %r)"
                        % (self.lock_holders(B), second.pid, self.srv.pid))
        self.assertIn("dispatcher: on", ok(self.co(["dispatch"], B)).stdout)
        self.assert_checks(self.browser("elsewhere-on", url=str(got.get("url") or "")), "s9 ")
        second.stop()
        self.servers.remove(second)
        self.assertTrue(wait(lambda: not elsewhere(), BACK_S, 1), "the notice stayed after the second server stopped")
        self.assertTrue(wait(lambda: self.lock_holders(B) == {self.srv.pid}, 30, 1),
                        "the shared server did not take Beta's dispatcher back: %r" % self.lock_holders(B))
        self.assert_checks(self.browser("elsewhere-off"), "s9 ")


if __name__ == "__main__":
    unittest.main()
