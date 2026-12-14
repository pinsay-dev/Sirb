"""`company state import`: move a product's file-kept company into its data repo and event log, once (work
folder 2026-11-18-company-state, PLAN.md decision 12).

Reads the product (its main checkout's company/work, company/handoffs, company/STATUS.md, the RUNS.md tables and the
token ledger, through the legacy parsers in progress.py, board.py and runs.py) and writes only the data repo and
the local state dir; the product's repo is never changed. In order:
  1. the data repo is made if missing (datarepo.init);
  2. files: every regular file of company/work and company/handoffs is copied in when it is missing there or the
     product's copy is newer (binaries too: they stay on this machine, the data repo's .gitignore keeps them out of
     git; each one gets a `file.local` event); RUNS.md of a work folder is skipped (the data repo generates it);
  3. events, every one marked `imported: true`, with ids that derive from what they describe (ulid time part = the
     source's time, random part = sha1 of a source key), so a second import, or another machine's import of the same
     product, adds nothing: features (one per work folder), tasks, qa bugs, hand-offs, decisions (the board's
     Waiting-for-CEO lines, "imported — still needed?"), runs (start + finish, or run.lost "imported: no exit
     recorded"; tokens from the ledger, no money) and file.local;
  4. `import.done` with the counts (only when something new was written).
Before the switch (state off), statuses guessed again by a later import are written as `item.status` when they
changed; once the product is on v2, an import only adds what is missing. Stdlib + PyYAML.
"""
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shutil

import board
import compat
import datarepo
import events
import ledger
import progress
import runs as runlog
import state
import statedb

BIG = 1024 * 1024
FEATURE_STATUS = {"request": "backlog", "spec": "spec", "plan": "planned", "build": "in_progress", "review": "review",
                  "finishing": "qa", "blocked": "blocked", "done": "done"}
TASK_STATUS = {"done": "done", "review": "review", "building": "in_progress", "pending": "planned", "blocked": "blocked"}
BUG_STATUS = {"queued": "backlog", "reopened": "backlog", "fixing": "in_progress", "fixed": "qa", "verified": "done",
              "dropped": "dropped", "wontfix": "dropped"}
HANDOFF_STATUS = {"queued": "backlog", "in progress": "in_progress", "in_progress": "in_progress", "done": "done"}
OPEN_HOURS = 6                       # an unclosed start younger than this may still run: left open, not lost
_BUG_FILE = re.compile(r"^(QA-BUG-\d+)\.md$")
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_EXIT = re.compile(r"^exit (-?\d+), (\d+) min")
_STATUS_LINE = re.compile(r"^\**Status:?\**\s*(.+)$", re.M)
_TO = re.compile(r"\bTo:\**\s*([a-z][a-z-]*)", re.I)
_FROM = re.compile(r"\bFrom:\**\s*([a-z][a-z-]*)", re.I)


# ---------- ids and times ----------
def det_id(ms, key):
    """A ULID whose time part is `ms` and whose random part is the first 80 bits of sha1(key): the same source makes
    the same id on every machine and every run."""
    rnd = int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:20], 16)
    n = (max(0, int(ms)) << 80) | rnd
    return "".join(events._B32[(n >> (5 * i)) & 31] for i in reversed(range(26)))


def _utc(dt):
    """A naive local datetime (RUNS.md rows, board dates) as an aware UTC one."""
    return dt.astimezone(datetime.timezone.utc)


def _ms(dt):
    return int(dt.timestamp() * 1000)


def _day(s):
    """'2026-11-18' → local midnight of that day (aware UTC), or None."""
    try:
        return _utc(datetime.datetime.strptime(s, "%Y-%m-%d"))
    except (TypeError, ValueError):
        return None


def _read(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit) if limit else f.read()
    except OSError:
        return ""


def _title(path, fallback):
    import state_cmds
    return state_cmds._heading(path, fallback)


