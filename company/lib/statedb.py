"""The local read copy of the company's state: a SQLite index of the event log (events.py), rebuilt from it at will
(work folder 2026-11-18-company-state, PLAN.md "DB schema" and "Fold").

$COMPANY_STATE_DIR/products/<product>/state.db, WAL mode. Every event is folded in by apply(), which is
order-independent: each field is a last-writer-wins register keyed by (ts, id) ("rev"), so two machines that ingest
the same events in any order hold the same rows, and replay(events) == the live DB (doctor()). Fields that an
`item.created` / `waiting.opened` sets carry the rev "0|<ts>|<id>", below any later explicit change ("<ts>|<id>").
Heartbeats and sync status are local (never compared, never synced). Stdlib only.
"""
import json
import os
import sqlite3
import time

import events

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, ts TEXT NOT NULL,
  machine TEXT NOT NULL, actor TEXT NOT NULL, type TEXT NOT NULL, item TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_item ON events(item, ts);
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, offset INTEGER NOT NULL, bad INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, kind TEXT, kind_rev TEXT, title TEXT, title_rev TEXT,
  parent TEXT, parent_rev TEXT, path TEXT, path_rev TEXT, owner TEXT, owner_rev TEXT, from_role TEXT,
  from_role_rev TEXT, text TEXT, text_rev TEXT,
  rank REAL, rank_rev TEXT, status TEXT, status_since TEXT, note TEXT, status_rev TEXT,
  suggestion TEXT, suggestion_rev TEXT, created TEXT, updated TEXT, machine TEXT, imported INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS items_status ON items(status);
CREATE INDEX IF NOT EXISTS items_parent ON items(parent);
CREATE TABLE IF NOT EXISTS decisions (id TEXT PRIMARY KEY, about TEXT, to_role TEXT, from_role TEXT, dkind TEXT,
  question TEXT,
  href TEXT, open_rev TEXT, state TEXT, answer TEXT, by TEXT, closed TEXT, state_rev TEXT, opened TEXT, kept TEXT,
  machine TEXT, imported INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, role TEXT, provider TEXT, model_id TEXT, tier TEXT,
  family TEXT, label TEXT, work TEXT, task TEXT, item TEXT, workdir TEXT, pid INTEGER, lstart TEXT, host TEXT,
  machine TEXT, started TEXT, ended TEXT, exit INTEGER, minutes REAL, outage INTEGER, tokens TEXT, end_rev TEXT,
  lost TEXT, lost_reason TEXT, imported INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS runs_work ON runs(work);
CREATE TABLE IF NOT EXISTS links (src TEXT NOT NULL, dst TEXT NOT NULL, rel TEXT NOT NULL, PRIMARY KEY (src, dst, rel));
CREATE TABLE IF NOT EXISTS verdicts (item TEXT NOT NULL, file TEXT NOT NULL, verdict TEXT, family TEXT, ts TEXT,
  rev TEXT, PRIMARY KEY (item, file));
CREATE TABLE IF NOT EXISTS markers (machine TEXT PRIMARY KEY, name TEXT, ts TEXT, live_runs TEXT, head TEXT, rev TEXT);
CREATE TABLE IF NOT EXISTS local_files (path TEXT PRIMARY KEY, machine TEXT, size INTEGER, ts TEXT, rev TEXT);
CREATE TABLE IF NOT EXISTS heartbeats (run TEXT PRIMARY KEY, pid INTEGER, lstart TEXT, beat REAL, output REAL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""
# What doctor() compares (everything folded from events; not heartbeats, meta, files or seq).
FOLDED = {"items": "id", "decisions": "id", "runs": "id", "links": "src, dst, rel", "verdicts": "item, file",
          "markers": "machine", "local_files": "path"}


def connect(path):
    """Open (and create) the DB at `path`: WAL, a 10 s busy timeout, the schema. ":memory:" for a scratch DB."""
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    cx = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA busy_timeout = 10000")
    if path != ":memory:":
        # Switching a fresh DB to WAL can answer "database is locked" at once (no busy wait) while another process
        # opens it too (a console starting beside a run); try again for up to the busy timeout.
        for attempt in range(100):
            try:
                cx.execute("PRAGMA journal_mode = WAL")
                break
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) or attempt == 99:
                    raise
                time.sleep(0.1)
        cx.execute("PRAGMA synchronous = NORMAL")
    if cx.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        cx.executescript(SCHEMA)
        cx.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
    if _stale(cx):
        _reset(cx)
    return cx


_EXPECTED = None


def _expected():
    """{table: [column names]} of SCHEMA, worked out once from a scratch DB."""
    global _EXPECTED
    if _EXPECTED is None:
        m = sqlite3.connect(":memory:")
        m.executescript(SCHEMA)
        names = [r[0] for r in m.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                         "AND name NOT LIKE 'sqlite_%'")]
        _EXPECTED = {t: [r[1] for r in m.execute("PRAGMA table_info(%s)" % t)] for t in names}
        m.close()
    return _EXPECTED


