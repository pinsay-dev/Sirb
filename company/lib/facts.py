"""An item's stage follows the facts (`state: v2`): an open feature moves forward by itself when its files or its git
history say so, instead of waiting for a role to record it. Facts, strongest first:
  1. its REQUEST.md says `Status: done` in its first 15 lines            → done
  2. its QA.md has a `Verdict|Result|Status: PASS|passed|APPROVE` line    → done
  3. its PLAN.md Run log's last line ends `status: done`                  → qa
  4. a `task/<x>` branch its PLAN.md names (or a run's worktree is on) is merged into main → qa
  5. every task child is done or dropped (at least one)                   → review
A fact only moves an item forward (ORDER), never touches done or dropped; blocked and waiting_ceo move only to done.
Each move is an `item.status` with `note: "fact: <reason>"`, `auto: true`, actor `system`.
Also the one-time cleanup: a table of old open items (`company items cleanup --out`) and loading a proposal back as
suggestions the owner confirms (`--load`)."""
import datetime
import os
import json
import re
import subprocess
import sys

ORDER = ("backlog", "spec", "approved", "planned", "in_progress", "review", "qa", "done")
OPEN = ("backlog", "spec", "approved", "planned", "in_progress", "review", "qa", "blocked", "waiting_ceo")
_QA_PASS = re.compile(r"^\W*(?:Verdict|Result|Status)\s*:\s*\**\s*(?:PASS|passed|APPROVE)\b", re.I | re.M)
_RUNLOG_DONE = re.compile(r"status:\s*done\s*$", re.I)
_BRANCH = re.compile(r"\btask/[\w./-]+")