# ---------- the plan of events ----------
class Plan:
    """The events an import would write, keyed by id (a later add with the same id is ignored)."""

    def __init__(self, machine_id):
        self.machine = machine_id
        self.events = {}
        self.counts = {"features": 0, "tasks": 0, "bugs": 0, "handoffs": 0, "decisions": 0, "runs": 0, "files": 0,
                       "local": 0, "skipped": 0}

    def add(self, type_, item, data, when, key, actor="system", id_ms=None):
        """`id_ms`: the id's time part when `when` is not the same on every machine (a board line with no date)."""
        data = dict(data, imported=True)
        ev = events.make(type_, item, data, actor=actor, machine_id=self.machine, ts=events.now_ts(when),
                         id_=det_id(_ms(when) if id_ms is None else id_ms, key))
        self.events.setdefault(ev["id"], ev)
        return ev


def _features(p, model, plan, current, legacy):
    """Features, their tasks and their qa bugs, from the legacy progress model (`progress.collect`)."""
    work = os.path.join(model["root"], "company", "work")
    for it in model["items"]:
        slug = it["slug"]
        folder = os.path.join(work, slug)
        when = _day(slug[:10]) or datetime.datetime.now(datetime.timezone.utc)
        fid = "f-" + slug
        title = _title(os.path.join(folder, "REQUEST.md"), "") or _title(os.path.join(folder, "SPEC.md"), slug[11:])
        _item(plan, current, legacy, fid, "feature", title, FEATURE_STATUS.get(it["stage"], "backlog"), when,
              {"path": "work/" + slug})
        plan.counts["features"] += 1
        tdir = os.path.join(folder, "tasks")
        try:
            names = sorted(os.listdir(tdir))
        except OSError:
            names = []
        for t in it["tasks"]:
            fname = next((n for n in names if n == t["id"] + ".md"), None) or next(
                (n for n in names if n.startswith(t["id"] + "-") and n.endswith(".md")
                 and not n.endswith((".status.md", ".review.md"))), None)
            extra = {"parent": fid}
            if fname:
                extra["path"] = "work/%s/tasks/%s" % (slug, fname)
            _item(plan, current, legacy, "t-%s-%s" % (slug, t["id"]), "task",
                  events_title(t.get("title") or t["id"]), TASK_STATUS.get(t["state"], "planned"), when, extra)
            plan.counts["tasks"] += 1
        try:
            top = sorted(os.listdir(folder))
        except OSError:
            top = []
        for n in top:
            m = _BUG_FILE.match(n)
            if not m:
                continue
            path = os.path.join(folder, n)
            sm = _STATUS_LINE.search(_read(path, 8192))
            word = (sm.group(1).strip().lower() if sm else "")
            status = next((v for k, v in BUG_STATUS.items() if word.startswith(k)), "backlog")
            _item(plan, current, legacy, "b-%s-%s" % (slug, m.group(1)), "bug", _title(path, m.group(1)), status,
                  when, {"parent": fid, "path": "work/%s/%s" % (slug, n)})
            plan.counts["bugs"] += 1


def events_title(s):
    s = " ".join(str(s).split())
    return s[:200] or "untitled"


def _item(plan, current, legacy, iid, kind, title, status, when, extra):
    """item.created once; before the switch, an item.status when a later import guesses another status."""
    data = dict(extra, kind=kind, title=events_title(title), status=status)
    plan.add("item.created", iid, data, when, "created|" + iid)
    have = current.get(iid)
    if legacy and have is not None and have != status:
        plan.add("item.status", iid, {"status": status, "note": "imported again"},
                 datetime.datetime.now(datetime.timezone.utc), "status|%s|%s|%s" % (iid, have, status))


def _handoffs(main, plan, current, legacy):
    d = os.path.join(main, "company", "handoffs")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return
    for n in names:
        path = os.path.join(d, n)
        if not n.endswith(".md") or not os.path.isfile(path) or n.upper().startswith("README"):
            continue
        head = _read(path, 4096)
        sm = _STATUS_LINE.search(head)
        word = sm.group(1).strip().lower() if sm else ""
        status = next((v for k, v in HANDOFF_STATUS.items() if word.startswith(k)), "backlog")
        dm = _DATE.match(n)
        when = _day(dm.group(1)) if dm else None
        when = when or datetime.datetime.fromtimestamp(os.path.getmtime(path), datetime.timezone.utc)
        extra = {"path": "handoffs/" + n}
        to, fr = _TO.search(head), _FROM.search(head)
        if to:
            extra["owner"] = to.group(1).lower()
        if fr:
            extra["from"] = fr.group(1).lower()
        _item(plan, current, legacy, "h-" + n[:-3], "handoff", _title(path, n[:-3]), status, when, extra)
        plan.counts["handoffs"] += 1


