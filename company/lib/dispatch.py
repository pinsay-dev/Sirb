"""The dispatcher: the company starts its next run by itself (company-hq work folder 2026-11-19-company-dispatcher,
PLAN.md D1-D19). A thread inside `company serve` (progress_serve), every TICK_S, for a `state: v2` product:

  1. judge the runs it started on this machine (ok / stuck / failed; failed twice or stuck → a question to the CEO);
  2. read the recorded state and the PLAN.md Run logs through five fixed rules (hand-off, SPEC approved, next run in
     the Run log, the CEO's answers, BLOCKED answered), each giving a trigger with a key;
  3. start each trigger once (a `dispatch.started` event, written before the run, is the ledger every machine syncs),
     unless a guard or a limit holds it: then the status says "held: <why>" and the next tick tries again.

It decides whether and which role to start, never what the work is; a start is exactly `company run <role>` with a
brief (templates/DISPATCH.md). No model, no network. Off until the CEO turns it on (company.yml `dispatcher.mode`).
Stdlib + PyYAML.
"""
import datetime
import hashlib
import json
import os
import re
import shlex
import sys
import threading
import time

import yaml

import compat
import env as _env
import events
import jobs
import state
import watcher

LIB = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.dirname(os.path.dirname(LIB))
COMPANY_BIN = os.path.join(KIT, "company", "bin", "company")
TEMPLATE = os.path.join(KIT, "company", "templates", "DISPATCH.md")

TICK_S = float(_env.get("DISPATCH_TICK_S") or 10)       # the env values are for tests only
SETTLE_S = float(_env.get("DISPATCH_SETTLE_S") or 20)   # a trigger waits this long after its newest
#                      event, so the run that made it finishes its writes
START_S = 180.0      # a dispatch with no run.started this long after it is judged failed
ALIVE_S = 30.0       # the status file is "alive" while it was written this recently
MODES = ("off", "on", "pause")
DEFAULTS = {"mode": "off", "since": None, "machine": None, "max_runs": 3, "max_per_family": 2, "quota_stop": 90,
            "daily_cap": 40, "never": []}
RANGES = {"max_runs": (1, 20), "max_per_family": (1, 20), "quota_stop": (1, 100), "daily_cap": (0, 500)}
RULES = ("handoff", "approved", "runlog", "answer", "unblocked")
OPEN_STATES = ("running", "stalled", "remote")
QUIET = ("run.", "sync.marker", "file.local", "dispatch.")   # event types that do not count as "recorded something"
RUNLOG_RE = re.compile(r"^- \d{4}-\d\d-\d\d ")
NEXT_RE = re.compile(r"\bnext:\s*(.+?)\s*·\s*status:\s*(\S+)\s*$")
TASK_RE = re.compile(r"^t-(.+)-([A-Za-z0-9]+)$")
ASK_PREFIX = "Dispatcher:"
ENDING = {
    "lead": "one new line at the end of PLAN.md's Run log: `- <date> <kind> run: done … · next: <the next run> · "
            "status: ok|stop|done`.",
    "builder": "your proof in tasks/{task}.status.md, one commit `{task}: …`, then `company task done` (or `company "
               "task block {task} \"<question>\"`).",
}
ENDING_OTHER = "your role's report, and `company handoff done <h-id>` for the hand-off you worked."


# ---------- settings ----------
def config(cfg):
    """The dispatcher's settings from company.yml `dispatcher:` with DEFAULTS for what is missing or out of range."""
    d = (cfg or {}).get("dispatcher")
    d = d if isinstance(d, dict) else {}
    out = dict(DEFAULTS, never=[])
    mode = d.get("mode")
    mode = {True: "on", False: "off"}.get(mode, mode) if isinstance(mode, bool) else mode   # YAML 1.1: bare on/off
    mode = str(mode or "off").strip().lower()
    out["mode"] = mode if mode in MODES else "off"
    out["since"] = d.get("since") or None
    out["machine"] = str(d["machine"]) if d.get("machine") else None
    for k, (lo, hi) in RANGES.items():
        v = d.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            out[k] = v
    never = d.get("never")
    if isinstance(never, list):
        out["never"] = sorted({str(r) for r in never if isinstance(r, str)})
    return out


