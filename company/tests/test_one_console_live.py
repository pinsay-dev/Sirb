"""Each company's background work in the one console (PLAN D5, D7): live on first open, elsewhere, errors kept to
itself, wake on restart, one machine loop, and clean stop."""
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
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import comeback  # noqa: E402
import compat  # noqa: E402
import progress_serve  # noqa: E402
import registry  # noqa: E402
import state  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def yml_block(dispatcher):
    if dispatcher is None:
        return ""
    lines = ["dispatcher:"]
    for k, v in dispatcher.items():
        lines.append("  %s: %s" % (k, json.dumps(v)))
    return "\n".join(lines) + "\n"


def make_v2_repo(product, roles, dispatcher=None):
    root = os.path.realpath(tempfile.mkdtemp(prefix="company-one-live-"))
    data = os.path.realpath(tempfile.mkdtemp(prefix="company-one-live-data-"))
    subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
    os.makedirs(os.path.join(root, "company"))
    for d in ("events", "work", "handoffs"):
        os.makedirs(os.path.join(data, d))
    for d in ("work", "handoffs"):
        compat.make_dir_link(os.path.join(data, d), os.path.join(root, "company", d))
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: %s\nstate: v2\n%s"
                % (product, roles, yml_block(dispatcher)))
    state.set_data_dir(product, data)
    return root, data


def start_server(root, product, go_live=True):
    port = free_port()
    srv = progress_serve._Server(root, product, port)
    if go_live:
        srv.go_live(progress_serve._load_cfg(root))
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    return srv, port, t


def stop_server(srv):
    srv._stop.set()
    srv.shutdown()
    for s in [srv.home] + list(srv.sites.values()):
        s.stop()
    srv.server_close()


