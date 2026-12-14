"""The live stream (lib/stream.py, `GET /api/stream`): the token cookie (HttpOnly, SameSite=Strict, per port, only the
stream reads it), the change payload with from/to (decision 16), Last-Event-ID resume, the stream limit, `live`, 204
for a legacy product; and SPEC Acceptance 2: `company idea add` reaches an open console within 1 s."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.client
import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import events  # noqa: E402
import progress_serve  # noqa: E402
import state  # noqa: E402
import stream  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Reader:
    """Reads one SSE response on a thread; messages land in `q` as dicts {event, id, data, at}."""

    def __init__(self, port, headers):
        self.c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        self.c.request("GET", "/api/stream", headers=dict({"Host": "127.0.0.1:%d" % port}, **headers))
        self.r = self.c.getresponse()
        self.q = queue.Queue()
        if self.r.status == 200:
            threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        msg = {}
        try:
            for raw in iter(self.r.fp.readline, b""):
                line = raw.decode().rstrip("\n")
                if not line:
                    if msg:
                        msg["at"] = time.time()
                        self.q.put(msg)
                    msg = {}
                elif line.startswith(":"):
                    msg.setdefault("event", "comment")
                else:
                    k, _, v = line.partition(": ")
                    msg[k] = json.loads(v) if k == "data" else v
        except (OSError, ValueError):
            pass

    def next(self, event, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                m = self.q.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                break
            if m.get("event") == event:
                return m
        return None

    def close(self):
        self.c.close()


class Base(unittest.TestCase):
    V2 = True

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-stream-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="company-stream-data-"))
        self.name = "Stream " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {pm: {}, lead: {}, builder: {}, "
                    "qa: {}}\n%s" % (self.name, "state: v2\n" if self.V2 else ""))
        self.cfg = {"product": self.name, "roles": {"pm": {}, "lead": {}, "builder": {}, "qa": {}}}
        if self.V2:
            self.cfg["state"] = "v2"
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        self.p = state.Product(self.name, self.cfg)
        self.port = free_port()
        self.srv = progress_serve._Server(self.root, self.name, self.port)
        self.srv.stream = progress_serve.start_stream(self.root, self.cfg)
        if self.srv.stream is not None:
            self.srv.stream.poll_s = 0.05
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.readers = []

    def tearDown(self):
        for r in self.readers:
            r.close()
        if self.srv.stream is not None:
            self.srv.stream.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def cookie(self):
        return "%s=%s" % (self.srv.cookie, self.srv.token)

    def open(self, **headers):
        r = Reader(self.port, headers or {"Cookie": self.cookie()})
        self.readers.append(r)
        return r

    def get(self, path, headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request("GET", path, headers=dict({"Host": "127.0.0.1:%d" % self.port}, **headers))
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()


class AuthTest(Base):
    def test_index_sets_the_port_cookie_httponly_strict(self):
        st, h, body = self.get("/app/", {})
        self.assertEqual(st, 200)
        self.assertEqual(h["Set-Cookie"], "company_token_%d=%s; Path=/api/stream; HttpOnly; SameSite=Strict"
                         % (self.port, self.srv.token))
        self.assertIn(self.srv.token.encode(), body)
        st, h, _ = self.get("/app/app.js", {})
        self.assertNotIn("Set-Cookie", h)

    def test_stream_needs_the_cookie_or_the_header(self):
        self.assertEqual(self.get("/api/stream", {})[0], 403)
        self.assertEqual(self.get("/api/stream", {"Cookie": "%s=wrong" % self.srv.cookie})[0], 403)
        self.assertEqual(self.get("/api/stream", {"Cookie": "company_token_1=%s" % self.srv.token})[0], 403)
        self.assertEqual(self.get("/api/stream", {"X-Company-Token": "wrong"})[0], 403)
        self.assertEqual(self.get("/api/stream", {"Cookie": self.cookie(), "Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.get("/api/stream", {"Cookie": self.cookie(), "Host": "evil.example:%d" % self.port})[0],
                         403)
        self.assertEqual(self.get("/api/stream", {"Cookie": self.cookie(), "Origin": "http://evil.example"})[0], 403)
        r = self.open()
        self.assertEqual(r.r.status, 200)
        self.assertEqual(r.r.getheader("Content-Type"), "text/event-stream; charset=utf-8")
        r1 = self.open(**{"Cookie": self.cookie(), "Origin": "http://127.0.0.1:%d" % self.port})
        self.assertEqual(r1.r.status, 200)
        r2 = self.open(**{"X-Company-Token": self.srv.token, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r2.r.status, 200)

    def test_other_api_calls_ignore_the_cookie(self):
        self.assertEqual(self.get("/api/meta", {"Cookie": self.cookie()})[0], 403)
        self.assertEqual(self.get("/api/meta", {"X-Company-Token": self.srv.token})[0], 200)


class LegacyTest(Base):
    V2 = False

    def test_legacy_product_has_no_stream(self):
        self.assertIsNone(self.srv.stream)
        st, h, body = self.get("/api/stream", {"Cookie": self.cookie()})
        self.assertEqual((st, body), (204, b""))


class PayloadTest(unittest.TestCase):
    def row(self, type_, data, actor="lead"):
        return {"seq": 7, "ts": "2026-11-18T10:00:00.000Z", "machine": "a" * 12, "actor": actor, "type": type_,
                "item": "x-1", "data": json.dumps(data)}

    def test_from_and_to(self):
        base = {"seq": 7, "ts": "2026-11-18T10:00:00.000Z", "machine": "a" * 12, "item": "x-1"}
        c = stream.change_of(self.row("item.created", {"kind": "handoff", "owner": "qa", "from": "lead"}))
        self.assertEqual(c, dict(base, type="item.created", actor="lead", **{"from": "lead", "to": "qa"}))
        c = stream.change_of(self.row("item.created", {"kind": "idea"}, actor="ceo"))
        self.assertEqual(c, dict(base, type="item.created", actor="ceo"))
        c = stream.change_of(self.row("waiting.opened", {"question": "?"}, actor="builder"))
        self.assertEqual((c["from"], c["to"]), ("builder", "ceo"))
        c = stream.change_of(self.row("waiting.opened", {"to": "lead", "from": "builder"}, actor="system"))
        self.assertEqual((c["from"], c["to"]), ("builder", "lead"))
        c = stream.change_of(self.row("waiting.answered", {"text": "ok", "to": "builder"}, actor="lead"))
        self.assertEqual((c["from"], c["to"]), ("lead", "builder"))
        c = stream.change_of(self.row("item.status", {"status": "done"}))
        self.assertNotIn("from", c)

    def test_data_not_a_dict(self):
        row = {"seq": 1, "ts": "t", "type": "waiting.opened", "item": "d-1", "machine": "m", "actor": "lead",
               "data": None}
        self.assertEqual(stream.change_of(row)["to"], "ceo")

    def test_parse_last_id(self):
        self.assertEqual([stream.parse_last_id(v) for v in ("12", " 3 ", "", None, "x", "-1")],
                         [12, 3, None, None, None, None])


class StreamTest(Base):
    def test_ac2_idea_add_reaches_an_open_console_within_1_s(self):
        r = self.open()
        time.sleep(0.3)
        env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
        for k in ("COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_RUN"):
            env.pop(k, None)
        out = subprocess.run([sys.executable, COMPANY, "idea", "add", "Live ideas for the console"], cwd=self.root,
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        m = r.next("change", timeout=3)
        self.assertIsNotNone(m, "no change on the stream within 3 s")
        ev = self.p.cx.execute("SELECT * FROM events WHERE seq = ?", (m["data"]["seq"],)).fetchone()
        self.assertEqual((m["data"]["type"], m["data"]["actor"]), ("item.created", "ceo"))
        self.assertEqual(m["id"], str(ev["seq"]))
        took = m["at"] - events.parse_ts(ev["ts"]).timestamp()
        print("\nAC2: company idea add → open stream after %.3f s" % took, file=sys.stderr)
        self.assertLess(took, 1.0)

    def test_handoff_and_ask_carry_from_and_to(self):
        import state_cmds
        r = self.open()
        time.sleep(0.2)
        state_cmds.handoff(self.p, "qa", "Check the live console", "lead")
        m = r.next("change")
        self.assertEqual((m["data"]["from"], m["data"]["to"]), ("lead", "qa"))
        d = state_cmds.ask(self.p, "ceo", "Ship it?", "lead")
        m = r.next("change")
        self.assertEqual((m["data"]["type"], m["data"]["from"], m["data"]["to"]), ("waiting.opened", "lead", "ceo"))
        state_cmds.answer(self.p, d["id"], "yes", "ceo")
        m = r.next("change")
        self.assertEqual((m["data"]["type"], m["data"]["from"], m["data"]["to"]), ("waiting.answered", "ceo", "lead"))

    def test_last_event_id_resumes(self):
        ids = []
        for i in range(3):
            self.p.write("item.created", "i-resume%d" % i, {"kind": "idea", "title": "t%d" % i, "status": "idea"},
                         actor="ceo")
            ids.append(self.p.cx.execute("SELECT max(seq) FROM events").fetchone()[0])
        deadline = time.time() + 3
        while self.srv.stream.last != ids[-1] and time.time() < deadline:
            time.sleep(0.05)
        r = self.open(**{"Cookie": self.cookie(), "Last-Event-ID": str(ids[0])})
        got = [r.next("change", 2) for _ in range(2)]
        self.assertEqual([g["data"]["item"] for g in got], ["i-resume1", "i-resume2"])
        self.assertIsNone(r.next("change", 0.5))
        self.p.write("item.created", "i-resume3", {"kind": "idea", "title": "t3", "status": "idea"}, actor="ceo")
        self.assertEqual(r.next("change")["data"]["item"], "i-resume3")

    def _wait_last(self):
        want = self.p.cx.execute("SELECT max(seq) FROM events").fetchone()[0]
        deadline = time.time() + 3
        while self.srv.stream.last != want and time.time() < deadline:
            time.sleep(0.05)
        return want

    def test_resume_replays_at_most_queue_max(self):
        for i in range(4):
            self.p.write("item.created", "i-cap%d" % i, {"kind": "idea", "title": "t", "status": "idea"}, actor="ceo")
        self._wait_last()
        old = stream.QUEUE_MAX
        stream.QUEUE_MAX = 2
        try:
            r = self.open(**{"Cookie": self.cookie(), "Last-Event-ID": "0"})
            got = [r.next("change", 2) for _ in range(2)]
            self.assertEqual([g["data"]["item"] for g in got], ["i-cap2", "i-cap3"])
            self.assertIsNone(r.next("change", 0.5))
        finally:
            stream.QUEUE_MAX = old

    def test_failed_subscribe_frees_its_slot(self):
        self.p.write("item.created", "i-slot", {"kind": "idea", "title": "t", "status": "idea"}, actor="ceo")
        self._wait_last()
        bc = self.srv.stream

        def boom(*a, **k):
            raise RuntimeError("db gone")
        bc._changes, real = boom, bc._changes
        try:
            with self.assertRaises(RuntimeError):
                bc.subscribe(0)
        finally:
            bc._changes = real
        self.assertEqual(bc.count(), 0)

    def test_stream_limit(self):
        old = stream.MAX_STREAMS
        stream.MAX_STREAMS = 2
        try:
            self.open()
            self.open()
            st, _, body = self.get("/api/stream", {"Cookie": self.cookie()})
            self.assertEqual(st, 503)
            self.assertEqual(json.loads(body)["error"]["code"], "busy")
        finally:
            stream.MAX_STREAMS = old

    def test_live_lists_open_runs(self):
        self.srv.stream.live_s = 0.2
        rid = events.ulid()
        self.p.write("run.started", "r-" + rid.lower(), {
            "run": rid, "role": "builder", "label": "x", "work": None, "task": None, "workdir": self.root,
            "seat": {"provider": "claude", "model_id": "claude-haiku-5-5", "tier": "low", "family": "claude"},
            "pid": os.getpid(), "lstart": "", "host": "h"}, actor="builder")
        r = self.open()
        m = r.next("live", 3)
        self.assertIsNotNone(m)
        self.assertEqual([x["run"] for x in m["data"]["runs"]], [rid])
        self.assertEqual(m["data"]["runs"][0]["state"], "running")
        self.assertIsNone(m["data"]["runs"][0]["machine_name"])


if __name__ == "__main__":
    unittest.main()