def _stale(cx):
    """The tables of an existing DB whose columns differ from SCHEMA (a DB made by an older build of the same
    SCHEMA_VERSION). A missing table is not stale: SCHEMA creates it."""
    out = []
    for t, cols in _expected().items():
        have = [r[1] for r in cx.execute("PRAGMA table_info(%s)" % t)]
        if have and have != cols:
            out.append(t)
    return out


def _reset(cx):
    """Remake a stale DB in place. It is a read copy of the event log: the folded tables, the event copy and the file
    offsets are dropped together (the next ingest folds every event file again); heartbeats and meta stay unless
    their own shape changed. Under BEGIN IMMEDIATE, re-checked inside, so two processes reset it once."""
    cx.execute("BEGIN IMMEDIATE")
    try:
        stale = _stale(cx)
        if stale:
            for t in sorted(set(stale) | set(FOLDED) | {"events", "files"}):
                cx.execute("DROP TABLE IF EXISTS %s" % t)
        cx.execute("COMMIT")
    except BaseException:
        cx.execute("ROLLBACK")
        raise
    cx.executescript(SCHEMA)


def rev_of(ev, base=False):
    """The LWW rank of an event: "<ts>|<id>"; with base=True "0|<ts>|<id>" (what a create sets: any change wins)."""
    r = "%s|%s" % (ev["ts"], ev["id"])
    return "0|" + r if base else r


def _set(cx, table, key, col, val, rev):
    """Set `col` (and `<col>_rev`) of row `key` when `rev` is newer than the stored one."""
    cx.execute("UPDATE %s SET %s = ?, %s_rev = ? WHERE id = ? AND (%s_rev IS NULL OR %s_rev < ?)"
               % (table, col, col, col, col), (val, rev, key, rev))


def _first(cx, table, col, key, ev):
    """Make sure row `key` exists; keep in `col` the earliest event time and in `machine` that event's machine (ties:
    the smaller machine id), whatever order the events come in."""
    if cx.execute("INSERT OR IGNORE INTO %s (id, %s, machine) VALUES (?, ?, ?)" % (table, col),
                  (key, ev["ts"], ev["machine"])).rowcount:
        return
    cx.execute("UPDATE %s SET %s = ?, machine = ? WHERE id = ? AND (%s > ? OR (%s = ? AND machine > ?))"
               % (table, col, col, col), (ev["ts"], ev["machine"], key, ev["ts"], ev["ts"], ev["machine"]))


def _touch(cx, item, ev):
    _first(cx, "items", "created", item, ev)
    cx.execute("UPDATE items SET updated = max(coalesce(updated, ''), ?) WHERE id = ?", (ev["ts"], item))


def _status(cx, item, status, note, ev, rev):
    cx.execute("UPDATE items SET status = ?, status_since = ?, note = ?, status_rev = ? "
               "WHERE id = ? AND (status_rev IS NULL OR status_rev < ?)", (status, ev["ts"], note, rev, item, rev))


