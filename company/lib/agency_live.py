"""The media agency's live runs, for the live floor's crew (work folder 2026-11-25-company-floor-crew).

`agency run` keeps one record per run while its model works: `<agency home>/runs/<pid>.json`, written before the
model starts and removed when the run ends (also on SIGTERM and SIGHUP); the folder ignores itself in git. A run
killed outright leaves its record behind; the record's process identity (pid, start time and boot, as `company bg`
keeps them in jobs.py) tells that it is gone, so it drops off the floor all the same. The console only reads these
records: `crew_runs()` gives the live runs of the client the product's media seat is contracted to, shaped like the
desks' run rows, and nothing when the agency module is off or no contract names an agency and a client."""
import datetime
import json
import os
import re

import yaml

import compat
import jobs
import watcher

RUNS = "runs"
NAME = re.compile(r"\d{1,10}\.json")
ROLE = re.compile(r"[a-z][a-z0-9-]{0,39}")
HEADING = re.compile(r"\s{0,3}#{1,6}\s+(.+?)(?:\s+#+)?\s*")  # a closing run of #s needs a space before it (CommonMark)
TASK = re.compile(r"(?:^|/)agency/work/([^/]+)/tasks/([^/]+)\.md$")
FROM = re.compile(r"(?:^|·)\s*From:\s*([^·]*?)\s*(?=·|$)")  # BRIEF.md: `Client: <slug> · From: <who> · Created: …`
ITEM = re.compile(r"(?<![0-9a-z-])([a-z]-[0-9a-z][0-9a-z-]{2,159})")  # a hand-off / item id: `h-2026-11-25-…`, `f-<slug>`
CEO = ("owner", "ceo", "you")
TEXT_MAX = 200
_FETCH = object()


def runs_dir(home):
    return os.path.join(home, RUNS)


def heading(path):
    """The first markdown heading in the file's first 200 lines (`# AS03: the hook` → `AS03: the hook`), or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= 200:
                    break
                m = HEADING.fullmatch(line.rstrip("\r\n"))
                if m:
                    return m.group(1)[:TEXT_MAX]
    except OSError:
        pass
    return None


def brief_from(path):
    """The brief's `From:` value (the header line of BRIEF.md, first 30 lines), or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= 30:
                    break
                m = FROM.search(line.rstrip("\r\n"))
                if m and m.group(1):
                    return m.group(1)[:TEXT_MAX]
    except OSError:
        pass
    return None


def _who(word):
    """`owner` / `ceo` / `you` → "ceo"; a company role id → itself; anything else (media itself, an id) → None."""
    w = (word or "").strip().lower()
    if w in CEO:
        return "ceo"
    if w == "media" or not ROLE.fullmatch(w) or ITEM.fullmatch(w):
        return None
    return w


def requester(raw, from_of=None):
    """Who asked for a brief, for media's line on the floor (the CEO, 2026-11-25): "ceo", a company role, or None
    (unknown: the floor falls back to media's org-chart line). `raw`: the brief's From: value: `owner`, `<role>`,
    or one naming a hand-off or item (`qa (h-2026-11-25-…)`), whose from-role wins: from_of(id) → that item's
    from_role in the product's state, or None."""
    s = (raw or "").strip().lower()
    if not s:
        return None
    m = ITEM.search(s)
    if m and from_of:
        try:
            who = _who(str(from_of(m.group(1)) or ""))
        except Exception:  # noqa: BLE001 - a state read never breaks the desks
            who = None
        if who:
            return who
    return _who(re.split(r"[\s(,;:]", s, 1)[0])


