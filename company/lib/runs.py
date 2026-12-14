"""Which `company run`s are still alive (work folder 2026-10-21-dashboard-stale-runs).

A run writes a `started` row in RUNS.md and, when it ends, a finishing row. A run killed from outside (the
orchestrator, a shell time limit, a closed session) never writes the second row. So `company run` records, for each
`started` row, its own PID, host and process start time in company/.dispatch/run-pids.jsonl (main checkout,
git-ignored with .dispatch). From that this module tells which open rows still run, and `reconcile` appends a
`stopped (no exit recorded; started <when>)` row for each dead one, so the log itself closes it. It never rewrites
a row.
"""
import json
import os
import re
import socket
import subprocess
from datetime import datetime, timedelta

import compat

ROW = re.compile(r"^\| (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \| "
                 r"`?([^|`]+?)`? \| ([^|]+?) \|(?: ([^|]*?) \|)?\s*$")  # same as progress._RUN_ROW
SIDECAR = os.path.join("company", ".dispatch", "run-pids.jsonl")
STOPPED = "stopped (no exit recorded; started %s)"
_STOPPED_AT = re.compile(r"^stopped \(no exit recorded; started (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\)")
_MIN = re.compile(r"\b(\d+) min\b")
_C = dict(os.environ, LC_ALL="C", LANG="C")  # `ps` prints lstart in the user's locale otherwise


def sidecar_path(main):
    return os.path.join(main, SIDECAR)


