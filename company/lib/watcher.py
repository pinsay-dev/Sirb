"""The watcher: keeps a `state: v2` product's recorded state honest (work folder 2026-11-18-company-state,
PLAN.md decisions 8 and 10; SPEC §5 and §10). A thread inside `company serve` (progress_serve), every 2 s:

  1. ingest new event lines (other machines' after a pull, lines a crashed command left) and, when the log grew,
     regenerate the views (a write the 1 s debounce skipped is caught up here);
  2. judge this machine's open runs: a run whose process is gone gets `run.lost` (actor system, auto) — so a run
     killed with `kill -9` shows stopped within one tick, never "running" for its last heartbeat's 15 s;
  3. every 10 minutes the self-check: a task branch merged into main → `item.suggested done`; the worktree of an
     in-progress item gone → `item.suggested blocked`; a hand-off file with no item → `item.created` (imported).
     Each suggestion once per item and reason (meta `selfcheck`); the lead or the CEO confirms, nothing moves itself.

run_states() is also what the API uses to show a run (decision 8), computed at read time, so it is honest even when
no watcher runs. Stdlib + PyYAML + git.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

import compat
import events
import state
import statedb

TICK_S = 2.0
STALL_S = 15.0           # a local run with no heartbeat for this long is stalled (process alive) or stopped
NOPID_S = 12 * 3600.0    # a local run with no process id and no heartbeat (an imported run) this old is stopped
MARKER_FRESH_S = 180.0   # another machine's run counts as running while its last sync.marker is younger than this
SELFCHECK_S = 600.0
HANDOFF_SETTLE_S = 60.0  # a hand-off file younger than this may still get its item from `company handoff`
ACTIVE = ("in_progress", "review", "qa")
_HSTATUS = {"queued": "backlog", "in progress": "in_progress", "in_progress": "in_progress", "done": "done"}


def _age(ts, now):
    try:
        return max(0.0, now - events.parse_ts(ts).timestamp())
    except (TypeError, ValueError):
        return None


def pid_alive(pid):
    """True when a process with this pid exists on this machine (also when it belongs to another user)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if compat.IS_WIN:
        return compat.pid_alive(pid)  # os.kill(pid, 0) would stop the process on Windows
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def same_process(pid, lstart):
    """The pid is alive and, when the run recorded its start time, is still that process (not a reused pid)."""
    if not pid_alive(pid):
        return False
    if not lstart:
        return True
    import runs
    now = runs._lstart(pid)
    return not now or now == lstart


def run_states(p, now=None):
    """Every open run (started, no run.finished, no run.lost), judged now. Returns {run id: {"state", "last_seen_s",
    "machine", "machine_name"}}; state: running | stalled | stopped | unknown for this machine's runs (machine_name
    None), remote | unknown for other machines' (machine_name = that machine's name), never plain running for them."""
    now = time.time() if now is None else now
    cx = p.cx
    me = p.machine["id"]
    markers = {r["machine"]: r for r in cx.execute("SELECT * FROM markers")}
    out = {}
    rows = cx.execute("SELECT r.id, r.machine, r.pid, r.lstart, r.started, h.beat, h.pid AS hpid, "
                      "h.lstart AS hlstart FROM runs r LEFT JOIN heartbeats h ON h.run = r.id "
                      "WHERE r.ended IS NULL AND r.lost IS NULL AND r.started IS NOT NULL").fetchall()
    for r in rows:
        if r["machine"] == me:
            pid, lstart = r["hpid"] or r["pid"], r["hlstart"] or r["lstart"]
            seen = (now - r["beat"]) if r["beat"] is not None else _age(r["started"], now)
            if pid and not pid_alive(pid):
                st = "stopped"
            elif seen is not None and seen <= STALL_S:
                st = "running"
            elif not pid:
                st = "stopped" if seen is not None and seen > NOPID_S else "unknown"
            elif same_process(pid, lstart):
                st = "stalled"
            else:
                st = "stopped"
            name = None
        else:
            m = markers.get(r["machine"])
            name = (m["name"] if m is not None and m["name"] else r["machine"])
            seen = _age(m["ts"], now) if m is not None else None
            live = json.loads(m["live_runs"] or "[]") if m is not None else []
            st = "remote" if seen is not None and seen < MARKER_FRESH_S and r["id"] in live else "unknown"
        out[r["id"]] = {"state": st, "last_seen_s": None if seen is None else int(seen), "machine": r["machine"],
                        "machine_name": name}
    return out


