"""What the console and the old pages show for a `state: v2` product, read from the local DB (work folder
2026-11-18-company-state, PLAN.md decisions 9, 14 and 16). Nothing here parses status from prose: statuses, runs and
decisions come from the folded events; files are read only for display (titles, links, the plan's phase column and
last Run log line).

  progress_model(main, cfg, product, now)  the same dict progress.collect returns (progress.html, dashboard, API)
  waiting(p)                               the open decisions for the CEO, in board.items' shape
  runs_view(p)                             /api/runs' shape from the runs table
  item_rows(p, view, kind)                 /api/items: the five views and their counts
  item_detail(p, id)                       /api/items/<id>
Stdlib + PyYAML.
"""
import datetime
import json
import os
import re
import time

import agency_live
import events
import state
import state_cmds
import watcher

ACTIVE = ("in_progress", "review", "qa")
VIEWS = {"in_progress": ("in_progress", "review", "qa"), "backlog": ("idea", "backlog", "spec", "approved", "planned"),
         "blocked": ("blocked",), "done": ("done",),
         "archive": ("in_progress", "review", "qa", "blocked", "waiting_ceo", "done", "dropped")}
STALE_DAYS = 14
QUIET_DAYS = 30
OPEN_HOURS = 6
DONE_MAX = 200
STAGE = {"idea": "request", "backlog": "request", "spec": "spec", "approved": "plan", "planned": "plan",
         "in_progress": "build", "review": "review", "qa": "finishing", "blocked": "blocked", "done": "done",
         "dropped": "done"}
TASK_STATE = {"done": "done", "dropped": "done", "review": "review", "in_progress": "building", "planned": "pending",
              "blocked": "blocked"}