def _read(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read() if limit is None else f.read(limit)
    except OSError:
        return ""


def _git(cwd, *args):
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


def _main(repo):
    for b in ("main", "master"):
        if _git(repo, "rev-parse", "--verify", "-q", "refs/heads/" + b) == 0:
            return b
    return None


def _last_runlog(plan):
    m = re.search(r"^## Run log\s*\n(.*?)(?=^## |\Z)", plan, re.S | re.M)
    if not m:
        return ""
    entries = [e for e in re.split(r"\n(?=- )", m.group(1).strip()) if e.strip().startswith("- ")]
    return " ".join(entries[-1].split()) if entries else ""


def branches(plan):
    out = []
    for b in _BRANCH.findall(plan):
        b = b.rstrip(".,;:)`'\"/")
        if b not in out:
            out.append(b)
    return out


def _repos(p, work, root):
    """The git repos a feature's branches may live in: the product's main checkout and the repos its runs worked in."""
    out = [root] if root else []
    try:
        rows = p.cx.execute("SELECT DISTINCT workdir FROM runs WHERE work = ? AND workdir IS NOT NULL", (work,))
        for r in rows:
            wd = r["workdir"]
            if wd and os.path.isdir(wd) and wd not in out:
                out.append(wd)
    except Exception:
        pass
    return out


def facts(p, row, root):
    """[(status, reason)] the facts give for an open feature row (`f-<work>`), strongest first."""
    if row["kind"] != "feature" or not row["id"].startswith("f-"):
        return []
    work = row["id"][2:]
    wdir = os.path.join(p.data, "work", work)
    out = []
    req = "\n".join(_read(os.path.join(wdir, "REQUEST.md"), 8192).splitlines()[:15])
    if re.search(r"^\W*Status:\s*\**\s*done\b", req, re.I | re.M):
        out.append(("done", "REQUEST.md says Status: done"))
    if _QA_PASS.search(_read(os.path.join(wdir, "QA.md"))):
        out.append(("done", "QA.md verdict PASS"))
    plan = _read(os.path.join(wdir, "PLAN.md"))
    if plan and _RUNLOG_DONE.search(_last_runlog(plan)):
        out.append(("qa", "PLAN.md run log ends status: done"))
    cands = branches(plan) if plan else []
    for wd in _repos(p, work, root)[1:]:   # the branch each run's worktree is on
        try:
            hb = subprocess.run(["git", "-C", wd, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                                text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            hb = ""
        if hb and hb not in ("HEAD", "main", "master") and hb not in cands:
            cands.append(hb)
    if cands:
        found = False
        for repo in _repos(p, work, root):
            main = _main(repo)
            if not main:
                continue
            for b in cands:
                if _git(repo, "rev-parse", "--verify", "-q", "refs/heads/" + b) != 0:
                    continue
                if _git(repo, "merge-base", "--is-ancestor", "refs/heads/" + b, main) == 0 and \
                        _has_own_commits(repo, b, main):
                    out.append(("qa", "branch %s merged into %s" % (b, main)))
                    found = True
                    break
            if found:
                break
    kids = [r["status"] for r in p.cx.execute("SELECT status FROM items WHERE parent = ? AND kind = 'task'",
                                              (row["id"],))]
    if kids and all(s in ("done", "dropped") for s in kids):
        out.append(("review", "every task is done"))
    return out


def _has_own_commits(repo, branch, main):
    """A branch just made from main (no commit of its own, tip on main's first-parent line) is not "merged"."""
    try:
        tip = subprocess.run(["git", "-C", repo, "rev-parse", "refs/heads/" + branch], capture_output=True, text=True,
                             timeout=30).stdout.strip()
        line = subprocess.run(["git", "-C", repo, "rev-list", "--first-parent", main], capture_output=True, text=True,
                              timeout=60).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(tip) and tip not in line


def forward(current, new):
    """True when moving `current` → `new` is forward under the rules above."""
    if current in ("done", "dropped") or current == new:
        return False
    if current in ("blocked", "waiting_ceo"):
        return new == "done"
    if current not in ORDER or new not in ORDER:
        return False
    return ORDER.index(new) > ORDER.index(current)


def best(p, row, root):
    """(status, reason) of the strongest fact that moves `row` forward, or None."""
    for st, why in facts(p, row, root):
        if forward(row["status"], st):
            return st, why
    return None


def _open_features(p, ids=None):
    q = "SELECT * FROM items WHERE kind = 'feature' AND status IN (%s)" % ",".join("?" * len(OPEN))
    args = list(OPEN)
    if ids:
        q += " AND id IN (%s)" % ",".join("?" * len(ids))
        args += list(ids)
    return p.cx.execute(q + " ORDER BY id", args).fetchall()


def check(p, root, ids=None):
    """[(id, status now, new status, reason)] the facts would move, writing nothing."""
    out = []
    for row in _open_features(p, ids):
        b = best(p, row, root)
        if b:
            out.append((row["id"], row["status"], b[0], b[1]))
    return out


def apply(p, root, ids=None):
    """Move every open feature (or only `ids`) its facts move forward. Returns [(id, status, reason)]."""
    made = []
    for iid, _cur, st, why in check(p, root, ids):
        p.write("item.status", iid, {"status": st, "note": "fact: " + why, "auto": True}, actor="system")
        made.append((iid, st, why))
    return made


# ---------- the one-time cleanup ----------
def _age_days(ts, now):
    try:
        t = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.astimezone()
        return (now - t).days
    except (TypeError, ValueError):
        return 0


def cleanup_rows(p, root, older=14, now=None):
    """Every open item older than `older` days: {id, kind, title, status, age, last, facts, suggest}."""
    now = now or datetime.datetime.now().astimezone()
    p.ingest()  # a fresh or stale local DB: fold the event log first (else a first run lists nothing)
    rows = p.cx.execute("SELECT * FROM items WHERE kind IS NOT NULL AND status IN (%s) ORDER BY created, id"
                        % ",".join("?" * len(OPEN)), OPEN).fetchall()
    out = []
    for r in rows:
        age = _age_days(r["created"], now)
        if age < older:
            continue
        last = p.cx.execute("SELECT max(ts) FROM events WHERE item = ?", (r["id"],)).fetchone()[0] or r["updated"]
        fs = facts(p, r, root)
        if any(st == "done" for st, _ in fs) or any(st == "qa" for st, _ in fs):
            sug = "done"
        elif _age_days(last, now) >= older and r["status"] in ("backlog", "spec", "planned", "blocked"):
            sug = "close"
        else:
            sug = "keep"
        out.append({"id": r["id"], "kind": r["kind"], "title": r["title"] or "", "status": r["status"], "age": age,
                    "last": (last or "")[:10], "facts": "; ".join(w for _, w in fs) or "–", "suggest": sug})
    return out


def _cell(s):
    return str(s).replace("|", "/").replace("\n", " ").strip()


def cleanup_table(rows):
    lines = ["| id | kind | title | status | age (days) | last event | facts | rule suggests |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| %s |" % " | ".join(_cell(r[k]) for k in ("id", "kind", "title", "status", "age", "last",
                                                                   "facts", "suggest")))
    return "\n".join(lines) + "\n"


_PROPOSAL = re.compile(r"^\|\s*([a-z]-[^|\s]+)\s*\|\s*(done|close|keep)\s*\|\s*([^|]*)\|", re.I | re.M)


def load_proposal(p, text, who="pm"):
    """Rows `| id | done|close|keep | why |` → `item.suggested` (done → done, close → dropped; keep writes nothing).
    Returns [(id, status, why)] written; unknown or closed items are skipped."""
    made = []
    for iid, verdict, why in _PROPOSAL.findall(text):
        verdict = verdict.lower()
        if verdict == "keep":
            continue
        r = p.cx.execute("SELECT status FROM items WHERE id = ?", (iid,)).fetchone()
        if not r or r["status"] in ("done", "dropped"):
            continue
        st = "done" if verdict == "done" else "dropped"
        why = why.strip() or verdict
        p.write("item.suggested", iid, {"status": st, "reason": "cleanup: " + why[:300]}, actor=who)
        made.append((iid, st, why))
    return made


CLEANUP_BRIEF = """cleanup run: {table}
You are the pm. The table above lists every open item of this product older than {older} days, with the facts
the files show and what a simple rule suggests. For each row decide: done (the work is finished: merged, QA
passed, or the request is met), close (no longer wanted, superseded, or abandoned) or keep (still wanted and not
finished). Read the item's work folder (company/work/<slug>/) when the row is not clear. Write {out} with one
line per item, exactly: | <id> | done|close|keep | <one plain line why> |
Then run: company items cleanup --load {out}
Change nothing else: no status, no file outside {out}."""

_KIT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))


def _cleanup_dir(state_dir):
    return os.path.join(state_dir, "cleanup")


def cleanup_job(state_dir):
    """The last cleanup run: its record + running, exit, suggested (rows in its proposal file), or None."""
    import jobs
    try:
        with open(os.path.join(_cleanup_dir(state_dir), "current.json")) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    job = jobs.load(rec["log"])
    out = dict(rec)
    out["running"] = bool(job and jobs.read_exit(job) is None and jobs.running(job))
    out["exit"] = jobs.read_exit(job) if job else None
    try:
        with open(rec["proposal"]) as f:
            out["suggested"] = len(_PROPOSAL.findall(f.read()))
    except OSError:
        out["suggested"] = 0
    return out


def cleanup_start(p, root, state_dir, older=14):
    """Start the pm on every open item older than `older` days. {"count": 0} when there is nothing to review;
    RuntimeError("running") while the last run still runs. Returns cleanup_job()."""
    import jobs
    cur = cleanup_job(state_dir)
    if cur and cur["running"]:
        raise RuntimeError("running")
    rows = cleanup_rows(p, root, older)
    if not rows:
        return {"count": 0}
    d = _cleanup_dir(state_dir)
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, "%s-%s" % (os.path.basename(root), datetime.datetime.now().strftime("%Y%m%d-%H%M%S")))
    table, proposal, log = base + ".md", base + "-proposal.md", base + ".log"
    with open(table, "w") as f:
        f.write(cleanup_table(rows))
    brief = CLEANUP_BRIEF.format(table=table, older=older, out=proposal)
    jobs.start([sys.executable, os.path.join(_KIT, "company", "bin", "company"), "run", "pm", "--task", brief],
               log=log, cwd=root)
    with open(os.path.join(d, "current.json"), "w") as f:
        json.dump({"log": log, "table": table, "proposal": proposal, "count": len(rows),
                   "started": datetime.datetime.now().isoformat(timespec="seconds")}, f)
    return cleanup_job(state_dir)
