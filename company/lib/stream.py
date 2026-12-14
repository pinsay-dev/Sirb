"""The console's live stream (`GET /api/stream`, Server-Sent Events) for a `state: v2` product (work folder
2026-11-18-company-state, PLAN.md decisions 13 and 16; SPEC §7, Acceptance 2).

One Broadcaster per server: a thread with its own DB connection polls `PRAGMA data_version` every 250 ms (it changes
whenever another connection — a `company` command, the watcher, the API — commits), reads the events stored since the
last one it sent (`seq`), and hands each open stream a `change`. Every 5 s, while a stream is open, it also sends
`live` (this machine's open runs judged now, watcher.run_states). The handler threads only wait on their queue and
write. At most MAX_STREAMS at once (the caller answers 503 beyond). Stdlib only.

Wire format (one message each):
    retry: 2000                                    (once, first)
    id: <seq>\\nevent: change\\ndata: {"seq", "ts", "type", "item", "machine", "actor"[, "from", "to"]}
    event: live\\ndata: {"now", "runs": [{"run", "state", "last_seen_s", "machine_name"}]}
    : ping                                         (every 15 s)
`from`/`to` ride on a hand-off's `item.created` (from, owner), `waiting.opened` (from or actor, to) and
`waiting.answered` (actor, to): the diagram pulses sender → receiver (decision 16).
"""
import json
import queue
import threading
import time

import events
import state
import statedb

POLL_S = 0.25
LIVE_S = 5.0
PING_S = 15.0
MAX_STREAMS = 16
QUEUE_MAX = 2000      # a stream this far behind is closed; the page reconnects with Last-Event-ID and catches up
RETRY_MS = 2000


def change_of(row):
    """The `change` payload of one `events` row (sqlite3.Row or dict with seq, id, ts, machine, actor, type, item,
    data as JSON text)."""
    d = row["data"]
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except ValueError:
            d = {}
    if not isinstance(d, dict):
        d = {}
    out = {"seq": row["seq"], "ts": row["ts"], "type": row["type"], "item": row["item"], "machine": row["machine"],
           "actor": row["actor"]}
    t = row["type"]
    if t == "item.created" and d.get("kind") == "handoff":
        out["from"], out["to"] = d.get("from") or row["actor"], d.get("owner")
    elif t == "waiting.opened":
        out["from"], out["to"] = d.get("from") or row["actor"], d.get("to") or "ceo"
    elif t == "waiting.answered":
        out["from"], out["to"] = row["actor"], d.get("to")
    return out


def message(event, data, id_=None):
    """One SSE message as bytes."""
    head = ("id: %d\n" % id_) if id_ is not None else ""
    return ("%sevent: %s\ndata: %s\n\n" % (head, event, json.dumps(data, ensure_ascii=False, sort_keys=True))
            ).encode("utf-8")


class Sub:
    def __init__(self, start):
        self.q = queue.Queue(QUEUE_MAX)
        self.start = start    # the last seq the broadcaster had sent when this stream joined
        self.dropped = False


