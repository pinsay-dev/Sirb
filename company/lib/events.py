"""The company's event log: the only source of truth for state (`state: v2`; work folder
2026-11-18-company-state, PLAN.md "Events").

One JSON object per line in <data repo>/events/<machine id>/<yyyy-mm>.jsonl. Each machine appends only to its own
folder, so a git sync never conflicts on events. A line is appended with O_APPEND under an exclusive advisory lock
(flock) on the file, then fsynced; a reader takes only complete lines (ending in a newline). Events are immutable: a
correction is a new event. Stdlib only.

  {"id": "<ulid>", "ts": "<UTC ISO, ms>Z", "machine": "<machine id>", "actor": "<role|ceo|system>",
   "type": "<type>", "item": "<item id>", "data": {...}}
"""
import datetime
import json
import os
import re
import secrets
import socket
import threading
import time

import yaml

import compat
import env as _env

TYPES = ("item.created", "item.status", "item.edited", "item.linked", "item.suggested",
         "run.started", "run.finished", "run.lost", "review.verdict",
         "waiting.opened", "waiting.answered", "waiting.closed", "waiting.kept",
         "sync.marker", "file.local", "import.done", "dispatch.started", "dispatch.ended")
KINDS = ("idea", "feature", "task", "bug", "handoff", "decision")
STATUSES = ("idea", "backlog", "spec", "approved", "planned", "in_progress", "blocked", "waiting_ceo", "review", "qa",
            "done", "dropped")
DATA_MAX = 16 * 1024          # bytes of one event's JSON `data`
ITEM_RE = re.compile(r"^[a-z]-[A-Za-z0-9._-]{1,200}$")
MACHINE_RE = re.compile(r"^[0-9a-f]{12}$")
ACTOR_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
_B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32 (ULID)
_MONTH = re.compile(r"^\d{4}-\d{2}\.jsonl$")


class EventError(ValueError):
    pass


def state_dir():
    """Machine state of this kit (SIRB_STATE_DIR / COMPANY_STATE_DIR, default ~/.config/sirb or ~/.config/company)."""
    return _env.state_dir()


_last = [0, 0]                  # [ms, random part] of this process's last clock ULID (monotonic within a millisecond)
_last_lock = threading.Lock()


def ulid(ms=None):
    """A 26-character ULID: 48-bit milliseconds since the epoch + 80 random bits, Crockford base32 (sorts by time).
    Without `ms`, ULIDs made by one process are strictly increasing: a second one in the same millisecond is the
    previous one + 1 (so two events one command writes in a row fold in the order it wrote them)."""
    if ms is None:
        with _last_lock:
            ms = int(time.time() * 1000)
            if ms <= _last[0]:
                ms, rnd = _last[0], _last[1] + 1
            else:
                rnd = int.from_bytes(secrets.token_bytes(10), "big") >> 1
            _last[0], _last[1] = ms, rnd
    else:
        ms, rnd = int(ms), int.from_bytes(secrets.token_bytes(10), "big")
    n = (ms << 80) | rnd
    return "".join(_B32[(n >> (5 * i)) & 31] for i in reversed(range(26)))


def now_ts(dt=None):
    """UTC ISO timestamp with milliseconds and a Z: 2026-11-18T12:00:00.123Z (fixed width, sorts as text)."""
    dt = dt or datetime.datetime.now(datetime.timezone.utc)
    dt = dt.astimezone(datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (dt.microsecond // 1000)


def parse_ts(ts):
    """The datetime (UTC, aware) of an event timestamp."""
    return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=datetime.timezone.utc)


def machine(state=None):
    """This machine's {id, name}, made once in <state dir>/machine.yml (id: 12 random hex digits; name: hostname).
    Created exclusively, so two commands starting together agree on one id."""
    path = os.path.join(state or state_dir(), "machine.yml")
    for _ in range(2):
        try:
            with open(path) as f:
                m = yaml.safe_load(f) or {}
            if MACHINE_RE.match(str(m.get("id", ""))):
                return {"id": str(m["id"]), "name": str(m.get("name") or m["id"])}
        except FileNotFoundError:
            pass
        os.makedirs(os.path.dirname(path), exist_ok=True)
        m = {"id": secrets.token_hex(6), "name": socket.gethostname().split(".")[0] or "machine"}
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | compat.O_BINARY, 0o644)
        except FileExistsError:
            time.sleep(0.05)
            continue
        with os.fdopen(fd, "w") as f:
            yaml.safe_dump(m, f, sort_keys=True)
        return m
    raise EventError(f"cannot read or make {path}")