def _decisions(main, plan):
    """The board's Waiting-for-CEO lines → open decisions to the CEO, `imported: true` ("imported — still
    needed?")."""
    for it in board.items(main):
        dm = _DATE.search(it["raw"])
        when = _day(dm.group(1)) if dm else None
        data = {"question": it["text"][:2000], "to": "ceo", "from": it.get("role") or "lead",
                "kind": it["kind"] if it["kind"] in ("spec", "blocked") else "other"}
        if it.get("href"):
            data["href"] = it["href"]
        if it.get("slug"):
            data["about"] = "f-" + it["slug"]
        plan.add("waiting.opened", "d-imp-" + it["id"], data,
                 when or datetime.datetime.now(datetime.timezone.utc), "decision|" + it["id"],
                 id_ms=None if when else 0)
        plan.counts["decisions"] += 1


def _run_rows(main):
    """Every RUNS.md row (central + each work folder; a line in several files counts once), oldest first:
    [(datetime, line, role, seat, work cell, workdir, result)]."""
    paths = runlog.run_paths(main)
    seen, rows = set(), []
    for p in paths:
        for line in _read(p).splitlines():
            m = runlog.ROW.match(line)
            if not m or line in seen:
                continue
            seen.add(line)
            when, role, seat, work, workdir, result = (g.strip() for g in m.groups()[:6])
            try:
                t = datetime.datetime.strptime(when, "%Y-%m-%d %H:%M")
            except ValueError:
                continue
            rows.append((t, line, role, seat, work, workdir, result))
    rows.sort(key=lambda r: r[0])
    return rows


def pair_runs(rows):
    """Starts with their closing row (runs.open_rows' rules): [(start row, end row or None)]."""
    groups, out = {}, []
    for r in rows:
        t, line, role, seat, work, workdir, result = r
        g = groups.setdefault((role, seat, work.rstrip("._-"), workdir), [])
        if result == "started":
            rec = [r, None]
            g.append(rec)
            out.append(rec)
            continue
        if not g:
            continue
        pick = None
        m = runlog._STOPPED_AT.match(result)
        if m:
            pick = next((s for s in g if s[0][0].strftime("%Y-%m-%d %H:%M") == m.group(1)), None)
        elif result.startswith("exit"):
            mm = runlog._MIN.search(result)
            cands = [s for s in g if s[0][0] <= t]
            if mm and cands:
                target = t - datetime.timedelta(minutes=int(mm.group(1)))
                pick = min(cands, key=lambda s: abs(s[0][0] - target))
        pick = pick or g[0]
        g.remove(pick)
        pick[1] = r
    return [(s, e) for s, e in out]


def _seat(cell):
    parts = [x.strip() for x in cell.split("·")]
    tier = next((x[5:].strip() for x in parts if x.startswith("tier ")), None)
    return {"provider": parts[0] if parts else None, "model_id": parts[1] if len(parts) > 1 else None,
            "tier": tier, "family": None}