def check_limits(body, roles):
    """Validate the limits part of PUT /api/settings `dispatcher` ({max_runs, max_per_family, quota_stop, daily_cap,
    never}). Returns the clean dict or raises ValueError with the message."""
    if not isinstance(body, dict) or set(body) - (set(RANGES) | {"never"}):
        raise ValueError("dispatcher takes max_runs, max_per_family, quota_stop, daily_cap and never")
    out = {}
    for k, (lo, hi) in RANGES.items():
        if k in body:
            v = body[k]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise ValueError("%s must be a whole number from %d to %d" % (k, lo, hi))
            out[k] = v
    if "never" in body:
        never = body["never"]
        if not isinstance(never, list) or any(not isinstance(r, str) or r not in roles for r in never):
            raise ValueError("never must be a list of hired roles (%s)" % ", ".join(sorted(roles)))
        out["never"] = sorted(set(never))
    return out


def set_mode(cfg, mode, machine_id, now=None):
    """company.yml after the CEO's switch: Off → On records `since` (D6) and `machine`; Pause → On keeps them.
    Returns the new cfg (a copy)."""
    if mode not in MODES:
        raise ValueError("mode is off, on or pause")
    cfg = dict(cfg or {})
    d = dict(cfg.get("dispatcher") or {}) if isinstance(cfg.get("dispatcher"), dict) else {}
    was = config(cfg)["mode"]
    d["mode"] = mode
    if mode == "on" and was == "off":
        d["since"] = events.now_ts(now)
        d["machine"] = machine_id
    cfg["dispatcher"] = d
    return cfg


def state_dir(p):
    return os.path.join(state.products_dir(), p.slug, "dispatch")


def status_path(p):
    return os.path.join(state_dir(p), "status.json")


def read_status(p):
    try:
        with open(status_path(p)) as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


# ---------- reading the state ----------
def _epoch(ts):
    try:
        return events.parse_ts(ts).timestamp()
    except (TypeError, ValueError):
        return None


def _hired(cfg):
    return set((cfg.get("roles") or {}).keys())


def work_of(p, item_id):
    """The work folder an item belongs to: f-<work>, t-<work>-<Txx>, or the parent of a hand-off / decision."""
    if not item_id:
        return None
    if item_id.startswith("f-"):
        return item_id[2:]
    m = TASK_RE.match(item_id)
    if item_id.startswith("t-") and m:
        return m.group(1)
    r = p.cx.execute("SELECT parent, path FROM items WHERE id = ?", (item_id,)).fetchone()
    if r is not None:
        if r["parent"] and r["parent"] != item_id:
            return work_of(p, r["parent"])
        if r["path"] and r["path"].startswith("work/"):
            return r["path"].split("/")[1]
    return None


def last_runlog(data, work):
    """The last Run log line (`- yyyy-mm-dd …`) of <data>/work/<work>/PLAN.md and the file's mtime, or (None, None)."""
    path = os.path.join(data, "work", work, "PLAN.md")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [ln.rstrip("\n") for ln in f if RUNLOG_RE.match(ln)]
        return (lines[-1].strip() if lines else None), os.path.getmtime(path)
    except OSError:
        return None, None