def req(port, method, path, token=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {"Host": f"127.0.0.1:{port}"}
    if token:
        h["X-Company-Token"] = token
    if method != "GET":
        h["Origin"] = f"http://127.0.0.1:{port}"
        h["Content-Type"] = "application/json"
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    text = r.read()
    c.close()
    try:
        return r.status, json.loads(text), r
    except ValueError:
        return r.status, text, r


class OneConsoleLiveTest(unittest.TestCase):
    def setUp(self):
        self._dirs = []
        self._servers = []
        self._procs = []

    def tearDown(self):
        for srv in reversed(self._servers):
            stop_server(srv)
        for p in self._procs:
            p.terminate()
            p.wait(timeout=5)
        for d in self._dirs:
            shutil.rmtree(d, ignore_errors=True)

    def _repo(self, product, roles="{pm: {}, lead: {}}", dispatcher=None):
        root, data = make_v2_repo(product, roles, dispatcher)
        self._dirs.extend((root, data))
        slug = registry.remember(root)
        assert slug
        return root, data, slug

    def _srv(self, root, product, go_live=True):
        srv, port, _ = start_server(root, product, go_live=go_live)
        self._servers.append(srv)
        return srv, port

    def test_live_on_first_open_and_stream(self):
        a, _, _ = self._repo("Alpha Test")
        b, _, bslug = self._repo("Beta Test", "{pm: {}, lead: {}, builder: {tier: [low, mid]}, qa: {}}")
        srv, port = self._srv(a, "Alpha Test")

        self.assertNotIn(bslug, srv.sites)
        st, _, _ = req(port, "GET", f"/p/{bslug}/app/")
        self.assertEqual(st, 200)

        site = srv.sites[bslug]
        self.assertTrue(site.live)
        self.assertIsNotNone(site.watcher)
        self.assertIsNotNone(site.stream)
        self.assertIsNotNone(site.dispatcher)
        self.assertIsNot(site.dispatcher, srv.home.dispatcher)
        self.assertTrue(registry.find(bslug)["opened"])

        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", f"/p/{bslug}/api/stream", headers={
            "Host": f"127.0.0.1:{port}",
            "X-Company-Token": site.token,
        })
        r = c.getresponse()
        try:
            self.assertEqual(r.status, 200)
            self.assertIn("text/event-stream", r.getheader("Content-Type"))
            line = r.readline()
            self.assertTrue(line)
        finally:
            c.close()

    def test_elsewhere_then_takes_over(self):
        a, _, _ = self._repo("Alpha Else")
        b, _, bslug = self._repo("Beta Else")
        srv2, port2 = self._srv(b, "Beta Else")
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self._procs.append(sleeper)
        os.makedirs(os.path.join(b, "company", ".dispatch"), exist_ok=True)
        with open(os.path.join(b, "company", ".dispatch", "serve.json"), "w") as f:
            json.dump({"pid": sleeper.pid, "port": port2, "root": b}, f)

        srv, port = self._srv(a, "Alpha Else")
        st, _, _ = req(port, "GET", f"/p/{bslug}/app/")
        self.assertEqual(st, 200)
        site = srv.sites[bslug]
        self.assertIsNotNone(site.elsewhere)
        self.assertEqual(site.elsewhere["port"], port2)
        self.assertIsNotNone(site.stream)
        self.assertIsNone(site.dispatcher)

        st, body, _ = req(port, "GET", f"/p/{bslug}/api/meta", token=site.token)
        self.assertEqual(st, 200, body)
        self.assertEqual(body["console"]["elsewhere"]["port"], port2)

        stop_server(srv2)
        self._servers.remove(srv2)
        site.ensure_live(srv, now=time.time() + 61)
        self.assertIsNone(site.elsewhere)
        self.assertIsNotNone(site.dispatcher)
        self.assertTrue(site.live)

    def test_error_kept_to_itself(self):
        a, _, _ = self._repo("Alpha Err")
        b, _, bslug = self._repo("Beta Err")
        c, _, cslug = self._repo("Gamma Err")
        with open(os.path.join(c, "company", "company.yml"), "w") as f:
            f.write("product: Gamma Err\nroles: [unclosed\n")

        srv, port = self._srv(a, "Alpha Err")
        st, _, _ = req(port, "GET", f"/p/{cslug}/app/")
        self.assertEqual(st, 200)
        csite = srv.sites[cslug]
        self.assertTrue(csite.error)
        self.assertFalse(csite.live)

        self.assertEqual(req(port, "GET", "/api/meta", token=srv.token)[0], 200)
        req(port, "GET", f"/p/{bslug}/app/")
        self.assertEqual(req(port, "GET", f"/p/{bslug}/api/meta", token=srv.sites[bslug].token)[0], 200)

    def test_wake(self):
        a, _, _ = self._repo("Alpha Wake")
        b_on, _, b_on_slug = self._repo("Beta Wake On", dispatcher={"mode": "on"})
        b_off, _, b_off_slug = self._repo("Beta Wake Off", dispatcher={"mode": "off"})
        b_unopened, _, b_unopened_slug = self._repo("Beta Wake Unopened", dispatcher={"mode": "on"})

        registry.mark_opened(b_on_slug)
        registry.mark_opened(b_off_slug)

        srv, _ = self._srv(a, "Alpha Wake")
        srv.wake()
        self.assertIn(b_on_slug, srv.sites)
        self.assertTrue(srv.sites[b_on_slug].live)
        self.assertNotIn(b_off_slug, srv.sites)
        self.assertNotIn(b_unopened_slug, srv.sites)

    def test_machine_loop(self):
        a, _, _ = self._repo("Alpha Loop")
        b, _, bslug = self._repo("Beta Loop")
        srv, port = self._srv(a, "Alpha Loop")
        calls = []

        def fake_tick(_cli, root):
            calls.append(root)
            if root == b:
                raise RuntimeError("boom")

        with mock.patch.object(comeback, "tick", side_effect=fake_tick):
            t = threading.Thread(target=progress_serve._machine_loop, args=(srv, 0.05), daemon=True)
            t.start()
            time.sleep(0.15)
            self.assertIn(a, calls)
            self.assertNotIn(b, calls)

            req(port, "GET", f"/p/{bslug}/app/")
            before_b = len([r for r in calls if r == a])
            time.sleep(0.2)
            self.assertIn(b, calls)
            self.assertGreater(len([r for r in calls if r == a]), before_b)

            srv._stop.set()  # the server stops: the loop ends (REVIEW 2)
            t.join(2)
            self.assertFalse(t.is_alive())
            n = len(calls)
            time.sleep(0.15)
            self.assertEqual(len(calls), n)

    def test_stop_stops_all_sites(self):
        a, _, _ = self._repo("Alpha Stop")
        b, _, bslug = self._repo("Beta Stop")
        srv, port = self._srv(a, "Alpha Stop")
        req(port, "GET", f"/p/{bslug}/app/")
        disp_b = srv.sites[bslug].dispatcher
        self.assertTrue(disp_b._thread.is_alive())

        for s in [srv.home] + list(srv.sites.values()):
            s.stop()
        self.assertFalse(disp_b._thread.is_alive())

    def test_wrong_token_never_starts_a_company(self):
        """REVIEW 3: a request without that company's token gets 403 and starts nothing, records nothing."""
        a, _, _ = self._repo("Alpha Tok")
        b, _, bslug = self._repo("Beta Tok")
        srv, port = self._srv(a, "Alpha Tok")
        for method, path in (("GET", f"/p/{bslug}/api/meta"), ("GET", f"/p/{bslug}/api/stream"),
                             ("PUT", f"/p/{bslug}/api/settings"), ("POST", f"/p/{bslug}/api/hire")):
            st, _, _ = req(port, method, path, token=srv.token, body={} if method != "GET" else None)
            self.assertEqual(st, 403, (method, path))
        st, _, _ = req(port, "GET", f"/p/{bslug}/nothing-here")
        self.assertEqual(st, 404)
        site = srv.sites[bslug]
        # T08 S4: the right token, but from another origin, or without a JSON content type: refused too
        for headers in ({"Origin": "http://evil.example", "Content-Type": "application/json"},
                        {"Origin": f"http://127.0.0.1:{port}"}):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("POST", f"/p/{bslug}/api/hire", body=b"{}",
                      headers=dict(headers, **{"Host": f"127.0.0.1:{port}", "X-Company-Token": site.token}))
            r = c.getresponse()
            r.read()
            c.close()
            self.assertIn(r.status, (403, 415), headers)
        # T08 S1: a cross-site <img> of the console, a 404 under app/ and a font: served, start nothing
        for path, headers in ((f"/p/{bslug}/app/", {"Sec-Fetch-Site": "cross-site"}),
                              (f"/p/{bslug}/app/index.html", {"Sec-Fetch-Site": "same-site"}),
                              (f"/p/{bslug}/app/no-such-file.png", {}),
                              (f"/p/{bslug}/app/fonts.css", {})):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", path, headers=dict(headers, Host=f"127.0.0.1:{port}"))
            c.getresponse().read()
            c.close()
        self.assertFalse(site.live)
        self.assertIsNone(site.watcher)
        self.assertIsNone(site.stream)
        self.assertIsNone(site.dispatcher)
        self.assertFalse(registry.find(bslug).get("opened"))
        self.assertEqual(req(port, "GET", f"/p/{bslug}/api/meta", token=site.token)[0], 200)  # the right one does
        self.assertTrue(site.live)
        self.assertTrue(registry.find(bslug)["opened"])

    def test_unknown_company_is_404_json(self):
        a, _, _ = self._repo("Alpha Unknown")
        srv, port = self._srv(a, "Alpha Unknown")
        st, body, _ = req(port, "GET", "/p/no-such-company/api/meta", token=srv.token)
        self.assertEqual(st, 404)
        self.assertEqual(body["error"]["code"], "not_found")
        with mock.patch.object(registry, "find", side_effect=RuntimeError("broken list")):
            st, body, _ = req(port, "GET", "/p/whatever/app/")
        self.assertEqual(st, 404)
        self.assertEqual(body["error"]["code"], "not_found")

    def test_consoles_survive_bad_product_files(self):
        """REVIEW 5: a corrupt products/bad.yml and a list-valued one leave the healthy companies listed."""
        a, _, aslug = self._repo("Alpha Bad")
        b, _, bslug = self._repo("Beta Bad")
        d = state.products_dir()
        self.addCleanup(lambda: [os.remove(os.path.join(d, n)) for n in ("bad.yml", "listy.yml")
                                 if os.path.exists(os.path.join(d, n))])
        with open(os.path.join(d, "bad.yml"), "w") as f:
            f.write("root: [unclosed\n")
        with open(os.path.join(d, "listy.yml"), "w") as f:
            f.write("- 1\n- 2\n")
        srv, port = self._srv(a, "Alpha Bad")
        st, body, _ = req(port, "GET", "/api/consoles", token=srv.token)
        self.assertEqual(st, 200, body)
        slugs = [i["slug"] for i in body["items"]]
        self.assertIn(aslug, slugs)
        self.assertIn(bslug, slugs)
        self.assertNotIn("bad", slugs)
        self.assertNotIn("listy", slugs)
        with mock.patch.object(registry, "listed", side_effect=RuntimeError("broken list")):
            st, body, _ = req(port, "GET", "/api/consoles", token=srv.token)
        self.assertEqual(st, 500)
        self.assertEqual(body["error"]["code"], "consoles_failed")

    def test_concurrent_ensure_live_never_204(self):
        """REVIEW 1: while one request makes a company live, another waits for it instead of finding no stream."""
        a, _, _ = self._repo("Alpha Race")
        b, _, bslug = self._repo("Beta Race")
        srv, port = self._srv(a, "Alpha Race")
        site = srv.site(bslug)
        real = progress_serve._elsewhere

        def slow(*args, **kw):
            time.sleep(0.3)
            return real(*args, **kw)
        seen = []
        with mock.patch.object(progress_serve, "_elsewhere", side_effect=slow):
            def one():
                site.ensure_live(srv)
                seen.append(site.stream is not None and site.live)
            ts = [threading.Thread(target=one) for _ in range(6)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(10)
        self.assertEqual(seen, [True] * 6)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", f"/p/{bslug}/api/stream", headers={"Host": f"127.0.0.1:{port}", "X-Company-Token": site.token})
        r = c.getresponse()
        try:
            self.assertEqual(r.status, 200)
        finally:
            c.close()

    def test_live_site_handed_over_and_back(self):
        """REVIEW A: a live /p/ company that another console starts serving stops its watcher, syncer and dispatcher
        here (the stream stays), and goes live again when that console stops."""
        a, _, _ = self._repo("Alpha Hand")
        b, _, bslug = self._repo("Beta Hand")
        srv, port = self._srv(a, "Alpha Hand")
        st, _, _ = req(port, "GET", f"/p/{bslug}/app/")
        self.assertEqual(st, 200)
        site = srv.sites[bslug]
        self.assertTrue(site.live)
        watcher, disp, bc = site.watcher, site.dispatcher, site.stream
        self.assertTrue(disp._thread.is_alive())

        srv2, port2 = self._srv(b, "Beta Hand")  # `company serve --port Q` in B
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self._procs.append(sleeper)
        os.makedirs(os.path.join(b, "company", ".dispatch"), exist_ok=True)
        with open(os.path.join(b, "company", ".dispatch", "serve.json"), "w") as f:
            json.dump({"pid": sleeper.pid, "port": port2, "root": b}, f)

        site.ensure_live(srv)  # within LIVE_RECHECK_S: nothing is asked yet
        self.assertTrue(site.live)
        srv.wake()  # the machine loop's round, after the recheck time
        site.checked -= progress_serve.LIVE_RECHECK_S + 1
        srv.wake()
        self.assertFalse(site.live)
        self.assertEqual(site.elsewhere["port"], port2)
        self.assertIsNone(site.watcher)
        self.assertIsNone(site.syncer)
        self.assertIsNone(site.dispatcher)
        self.assertFalse(disp._thread.is_alive())
        self.assertIs(site.stream, bc)
        st, body, _ = req(port, "GET", f"/p/{bslug}/api/meta", token=site.token)
        self.assertEqual(body["console"]["elsewhere"]["port"], port2)

        stop_server(srv2)
        self._servers.remove(srv2)
        site.ensure_live(srv, now=time.time() + progress_serve.LIVE_RECHECK_S + 1)
        self.assertTrue(site.live)
        self.assertIsNone(site.elsewhere)
        self.assertIsNotNone(site.watcher)
        self.assertIsNot(site.watcher, watcher)
        self.assertTrue(site.dispatcher._thread.is_alive())
        self.assertIs(site.stream, bc)

    def test_slow_stop_does_not_block_requests(self):
        """T08 W1: a handover whose syncer takes 3 s to stop never holds a request to that company."""
        a, _, _ = self._repo("Alpha Slow")
        b, _, bslug = self._repo("Beta Slow")
        srv, port = self._srv(a, "Alpha Slow")
        req(port, "GET", f"/p/{bslug}/app/")
        site = srv.sites[bslug]
        self.assertTrue(site.live)

        class SlowStop:
            stopped = threading.Event()

            def stop(self):
                time.sleep(3)
                self.stopped.set()
        slow = SlowStop()
        site.syncer = slow
        other = {"port": 1, "pid": 1, "url": "http://127.0.0.1:1/app/"}
        site.checked -= progress_serve.LIVE_RECHECK_S + 1
        with mock.patch.object(progress_serve, "_elsewhere", return_value=other):
            t = threading.Thread(target=site.ensure_live, args=(srv,), daemon=True)
            t.start()
            deadline = time.time() + 5
            while site.live and time.time() < deadline:
                time.sleep(0.01)
            self.assertFalse(site.live)
            self.assertEqual(site.elsewhere, other)
            self.assertIsNone(site.syncer)
            t0 = time.time()
            st, _, _ = req(port, "GET", f"/p/{bslug}/app/fonts.css")
            took = time.time() - t0
            self.assertEqual(st, 200)
            self.assertLess(took, 0.5)
            self.assertFalse(slow.stopped.is_set())  # still stopping, outside the lock
            t.join(10)
        self.assertTrue(slow.stopped.is_set())

    def test_inconclusive_probe_keeps_elsewhere(self):
        """T08 W2: a slow answer ({}) from the console that serves the company keeps it there; nothing answering
        (None) hands it back."""
        root = os.path.realpath(tempfile.mkdtemp(prefix="company-one-live-probe-"))
        self._dirs.append(root)
        os.makedirs(os.path.join(root, "company", ".dispatch"))
        with open(os.path.join(root, "company", ".dispatch", "serve.json"), "w") as f:
            json.dump({"pid": os.getpid() + 1, "port": 40001, "root": root}, f)
        keep = {"port": 40001, "pid": 7, "url": progress_serve.app_url(40001)}
        with mock.patch.object(progress_serve, "probe", return_value={}):
            self.assertIs(progress_serve._elsewhere(root, 40002, keep=keep), keep)
            self.assertIsNone(progress_serve._elsewhere(root, 40002))
            self.assertIsNone(progress_serve._elsewhere(root, 40002, keep=dict(keep, port=40009)))
        with mock.patch.object(progress_serve, "probe", return_value=None):
            self.assertIsNone(progress_serve._elsewhere(root, 40002, keep=keep))


class SetupModeTest(unittest.TestCase):
    def test_setup_home_has_no_slug_and_shadows_nothing(self):
        """REVIEW 4: `company serve` in a folder with no company yet (named like a listed company) gives the home
        no name and no slug; /p/<that slug>/ stays the listed company."""
        root, data = make_v2_repo("Shadow Test", "{pm: {}}")
        parent = os.path.realpath(tempfile.mkdtemp(prefix="company-setup-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, data, True)
        self.addCleanup(shutil.rmtree, parent, True)
        slug = registry.remember(root)
        empty = os.path.join(parent, slug)
        os.makedirs(empty)
        port = free_port()
        made = []

        class Spy(progress_serve._Server):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                made.append(self)
        with mock.patch.object(progress_serve, "_Server", Spy):
            t = threading.Thread(target=progress_serve.serve, args=(empty, None, port),
                                 kwargs={"idle": 1.0, "cfg": {}}, daemon=True)
            t.start()
            deadline = time.time() + 10
            while time.time() < deadline and progress_serve.probe(port, 0.3) is None:
                time.sleep(0.05)
            srv = made[0]
            self.assertIsNone(srv.home.product)
            self.assertIsNone(srv.home.slug)
            self.assertNotIn(slug, [x["slug"] for x in progress_serve.probe(port)["products"] if x["root"] == empty])
            site = srv.site(slug)
            self.assertIsNot(site, srv.home)
            self.assertEqual(site.root, root)
            st, body, _ = req(port, "GET", f"/p/{slug}/api/meta", token=site.token)
            self.assertEqual(st, 200, body)
            t.join(15)  # the idle stop ends serve(), its machine loop and every company's threads
        self.assertFalse(t.is_alive())
        self.assertTrue(srv._stop.is_set())


if __name__ == "__main__":
    unittest.main()