_PHASE_ROW = re.compile(r"^\|\s*((?:DB|T|D|S)\d+[a-z]?)\s*\|.*\|\s*(\d+)\s*\|\s*$", re.MULTILINE)
_RUN_LOG = re.compile(r"^## Run log[^\n]*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
_RANK = {"T": 0, "DB": 1, "D": 2, "S": 3}
AFTER_PREPARE = ("qa", "done", "dropped")


def prepares(role, task, status):
    """True for a qa *prepare* run (roles/qa.md § Your job): a qa run on a feature (no task) whose status has not
    reached qa, so qa writes QA-PLAN.md and its tests while the feature is built. Its check at the hand-off, bug
    re-checks and fix runs all come after the qa status."""
    return role == "qa" and not task and bool(status) and status not in AFTER_PREPARE


def _secs(ts):
    try:
        return events.parse_ts(ts).timestamp()
    except (TypeError, ValueError):
        return None


def _local(ts, fmt="%Y-%m-%d %H:%M"):
    s = _secs(ts)
    return datetime.datetime.fromtimestamp(s).strftime(fmt) if s is not None else None


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _task_order(tid):
    m = re.match(r"(DB|T|D|S)(\d+)([a-z]?)$", tid)
    return (_RANK[m.group(1)], int(m.group(2)), m.group(3)) if m else (9, 0, tid)


def machines(p):
    """{machine id: {"name", "seen_s"}} from the sync markers (seen_s: age of that machine's last marker)."""
    now = time.time()
    out = {}
    for r in p.cx.execute("SELECT machine, name, ts FROM markers"):
        s = _secs(r["ts"])
        out[r["machine"]] = {"name": r["name"] or r["machine"], "seen_s": int(now - s) if s is not None else None}
    return out


def _where(p, machine, ms):
    """(machine_name, synced_s) of a row: (None, None) for this machine's."""
    if not machine or machine == p.machine["id"]:
        return None, None
    m = ms.get(machine) or {}
    return m.get("name") or machine, m.get("seen_s")


# ---------- the progress model (decision 9) ----------
def _seat(r):
    return "%s · %s" % (r["provider"] or "?", r["model_id"] or "?")


def run_dispatch(p, run_id, item):
    """{"id", "rule", "why"} of the dispatcher's start of this run (its run.started `dispatch`), or None (D15)."""
    import json
    for r in p.cx.execute("SELECT data FROM events WHERE type = 'run.started' AND item = ? AND data LIKE ?",
                          (item or "", '%"' + run_id + '"%')):
        d = json.loads(r[0])
        if d.get("run") == run_id:
            return d.get("dispatch") or None
    return None


def run_lists(p, now=None):
    """(running, stopped) in progress.collect's run shape, newest first. Running: open runs judged running, stalled
    or remote (watcher.run_states). Stopped: open runs judged stopped, and runs lost in the last 6 hours."""
    now = time.time() if now is None else now
    states = watcher.run_states(p, now)
    running, stopped = [], []
    for r in p.cx.execute("SELECT * FROM runs WHERE started IS NOT NULL ORDER BY started DESC, id DESC"):
        st = states.get(r["id"])
        start = _secs(r["started"]) or now
        if st is not None and st["state"] in ("running", "stalled", "remote"):
            out = running
        elif (st is not None and st["state"] == "stopped") or (
                r["lost"] and r["ended"] is None and now - start < OPEN_HOURS * 3600):
            out = stopped
        else:
            continue
        out.append({"slug": r["work"], "role": r["role"], "task": r["task"], "seat": _seat(r),
                    "since": datetime.datetime.fromtimestamp(start).strftime("%H:%M"),
                    "minutes": max(0, int((now - start) // 60)), "workdir": r["workdir"], "run": r["id"],
                    "state": st["state"] if st else "stopped",
                    "machine_name": st["machine_name"] if st else None})
    return running, stopped


def _section(p, d, about):
    """The questions of the file section a decision's href points to (`path#anchor`, or a "§ Heading" in its
    question), read from inside the item's work folder, the data repo or the product root; None otherwise."""
    import sections
    hit = sections.find(d["href"], d["question"])
    if not hit:
        return None
    rel, heading = hit
    bases = []
    ipath = about["path"] if about is not None and "path" in about.keys() else None
    if p.data:
        if ipath and ipath.startswith("work/"):
            bases.append(os.path.join(p.data, ipath))
        bases.append(p.data)
    if p.root:
        bases.append(p.root)
    for base in bases:
        full = os.path.realpath(os.path.join(base, rel))
        root = os.path.realpath(base)
        if full != root and not full.startswith(root + os.sep):
            continue
        q = sections.questions(full, heading)
        if q:
            return {"file": rel, "title": q["title"], "questions": q["questions"]}
    return None


def waiting(p):
    """Open decisions for the CEO, oldest first, in board.items' shape: {id, kind (spec|blocked|other), text, href,
    slug, role, task?} plus {opened, stale, imported, about, why, options, about_title, about_kind}. A blocked one
    names its task {folder, id, question}. `why` and `options` come from the decision's waiting.opened event."""
    out = []
    now = time.time()
    extra = {}
    for e in p.cx.execute("SELECT e.item, e.data FROM events e JOIN decisions d ON d.id = e.item WHERE "
                          "e.type = 'waiting.opened' AND d.state = 'open' AND d.to_role = 'ceo' ORDER BY e.seq"):
        try:
            extra[e["item"]] = json.loads(e["data"])
        except ValueError:
            pass
    for d in p.cx.execute("SELECT * FROM decisions WHERE state = 'open' AND to_role = 'ceo' ORDER BY opened, id"):
        about = d["about"] or ""
        slug, task = None, None
        m = re.match(r"^[ft]-(\d{4}-\d{2}-\d{2}-.+?)(?:-((?:DB|T|D|S)\d+[a-z]?))?$", about)
        if m:
            slug = m.group(1)
            if m.group(2):
                task = {"folder": slug, "id": m.group(2), "question": d["question"]}
        since = _secs(max(d["opened"] or "", d["kept"] or "")) or now
        it = {"id": d["id"], "kind": d["dkind"] or "other", "text": d["question"] or "", "href": d["href"],
              "slug": slug, "role": d["from_role"], "about": d["about"], "opened": d["opened"],
              "stale": now - since > STALE_DAYS * 86400, "imported": bool(d["imported"])}
        x = extra.get(d["id"]) or {}
        opts = x.get("options")
        it["why"] = x.get("why") if isinstance(x.get("why"), str) else None
        it["options"] = [o for o in opts if isinstance(o, str)] if isinstance(opts, list) else []
        ab = p.cx.execute("SELECT title, kind, path FROM items WHERE id = ?", (d["about"],)).fetchone() if d["about"] else None
        it["about_title"], it["about_kind"] = (ab["title"], ab["kind"]) if ab else (None, None)
        if it["kind"] == "blocked" and task:
            it["task"] = task
        # a reply in a thread (the CEO answered with a question): the earlier turns, oldest first
        it["thread"] = state_cmds.thread(p, d["id"]) if x.get("re") else []
        it["reply"] = bool(it["thread"])
        sec = _section(p, d, ab)
        if sec:
            it["section"] = sec
        out.append(it)
    return out


def _feature(p, f, running, waiting_slugs):
    slug = f["id"][2:]
    wdir = os.path.join(p.data, "work", slug)
    status = f["status"] or "backlog"
    tasks = []
    plan = _read(os.path.join(wdir, "PLAN.md"))
    phases = {}
    for tid, ph in _PHASE_ROW.findall(plan):
        phases.setdefault(tid, int(ph))
    prefix = "t-%s-" % slug
    for t in p.cx.execute("SELECT * FROM items WHERE parent = ? AND kind = 'task'", (f["id"],)):
        tid = t["id"][len(prefix):] if t["id"].startswith(prefix) else t["id"]
        if t["status"] == "dropped":
            continue
        tasks.append({"id": tid, "title": t["title"] or tid, "state": TASK_STATE.get(t["status"], "pending"),
                      "note": t["note"], "phase": phases.get(tid)})
    tasks.sort(key=lambda x: _task_order(x["id"]))
    import progress
    counts = {s: sum(1 for t in tasks if t["state"] == s) for s in progress.STATES}
    counts["total"] = len(tasks)
    finished = status in ("done", "dropped")
    stage = STAGE.get(status, "request")
    percent = 100 if finished else (round(100 * (counts["done"] + 0.5 * counts["review"]) / len(tasks)) if tasks else 0)

    def names(state_):
        return ", ".join(t["id"] for t in tasks if t["state"] == state_)
    if finished:
        nxt = ""
    elif counts["blocked"]:
        nxt = "lead: answer BLOCKED in " + names("blocked")
    elif counts["building"]:
        nxt = "builders working: " + names("building")
    elif counts["pending"]:
        nxt = "lead: start builders for " + names("pending")
    elif status == "review" or (tasks and counts["done"] + counts["review"] == len(tasks) and status == "in_progress"):
        nxt = "reviewer: review %s (finish run)" % slug
    elif status == "qa":
        nxt = "qa: check %s" % slug
    else:
        nxt = {"request": "route it: pm (SPEC) or lead (PLAN)", "spec": "CEO: approve SPEC.md",
               "plan": "lead: PLAN.md and tasks"}.get(stage, "")
    log = _RUN_LOG.search(plan)
    lines = [x.strip()[2:].strip() for x in (log.group(1) if log else "").splitlines() if x.strip().startswith("- ")]
    run_log = (lines[-1] if len(lines[-1]) <= 240 else lines[-1][:239] + "…") if lines else None
    links = {k: ("work/%s/%s" % (slug, n) if os.path.isfile(os.path.join(wdir, n)) else None)
             for k, n in (("request", "REQUEST.md"), ("spec", "SPEC.md"), ("plan", "PLAN.md"))}
    bugs_open = p.cx.execute("SELECT count(*) FROM items WHERE parent = ? AND kind = 'bug' AND status NOT IN "
                             "('done', 'dropped')", (f["id"],)).fetchone()[0]
    folder_runs = [r for r in running if r["slug"] == slug]
    for r in folder_runs:
        r["prepare"] = prepares(r["role"], r["task"], status) and not bugs_open
    return {"slug": slug, "name": slug[11:], "date": slug[:10], "stage": stage, "finished": finished,
            "percent": percent, "counts": counts, "tasks": tasks, "running": folder_runs, "next": nxt,
            "waiting": slug in waiting_slugs, "copies": ["data"], "links": links, "log": run_log,
            "updated": _local(f["updated"]), "qa": "open" if status == "qa" or bugs_open else None,
            "bugs_open": bugs_open, "released": False, "active_now": bool(folder_runs), "id": f["id"],
            "status": status, "imported": bool(f["imported"])}


def progress_model(main, cfg, product=None, now=None):
    """The progress model (progress.collect's dict) of a v2 product, from the DB."""
    import progress
    now = now or datetime.datetime.now()
    p = state.for_root(main, cfg)
    try:
        if p.has_data():
            p.ingest()
        running, stopped = run_lists(p)
        wait = waiting(p)
        wslugs = set(w["slug"] for w in wait if w["slug"])
        gone = gone_features(p)
        items = [_feature(p, f, running, wslugs) for f in p.cx.execute(
            "SELECT * FROM items WHERE kind = 'feature' AND id LIKE 'f-____-__-__-%' ORDER BY id")
            if f["id"] not in gone]
    finally:
        p.close()
    active = sorted(sorted((i for i in items if not i["finished"]), key=lambda i: i["slug"]), key=lambda i: i["date"],
                    reverse=True)
    done = sorted(sorted((i for i in items if i["finished"]), key=lambda i: i["slug"]), key=lambda i: i["date"],
                  reverse=True)
    return {"product": product or cfg.get("product") or os.path.basename(main), "root": main,
            "generated": now.strftime("%Y-%m-%d %H:%M"), "url": progress.URL, "waiting": wait, "running": running,
            "stopped": stopped, "items": active + done, "tokens": progress._tokens(main), "mode": "v2"}


# ---------- /api/runs (v2) ----------
def runs_view(p, limit=300):
    """/api/runs' shape: {rows (newest first, a start row and an end row per run), total, open {running, stopped}}."""
    import ledger
    rows = []
    for r in p.cx.execute("SELECT * FROM runs WHERE started IS NOT NULL"):
        base = {"role": r["role"], "family": r["family"] or "", "model_id": r["model_id"] or "", "tier": r["tier"] or "",
                "work": (r["work"] or "–").rstrip("._-"), "kind": "run", "run": r["id"]}
        rows.append((r["started"], r["id"], 0, dict(base, when=_local(r["started"]), result="started",
                                                    status="started", minutes=None, tokens=None)))
        if r["ended"]:
            tok = None
            if r["tokens"]:
                try:
                    tok = ledger.total(json.loads(r["tokens"]))
                except Exception:
                    tok = None
            res = "exit %s, %.0f min%s" % (r["exit"], r["minutes"] or 0, ", outage or quota" if r["outage"] else "")
            rows.append((r["ended"], r["id"], 1, dict(base, when=_local(r["ended"]), result=res,
                                                      status="ok" if r["exit"] == 0 else "failed",
                                                      minutes=int(r["minutes"] or 0), tokens=tok)))
        elif r["lost"]:
            rows.append((r["lost"], r["id"], 1, dict(base, when=_local(r["lost"]), result="stopped (%s)" % (
                r["lost_reason"] or "process gone"), status="stopped", minutes=None, tokens=None)))
    rows.sort(key=lambda x: x[:3], reverse=True)
    states = watcher.run_states(p)
    return {"rows": [x[3] for x in rows[:limit]], "total": len(rows),
            "open": {"running": sum(1 for s in states.values() if s["state"] in ("running", "stalled", "remote")),
                     "stopped": sum(1 for s in states.values() if s["state"] == "stopped")}}


# ---------- /api/items (decision 14) ----------
def _files(p, path):
    if not path:
        return []
    pre = path.rstrip("/") + "/"
    ms = machines(p)
    out = []
    for r in p.cx.execute("SELECT * FROM local_files WHERE path = ? OR substr(path, 1, ?) = ? ORDER BY path",
                          (path, len(pre), pre)):
        out.append({"path": r["path"], "size": r["size"], "machine_name": _where(p, r["machine"], ms)[0]})
    return out


def item_row(p, r, ms=None, now=None):
    now = time.time() if now is None else now
    ms = machines(p) if ms is None else ms
    name, seen = _where(p, r["machine"], ms)
    upd = _secs(r["updated"])
    quiet = None
    if r["status"] in ACTIVE + ("blocked",) and upd is not None and now - upd > QUIET_DAYS * 86400:
        quiet = int((now - upd) // 86400)
    sug = None
    if r["suggestion"]:
        try:
            sug = json.loads(r["suggestion"])
        except ValueError:
            sug = None
        # Dismissed (no status) or already done (the item is in the suggested status): nothing to confirm.
        if not isinstance(sug, dict) or not sug.get("status") or sug.get("status") == r["status"]:
            sug = None
    return {"id": r["id"], "kind": r["kind"], "title": r["title"] or r["id"], "status": r["status"],
            "parent": r["parent"], "path": r["path"], "owner": r["owner"], "from": r["from_role"],
            "status_since": r["status_since"], "created": r["created"], "updated": r["updated"],
            "machine": r["machine"], "machine_name": name, "synced_s": seen, "imported": bool(r["imported"]),
            "rank": r["rank"], "quiet_days": quiet, "suggestion": sug, "local_files": _files(p, r["path"]),
            "note": r["note"], "text": r["text"]}


def decision_row(p, d, ms=None, now=None):
    now = time.time() if now is None else now
    ms = machines(p) if ms is None else ms
    name, seen = _where(p, d["machine"], ms)
    since = _secs(max(d["opened"] or "", d["kept"] or "")) or now
    return {"id": d["id"], "kind": "decision", "dkind": d["dkind"], "title": d["question"] or d["id"],
            "status": "waiting_ceo" if d["state"] == "open" else d["state"], "state": d["state"],
            "about": d["about"], "from": d["from_role"], "to": d["to_role"], "href": d["href"],
            "created": d["opened"], "updated": d["closed"] or d["kept"] or d["opened"], "answer": d["answer"],
            "machine": d["machine"], "machine_name": name, "synced_s": seen, "imported": bool(d["imported"]),
            "stale": d["state"] == "open" and now - since > STALE_DAYS * 86400}


def _in(states):
    return "(%s)" % ", ".join("'%s'" % s for s in states)


_WT_CACHE = {}   # main checkout -> (time, set of work-folder names in its worktrees)
_WT_TTL_S = 30.0


def _worktree_folders(main):
    """Work-folder names under company/work of the product's other git worktrees (branches not yet adopted into the
    data repo keep their folders there). Cached for 30 s: one `git worktree list` per request is too many."""
    if not main:
        return set()
    hit = _WT_CACHE.get(main)
    if hit and time.time() - hit[0] < _WT_TTL_S:
        return hit[1]
    import progress
    out = set()
    for wt in progress._worktrees(main):
        try:
            out.update(os.listdir(os.path.join(wt["path"], "company", "work")))
        except OSError:
            pass
    _WT_CACHE[main] = (time.time(), out)
    return out


def gone_features(p):
    """Ids of the features whose work folder is nowhere: not in the data repo and not in a worktree of the product
    (moved to another product, deleted). They, their tasks and their hand-offs are not listed."""
    missing = set(r[0] for r in p.cx.execute("SELECT id FROM items WHERE kind = 'feature' AND id LIKE 'f-%'")
                  if not os.path.isdir(os.path.join(p.data, "work", r[0][2:])))
    if not missing:
        return missing
    in_wt = _worktree_folders(getattr(p, "root", None))
    return set(f for f in missing if f[2:] not in in_wt)


def _shown(r, gone):
    return r["id"] not in gone and r["parent"] not in gone


CLOSED = ("done", "dropped")


def _top(p, item_id):
    """The item row of a work item: a task (t-…) gives its parent. None when unknown or without a kind."""
    r = p.cx.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone() if item_id else None
    if r is not None and r["id"].startswith("t-") and r["parent"]:
        r = p.cx.execute("SELECT * FROM items WHERE id = ?", (r["parent"],)).fetchone()
    return r if r is not None and r["kind"] else None


def task_state(p, child):
    """done | running | not_started | stopped for a task row (an items row or item_row dict), from its last run."""
    last = p.cx.execute("SELECT * FROM runs WHERE item = ? ORDER BY started DESC LIMIT 1", (child["id"],)).fetchone()
    lost = bool(last and last["lost"])
    if last is not None and last["ended"] is None and not lost:
        return "running"
    if child["status"] in ("done", "dropped", "review"):
        return "done"
    if child["status"] == "blocked" or lost or (last is not None and last["exit"] not in (None, 0)):
        return "stopped"
    if child["status"] == "planned" and last is None:
        return "not_started"
    return "running" if child["status"] == "in_progress" else "not_started"


def tasks_summary(p, item_id):
    out = {"done": 0, "running": 0, "not_started": 0, "stopped": 0, "total": 0}
    for c in p.cx.execute("SELECT * FROM items WHERE parent = ? AND kind IS NOT NULL", (item_id,)):
        out[task_state(p, c)] += 1
        out["total"] += 1
    return out


def live(p):
    """GET /api/live: {"running", "waiting"}: the work with an open run, and the work with an open CEO question and
    no run. A closed work (done or dropped) is never live, whatever still points to it: it is in the Archive, and its
    open questions stay in Waiting for you until answered. Everything else is in the Archive."""
    cx = p.cx
    rows = {}

    def top_row(top):
        if top["id"] not in rows:
            rows[top["id"]] = {"id": top["id"], "title": top["title"] or top["id"], "kind": top["kind"],
                               "status": top["status"], "stage": STAGE.get(top["status"]), "roles": [],
                               "waiting": 0, "tasks": tasks_summary(p, top["id"]), "_run": "", "_ask": ""}
        return rows[top["id"]]

    for r in cx.execute("SELECT * FROM runs WHERE ended IS NULL AND (lost IS NULL OR lost = 0) AND item IS NOT NULL "
                        "ORDER BY started DESC, id DESC"):
        top = _top(p, r["item"])
        if top is None or top["status"] in CLOSED:
            continue
        row = top_row(top)
        row["roles"].append({"role": r["role"], "model": r["model_id"], "task": r["task"], "since": r["started"]})
        row["_run"] = max(row["_run"], r["started"] or "")
    for d in cx.execute("SELECT * FROM decisions WHERE state = 'open' AND to_role = 'ceo' AND about IS NOT NULL "
                        "ORDER BY opened, id"):
        top = _top(p, d["about"])
        if top is None or top["status"] in CLOSED:
            continue
        row = top_row(top)
        row["waiting"] += 1
        row["_ask"] = row["_ask"] or (d["opened"] or "")
    out = list(rows.values())
    running = sorted((x for x in out if x["roles"]), key=lambda x: x["_run"], reverse=True)
    waiting = sorted((x for x in out if x["waiting"] and not x["roles"]), key=lambda x: x["_ask"])
    for x in out:
        x.pop("_run")
        x.pop("_ask")
    return {"running": running, "waiting": waiting}


def _live_ids(p):
    lv = live(p)
    return set(x["id"] for x in lv["running"] + lv["waiting"]), len(lv["running"]) + len(lv["waiting"])


def counts(p, gone=None):
    cx = p.cx
    gone = gone_features(p) if gone is None else gone
    out = {"waiting": cx.execute("SELECT count(*) FROM decisions WHERE state = 'open' AND to_role = 'ceo'"
                                 ).fetchone()[0]}
    ids, n = _live_ids(p)
    for v, sts in VIEWS.items():
        q = "SELECT id, parent FROM items WHERE status IN %s AND kind IS NOT NULL" % _in(sts)
        out[v] = sum(1 for r in cx.execute(q) if _shown(r, gone) and not (v == "archive" and r["id"] in ids))
    out["live"] = n
    out["suggested"] = len(suggested_items(p))
    return out


def suggested_items(p):
    """Open items whose suggestion has a status other than their own (what item_row shows to confirm)."""
    out = []
    for r in p.cx.execute("SELECT id, title, status, suggestion FROM items WHERE kind IS NOT NULL AND suggestion IS NOT NULL "
                          "AND status NOT IN ('done', 'dropped') ORDER BY created, id"):
        try:
            sug = json.loads(r["suggestion"])
        except ValueError:
            continue
        if isinstance(sug, dict) and sug.get("status") and sug["status"] != r["status"]:
            out.append({"id": r["id"], "title": r["title"] or r["id"], "status": r["status"], "suggestion": sug})
    return out


def item_rows(p, view, kind=None):
    """/api/items?view=…&kind=…: {items, counts}. waiting: open decisions for the CEO (oldest first); backlog: by
    rank (unranked last, then created); done: newest first, at most 200; the others: newest status first."""
    ms, now = machines(p), time.time()
    if view == "waiting":
        rows = [decision_row(p, d, ms, now) for d in p.cx.execute(
            "SELECT * FROM decisions WHERE state = 'open' AND to_role = 'ceo' ORDER BY opened, id")]
        return {"items": rows, "counts": counts(p)}
    if view not in VIEWS:
        raise state.StateError("unknown view %r (waiting, in_progress, backlog, blocked, done)" % view)
    q, args = "SELECT * FROM items WHERE status IN %s AND kind IS NOT NULL" % _in(VIEWS[view]), []
    if kind:
        q += " AND kind = ?"
        args.append(kind)
    if view == "backlog":
        q += " ORDER BY rank IS NULL, rank, created, id"
    else:
        q += " ORDER BY status_since DESC, id DESC"
    gone = gone_features(p)
    skip = _live_ids(p)[0] if view == "archive" else ()
    rows = [item_row(p, r, ms, now) for r in p.cx.execute(q, args) if _shown(r, gone) and r["id"] not in skip]
    if view in ("done", "archive"):
        rows = rows[:DONE_MAX]
    return {"items": rows, "counts": counts(p, gone)}


def _child(p, c):
    out = item_row(p, c)
    out["task_state"] = task_state(p, c)
    last = p.cx.execute("SELECT role, model_id FROM runs WHERE item = ? ORDER BY started DESC LIMIT 1",
                        (c["id"],)).fetchone()
    out["by"] = {"role": last["role"], "model": last["model_id"]} if last else None
    return out


def item_detail(p, item_id):
    """One item (or decision) with children, runs, its last 50 events and its decisions. None when unknown."""
    cx = p.cx
    if item_id.startswith("d-"):
        d = cx.execute("SELECT * FROM decisions WHERE id = ?", (item_id,)).fetchone()
        if d is None or not d["question"]:
            return None
        out = decision_row(p, d)
    else:
        r = cx.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if r is None or not r["kind"]:
            return None
        out = item_row(p, r)
        out["children"] = [_child(p, c) for c in cx.execute("SELECT * FROM items WHERE parent = ? AND kind IS NOT "
                                                              "NULL ORDER BY id", (item_id,))]
        out["runs"] = [{"run": x["id"], "role": x["role"], "task": x["task"], "seat": _seat(x), "started": x["started"],
                        "ended": x["ended"], "exit": x["exit"], "lost": x["lost"]}
                       for x in cx.execute("SELECT * FROM runs WHERE item = ? ORDER BY started DESC LIMIT 50",
                                           (item_id,))]
        out["decisions"] = [decision_row(p, d) for d in cx.execute("SELECT * FROM decisions WHERE about = ? AND "
                                                                   "question IS NOT NULL ORDER BY opened", (item_id,))]
    out["events"] = [{"seq": e["seq"], "ts": e["ts"], "type": e["type"], "actor": e["actor"],
                      "data": json.loads(e["data"])} for e in cx.execute(
        "SELECT * FROM (SELECT * FROM events WHERE item = ? ORDER BY seq DESC LIMIT 50) ORDER BY seq", (item_id,))]
    return out


# ---------- the diagram's desks (decision 16) ----------
DESK_MAX = 100        # items listed per desk (counts.items is the full number)
RECENT_S = 600
RECENT_MAX = 20
LOST_SHOW_S = 900     # a lost run stays on its desk's `lost` list this long (the live floor's red ring)


def _phases(p, work, cache):
    """{task id: phase} from work/<work>/PLAN.md's task table (the template's last column), read once per call."""
    if work not in cache:
        plan = _read(os.path.join(p.data, "work", work, "PLAN.md")) if work else ""
        ph = {}
        for tid, n in _PHASE_ROW.findall(plan):
            ph.setdefault(tid, int(n))
        cache[work] = ph
    return cache[work]


def run_phase(p, work, task, cache):
    """{"n", "of"} for a run: its task's phase of the plan's last phase; a run without a task in the table (a lead
    run) is in the lowest phase that still has a task not done; None when the plan has no phase column."""
    ph = _phases(p, work, cache)
    if not ph:
        return None
    top = max(ph.values())
    if task in ph:
        return {"n": ph[task], "of": top}
    pre = "t-%s-" % work
    done = set(r["id"][len(pre):] for r in p.cx.execute(
        "SELECT id FROM items WHERE parent = ? AND kind = 'task' AND status IN ('done', 'dropped')", ("f-" + work,)))
    left = [n for tid, n in ph.items() if tid not in done]
    return {"n": min(left) if left else top, "of": top}


def holder(kind, status, owner=None):
    """The role whose desk holds an open item: its owner; else task → builder; bug → lead in backlog, else builder;
    feature → pm (idea/backlog/spec), lead (approved/planned/in_progress/blocked), reviewer (review), qa (qa). None
    for ideas and anything else (they stay in the Backlog view)."""
    if owner:
        return owner
    if kind == "task":
        return "builder"
    if kind == "bug":
        return "lead" if status == "backlog" else "builder"
    if kind == "feature":
        if status in ("idea", "backlog", "spec"):
            return "pm"
        if status in ("approved", "planned", "in_progress", "blocked"):
            return "lead"
        return {"review": "reviewer", "qa": "qa"}.get(status)
    return None


def desks(p, now=None):
    """GET /api/desks: who runs what and who holds what, now, plus the hand-offs and asks of the last 10 minutes.
    The media agency's live runs for this product's client sit on `crew:<agency role>` desks (`crew: true` rows).
    `waiting_now`: the CEO's open questions about a feature or item that has a run going now (the live floor counts
    these, not every open question: old notes and roadmap asks stay in the Command center's Waiting list)."""
    import stream
    now = time.time() if now is None else now
    cx = p.cx
    ms = machines(p)
    roles = {}

    def desk(role):
        return roles.setdefault(role, {"runs": [], "items": [], "counts": {"runs": 0, "items": 0}})

    titles, phases, fstatus = {}, {}, {}

    def run_row(r, state_, seen, machine_name):
        if r["item"] and r["item"] not in titles:
            t = cx.execute("SELECT title FROM items WHERE id = ?", (r["item"],)).fetchone()
            titles[r["item"]] = t["title"] if t else None
        if r["work"] and r["work"] not in fstatus:
            f = cx.execute("SELECT status FROM items WHERE id = ?", ("f-" + r["work"],)).fetchone()
            fstatus[r["work"]] = f["status"] if f else None
        return {"run": r["id"], "role": r["role"], "task": r["task"], "item": r["item"], "title": titles.get(r["item"]),
                "work": r["work"], "seat": _seat(r), "tier": r["tier"], "state": state_, "last_seen_s": seen,
                "started": r["started"], "machine_name": machine_name, "family": r["family"],
                "phase": run_phase(p, r["work"], r["task"], phases) if r["work"] else None,
                "prepare": prepares(r["role"], r["task"], fstatus.get(r["work"])),
                "dispatch": run_dispatch(p, r["id"], r["item"])}

    stopped, live = [], set()
    for rid, st in sorted(watcher.run_states(p, now).items()):
        r = cx.execute("SELECT * FROM runs WHERE id = ?", (rid,)).fetchone()
        if r is None or not r["role"]:
            continue
        if st["state"] == "stopped":
            stopped.append(rid)
            desk(r["role"]).setdefault("lost", []).append(run_row(r, "lost", st["last_seen_s"], st["machine_name"]))
            continue
        desk(r["role"])["runs"].append(run_row(r, st["state"], st["last_seen_s"], st["machine_name"]))
        live.update(x for x in (r["item"], "f-" + r["work"] if r["work"] else None) if x)
    # the media agency's crew: its own live runs for this product's client (agency_live; read-only)
    # `requester`: who asked for the brief (its From:, a hand-off's from-role): media's line on the floor goes there
    def from_of(i):
        f = cx.execute("SELECT from_role FROM items WHERE id = ?", (i,)).fetchone()
        return f["from_role"] if f else None

    for r in agency_live.crew_runs(p.cfg, p.root):
        r["requester"] = agency_live.requester(r.pop("brief_from", None), from_of)
        desk(r["role"])["runs"].append(r)
    since = datetime.datetime.fromtimestamp(now - LOST_SHOW_S, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.000Z")
    for r in cx.execute("SELECT * FROM runs WHERE lost IS NOT NULL AND lost >= ? AND ended IS NULL AND role IS NOT "
                        "NULL ORDER BY lost DESC", (since,)):
        if r["id"] not in stopped:
            desk(r["role"]).setdefault("lost", []).append(run_row(r, "lost", None, _where(p, r["machine"], ms)[0]))
    held = []
    for r in cx.execute("SELECT * FROM items WHERE kind IS NOT NULL AND kind != 'idea' AND status IS NOT NULL AND "
                        "status NOT IN ('done', 'dropped')"):
        who = holder(r["kind"], r["status"], r["owner"])
        if not who:
            continue
        since = r["status_since"] or r["created"]
        s = _secs(since)
        held.append((who, since or "", {
            "id": r["id"], "kind": r["kind"], "title": r["title"] or r["id"], "status": r["status"],
            "from": r["from_role"], "since": since, "age_s": int(now - s) if s is not None else None,
            "machine_name": _where(p, r["machine"], ms)[0], "imported": bool(r["imported"])}))
    now_ceo = []
    for d in cx.execute("SELECT * FROM decisions WHERE state = 'open' AND question IS NOT NULL"):
        s = _secs(d["opened"])
        to = d["to_role"] or "ceo"
        row = {"id": d["id"], "kind": "decision", "title": d["question"], "status": "waiting_ceo" if to == "ceo" else
               "open", "from": d["from_role"], "about": d["about"], "since": d["opened"],
               "age_s": int(now - s) if s is not None else None, "machine_name": _where(p, d["machine"], ms)[0],
               "imported": bool(d["imported"])}
        held.append((to, d["opened"] or "", row))
        if to == "ceo" and d["about"] in live:
            now_ceo.append(row)
    held.sort(key=lambda x: (x[1], x[2]["id"]), reverse=True)
    for who, _since, it in held:
        dk = desk(who)
        dk["counts"]["items"] += 1
        if len(dk["items"]) < DESK_MAX:
            dk["items"].append(it)
    for dk in roles.values():
        dk["counts"]["runs"] = len(dk["runs"])
        dk.setdefault("lost", [])
    cutoff = datetime.datetime.fromtimestamp(now - RECENT_S, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.000Z")
    recent = []
    for e in cx.execute("SELECT seq, ts, machine, actor, type, item, data FROM events WHERE ts >= ? AND type IN "
                        "('item.created', 'waiting.opened', 'waiting.answered') ORDER BY seq DESC LIMIT 200",
                        (cutoff,)):
        c = stream.change_of(e)
        if c.get("from") and c.get("to"):
            recent.append({k: c[k] for k in ("seq", "type", "item", "from", "to", "ts")})
            if len(recent) >= RECENT_MAX:
                break
    recent.reverse()
    now_ceo.sort(key=lambda x: (x["since"] or "", x["id"]), reverse=True)
    return {"mode": "v2", "now": events.now_ts(), "machine": p.machine, "roles": roles, "recent": recent,
            "waiting_now": now_ceo}


# ---------- one run's trail (the live floor's Follow; work folder 2026-11-18-company-live-floor) ----------
TRAIL_MAX = 12
HELPERS = ("scout", "runner")
NEXT = {"pm": ("lead", "builder", "reviewer", "qa"), "lead": ("builder", "reviewer", "qa"), "builder": ("reviewer", "qa"),
        "reviewer": ("qa",), "qa": (), "devops": (), "security": ("lead",), "db-architect": ("lead",),
        "designer": ("lead",), "backend-lead": ("builder", "reviewer", "qa"), "frontend-lead": ("builder", "reviewer",
                                                                                               "qa")}
PREPARE_NEXT = {"review": ("reviewer", "qa")}  # a prepare run's feature still goes builder → reviewer → qa


def _step(e, root, ids):
    """One trail step from one events row, or None when the event is not a step."""
    t, d, actor = e["type"], json.loads(e["data"] or "{}"), e["actor"]
    if t == "item.created" and d.get("kind") == "handoff" and d.get("parent") in ids:
        return {"role": d.get("from") or actor, "kind": "handoff", "to": d.get("owner")}
    if t == "item.created" and e["item"] == root:
        return {"role": d.get("from") or actor, "kind": "created"}
    if t == "item.status" and e["item"] == root and d.get("status"):
        return {"role": actor, "kind": "status", "status": d["status"]}
    if t == "run.started" and d.get("role"):
        return {"role": d["role"], "kind": "run", "task": d.get("task")}
    if t == "waiting.opened":
        return {"role": d.get("from") or actor, "kind": "ask", "to": d.get("to") or "ceo"}
    if t == "waiting.answered":
        return {"role": actor, "kind": "answer", "to": d.get("to")}
    return None


def trail(p, run_id):
    """GET /api/trail/<run>: where the work of one run has been (steps, oldest first, at most TRAIL_MAX; `more` = the
    older ones left out), where it is now (the run) and where it goes next. None when the run is unknown."""
    cx = p.cx
    r = cx.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if r is None or not r["role"]:
        return None
    feat = "f-" + r["work"] if r["work"] else None
    if feat and cx.execute("SELECT 1 FROM items WHERE id = ? AND kind IS NOT NULL", (feat,)).fetchone() is None:
        feat = None
    root = feat or r["item"]
    ids = set(x for x in (root, r["item"]) if x)
    if root:
        ids.update(x["id"] for x in cx.execute("SELECT id FROM items WHERE parent = ?", (root,)))
    ids = sorted(ids)[:400]
    dids = [x["id"] for x in cx.execute("SELECT id FROM decisions WHERE about IN (%s)" % ",".join("?" * len(ids)),
                                        ids)] if ids else []
    hids = [x["id"] for x in cx.execute("SELECT id FROM items WHERE kind = 'handoff' AND parent IN (%s)"
                                        % ",".join("?" * len(ids)), ids)] if ids else []
    every = ids + dids[:300] + hids[:200]
    start = cx.execute("SELECT min(seq) FROM events WHERE type = 'run.started' AND json_extract(data, '$.run') = ?",
                       (run_id,)).fetchone()[0]
    steps = []
    fst = cx.execute("SELECT status FROM items WHERE id = ?", (feat,)).fetchone()["status"] if feat else None
    cur = None  # the feature's status as the events go by: a qa run before qa's hand-off is a prepare step
    if every:
        q = ("SELECT seq, ts, type, actor, item, data FROM events WHERE item IN (%s) AND seq < ? ORDER BY seq"
             % ",".join("?" * len(every)))
        for e in cx.execute(q, every + [start if start is not None else 1 << 62]):
            if feat and e["item"] == feat and e["type"] in ("item.created", "item.status"):
                cur = json.loads(e["data"] or "{}").get("status") or cur
            s = _step(e, root, set(ids))
            if s is None:
                continue
            if s["kind"] == "run" and feat and prepares(s["role"], s.get("task"), cur):
                s["kind"] = "prepare"
            s["ts"] = e["ts"]
            last = steps[-1] if steps else None
            if last and all(last.get(k) == s.get(k) for k in ("role", "kind", "task", "status", "to")):
                last["n"] = last.get("n", 1) + 1
                last["ts"] = s["ts"]
                continue
            steps.append(s)
    more = max(0, len(steps) - TRAIL_MAX)
    steps = steps[more:]
    role = r["role"]
    prep = bool(feat) and prepares(role, r["task"], fst)
    if prep:
        nxt = list(PREPARE_NEXT.get(fst, ("builder", "reviewer", "qa"))) + ["done"]
    elif role in HELPERS:
        caller = next((s["role"] for s in reversed(steps) if s["role"] not in HELPERS), None)
        nxt = [caller] if caller else []
    else:
        nxt = list(NEXT.get(role, ())) + ["done"]
    title = None
    for x in (root, r["item"]):
        row = cx.execute("SELECT title FROM items WHERE id = ?", (x,)).fetchone() if x else None
        if row and row["title"]:
            title = row["title"]
            break
    disp = run_dispatch(p, run_id, r["item"])
    return {"run": run_id, "role": role, "task": r["task"], "item": r["item"], "work": r["work"], "root": root,
            "title": title, "phase": run_phase(p, r["work"], r["task"], {}) if r["work"] else None, "steps": steps,
            "more": more, "now": {"role": role, "kind": "prepare" if prep else "run", "task": r["task"],
                                  "started": r["started"], "dispatch": disp}, "prepare": prep, "next": nxt,
            "dispatch": disp}