def apply(cx, ev):
    """Fold one event into the tables (the caller already inserted it into `events`). Unknown types are kept in
    `events` and not folded."""
    t, item, d = ev["type"], ev["item"], ev["data"]
    if t in ("item.created", "item.edited", "item.status", "item.suggested"):
        _touch(cx, item, ev)
        base = t == "item.created"
        rev = rev_of(ev, base)
        for col in ("kind", "title", "parent", "path", "owner", "text", "rank"):
            if col in d and (base or col not in ("kind",)):
                _set(cx, "items", item, col, d[col], rev)
        if "from" in d and t in ("item.created", "item.edited"):
            _set(cx, "items", item, "from_role", d["from"], rev)
        if base and d.get("imported"):
            cx.execute("UPDATE items SET imported = 1 WHERE id = ?", (item,))
        if "status" in d and t in ("item.created", "item.status"):
            _status(cx, item, d["status"], d.get("note"), ev, rev)
        if t == "item.suggested":
            _set(cx, "items", item, "suggestion", json.dumps({"status": d.get("status"), "reason": d.get("reason")},
                                                            sort_keys=True), rev)
    elif t == "item.linked":
        cx.execute("INSERT OR IGNORE INTO links (src, dst, rel) VALUES (?, ?, ?)", (item, d.get("to"), d.get("rel")))
    elif t == "waiting.opened":
        rev = rev_of(ev, True)
        _first(cx, "decisions", "opened", item, ev)
        cx.execute("UPDATE decisions SET about = ?, to_role = ?, from_role = ?, dkind = ?, question = ?, href = ?, "
                   "open_rev = ?, imported = ? WHERE id = ? AND (open_rev IS NULL OR open_rev < ?)",
                   (d.get("about"), d.get("to", "ceo"), d.get("from") or ev["actor"], d.get("kind", "other"),
                    d.get("question"), d.get("href"), rev, 1 if d.get("imported") else 0, item, rev))
        cx.execute("UPDATE decisions SET state = 'open', state_rev = ? WHERE id = ? "
                   "AND (state_rev IS NULL OR state_rev < ?)", (rev, item, rev))
    elif t in ("waiting.answered", "waiting.closed"):
        rev = rev_of(ev)
        _first(cx, "decisions", "opened", item, ev)
        state = "answered" if t == "waiting.answered" else (d.get("reason") or "closed")
        cx.execute("UPDATE decisions SET state = ?, answer = ?, by = ?, closed = ?, state_rev = ? "
                   "WHERE id = ? AND (state_rev IS NULL OR state_rev < ?)",
                   (state, d.get("text"), ev["actor"], ev["ts"], rev, item, rev))
    elif t == "waiting.kept":
        _first(cx, "decisions", "opened", item, ev)
        cx.execute("UPDATE decisions SET kept = max(coalesce(kept, ''), ?) WHERE id = ?", (ev["ts"], item))
    elif t == "run.started":
        seat = d.get("seat") or {}
        cx.execute("INSERT OR IGNORE INTO runs (id) VALUES (?)", (d.get("run"),))
        cx.execute("UPDATE runs SET role = ?, provider = ?, model_id = ?, tier = ?, family = ?, label = ?, work = ?, "
                   "task = ?, item = ?, workdir = ?, pid = ?, lstart = ?, host = ?, machine = ?, started = ?, "
                   "imported = ? WHERE id = ?",
                   (d.get("role"), seat.get("provider"), seat.get("model_id"), seat.get("tier"), seat.get("family"),
                    d.get("label"), d.get("work"), d.get("task"), item, d.get("workdir"), d.get("pid"),
                    d.get("lstart"), d.get("host"), ev["machine"], d.get("at") or ev["ts"],
                    1 if d.get("imported") else 0, d.get("run")))
    elif t == "run.finished":
        rev = rev_of(ev)
        cx.execute("INSERT OR IGNORE INTO runs (id) VALUES (?)", (d.get("run"),))
        cx.execute("UPDATE runs SET ended = ?, exit = ?, minutes = ?, outage = ?, tokens = ?, end_rev = ? "
                   "WHERE id = ? AND (end_rev IS NULL OR end_rev < ?)",
                   (d.get("at") or ev["ts"], d.get("exit"), d.get("minutes"), 1 if d.get("outage") else 0,
                    json.dumps(d["tokens"], sort_keys=True) if d.get("tokens") else None, rev, d.get("run"), rev))
    elif t == "run.lost":
        cx.execute("INSERT OR IGNORE INTO runs (id) VALUES (?)", (d.get("run"),))
        cx.execute("UPDATE runs SET lost = ?, lost_reason = ? WHERE id = ? AND (lost IS NULL OR lost > ?)",
                   (ev["ts"], d.get("reason"), d.get("run"), ev["ts"]))
    elif t == "review.verdict":
        rev = rev_of(ev)
        cx.execute("INSERT OR IGNORE INTO verdicts (item, file) VALUES (?, ?)", (item, d.get("file") or ""))
        cx.execute("UPDATE verdicts SET verdict = ?, family = ?, ts = ?, rev = ? WHERE item = ? AND file = ? "
                   "AND (rev IS NULL OR rev < ?)",
                   (d.get("verdict"), d.get("family"), ev["ts"], rev, item, d.get("file") or "", rev))
    elif t == "sync.marker":
        rev = rev_of(ev)
        cx.execute("INSERT OR IGNORE INTO markers (machine) VALUES (?)", (ev["machine"],))
        cx.execute("UPDATE markers SET name = ?, ts = ?, live_runs = ?, head = ?, rev = ? WHERE machine = ? "
                   "AND (rev IS NULL OR rev < ?)",
                   (d.get("name"), ev["ts"], json.dumps(sorted(d.get("live_runs") or [])), d.get("head"), rev,
                    ev["machine"], rev))
    elif t == "file.local":
        rev = rev_of(ev)
        cx.execute("INSERT OR IGNORE INTO local_files (path) VALUES (?)", (d.get("path"),))
        cx.execute("UPDATE local_files SET machine = ?, size = ?, ts = ?, rev = ? WHERE path = ? "
                   "AND (rev IS NULL OR rev < ?)", (ev["machine"], d.get("size"), ev["ts"], rev, d.get("path"), rev))