def _runs(main, plan, slugs, now):
    toks = {}
    for e in ledger.read(ledger.path(main)):
        if e.get("via") in (None, "company run") and e.get("end"):
            toks[(e.get("role"), e.get("seat"), e.get("work"), e.get("workdir"), e.get("end"))] = e
    for start, end in pair_runs(_run_rows(main)):
        t, line, role, seat, work, workdir, _ = start
        slug = work.rstrip("._-")
        rid = det_id(_ms(_utc(t)), "run|" + line)
        known = slug in slugs
        tm = progress._RUN_TASK.search(os.path.basename(workdir.rstrip("/")))
        task = tm.group(1).upper() if tm else None
        item = ("t-%s-%s" % (slug, task) if known and task and ("t-%s-%s" % (slug, task)) in plan.items
                else ("f-" + slug if known else "r-" + rid.lower()))
        actor = role if events.ACTOR_RE.match(role or "") else "system"
        plan.add("run.started", item, {"run": rid, "role": role, "seat": _seat(seat), "label": None if known else work,
                                       "work": slug if known else None, "task": task, "workdir": workdir,
                                       "pid": None, "lstart": None, "host": None, "at": events.now_ts(_utc(t))},
                 _utc(t), "start|" + line, actor)
        plan.counts["runs"] += 1
        if end is None:
            if now - t >= datetime.timedelta(hours=OPEN_HOURS):
                plan.add("run.lost", item, {"run": rid, "reason": "imported: no exit recorded", "auto": True},
                         _utc(t), "lost|" + line)
            continue
        et, eline, *_rest, result = end
        m = _EXIT.match(result)
        if not m:          # "stopped (no exit recorded; …)": the legacy reconcile closed it
            plan.add("run.lost", item, {"run": rid, "reason": "imported: no exit recorded", "auto": True},
                     _utc(et), "lost|" + line)
            continue
        data = {"run": rid, "exit": int(m.group(1)), "minutes": int(m.group(2)), "outage": "outage" in result,
                "at": events.now_ts(_utc(et))}
        e = toks.get((role, seat, work, workdir, et.strftime("%Y-%m-%d %H:%M")))
        if e:
            data["tokens"] = {k: int(e.get(k) or 0) for k in ("input", "cache_write", "cache_read", "output")}
            data["tokens"]["source"] = e.get("source") or "session"
            data["tokens"]["models"] = list(e.get("models") or [])
        plan.add("run.finished", item, data, _utc(et), "end|" + eline + "|" + line, actor)


# ---------- files ----------
def _binary(path, name):
    if any(fnmatch.fnmatch(name.lower(), pat) for pat in datarepo.BINARIES):
        return True
    try:
        if os.path.getsize(path) > BIG:
            return True
        with open(path, "rb") as f:
            return b"\0" in f.read(8192)
    except OSError:
        return True


def _owner_item(rel):
    """The item a data-repo path belongs to: its work folder's feature, else its hand-off, else None."""
    parts = rel.split("/")
    if parts[0] == "work" and len(parts) > 2:
        return "f-" + parts[1]
    if parts[0] == "handoffs" and len(parts) > 1 and parts[1].endswith(".md"):
        return "h-" + parts[1][:-3]
    return None


def copy_files(main, data, plan, dry=False):
    """Copy company/work and company/handoffs into the data repo (missing or older there); binaries are copied too
    and get a `file.local` event (they never reach git). Symlinks are skipped."""
    for top in datarepo.LINKS:
        src_top = os.path.join(main, "company", top)
        if compat.is_dir_link(src_top) or not os.path.isdir(src_top):
            continue
        for dirpath, dirs, files in os.walk(src_top):
            dirs[:] = sorted(x for x in dirs if x not in (".git", "node_modules")
                             and not compat.is_dir_link(os.path.join(dirpath, x)))
            for name in sorted(files):
                src = os.path.join(dirpath, name)
                rel = top + "/" + os.path.relpath(src, src_top).replace(os.sep, "/")
                if os.path.islink(src) or not os.path.isfile(src) or name in (".DS_Store",) or (
                        top == "work" and rel.count("/") == 2 and name == "RUNS.md"):
                    plan.counts["skipped"] += 1
                    continue
                dst = os.path.join(data, rel)
                try:
                    st = os.stat(src)
                    dt = os.stat(dst)
                    fresh = dt.st_mtime >= st.st_mtime and dt.st_size == st.st_size or dt.st_mtime > st.st_mtime
                except OSError:
                    fresh = False
                if not fresh:
                    plan.counts["files"] += 1
                    if not dry:
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.copy2(src, dst)
                if _binary(src, name):
                    owner = _owner_item(rel)
                    if owner and events.ITEM_RE.match(owner):
                        dm = _DATE.search(rel)
                        when = (_day(dm.group(1)) if dm else None) or datetime.datetime.fromtimestamp(
                            int(os.path.getmtime(src)), datetime.timezone.utc)
                        plan.add("file.local", owner, {"path": rel, "size": os.path.getsize(src)}, when,
                                 "file|" + rel)
                        plan.counts["local"] += 1