def _sha(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def task_tier(path):
    """(tier, family) from the first 5 lines of a task file (`Tier: low|mid`, `Family: glm|gemini|claude`)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = "".join(f.readline() for _ in range(5))
    except OSError:
        return None, None
    t = re.search(r"\bTier:\s*(low|mid)\b", head)
    fam = re.search(r"\bFamily:\s*(glm|gemini|claude)\b", head)
    return (t.group(1) if t else None), (fam.group(1) if fam else None)


def _trig(rule, key, role, item, newest, why, what, work=None, task=None, title=None, **extra):
    t = {"rule": rule, "key": key, "role": role, "item": item, "newest": newest, "why": why, "what": what,
         "work": work, "task": task, "title": title or item, "tier": None, "family": None, "task_file": None,
         "decisions": None, "hold": None}
    t.update(extra)
    return t


def rules(p, root, cfg, used=frozenset()):
    """Every trigger the five rules see now (D3), in a fixed order. `used`: decision ids already in a dispatch (the
    answer rule leaves them out)."""
    cx = p.cx
    out = []
    # 1. a hand-off on a role's desk, not yet taken
    for r in cx.execute("SELECT id, title, owner, from_role, path, status_since, created FROM items "
                        "WHERE kind = 'handoff' AND status = 'backlog' AND owner IS NOT NULL AND owner != 'ceo' "
                        "ORDER BY id").fetchall():
        work = work_of(p, r["id"])
        frm = r["from_role"] or "?"
        task = r["title"] + (" (company/work/%s)" % work if work else "")
        what = ("Hand-off %s from %s: %s\nFile: company/%s\nTake it (`company handoff take %s`), do what it asks, fill "
                "its Result, and end with `company handoff done %s`." % (r["id"], frm, r["title"], r["path"] or "?",
                                                                         r["id"], r["id"]))
        out.append(_trig("handoff", "h:" + r["id"], r["owner"], r["id"], _epoch(r["status_since"] or r["created"]),
                         "hand-off from %s to %s: %s" % (frm, r["owner"], r["title"]), what, work=work,
                         title=r["title"], task_text=task))
    # 2. a feature's SPEC approved, no plan yet, no lead hand-off about it open
    for r in cx.execute("SELECT id, title, status_since FROM items WHERE kind = 'feature' AND status = 'approved' "
                        "ORDER BY id").fetchall():
        work = r["id"][2:]
        if os.path.exists(os.path.join(p.data, "work", work, "PLAN.md")):
            continue
        if cx.execute("SELECT 1 FROM items WHERE kind = 'handoff' AND owner = 'lead' AND parent = ? "
                      "AND status IN ('backlog', 'in_progress')", (r["id"],)).fetchone():
            continue
        out.append(_trig("approved", "a:%s:%s" % (r["id"], r["status_since"]), "lead", r["id"],
                         _epoch(r["status_since"]), "the CEO approved the SPEC of %s" % work,
                         "plan run: company/work/%s" % work, work=work, title=r["title"],
                         task_text="plan run: company/work/%s" % work))
    # 3. the last Run log line says `next: <X> · status: ok`
    for r in cx.execute("SELECT id, title FROM items WHERE kind = 'feature' AND coalesce(status, '') "
                        "NOT IN ('done', 'dropped') ORDER BY id").fetchall():
        work = r["id"][2:]
        line, mtime = last_runlog(p.data, work)
        m = NEXT_RE.search(line or "")
        if not m or m.group(2).lower() != "ok":
            continue
        nxt = re.sub(r"\s+run$", "", m.group(1).strip())
        out.append(_trig("runlog", "l:%s:%s" % (r["id"], _sha(line)), "lead", r["id"], mtime,
                         "PLAN.md Run log: next: %s" % nxt,
                         "%s run: company/work/%s (the last line of its PLAN.md Run log names it; read that line, "
                         "then the files)." % (nxt, work), work=work, title=r["title"],
                         task_text="%s run: company/work/%s" % (nxt, work)))
    # 4. the CEO answered a question: one start per (asker, item) round, when the whole round is answered (D19)
    hired = _hired(cfg)
    groups = {}
    for r in cx.execute("SELECT id, about, from_role, dkind, question, answer, closed FROM decisions "
                        "WHERE state = 'answered' AND by = 'ceo' AND to_role = 'ceo' "
                        "AND coalesce(dkind, 'other') != 'blocked' ORDER BY closed, id").fetchall():
        if r["id"] in used or r["from_role"] not in hired:
            continue
        if r["dkind"] == "spec" and (r["answer"] or "").strip().lower() == "approved":
            continue   # an approval goes to the lead (the hand-off v2_approve makes, or rule 2)
        groups.setdefault((r["from_role"], r["about"] or r["id"]), []).append(r)
    for (role, about), ds in sorted(groups.items()):
        ids = sorted(d["id"] for d in ds)
        item = about
        work = work_of(p, about) if about != ids[0] else None
        import state_cmds
        back = [d["id"] for d in ds if state_cmds._asked(p, d["id"])]
        what = "\n\n".join("Your question %s%s:\n%s\nThe CEO's answer%s:\n%s" % (
            d["id"], (" about " + d["about"]) if d["about"] else "", d["question"],
            " (a question back to you)" if d["id"] in back else "", d["answer"]) for d in ds)
        what += "\n\nContinue the work %s about with %s." % (("they are", "these answers") if len(ds) > 1
                                                            else ("it is", "that answer"))
        if back:
            what += ("\n\nThe CEO answered %s with a question: it is not settled. Reply in the same thread, with the "
                     "full text the CEO needs (each open question numbered, with its default): "
                     "`company reply <d-id> \"<reply>\"` (%s). Never reply only in chat or in a file; the CEO reads "
                     "the console." % ("these" if len(back) > 1 else "it", ", ".join(back)))
        hold = None
        if about != ids[0]:
            n = cx.execute("SELECT count(*) FROM decisions WHERE state = 'open' AND to_role = 'ceo' AND from_role = ? "
                           "AND about = ?", (role, about)).fetchone()[0]
            if n:
                hold = "waiting for %d more answers" % n
        out.append(_trig("answer", "q:" + _sha(",".join(ids)), role, item,
                         max(_epoch(d["closed"]) or 0 for d in ds),
                         "the CEO answered your question%s %s" % ("s" if len(ids) > 1 else "", ", ".join(ids)), what,
                         work=work, title=ds[0]["question"], decisions=ids, hold=hold,
                         task_text="answers to %s" % ", ".join(ids) + (" (company/work/%s)" % work if work else "")))
    # 5. a BLOCKED task answered (by the lead or the CEO), back to planned: the newest answer per task
    seen = set()
    for r in cx.execute("SELECT d.id, d.about, d.answer, d.by, d.closed FROM decisions d JOIN items i ON i.id = d.about "
                        "WHERE d.dkind = 'blocked' AND d.state = 'answered' AND i.status = 'planned' "
                        "ORDER BY d.closed DESC, d.id DESC").fetchall():
        m = TASK_RE.match(r["about"] or "")
        if not m or r["about"] in seen:
            continue
        seen.add(r["about"])
        work, tid = m.group(1), m.group(2)
        tf = os.path.join(root, "company", "work", work, "tasks", tid + ".md")
        tier, fam = task_tier(os.path.join(p.data, "work", work, "tasks", tid + ".md"))
        hold = None
        if not tier:
            last = cx.execute("SELECT tier FROM runs WHERE item = ? AND role = 'builder' AND tier IS NOT NULL "
                              "ORDER BY started DESC LIMIT 1", (r["about"],)).fetchone()
            tier = last["tier"] if last else None
            if not tier:
                hold = "no tier in %s" % tid
        out.append(_trig("unblocked", "b:" + r["id"], "builder", r["about"], _epoch(r["closed"]),
                         "%s answered BLOCKED %s" % (r["by"], tid),
                         "Your task %s was amended to answer your BLOCKED report (%s). Read the task file again in "
                         "full and do the task as it now says." % (tid, r["answer"]), work=work, task=tid,
                         title=tid, tier=tier, family=fam, task_file=tf, hold=hold))
    return out


# ---------- the ledger ----------
def ledger(p):
    """({key: [dispatch.started rows]}, {dispatch id: dispatch.ended data}); a row = data + id, ts, machine, item."""
    started, ended = {}, {}
    for r in p.cx.execute("SELECT id, ts, machine, item, type, data FROM events WHERE type IN ('dispatch.started', "
                          "'dispatch.ended') ORDER BY ts, id").fetchall():
        d = json.loads(r["data"])
        if r["type"] == "dispatch.started":
            started.setdefault(d.get("key"), []).append(dict(d, id=r["id"], ts=r["ts"], machine=r["machine"],
                                                             item=r["item"]))
        elif d.get("dispatch"):
            ended[d["dispatch"]] = d
    return started, ended


def attempt_of(rows, ended):
    """The attempt a key may start now: 1 (never started), 2 (started once and that one failed), or None."""
    if not rows:
        return 1
    if len(rows) == 1 and (ended.get(rows[0]["id"]) or {}).get("outcome") == "failed":
        return 2
    return None


def dispatch_runs(p):
    """{dispatch id: [run ids]} from the run.started events that carry a `dispatch`."""
    out = {}
    for r in p.cx.execute("SELECT data FROM events WHERE type = 'run.started' AND data LIKE '%\"dispatch\"%'"):
        d = json.loads(r[0])
        did = (d.get("dispatch") or {}).get("id")
        if did:
            out.setdefault(did, []).append(d.get("run"))
    return out


def open_work(p, now, started, ended, runs_of):
    """What runs now: [{role, work, item, family, dispatch}] — open runs (running / stalled / remote) and dispatches
    not ended whose run has not started yet (so the gap between a start and its run.started never starts twice)."""
    states = watcher.run_states(p, now)
    out, carried = [], set()
    for rid, s in states.items():
        if s["state"] not in OPEN_STATES:
            continue
        r = p.cx.execute("SELECT role, work, item, family FROM runs WHERE id = ?", (rid,)).fetchone()
        did = next((d for d, rs in runs_of.items() if rid in rs), None)
        carried.add(did)
        out.append({"run": rid, "role": r["role"], "work": r["work"], "item": r["item"], "family": r["family"],
                    "dispatch": did})
    for rows in started.values():
        for row in rows:
            if row["id"] in ended or row["id"] in carried:
                continue
            if any(rid in states and states[rid]["state"] not in OPEN_STATES for rid in runs_of.get(row["id"], [])):
                continue   # its run is over; judge() closes it
            out.append({"run": None, "role": row.get("role"), "work": row.get("work"), "item": row.get("item"),
                        "family": row.get("family"), "dispatch": row["id"]})
    return out


def today_count(started, now):
    day = datetime.datetime.fromtimestamp(now).date()
    n = 0
    for rows in started.values():
        for row in rows:
            e = _epoch(row["ts"])
            if e is not None and datetime.datetime.fromtimestamp(e).date() == day:
                n += 1
    return n


# ---------- guards and limits ----------
def check(p, cfg, dcfg, trig, open_, picked, quotas, today):
    """None when `trig` may start now, else the hold text (D7 guards, then D8 limits, in that order)."""
    role = trig["role"]
    if trig.get("hold"):
        return trig["hold"]
    if role not in _hired(cfg):
        return "%s is not hired" % role
    if role in dcfg["never"]:
        return "the dispatcher never starts %s" % role
    for o in open_:
        if o["role"] == role and ((trig["work"] and o["work"] == trig["work"]) or o["item"] == trig["item"]):
            return "%s is already working on %s" % (role, trig["work"] or trig["item"])
    if p.cx.execute("SELECT 1 FROM decisions WHERE state = 'open' AND about = ? AND question LIKE ?",
                    (trig["item"], ASK_PREFIX + "%")).fetchone():
        return "waiting for the CEO (the dispatcher asked about %s)" % trig["item"]
    for t in picked:
        if t["role"] == role and ((trig["work"] and t["work"] == trig["work"]) or t["item"] == trig["item"]):
            return "%s starts on %s already" % (role, trig["work"] or trig["item"])
    busy = len(open_) + len(picked)
    if busy >= dcfg["max_runs"]:
        return "%d runs at once (limit %d)" % (busy, dcfg["max_runs"])
    fam = trig.get("seat_family")
    if fam:
        n = sum(1 for o in open_ if o.get("family") == fam) + sum(1 for t in picked if t.get("seat_family") == fam)
        if n >= dcfg["max_per_family"]:
            return "%d runs on %s (limit %d)" % (n, fam, dcfg["max_per_family"])
        q = quotas.get(fam) or {}
        if q.get("down"):
            return "%s is down" % fam
        if q.get("percent") is not None and q["percent"] >= dcfg["quota_stop"]:
            return "%s quota at %s%% (stop at %d%%)" % (fam, q["percent"], dcfg["quota_stop"])
    if today + len(picked) >= dcfg["daily_cap"]:
        return "%d dispatched runs today (cap %d)" % (today + len(picked), dcfg["daily_cap"])
    return None


# ---------- starting a run ----------
def workdir_for(p, root, trig):
    """D9: builder → the last run's workdir on that task, else the last lead run's on its work; lead → the last lead
    run's on its work; else (and when that folder is gone) the main checkout."""
    cx = p.cx
    rows = []
    if trig["role"] == "builder":
        rows.append(cx.execute("SELECT workdir FROM runs WHERE item = ? AND workdir IS NOT NULL ORDER BY started DESC "
                               "LIMIT 1", (trig["item"],)).fetchone())
    if trig["role"] in ("builder", "lead") and trig["work"]:
        rows.append(cx.execute("SELECT workdir FROM runs WHERE work = ? AND role = 'lead' AND workdir IS NOT NULL "
                               "ORDER BY started DESC LIMIT 1", (trig["work"],)).fetchone())
    for r in rows:
        if r is not None and os.path.isdir(r["workdir"]):
            return r["workdir"]
    return root


def brief(p, trig, did, when):
    """The brief (templates/DISPATCH.md) for one start."""
    with open(TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    ending = ENDING.get(trig["role"], ENDING_OTHER).format(task=trig.get("task") or "<Txx>")
    return tpl.format(role=trig["role"], product=p.product, machine=p.machine["name"], when=when, dispatch=did,
                      why=trig["why"], item=trig["item"],
                      work_line=("\nWork folder: company/work/%s" % trig["work"]) if trig["work"] else "",
                      what=trig["what"], ending=ending)


def command(trig, brief_path, did, workdir):
    """The shell line of one start (D13): exactly `company run <role>` of this kit, without the starter's run
    variables."""
    args = [COMPANY_BIN, "run", trig["role"]]
    if trig["role"] == "builder" and trig.get("tier"):
        args += ["--tier", trig["tier"]]
    if trig["role"] == "builder" and trig.get("family"):
        args += ["--family", trig["family"]]
    if trig.get("task_file"):
        args += ["--task-file", trig["task_file"]]
    else:
        args += ["--task", trig.get("task_text") or trig["what"]]
    args += ["--brief", brief_path, "--dispatch", did, "--workdir", workdir]
    if compat.IS_WIN:  # an argv (no shell); spawn_job drops the starter's run variables (RUN_VARS)
        return compat.python_cmd() + args
    return ("env -u COMPANY_RUN -u COMPANY_ROLE -u COMPANY_WORK -u COMPANY_TASK "
            "-u SIRB_RUN -u SIRB_ROLE -u SIRB_WORK -u SIRB_TASK " + " ".join(shlex.quote(a) for a in args))


def start(p, root, trig, attempt, spawn, now=None):
    """Record the start (dispatch.started, before anything runs: a crash after it is a failed start, never a double
    one), write the brief, spawn the run. Returns the dispatch id."""
    workdir = workdir_for(p, root, trig)
    line, _ = last_runlog(p.data, trig["work"]) if trig["role"] == "lead" and trig["work"] else (None, None)
    data = {"key": trig["key"], "rule": trig["rule"], "role": trig["role"], "work": trig["work"],
            "task": trig.get("task"), "why": trig["why"], "attempt": attempt, "runlog": line, "workdir": workdir,
            "family": trig.get("seat_family")}
    if trig.get("decisions"):
        data["decisions"] = trig["decisions"]
    item = trig["item"] if events.ITEM_RE.match(trig["item"] or "") else "f-" + (trig["work"] or "unknown")
    ev = p.write("dispatch.started", item, data, actor="system")
    did = ev["id"]
    d = state_dir(p)
    os.makedirs(d, exist_ok=True)
    bpath = os.path.join(d, did + ".md")
    when = datetime.datetime.fromtimestamp(now or time.time()).strftime("%Y-%m-%d %H:%M")
    with open(bpath, "w", encoding="utf-8") as f:
        f.write(brief(p, trig, did, when))
    spawn(command(trig, bpath, did, workdir), os.path.join(d, did + ".log"), root)
    return did


RUN_VARS = ("COMPANY_RUN", "COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK",
            "SIRB_RUN", "SIRB_ROLE", "SIRB_WORK", "SIRB_TASK")


def spawn_job(cmd, log, cwd):
    """The real start: a detached job (jobs.start), so the run outlives the console. An argv (Windows) runs without
    the starter's run variables, as `env -u` does in the POSIX line."""
    e = _env.mirror(dict(os.environ))
    if isinstance(cmd, list):
        return jobs.start(cmd, log=log, cwd=cwd, env={k: v for k, v in e.items() if k not in RUN_VARS})
    return jobs.start(cmd, log=log, cwd=cwd, env=e)


# ---------- judging what ended ----------
def _job_done(log):
    """(ended, exit code or None) of the job on `log`; (False, None) while it runs; (True, None) with no record."""
    rec = jobs.load(log)
    if rec is None:
        return None, None
    code = jobs.read_exit(rec)
    if code is not None:
        return True, code
    if jobs.running(rec):
        return False, None
    # it may have ended between the two reads: the wrapper writes the exit file before it exits (as jobs.wait)
    return True, jobs.read_exit(rec)


def judge(p, now=None):
    """Close this machine's dispatches whose run is over: dispatch.ended ok | stuck | failed | stopped, and for stuck
    and failed-twice a question to the CEO from the role (D10). Returns [(dispatch id, outcome)]."""
    import state_cmds
    now = time.time() if now is None else now
    me = p.machine["id"]
    started, ended = ledger(p)
    runs_of = dispatch_runs(p)
    out = []
    for rows in started.values():
        for row in rows:
            did = row["id"]
            if did in ended or row["machine"] != me:
                continue
            age = now - (_epoch(row["ts"]) or now)
            done, code = _job_done(os.path.join(state_dir(p), did + ".log"))
            rids = [r for r in runs_of.get(did, []) if r]
            rr = [p.cx.execute("SELECT ended, exit, lost FROM runs WHERE id = ?", (r,)).fetchone() for r in rids]
            if done is None:            # no job record: the start never happened (crash between event and spawn)
                if age < START_S:
                    continue
                outcome = "failed"
            elif not done:
                continue
            elif any(r is None or (r["ended"] is None and r["lost"] is None) for r in rr):
                continue                # the job is over but its run is not closed yet; the watcher closes it
            elif code != 0 or not rr or any(r["lost"] for r in rr) or any((r["exit"] or 0) != 0 for r in rr):
                outcome = "failed"
            elif _quiet(p, row):
                outcome = "stuck"
            else:
                outcome = "ok"
            if outcome == "failed" and row.get("attempt") == 2:
                outcome = "stopped"
            p.write("dispatch.ended", row["item"], {"dispatch": did, "outcome": outcome, "exit": code, "runs": rids},
                    actor="system")
            if outcome in ("stuck", "stopped"):
                _ask(p, state_cmds, row, outcome, did)
            out.append((did, outcome))
    return out


def _quiet(p, row):
    """True when the dispatched run recorded nothing: no event by its role since the start other than run / sync /
    dispatch ones, and (a lead run with a work folder) the last Run log line unchanged."""
    q = p.cx.execute("SELECT type FROM events WHERE actor = ? AND ts > ?", (row["role"], row["ts"])).fetchall()
    if any(not r["type"].startswith(QUIET) for r in q):
        return False
    if row["role"] == "lead" and row.get("work"):
        line, _ = last_runlog(p.data, row["work"])
        if line != row.get("runlog"):
            return False
    return True


def _ask(p, state_cmds, row, outcome, did):
    item = row["item"]
    it = state_cmds.get(p, item)
    about = item if it and it.get("kind") else None
    log = os.path.join(state_dir(p), did + ".log")
    if outcome == "stuck":
        q = ("%s stuck after %s run on %s (%s): it ended without recording anything. Answer with what %s should do "
             "next; your answer starts it again." % (ASK_PREFIX, row["role"], item, row.get("why"), row["role"]))
    else:
        q = ("%s %s failed twice on %s (%s). Log: %s. Answer to let it try again."
             % (ASK_PREFIX, row["role"], item, row.get("why"), log))
    try:
        state_cmds.ask(p, "ceo", q[:state_cmds.TEXT_MAX], row["role"], about=about, check_role=False)
    except Exception as e:
        print("[company serve] dispatcher: could not ask the CEO about %s: %s" % (item, e), file=sys.stderr,
              flush=True)


# ---------- one round ----------
def default_family(cfg, role, tier, family):
    """The family of the seat `company run <role>` would take (None when it cannot be worked out)."""
    try:
        import api
        return api.cli().resolve(cfg, role, tier, family=family).get("family")
    except BaseException:
        return None


def default_quotas():
    """{family: {"percent", "down"}} from the quota view."""
    try:
        import api
        rows, _ = api.quotas_view(api.cli())
        return {r["family"]: r for r in rows}
    except BaseException:
        return {}


def plan(p, root, cfg, now=None, family_of=default_family, quotas=None, settle_s=SETTLE_S):
    """What one tick would do now, writing nothing: {"mode", "start": [triggers], "held": [...], "before": n,
    "open": [...], "today": n}. `company dispatch plan` prints it; tick() acts on it."""
    now = time.time() if now is None else now
    dcfg = config(cfg)
    started, ended = ledger(p)
    # decisions already in a dispatch, except one that failed once: its key may start once more (attempt 2, D10)
    used = {d for rows in started.values() if attempt_of(rows, ended) != 2 for row in rows
            for d in (row.get("decisions") or [])}
    runs_of = dispatch_runs(p)
    open_ = open_work(p, now, started, ended, runs_of)
    today = today_count(started, now)
    qs = default_quotas() if quotas is None else quotas
    since = _epoch(dcfg["since"]) if dcfg["since"] else None
    picked, held, before = [], [], 0
    for trig in rules(p, root, cfg, used):
        att = attempt_of(started.get(trig["key"]), ended)
        if att is None:
            continue
        # settle_s 0 = no wait: Windows may stamp a file just written a fraction of a microsecond after time.time()
        if settle_s > 0 and trig["newest"] is not None and now - trig["newest"] < settle_s:
            continue
        if since is not None and att == 1 and trig["newest"] is not None and trig["newest"] <= since:
            before += 1
            continue
        trig["attempt"] = att
        trig["seat_family"] = family_of(cfg, trig["role"], trig.get("tier"), trig.get("family"))
        why = check(p, cfg, dcfg, trig, open_, picked, qs, today)
        if why:
            held.append(dict(trig, held=why))
        else:
            picked.append(trig)
    return {"mode": dcfg["mode"], "config": dcfg, "start": picked, "held": held, "before": before, "open": open_,
            "today": today}


def load_cfg(root, fallback=None):
    try:
        with open(os.path.join(root, "company", "company.yml")) as f:
            return yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return fallback or {}


class Dispatcher:
    """The dispatcher of one product (`root`: its main checkout). start() runs tick() every `tick_s` in a daemon
    thread with its own DB connection; stop() ends it. Only the holder of the product's dispatch lock starts runs."""

    def __init__(self, root, cfg, tick_s=TICK_S, on_busy=None, spawn=spawn_job, family_of=default_family,
                 quotas=None, settle_s=SETTLE_S):
        self.root, self.cfg = root, cfg
        self.tick_s, self.on_busy, self.spawn = tick_s, on_busy, spawn
        self.family_of, self.quotas, self.settle_s = family_of, quotas, settle_s
        self.p = None
        self._lock = None
        self._stop = threading.Event()
        self._thread = None

    def product(self):
        if self.p is None:
            self.p = state.for_root(self.root, self.cfg)
        return self.p

    def holds_lock(self):
        """Take the product's dispatch lock (non-blocking, held for this object's life). False: another process
        dispatches this product."""
        if self._lock is not None:
            return True
        d = state_dir(self.product())
        os.makedirs(d, exist_ok=True)
        f = open(os.path.join(d, "lock"), "a")
        try:
            got = compat.lock(f, blocking=False)
        except OSError:
            got = False
        if not got:
            f.close()
            return False
        self._lock = f
        return True

    def release(self):
        if self._lock is not None:
            try:
                compat.unlock(self._lock)
            finally:
                self._lock.close()
                self._lock = None

    def tick(self, now=None):
        """One round: judge, then start what the rules and limits allow. Returns {"started", "held", "ended",
        "here"}; {} when the product has no event log yet."""
        p = self.product()
        if not p.has_data():
            return {}
        now = time.time() if now is None else now
        cfg = load_cfg(self.root, self.cfg)
        here = self.holds_lock()
        out = {"started": [], "held": [], "ended": [], "here": here}
        if not here:
            return out
        p.ingest()
        out["ended"] = judge(p, now)
        pl = plan(p, self.root, cfg, now, self.family_of, self.quotas, self.settle_s)
        dcfg = pl["config"]
        mine = not dcfg["machine"] or dcfg["machine"] == p.machine["id"]
        running = list(pl["open"])
        if dcfg["mode"] == "on" and mine:
            for trig in pl["start"]:
                did = start(p, self.root, trig, trig["attempt"], self.spawn, now)
                out["started"].append(dict(trig, dispatch=did))
                running.append({"run": None, "role": trig["role"], "work": trig["work"], "item": trig["item"],
                                "family": trig.get("seat_family"), "dispatch": did})
        out["held"] = pl["held"] if dcfg["mode"] == "on" and mine else []
        self._write_status(p, now, dcfg, mine, pl, running, out)
        busy = running or out["held"]
        if self.on_busy and busy and (dcfg["mode"] == "on" or (dcfg["mode"] == "pause" and running)):
            self.on_busy()
        return out

    def _write_status(self, p, now, dcfg, mine, pl, running, out):
        started, _ = ledger(p)
        stuck = [{"decision": r["id"], "item": r["about"], "question": r["question"]} for r in p.cx.execute(
            "SELECT id, about, question FROM decisions WHERE state = 'open' AND to_role = 'ceo' AND question LIKE ? "
            "ORDER BY opened", (ASK_PREFIX + "%",)).fetchall()]
        st = {"ticked": events.now_ts(datetime.datetime.fromtimestamp(now, datetime.timezone.utc)),
              "machine": dcfg["machine"], "here": mine, "mode": dcfg["mode"],
              "today": today_count(started, now), "running": [
                  {"dispatch": r["dispatch"], "run": r["run"], "role": r["role"], "item": r["item"],
                   "work": r["work"]} for r in running],
              "held": [{"key": t["key"], "rule": t["rule"], "role": t["role"], "item": t["item"], "title": t["title"],
                        "why": t["held"]} for t in out["held"]],
              "before": pl["before"] if dcfg["mode"] == "on" else 0, "stuck": stuck}
        path = status_path(p)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f, indent=1, sort_keys=True)
        os.replace(tmp, path)

    def _loop(self):
        try:
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception as e:  # one bad round never ends the dispatcher
                    print("[company serve] dispatcher: %s" % e, file=sys.stderr, flush=True)
                self._stop.wait(self.tick_s)
        finally:
            self.release()
            if self.p is not None:
                self.p.close()

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="company-dispatcher", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout=10):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