def insert(cx, ev):
    """Store and fold one event unless its id is already stored. Returns True when it was new. The caller holds a
    transaction."""
    cur = cx.execute("INSERT OR IGNORE INTO events (id, ts, machine, actor, type, item, data) VALUES (?,?,?,?,?,?,?)",
                     (ev["id"], ev["ts"], ev["machine"], ev["actor"], ev["type"], ev["item"],
                      json.dumps(ev["data"], ensure_ascii=False, sort_keys=True)))
    if cur.rowcount != 1:
        return False
    apply(cx, ev)
    return True


def ingest(cx, data_dir, only=None):
    """Read every event file (or only the relative paths in `only`) from its stored byte offset and fold the new
    events in, one transaction per file. Returns {"new": n, "bad": n}."""
    out = {"new": 0, "bad": 0}
    for rel in (only if only is not None else events.files(data_dir)):
        row = cx.execute("SELECT offset FROM files WHERE path = ?", (rel,)).fetchone()
        evs, bad, end = events.read_from(os.path.join(data_dir, rel), row["offset"] if row else 0)
        if row and end == row["offset"] and not evs:
            continue
        cx.execute("BEGIN IMMEDIATE")
        try:
            for ev in evs:
                out["new"] += insert(cx, ev)
            # max(): two ingesters never move an offset back; a file cut below where this one started was
            # replaced (read_from began again at 0), so its offset is set, not kept
            shrunk = 1 if row and end < row["offset"] else 0
            cx.execute("INSERT INTO files (path, offset, bad) VALUES (?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
                       "offset = CASE WHEN ? THEN excluded.offset ELSE max(offset, excluded.offset) END, "
                       "bad = bad + excluded.bad", (rel, end, len(bad), shrunk))
            cx.execute("COMMIT")
        except BaseException:
            cx.execute("ROLLBACK")
            raise
        out["bad"] += len(bad)
    return out


def replay(data_dir, sort=True):
    """A fresh in-memory DB built from every event file. sort=True folds all events in (ts, id) order (the
    reference order); False folds them file by file."""
    cx = connect(":memory:")
    if not sort:
        ingest(cx, data_dir)
        return cx
    allev = []
    for rel in events.files(data_dir):
        allev += events.read_from(os.path.join(data_dir, rel))[0]
    allev.sort(key=lambda e: (e["ts"], e["id"]))
    cx.execute("BEGIN")
    for ev in allev:
        insert(cx, ev)
    cx.execute("COMMIT")
    return cx


def dump(cx):
    """{table: [row tuples]} of every folded table, rows sorted (what doctor compares), plus the set of event ids."""
    out = {}
    for table, key in FOLDED.items():
        out[table] = [tuple(r) for r in cx.execute("SELECT * FROM %s ORDER BY %s" % (table, key))]
    out["event_ids"] = [r[0] for r in cx.execute("SELECT id FROM events ORDER BY id")]
    return out


def doctor(cx, data_dir):
    """Compare the live DB with a replay of every event file. Returns {"ok", "events", "diffs": [text], "bad"}: the
    DB is first brought up to date (ingest), so a difference is a real fold error or a DB edited by hand."""
    ingest(cx, data_dir)
    want = dump(replay(data_dir))
    have = dump(cx)
    diffs = []
    for table in list(FOLDED) + ["event_ids"]:
        a, b = set(have[table]), set(want[table])
        for r in sorted(a - b, key=repr)[:20]:
            diffs.append("%s: only in the DB: %r" % (table, r))
        for r in sorted(b - a, key=repr)[:20]:
            diffs.append("%s: only in the replay: %r" % (table, r))
    bad = cx.execute("SELECT coalesce(sum(bad), 0) FROM files").fetchone()[0]
    return {"ok": not diffs, "events": len(want["event_ids"]), "diffs": diffs, "bad": bad}


def meta_get(cx, key, default=None):
    r = cx.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def meta_set(cx, key, value):
    cx.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
               (key, json.dumps(value, sort_keys=True)))


def beat(cx, run, pid=None, lstart=None, output=None, now=None):
    """Record a heartbeat of a local run (time.time() floats). `output`: when it last printed something."""
    import time
    now = time.time() if now is None else now
    cx.execute("INSERT INTO heartbeats (run, pid, lstart, beat, output) VALUES (?, ?, ?, ?, ?) ON CONFLICT(run) DO "
               "UPDATE SET beat = excluded.beat, pid = coalesce(excluded.pid, pid), "
               "lstart = coalesce(excluded.lstart, lstart), output = coalesce(excluded.output, output)",
               (run, pid, lstart, now, output))