def _lstart(pid):
    """The process's start time as `ps` prints it in the C locale, spaces normalised ('' when ps fails).
    Windows: its creation time (compat.started_at) as a decimal string ('' when it is gone)."""
    if compat.IS_WIN:
        t = compat.started_at(pid)
        return "" if t is None else str(t)
    try:
        out = subprocess.run(["ps", "-ww", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                             env=_C, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(out.split())


def record(main, row, pid=None):
    """Remember which process wrote this `started` row (its exact text, no newline). Best effort: never raises."""
    pid = pid or os.getpid()
    rec = {"row": row, "pid": pid, "host": socket.gethostname(), "lstart": _lstart(pid)}
    try:
        p = sidecar_path(main)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def load(main):
    """{started row text: [records]} from the sidecar ({} when it is missing; bad lines are skipped)."""
    out = {}
    try:
        with open(sidecar_path(main), errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and isinstance(rec.get("row"), str):
                    out.setdefault(rec["row"], []).append(rec)
    except OSError:
        pass
    return out


def processes():
    """{pid: (lstart, command)} of every process on this machine from one `ps` call; None when ps cannot run.
    Windows: every pid with its creation time (as _lstart) and an empty command; None when the list fails."""
    if compat.IS_WIN:
        ids = compat.pids()
        if ids is None:
            return None
        out = {}
        for pid in ids:
            t = compat.started_at(pid)
            out[pid] = ("" if t is None else str(t), "")
        return out
    try:
        r = subprocess.run(["ps", "-axww", "-o", "pid=,lstart=,command="], capture_output=True, text=True,
                           env=_C, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out = {}
    for line in r.stdout.splitlines():
        parts = line.split(None, 6)
        if len(parts) < 6 or not parts[0].isdigit():
            continue
        out[int(parts[0])] = (" ".join(parts[1:6]), parts[6] if len(parts) > 6 else "")
    return out


def _legacy(role, workdir, procs):
    """A row written before PIDs were recorded: 'running' when a `company run <role> --workdir <its workdir>`
    process lives, or the tool process `company run` starts for it (`cd <workdir> && claude|opencode|agy …`);
    'unknown' when only a `company run <role>` without --workdir lives (its directory is not in its command
    line); 'stopped' otherwise."""
    want = workdir.rstrip("/")
    tool = re.compile(r"(?:^|[\s;&(])cd\s+['\"]?" + re.escape(want) + r"/?['\"]?\s*&&\s*(?:\S*/)?(?:claude|opencode|agy)(?:\s|$)")
    vague = False
    for _, cmd in procs.values():
        if tool.search(cmd):
            return "running"
        t = cmd.split()
        for i in range(1, len(t) - 1):
            if t[i] != "run" or t[i + 1] != role or not any(os.path.basename(x) == "company" for x in t[:i]):
                continue
            wd = None
            for j, x in enumerate(t):
                if x == "--workdir" and j + 1 < len(t):
                    wd = t[j + 1]
                elif x.startswith("--workdir="):
                    wd = x[len("--workdir="):]
            if wd is None:
                vague = True
            elif wd.strip("'\"").rstrip("/") == want:
                return "running"
    return "unknown" if vague else "stopped"


def state(row, role, workdir, recs, procs, host=None):
    """'running', 'stopped' or 'unknown' for an open `started` row. `recs`: its sidecar records (or None);
    `procs`: processes() (None: unknown). Running when a recorded process is proven alive, or (a row with no
    record) its `company run` or tool process lives for its workdir; stopped when every record is from this host
    and its process is gone, or the row has no record and no such process lives; unknown otherwise (no ps,
    another host, a row with no record whose only match is a `company run <role>` without --workdir)."""
    if procs is None:
        return "unknown"
    if not recs:
        return _legacy(role, workdir, procs)
    host = host or socket.gethostname()
    other_host = False
    for rec in recs:
        if rec.get("host") != host:
            other_host = True
            continue
        p = procs.get(rec.get("pid"))
        if p and (not rec.get("lstart") or p[0] == rec["lstart"]):
            return "running"
    return "unknown" if other_host else "stopped"


def _read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def open_rows(paths):
    """The `started` rows of these RUNS.md files that no later row closes, oldest first. A line found in several
    files counts once. Each: {when (datetime), role, seat, work (slug, trailing `._-` cut), cell_work (the cell as
    written), workdir, row (the line), files (the paths holding it)}. Within one (role, seat, work, workdir):
    `stopped (no exit recorded; started X)` closes the start at X; `exit …, N min` closes the open start nearest
    to its own time minus N minutes; any other row closes the oldest open start."""
    files, order = {}, []
    for p in paths:
        for line in _read(p).splitlines():
            if not ROW.match(line):
                continue
            if line not in files:
                files[line] = []
                order.append(line)
            if p not in files[line]:
                files[line].append(p)
    rows = []
    for line in order:
        when, role, seat, work, workdir, result = (g.strip() for g in ROW.match(line).groups()[:6])
        try:
            t = datetime.strptime(when, "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        rows.append((t, line, role, seat, work, workdir, result))
    rows.sort(key=lambda r: r[0])  # stable: rows of the same minute keep their order
    groups = {}
    for t, line, role, seat, work, workdir, result in rows:
        slug = work.rstrip("._-")  # older rows kept the sentence's full stop after the slug
        g = groups.setdefault((role, seat, slug, workdir), [])
        if result == "started":
            g.append({"when": t, "role": role, "seat": seat, "work": slug, "cell_work": work, "workdir": workdir,
                      "row": line, "files": files[line]})
            continue
        if not g:
            continue
        pick = None
        m = _STOPPED_AT.match(result)
        if m:
            pick = next((s for s in g if s["when"].strftime("%Y-%m-%d %H:%M") == m.group(1)), None)
        elif result.startswith("exit"):
            mm = _MIN.search(result)
            cands = [s for s in g if s["when"] <= t]
            if mm and cands:
                target = t - timedelta(minutes=int(mm.group(1)))
                pick = min(cands, key=lambda s: abs(s["when"] - target))
        g.remove(pick or g[0])
    out = [s for g in groups.values() for s in g]
    out.sort(key=lambda s: s["when"])
    return out


def judge(rows, main, procs, host=None):
    """Sets 'state' on each open row (sidecar records from the main checkout `main`). Returns the rows."""
    recs = load(main)
    for r in rows:
        r["state"] = state(r["row"], r["role"], r["workdir"], recs.get(r["row"]), procs, host)
    return rows


def run_paths(main):
    """The central log and every work folder's RUNS.md in the main checkout `main`."""
    paths = [os.path.join(main, "company", ".dispatch", "RUNS.md")]
    work = os.path.join(main, "company", "work")
    try:
        names = sorted(os.listdir(work))
    except OSError:
        names = []
    for n in names:
        p = os.path.join(work, n, "RUNS.md")
        if os.path.isfile(p):
            paths.append(p)
    return paths


def reconcile(main, now=None, dry=False, host=None):
    """For every open row of `main`'s logs whose process is gone, append
    `| <now> | role | seat | work | `workdir` | stopped (no exit recorded; started X) | – |` to each file that holds
    its `started` row. Returns those rows, each with 'line' (the row appended, or that would be with dry=True).
    Changes nothing when `ps` cannot run."""
    procs = processes()
    if procs is None:
        return []
    now = now or datetime.now()
    out = [r for r in judge(open_rows(run_paths(main)), main, procs, host) if r["state"] == "stopped"]
    for r in out:
        r["line"] = "| %s | %s | %s | %s | `%s` | %s | – |" % (
            now.strftime("%Y-%m-%d %H:%M"), r["role"], r["seat"], r["cell_work"], r["workdir"],
            STOPPED % r["when"].strftime("%Y-%m-%d %H:%M"))
        if not dry:
            for p in r["files"]:
                with open(p, "a") as f:
                    f.write(r["line"] + "\n")
    return out