def judge(p, now=None):
    """Write `run.lost` for every run of this machine whose process is gone. Returns the run ids."""
    lost = []
    for rid, s in sorted(run_states(p, now).items()):
        if s["state"] != "stopped" or s["machine_name"] is not None:
            continue
        r = p.cx.execute("SELECT r.item, r.pid, h.pid AS hpid FROM runs r LEFT JOIN heartbeats h ON h.run = r.id "
                         "WHERE r.id = ?", (rid,)).fetchone()
        item = r["item"] if r is not None and r["item"] else "r-" + rid.lower()
        why = "process gone" if r is None or r["pid"] or r["hpid"] else "no process recorded, started over 12 h ago"
        p.write("run.lost", item, {"run": rid, "reason": why, "auto": True}, actor="system")
        lost.append(rid)
    return lost


# ---------- the self-check ----------
def _git(cwd, *args):
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return subprocess.CompletedProcess(args, 1, "", "")


def _main_branch(root):
    for b in ("main", "master"):
        if _git(root, "rev-parse", "--verify", "-q", "refs/heads/" + b).returncode == 0:
            return b
    return None


def _branch(workdir):
    r = _git(workdir, "rev-parse", "--abbrev-ref", "HEAD")
    b = r.stdout.strip() if r.returncode == 0 else ""
    return b if b and b != "HEAD" else None


def merged(root, branch, main):
    """True when `branch` was merged into `main` with a merge commit: its tip is in main's history but not on main's
    first-parent line (a branch just made from main, with no commits of its own, is not "merged"; a fast-forward
    merge is not detected)."""
    tip = _git(root, "rev-parse", "--verify", "-q", "refs/heads/" + branch).stdout.strip()
    if not tip or _git(root, "merge-base", "--is-ancestor", tip, main).returncode != 0:
        return False
    line = _git(root, "rev-list", "--first-parent", main).stdout.split()
    return tip not in line


def _work_of(item_id, kind):
    if kind == "feature":
        return item_id[2:], None
    m = re.match(r"^t-(.+)-([A-Za-z0-9]+)$", item_id)
    return (m.group(1), m.group(2)) if m else (None, None)


def _handoff_items(p, now):
    """item.created (imported) for each hand-off file in <data>/handoffs with no item yet (older than
    HANDOFF_SETTLE_S, so a `company handoff` writing its file right now records it first)."""
    import state_cmds
    made = []
    hdir = os.path.join(p.data, "handoffs")
    try:
        names = sorted(os.listdir(hdir))
    except OSError:
        return made
    for name in names:
        full = os.path.join(hdir, name)
        if not name.endswith(".md") or name.startswith(".") or not os.path.isfile(full):
            continue
        try:
            if now - os.path.getmtime(full) < HANDOFF_SETTLE_S:
                continue
            with open(full, encoding="utf-8", errors="replace") as f:
                text = f.read(8192)
        except OSError:
            continue
        hid = "h-" + state_cmds._slug(name[:-3], 180)
        it = state_cmds.get(p, hid)
        if it and it.get("kind"):
            continue
        head = re.search(r"^#\s+(?:Hand-?off:\s*)?(.+)$", text, re.M | re.I)
        st = re.search(r"^Status:\s*([A-Za-z_ ]+?)\s*$", text, re.M)
        to = re.search(r"\bTo:\s*([a-z][a-z0-9-]*)", text)
        frm = re.search(r"\bFrom:\s*([a-z][a-z0-9-]*)", text)
        data = {"kind": "handoff", "title": state_cmds.first_line(head.group(1) if head else name[:-3]),
                "status": _HSTATUS.get(st.group(1).strip().lower(), "backlog") if st else "backlog",
                "path": "handoffs/" + name, "imported": True}
        if to:
            data["owner"] = to.group(1)
        if frm:
            data["from"] = frm.group(1)
        p.write("item.created", hid, data, actor="system")
        made.append((hid, "created", "hand-off file with no item"))
    return made