# ---------- the writer (`agency run`) ----------
def start(home, role, client, seat, task_file=None, task=None, workdir=None, now=None):
    """Write this process's record; returns its path (give it to end()). Never raises: a run is never stopped
    because the floor cannot see it."""
    pid = os.getpid()
    now = now or datetime.datetime.now(datetime.timezone.utc)
    rec = {"v": 1, "pid": pid, "lstart": None if compat.IS_WIN else jobs.start_time(pid),
           "ctime": compat.started_at(pid), "boot": None if compat.IS_WIN else jobs.boot_id(),
           "role": role, "client": client, "task_file": os.path.abspath(task_file) if task_file else None,
           "title": (heading(task_file) if task_file else (task or "").strip().splitlines()[0][:TEXT_MAX]
                     if (task or "").strip() else None),
           "workdir": workdir, "provider": seat.get("provider"), "family": seat.get("family"),
           "model_id": seat.get("model_id"), "tier": seat.get("tier"),
           "started": now.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
    path = os.path.join(runs_dir(home), "%d.json" % pid)
    try:
        os.makedirs(runs_dir(home), exist_ok=True)
        ign = os.path.join(runs_dir(home), ".gitignore")  # the agency home is a git repo: these never get committed
        if not os.path.exists(ign):
            with open(ign, "w") as f:
                f.write("*\n")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        return None
    return path


def end(path):
    """Remove the record start() wrote (gone already is fine)."""
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


# ---------- the reader (the console; read-only) ----------
def contract(cfg, root):
    """(agency home, client slug) of the product's media seat under contract, or None: the agency module is off
    (company.yml `modules: {agency: false}`), the media seat has no contract, or the contract names no agency or
    client."""
    mods = cfg.get("modules") or {}
    if "agency" in mods and not mods["agency"]:
        return None
    rel = ((cfg.get("roles") or {}).get("media") or {}).get("contract")
    if not rel or not root:
        return None
    path = rel if os.path.isabs(rel) else os.path.join(root, rel)
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict) or not data.get("agency") or not data.get("client"):
        return None
    return os.path.expanduser(str(data["agency"])), str(data["client"])


def alive(rec, procs=None, boot=None):
    """True while the process that wrote `rec` still runs: same pid, same start time (a reused pid is not it), same
    boot. `procs`: jobs.processes() (None: `ps` could not run, then the pid alone decides)."""
    pid = rec.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if compat.IS_WIN:
        return compat.pid_alive(pid) and (not rec.get("ctime") or compat.started_at(pid) == rec["ctime"])
    if rec.get("boot") and boot and boot != rec["boot"]:
        return False
    if procs is None:
        return watcher.pid_alive(pid)
    row = [p for p in procs if p[0] == pid]
    if not row or row[0][2].startswith("Z"):
        return False
    return not rec.get("lstart") or row[0][3] == rec["lstart"]


def row(rec, client):
    """One live record as a desks run row (state_views.desks; the floor reads it like a company run's)."""
    tf = rec.get("task_file") or ""
    m = TASK.search(tf.replace("\\", "/")) if tf else None
    work, task = (m.group(1), m.group(2)) if m else (None, os.path.splitext(os.path.basename(tf))[0] or None)
    title = (heading(tf) if tf else None) or rec.get("title") or task
    bf = os.path.join(os.path.dirname(os.path.dirname(tf)), "BRIEF.md") if m else None
    brief, frm = (heading(bf), brief_from(bf)) if bf else (None, None)
    return {"run": "crew-%d" % rec["pid"], "role": "crew:" + rec["role"], "task": task, "item": None, "title": title,
            "work": work, "seat": "%s · %s" % (rec.get("provider") or "?", rec.get("model_id") or "?"),
            "tier": rec.get("tier"), "state": "running", "last_seen_s": None, "started": rec.get("started"),
            "machine_name": None, "family": rec.get("family"), "phase": None, "prepare": False, "dispatch": None,
            "crew": True, "client": client, "brief": brief, "brief_from": frm,
            "requester": requester(frm)}


def crew_runs(cfg, root, procs=_FETCH, boot=_FETCH):
    """The agency's live runs for this product's client, oldest first (desks run rows, role `crew:<agency role>`).
    Reads `<agency home>/runs/` only; finished, killed and other clients' runs are left out."""
    c = contract(cfg, root)
    if not c:
        return []
    home, client = c
    try:
        names = sorted(n for n in os.listdir(runs_dir(home)) if NAME.fullmatch(n))
    except OSError:
        return []
    recs = []
    for n in names:
        try:
            with open(os.path.join(runs_dir(home), n), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("client") == client and ROLE.fullmatch(str(rec.get("role") or "")):
            recs.append(rec)
    if not recs:
        return []
    if not compat.IS_WIN:
        procs = jobs.processes() if procs is _FETCH else procs
        boot = jobs.boot_id() if boot is _FETCH else boot
    else:
        procs = boot = None
    out = [row(r, client) for r in recs if alive(r, procs, boot)]
    return sorted(out, key=lambda r: (r["started"] or "", r["run"]))