def make(type_, item, data=None, actor="system", machine_id=None, ts=None, id_=None):
    """A new event (dict), checked with validate()."""
    ev = {"id": id_ or ulid(), "ts": ts or now_ts(), "machine": machine_id or machine()["id"], "actor": actor,
          "type": type_, "item": item, "data": data or {}}
    validate(ev)
    return ev


def validate(ev):
    """Raise EventError unless `ev` has the event shape (any `type` matching x.y is accepted for forward
    compatibility; `make` only builds known ones)."""
    if not isinstance(ev, dict):
        raise EventError("an event is a JSON object")
    for k in ("id", "ts", "machine", "actor", "type", "item"):
        if not isinstance(ev.get(k), str) or not ev[k]:
            raise EventError(f"event field {k!r} must be a non-empty string")
    if len(ev["id"]) != 26 or any(c not in _B32 for c in ev["id"]):
        raise EventError(f"bad event id {ev['id']!r}")
    try:
        parse_ts(ev["ts"])
    except ValueError:
        raise EventError(f"bad event ts {ev['ts']!r}")
    if not MACHINE_RE.match(ev["machine"]):
        raise EventError(f"bad machine id {ev['machine']!r}")
    if not ACTOR_RE.match(ev["actor"]):
        raise EventError(f"bad actor {ev['actor']!r}")
    if not re.match(r"^[a-z]+\.[a-z_]+$", ev["type"]):
        raise EventError(f"bad event type {ev['type']!r}")
    if not ITEM_RE.match(ev["item"]):
        raise EventError(f"bad item id {ev['item']!r}")
    if not isinstance(ev.get("data"), dict):
        raise EventError("event field 'data' must be an object")
    if len(json.dumps(ev["data"], ensure_ascii=False).encode()) > DATA_MAX:
        raise EventError(f"event data over {DATA_MAX} bytes")
    return ev


def encode(ev):
    """The event's line (bytes, newline-terminated; keys sorted, compact)."""
    return (json.dumps(ev, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def file_for(data_dir, ev):
    """Where `ev` is appended: <data>/events/<machine>/<yyyy-mm of its ts>.jsonl."""
    return os.path.join(data_dir, "events", ev["machine"], ev["ts"][:7] + ".jsonl")


def append(data_dir, ev):
    """Append one event to its machine's month file: O_APPEND, under flock, fsynced. A torn last line left by a crashed
    writer is closed with a newline first (it then fails to parse and is skipped, never glued to this one). Returns
    the file's path."""
    validate(ev)
    path = file_for(data_dir, ev)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = encode(ev)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | compat.O_BINARY, 0o644)
    try:
        compat.lock(fd)
        size = os.fstat(fd).st_size
        if size:
            with open(path, "rb") as f:
                f.seek(size - 1)
                if f.read(1) != b"\n":
                    line = b"\n" + line
        view = memoryview(line)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
    finally:
        try:
            compat.unlock(fd)
        finally:
            os.close(fd)
    return path


def locked(path):
    """Context manager: hold the writers' lock on an event file (sync stages it under this lock)."""
    class _L:
        def __enter__(self):
            self.fd = os.open(path, os.O_RDONLY | compat.O_BINARY)
            compat.lock(self.fd)
            return self

        def __exit__(self, *exc):
            try:
                compat.unlock(self.fd)
            finally:
                os.close(self.fd)
    return _L()


def files(data_dir):
    """Every event file under <data>/events, as paths relative to `data_dir` ("events/<machine>/<yyyy-mm>.jsonl"),
    sorted."""
    out = []
    base = os.path.join(data_dir, "events")
    try:
        machines = sorted(os.listdir(base))
    except OSError:
        return out
    for m in machines:
        if not MACHINE_RE.match(m):
            continue
        try:
            names = sorted(os.listdir(os.path.join(base, m)))
        except OSError:
            continue
        out += ["events/%s/%s" % (m, n) for n in names if _MONTH.match(n)]
    return out


def read_from(path, offset=0):
    """Complete lines of `path` from byte `offset`: (events, bad, new offset). `bad`: [(byte offset, reason)] of
    lines that are not valid events (skipped). A last line without its newline is left for the next read. When
    the file is shorter than `offset` (it was replaced), it is read from 0."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size < offset:
                offset = 0
            f.seek(offset)
            buf = f.read()
    except FileNotFoundError:
        return [], [], 0
    end = buf.rfind(b"\n") + 1
    evs, bad, pos = [], [], offset
    for raw in buf[:end].split(b"\n")[:-1]:
        here = pos
        pos += len(raw) + 1
        if not raw.strip():
            continue
        try:
            evs.append(validate(json.loads(raw.decode("utf-8"))))
        except (ValueError, UnicodeDecodeError) as e:
            bad.append((here, str(e)[:120]))
    return evs, bad, offset + end