def selfcheck(p, root, now=None):
    """Compare the state with reality (decision 8). Returns [(item, status, reason)] of what it recorded."""
    now = time.time() if now is None else now
    cx = p.cx
    done = set(statedb.meta_get(cx, "selfcheck", []))
    made = []

    def suggest(item, status, reason):
        key = "%s|%s|%s" % (item, status, reason)
        if key in done:
            return
        p.write("item.suggested", item, {"status": status, "reason": reason, "auto": True}, actor="system")
        done.add(key)
        made.append((item, status, reason))

    main = _main_branch(root)
    rootreal = os.path.realpath(root)
    items = cx.execute("SELECT id, kind, status FROM items WHERE kind IN ('feature', 'task') AND status IN (%s) "
                       "ORDER BY id" % ",".join("?" * len(ACTIVE)), ACTIVE).fetchall()
    for it in items:
        work, task = _work_of(it["id"], it["kind"])
        if not work:
            continue
        q = "SELECT workdir, max(started) AS s FROM runs WHERE work = ? AND machine = ? AND workdir IS NOT NULL"
        args = [work, p.machine["id"]]
        if task:
            q += " AND task = ?"
            args.append(task)
        wds = [r["workdir"] for r in cx.execute(q + " GROUP BY workdir ORDER BY s", args)]
        if not wds:
            continue
        if it["status"] == "in_progress" and not os.path.isdir(wds[-1]):
            suggest(it["id"], "blocked", "worktree gone: %s" % wds[-1])
            continue
    # an open feature's stage follows the facts (lib/facts.py): merged branch, QA PASS, finish run done, …
    import facts
    try:
        for iid, _cur, st, why in facts.check(p, root):
            key = "fact|%s|%s|%s" % (iid, st, why)
            if key in done:
                continue
            p.write("item.status", iid, {"status": st, "note": "fact: " + why, "auto": True}, actor="system")
            done.add(key)
            made.append((iid, st, "fact: " + why))
    except Exception as e:  # a fact that cannot be read never stops the self-check
        sys.stderr.write("company watcher: facts: %s\n" % e)
    made += _handoff_items(p, now)
    statedb.meta_set(cx, "selfcheck", sorted(done))
    return made


# ---------- the thread ----------
class Watcher:
    """The watcher of one product (`root`: its main checkout, `cfg`: its company.yml). start() runs tick() every
    `tick_s` in a daemon thread with its own DB connection; stop() ends it."""

    def __init__(self, root, cfg, tick_s=TICK_S, selfcheck_s=SELFCHECK_S):
        self.root, self.cfg = root, cfg
        self.tick_s, self.selfcheck_s = tick_s, selfcheck_s
        self.p = None
        self.seq = None
        self.last_check = 0.0
        self._stop = threading.Event()
        self._thread = None

    def product(self):
        if self.p is None:
            self.p = state.for_root(self.root, self.cfg)
        return self.p

    def tick(self, now=None):
        """One round. Returns {"new": events ingested, "lost": [run ids], "suggested": [...] (when the self-check
        ran)}; {} when the product has no event log yet."""
        p = self.product()
        if not p.has_data():
            return {}
        out = {"new": p.ingest()["new"], "lost": judge(p, now)}
        seq = p.cx.execute("SELECT coalesce(max(seq), 0) FROM events").fetchone()[0]
        if seq != self.seq:
            import datarepo
            if os.path.isdir(os.path.join(p.data, "views")):
                datarepo.write_views(p, force=True)
            self.seq = seq
        if time.time() - self.last_check >= self.selfcheck_s:
            self.last_check = time.time()
            out["suggested"] = selfcheck(p, self.root)
        return out

    def _loop(self):
        try:
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception as e:  # one bad round never ends the watcher
                    print("[company serve] watcher: %s" % e, file=sys.stderr, flush=True)
                self._stop.wait(self.tick_s)
        finally:
            if self.p is not None:
                self.p.close()

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="company-watcher", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout=10):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