# ---------- writing ----------
def append_many(data, evs):
    """Append events grouped by file: each file opened once, under its writers' lock, one fsync."""
    by_file = {}
    for ev in evs:
        by_file.setdefault(events.file_for(data, ev), []).append(ev)
    for path, group in sorted(by_file.items()):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | compat.O_BINARY, 0o644)
        try:
            compat.lock(fd)
            size = os.fstat(fd).st_size
            buf = b"".join(events.encode(ev) for ev in group)
            if size:
                with open(path, "rb") as f:
                    f.seek(size - 1)
                    if f.read(1) != b"\n":
                        buf = b"\n" + buf
            view = memoryview(buf)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            try:
                compat.unlock(fd)
            finally:
                os.close(fd)
    return sorted(by_file)


def run(root, cfg, data=None, dry=False, now=None):
    """Import the product whose checkout is `root`. Returns {counts, new, events, data, dry}."""
    main = progress._main_checkout(os.path.abspath(root))
    if data:
        state.set_data_dir(state.for_root(main, cfg).product, data)
    p = state.for_root(main, cfg)
    p.views = False
    try:
        if not dry:
            datarepo.init(p)
        if p.has_data():
            p.ingest()
        current = {r["id"]: r["status"] for r in p.cx.execute("SELECT id, status FROM items")} if p.has_data() else {}
        have = set(r[0] for r in p.cx.execute("SELECT id FROM events")) if p.has_data() else set()
        plan = Plan(p.machine["id"])
        plan.items = set()
        model = progress.collect(main, product=p.product)
        legacy = not p.on
        _features(p, model, plan, current, legacy)
        plan.items = set(ev["item"] for ev in plan.events.values() if ev["type"] == "item.created")
        _handoffs(main, plan, current, legacy)
        _decisions(main, plan)
        _runs(main, plan, set(it["slug"] for it in model["items"]), now or datetime.datetime.now())
        copy_files(main, p.data, plan, dry=dry)
        new = [ev for ev in plan.events.values() if ev["id"] not in have]
        new.sort(key=lambda e: (e["ts"], e["id"]))
        out = {"counts": plan.counts, "new": len(new), "events": len(plan.events), "data": p.data, "dry": dry}
        if dry:
            return out
        if new or not any(1 for _ in p.cx.execute("SELECT 1 FROM events WHERE type = 'import.done' LIMIT 1")):
            stamp = datetime.datetime.now(datetime.timezone.utc)
            new.append(events.make("import.done", "x-import",
                                   {"source": "company/work, company/handoffs, company/STATUS.md, RUNS.md, "
                                              "tokens.jsonl", "counts": plan.counts, "new": len(new)},
                                   machine_id=p.machine["id"], ts=events.now_ts(stamp)))
        paths = append_many(p.data, new)
        statedb.ingest(p.cx, p.data, only=[os.path.relpath(x, p.data).replace(os.sep, "/") for x in paths])
        p.views = True
        if os.path.isdir(os.path.join(p.data, "views")):
            datarepo.write_views(p, force=True)
            for slug in set(it["slug"] for it in model["items"]):
                if os.path.isdir(os.path.join(p.data, "work", slug)):
                    datarepo._write(os.path.join(p.data, "work", slug, "RUNS.md"), datarepo.runs_md(p.cx, slug))
        return out
    finally:
        p.close()


def report(res):
    c = res["counts"]
    lines = ["%s %s" % ("would import into" if res["dry"] else "imported into", res["data"]),
             "features %(features)d · tasks %(tasks)d · bugs %(bugs)d · handoffs %(handoffs)d · decisions "
             "%(decisions)d · runs %(runs)d" % c,
             "files copied %(files)d · kept on this machine only (binary or > 1 MiB) %(local)d · skipped %(skipped)d"
             % c,
             "events: %d new of %d" % (res["new"], res["events"])]
    return "\n".join(lines)


def cli(root, cfg, data=None, dry=False, as_json=False):
    res = run(root, cfg, data=data, dry=dry)
    print(json.dumps(res, indent=1, sort_keys=True) if as_json else report(res))
    return 0