class Broadcaster:
    """`start()` the thread; `subscribe(last_id)` → (Sub, backlog messages) or (None, None) when full;
    `unsubscribe(sub)`; `stop()`."""

    def __init__(self, product, poll_s=POLL_S, live_s=LIVE_S):
        self.p = product
        self.poll_s, self.live_s = poll_s, live_s
        self.subs = set()
        self.lock = threading.Lock()
        self.last = None
        self.live = None
        self._stop = threading.Event()
        self._thread = None
        self._cx = None

    # ---- the thread
    def _db(self):
        if self._cx is None:
            self._cx = statedb.connect(state.db_path(self.p.product))
        return self._cx

    def _max_seq(self, cx):
        return cx.execute("SELECT coalesce(max(seq), 0) FROM events").fetchone()[0]

    def start(self):
        cx = self._db()
        self.last = self._max_seq(cx)
        self._thread = threading.Thread(target=self._loop, name="company-stream", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        with self.lock:
            for s in self.subs:
                s.dropped = True
                try:
                    s.q.put_nowait(None)
                except queue.Full:
                    pass
            self.subs.clear()

    def _send(self, msgs, last=None):
        with self.lock:
            if last is not None:
                self.last = last
            for s in list(self.subs):
                try:
                    for m in msgs:
                        s.q.put_nowait(m)
                except queue.Full:   # a stalled reader: close it rather than grow without bound
                    s.dropped = True
                    self.subs.discard(s)

    def _changes(self, cx, after, upto=None):
        sql, args = "SELECT seq, ts, machine, actor, type, item, data FROM events WHERE seq > ?", [after]
        if upto is not None:
            sql += " AND seq <= ?"
            args.append(upto)
        return [change_of(r) for r in cx.execute(sql + " ORDER BY seq", args)]

    def _live(self):
        import watcher
        p = state.Product(self.p.product, self.p.cfg, data=self.p.data)
        p._cx = self._db()
        st = watcher.run_states(p)
        return {"now": events.now_ts(), "runs": [
            {"run": rid, "state": s["state"], "last_seen_s": s["last_seen_s"], "machine_name": s["machine_name"]}
            for rid, s in sorted(st.items())]}

    def tick(self):
        """One poll: new events → `change` to every stream. Returns how many were sent."""
        cx = self._db()
        dv = cx.execute("PRAGMA data_version").fetchone()[0]
        if dv == getattr(self, "_dv", None):
            return 0
        self._dv = dv
        rows = self._changes(cx, self.last)
        if rows:   # the new `last` and the sends under one lock: a stream joining now gets each change exactly once
            self._send([message("change", c, c["seq"]) for c in rows], last=rows[-1]["seq"])
        return len(rows)

    def _loop(self):
        next_live = 0.0
        while not self._stop.is_set():
            try:
                self.tick()
                if self.subs and time.time() >= next_live:
                    self.live = self._live()
                    self._send([message("live", self.live)])
                    next_live = time.time() + self.live_s
            except Exception as e:  # a locked or briefly missing DB: try again next poll
                import sys
                print("[company] stream: %s" % e, file=sys.stderr)
            self._stop.wait(self.poll_s)
        if self._cx is not None:
            self._cx.close()
            self._cx = None

    # ---- the handlers' side
    def subscribe(self, last_id=None):
        """Join the stream. `last_id`: the Last-Event-ID the page sent (a seq) → the events after it come first.
        Returns (Sub, [messages to send first]) or (None, None) when MAX_STREAMS are open."""
        with self.lock:
            if len(self.subs) >= MAX_STREAMS:
                return None, None
            sub = Sub(self.last)
            self.subs.add(sub)
        try:
            first = [("retry: %d\n\n" % RETRY_MS).encode()]
            if last_id is not None and last_id < sub.start:
                # at most QUEUE_MAX changes: the views re-read the API on any change, so older ones add nothing
                after = max(last_id, sub.start - QUEUE_MAX)
                cx = statedb.connect(state.db_path(self.p.product))
                try:
                    first += [message("change", c, c["seq"]) for c in self._changes(cx, after, sub.start)]
                finally:
                    cx.close()
            if self.live is not None:
                first.append(message("live", self.live))
            return sub, first
        except BaseException:
            self.unsubscribe(sub)   # never keep a slot for a stream that did not start
            raise

    def unsubscribe(self, sub):
        with self.lock:
            self.subs.discard(sub)

    def count(self):
        with self.lock:
            return len(self.subs)


def parse_last_id(value):
    try:
        n = int(str(value or "").strip())
    except ValueError:
        return None
    return n if n >= 0 else None


def serve_stream(handler, bc, last_id):
    """Write the stream to one request (an http.server handler, HTTP/1.0: the body ends when the connection closes)
    until the page goes away or the server stops."""
    sub, first = bc.subscribe(last_id)
    if sub is None:
        handler._json(503, {"error": {"code": "busy", "message": "too many open live streams (%d)" % MAX_STREAMS}})
        return
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers_raw()
        w = handler.wfile
        for m in first:
            w.write(m)
        w.flush()
        next_ping = time.time() + PING_S
        while True:
            try:
                m = sub.q.get(timeout=1.0)
            except queue.Empty:
                m = b""
            if m is None or sub.dropped:
                return
            if time.time() >= next_ping:
                m += b": ping\n\n"
                next_ping = time.time() + PING_S
                handler.server.last_request = time.time()   # an open page keeps the server up
            if m:
                w.write(m)
                w.flush()
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
        return
    finally:
        bc.unsubscribe(sub)
