"""The company's progress model and terminal table.

Reads a product's `company/work/*`, `company/.dispatch/RUNS.md`, `company/STATUS.md` and its git worktrees, and returns
one plain dict (see `collect`) that the terminal table, the HTML page and the local server all share. Nothing here is
specific to one product, and nothing is hand-kept: every number is derived from files and git. Stdlib only, Python 3.9.
"""
import os
import re
import subprocess
from datetime import datetime, timedelta

import env as _env
import runs as runlog

PORT = int(_env.get("PORT") or 8795)  # the local page server (the old kit used another port)
URL = f"http://127.0.0.1:{PORT}/company/progress.html"
STAGES = ("request", "spec", "plan", "build", "review", "finishing", "blocked", "done")
STATES = ("done", "review", "building", "pending", "blocked")

_WORK_ID = re.compile(r"(?<![A-Za-z0-9])((?:DB|T|D|S)\d+[a-z]?)(?![A-Za-z0-9])")
_REVIEW_ID = re.compile(r"(?<![A-Za-z0-9])(R(?:-[A-Za-z]*)?\d+[a-z]?)(?![A-Za-z0-9])")
_TASK_FILE = re.compile(r"^((?:DB|T|D|S)\d+[a-z]?)(?:-([A-Za-z0-9-]+))?\.md$")
_STATUS_FILE = re.compile(r"^((?:DB|T|D|S)\d+[a-z]?)(?:-[A-Za-z0-9-]+)?\.status\.md$")
_VERDICT = re.compile(r"verdict[\s*:#_\-—–>]{0,12}(approved?|pass(?:ed)?|ready|changes(?: requested)?|fail(?:ed)?|reject(?:ed)?)\b",
                      re.IGNORECASE)
_RUN_ROW = re.compile(r"^\| (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \| "
                      r"`?([^|`]+?)`? \| ([^|]+?) \|(?: ([^|]*?) \|)?\s*$")  # the 7th cell (tokens) since 2026-10-14
_RUN_TASK = re.compile(r"-((?:db|t|d|s|r|q)\d+[a-z]?)$", re.IGNORECASE)
_FOLDER = re.compile(r"^\d{4}-\d{2}-\d{2}-.+")
_DONE_MARK = re.compile(r"^Status:\s*done\b", re.MULTILINE)
_LINK = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
_RANK = {"T": 0, "DB": 1, "D": 2, "S": 3}
_OPEN_HOURS = 6
_TASK_SUFFIX = re.compile(r"-((?:db|t|d|s|r|q)\d+[a-z]?)$", re.IGNORECASE)
_END_FILE = re.compile(r"(DEPLOY|RELEASE|REPORT|MEDIA-HANDOFF).*\.md$")
_FEATURE_REVIEW = re.compile(r"^review-feature", re.IGNORECASE)
_BRIEF = re.compile(r"(?:^|[-_.])(?:brief|request|task)(?=[-_.]|$)", re.IGNORECASE)  # a brief for the reviewer, not a review
_VERDICT_WORD = r"(?:approved?|pass(?:ed)?|ready|changes(?: requested)?|fail(?:ed)?|reject(?:ed)?)"
# a choice offered to the reviewer: a verdict word on both sides of `or`, `|` or `/` (not a table's `|`)
_CHOICE_AFTER = re.compile(r"[`*\s]*(?:or\b|\||/)[`*\s]*(?:verdict[\s*:#_\-—–>]{0,12})?" + _VERDICT_WORD + r"\b",
                           re.IGNORECASE)
_CHOICE_BEFORE = re.compile(_VERDICT_WORD + r"[`*\s]*(?:\bor|\||/)[`*\s]*$", re.IGNORECASE)
_PHASE_ROW = re.compile(r"^\|\s*((?:DB|T|D|S)\d+[a-z]?)\s*\|.*\|\s*(\d+)\s*\|\s*$", re.MULTILINE)
_RUN_LOG = re.compile(r"^## Run log[^\n]*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
_BUG_FILE = re.compile(r"^QA-BUG-\d+[a-z]?\.md$")
_BUG_OPEN = re.compile(r"^Status:\s*(queued|fixing|reopened)\b", re.MULTILINE | re.IGNORECASE)
_QA_PLAN = re.compile(r"^QA-PLAN[^/]*\.md$")  # qa's plan, written while the feature is built: not a qa result


def prepares(role, task, qa_state):
    """True for a qa *prepare* run: a qa run on a feature (no task) that has not reached qa yet (no QA report, no
    bug), so qa writes QA-PLAN.md and its tests while the feature is built (roles/qa.md § Your job)."""
    return role == "qa" and not task and not qa_state


def _git_rc(cwd, *args):
    try:
        p = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None, None
    return p.returncode, p.stdout


def _git(cwd, *args):
    rc, out = _git_rc(cwd, *args)
    return out if rc == 0 else None


def _branches(main):
    """{branch name: sha} of the local branches of the product repo."""
    out = _git(main, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/")
    found = {}
    for line in (out or "").splitlines():
        name, _, sha = line.rpartition(" ")
        if name and sha:
            found[name] = sha
    return found


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _main_checkout(root):
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    common = (common or "").strip()
    if common and os.name == "nt":
        common = os.path.normpath(common)  # git prints C:/x on Windows
    if common and os.path.basename(common) == ".git":
        return os.path.dirname(common)
    return root


def _worktrees(main):
    out = _git(main, "worktree", "list", "--porcelain")
    if not out:
        return []
    found = []
    for block in out.split("\n\n"):
        wt = {"path": "", "branch": "", "head": ""}
        for line in block.splitlines():
            if line.startswith("worktree "):
                wt["path"] = line[len("worktree "):].strip()
            elif line.startswith("HEAD "):
                wt["head"] = line[len("HEAD "):].strip()
            elif line.startswith("branch "):
                ref = line[len("branch "):].strip()
                wt["branch"] = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
        if wt["path"] and os.path.isdir(wt["path"]) and os.path.realpath(wt["path"]) != os.path.realpath(main):
            found.append(wt)
    return found


def _work_slug(path):
    path = path.strip().strip('"')
    if " -> " in path:
        path = path.split(" -> ")[-1].strip().strip('"')
    prefix = "company/work/"
    if not path.startswith(prefix):
        return None
    rest = path[len(prefix):]
    return rest.split("/")[0] if "/" in rest else None


def _touched(wt, main_head):
    """{slug: live} for the work folders this worktree's branch touched (committed or not)."""
    if not main_head:
        return {}
    slugs = set()
    base = _git(wt, "merge-base", main_head, "HEAD")
    if base and base.strip():
        out = _git(wt, "diff", "--name-only", base.strip(), "HEAD", "--", "company/work/")
        for line in (out or "").splitlines():
            s = _work_slug(line)
            if s:
                slugs.add(s)
    dirty = set()
    out = _git(wt, "status", "--porcelain", "--untracked-files=all", "--", "company/work/")
    for line in (out or "").splitlines():
        s = _work_slug(line[3:])
        if s:
            dirty.add(s)
    rc, _ = _git_rc(wt, "merge-base", "--is-ancestor", "HEAD", main_head)
    unmerged = rc == 1
    return {s: unmerged or s in dirty for s in slugs | dirty}


def _runs(paths, now, main):
    """Open runs (a `started` row no later row closes; runs.py), newest first, as (running, stopped).
    Running: its recorded process is alive, or that cannot be told (no `ps`, another host, a row from before
    PIDs were recorded whose only match is a `company run` without --workdir) and it started less than 6 hours ago. Stopped: its
    process is gone and it started less than 6 hours ago (older ones are left to `company runs reconcile`)."""
    rows = runlog.open_rows(paths)
    if rows:
        runlog.judge(rows, main, runlog.processes())
    running, stopped = [], []
    for r in rows:
        recent = now - r["when"] < timedelta(hours=_OPEN_HOURS)
        if r["state"] == "running" or (r["state"] == "unknown" and recent):
            out = running
        elif r["state"] == "stopped" and recent:
            out = stopped
        else:
            continue
        m = _RUN_TASK.search(os.path.basename(r["workdir"].rstrip("/")))
        out.append((r["when"], {
            "slug": r["work"], "role": r["role"], "task": m.group(1).upper() if m else None,
            "seat": r["seat"].split(" · tier")[0], "since": r["when"].strftime("%H:%M"),
            "minutes": max(0, int((now - r["when"]).total_seconds() // 60)), "workdir": r["workdir"]}))
    running.sort(key=lambda x: x[0], reverse=True)
    stopped.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in running], [r for _, r in stopped]


def _verdict(text):
    """The last verdict in a review: "approve", "changes" or None. A verdict word offered as a choice
    (`Verdict: APPROVE` or `Verdict: CHANGES`, `APPROVE|CHANGES`, also across a line break) is an instruction, not a
    verdict."""
    found = [m.group(1) for m in _VERDICT.finditer(text)
             if not _CHOICE_AFTER.match(text, m.end())
             and not _CHOICE_BEFORE.search(text[max(0, m.start() - 40):m.start()])]
    if not found:
        return None
    word = found[-1].lower()
    return "approve" if word.startswith(("approve", "pass", "ready")) else "changes"


def _waiting(company_dir):
    text = _read(os.path.join(company_dir, "STATUS.md"))
    m = re.search(r"^## Waiting for CEO[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not m:
        return []
    section = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.DOTALL)
    out = []
    for line in section.splitlines():
        if not line.startswith("- "):
            continue
        links = _LINK.findall(line)
        slug = None
        for _, href in links:
            s = re.search(r"work/([^/)\s]+)/", href)
            if s:
                slug = s.group(1)
                break
        out.append({"text": _LINK.sub(lambda mm: mm.group(1), line[2:]).strip(),
                    "href": links[0][1].strip() if links else None, "slug": slug})
    return out


def _view(copies):
    """{relative path: (absolute path, mtime)} over the top, tasks/ and reviews/ of every copy; newest copy wins."""
    view = {}
    for _label, folder, *_rest in copies:
        for sub in ("", "tasks", "reviews"):
            d = os.path.join(folder, sub)
            try:
                names = sorted(os.listdir(d))
            except OSError:
                continue
            for name in names:
                p = os.path.join(d, name)
                try:
                    if not os.path.isfile(p):
                        continue
                    mtime = os.path.getmtime(p)
                except OSError:
                    continue
                rel = sub + "/" + name if sub else name
                if rel not in view or mtime > view[rel][1]:
                    view[rel] = (p, mtime)
    return view


def _task_order(task_id):
    m = re.match(r"(DB|T|D|S)(\d+)([a-z]?)$", task_id)
    return (_RANK[m.group(1)], int(m.group(2)), m.group(3))


_RESOLVED = re.compile(r"^(ACCEPTED|ANSWERED)\b")
_LEAD_HEADING = re.compile(r"^lead\s+(acceptance|answer)", re.I)


def _status_state(text):
    """The current state of a status file: (kind, line), kind "blocked", "answered", "accepted" or None.

    The latest word wins: a first line `ACCEPTED …` or `ANSWERED …` (the lead's rule), else the last `ACCEPTED` /
    `ANSWERED` line or `## Lead acceptance` / `## Lead answer` heading below the builder's `BLOCKED: …` line.
    """
    raw = [l.strip() for l in text.splitlines() if l.strip()]
    lines = [l.lstrip("#*> ").strip() for l in raw]
    if not lines:
        return None, None

    def mark(i):
        m = _RESOLVED.match(lines[i])
        if m:
            return "accepted" if m.group(1) == "ACCEPTED" else "answered"
        m = _LEAD_HEADING.match(lines[i]) if raw[i].startswith("#") else None
        if m:
            return "accepted" if m.group(1).lower() == "acceptance" else "answered"
        return None

    if mark(0):
        return mark(0), lines[0]
    blocked = next((i for i, l in enumerate(lines[:8]) if l.startswith("BLOCKED")), None)
    if blocked is None and "BLOCKED" in lines[0]:
        blocked = 0
    for i in range(len(lines) - 1, -1 if blocked is None else blocked, -1):
        if mark(i):
            return mark(i), lines[i]
    return ("blocked", lines[blocked]) if blocked is not None else (None, None)


def _cut(s, n):
    return s if len(s) <= n else s[:n - 1] + "…"


def _folder(slug, copies, runs, waiting_slugs, merge_ctx):
    view = _view(copies)
    folder_runs = [r for r in runs if r["slug"] == slug]
    live_copies = [c for c in copies if c[4] and not c[2]]
    live = bool(folder_runs)  # a worktree alone is open work, not a run (REQUEST.md 2026-10-21 17:50)

    def text(rel):
        return _read(view[rel][0])

    # work tasks, status files, reviews
    task_files = {}
    status_files = {}
    for rel in sorted(view):
        if os.path.dirname(rel) != "tasks":
            continue
        base = os.path.basename(rel)
        if base.endswith((".status.md", ".review.md")):
            m = _STATUS_FILE.match(base)
            if m and base.endswith(".status.md"):
                status_files.setdefault(m.group(1), rel)
            continue
        m = _TASK_FILE.match(base)
        if m and m.group(1) not in task_files:
            task_files[m.group(1)] = (rel, m.group(2) or "")
    ids = sorted(task_files, key=_task_order)
    id_set = set(ids)
    plan_text = text("PLAN.md") if "PLAN.md" in view else ""
    phases = {}
    for tid, phase in _PHASE_ROW.findall(plan_text):
        phases.setdefault(tid, int(phase))
    log_section = _RUN_LOG.search(plan_text)
    log_lines = [l.strip()[2:].strip() for l in (log_section.group(1) if log_section else "").splitlines()
                 if l.strip().startswith("- ")]
    run_log = _cut(log_lines[-1], 240) if log_lines else None
    updated = datetime.fromtimestamp(max(m for _p, m in view.values())).strftime("%Y-%m-%d %H:%M") if view else None

    latest = {}
    feature = None  # (mtime, file name, verdict) of the newest REVIEW-feature* file: the one review per feature
    for rel in view:
        base = os.path.basename(rel)
        if "review" not in base.lower() or not base.endswith(".md") or os.path.dirname(rel) not in ("", "tasks", "reviews"):
            continue
        if _BRIEF.search(base[:-3]) and not _FEATURE_REVIEW.match(base):  # REVIEW-brief.md, REVIEW-request-*.md, REVIEW-TASK-*.md, *-TASK.md
            continue
        body = text(rel)
        verdict = _verdict(body)
        if verdict is None:
            continue
        if _FEATURE_REVIEW.match(base):
            if feature is None or (view[rel][1], base) > feature[:2]:
                feature = (view[rel][1], base, verdict)
            continue
        covered = set(_WORK_ID.findall(base)) & id_set
        for rid in _REVIEW_ID.findall(base):
            for trel in sorted(view):
                tb = os.path.basename(trel)
                if os.path.dirname(trel) == "tasks" and (tb == rid + ".md" or (tb.startswith(rid + "-") and tb.endswith(".md"))):
                    covered |= set(_WORK_ID.findall(text(trel))) & id_set
                    break
        if not covered:
            covered = set(_WORK_ID.findall(body)) & id_set
        if not covered:
            covered = id_set
        key = (view[rel][1], base)
        for tid in covered:
            if tid not in latest or key > latest[tid][0]:
                latest[tid] = (key, verdict)

    qa_pass = any(os.path.dirname(rel) == "" and os.path.basename(rel).startswith("QA") and not _QA_PLAN.match(rel)
                  and _verdict(text(rel)) == "approve" for rel in view)
    deploy_report = any(os.path.dirname(rel) == "" and re.match(r"(DEPLOY|RELEASE|REPORT).*\.md$", rel) for rel in view)
    bugs_open = sum(1 for rel in view if os.path.dirname(rel) == "" and _BUG_FILE.match(rel)
                    and _BUG_OPEN.search("\n".join(text(rel).splitlines()[:15])))
    qa_report = any(os.path.dirname(rel) == "" and rel.startswith("QA") and rel.endswith(".md")
                    and not _BUG_FILE.match(rel) and not _QA_PLAN.match(rel) for rel in view)
    qa_state = "pass" if qa_pass else ("open" if bugs_open or qa_report else None)
    for r in folder_runs:  # a qa run on the feature before qa's hand-off prepares the tests (roles/qa.md)
        r["prepare"] = prepares(r.get("role"), r.get("task"), qa_state)

    # merged: a branch ending with -<id> is reachable from an integration copy that holds the task's status file
    main_dir, branches, cache = merge_ctx
    integration = []
    for c in copies:
        if not c[6] or not c[5]:
            continue
        try:
            names = os.listdir(os.path.join(c[1], "tasks"))
        except OSError:
            names = []
        integration.append((c[5], [(m.group(1), n) for n in names for m in [_STATUS_FILE.match(n)] if m]))

    def is_merged(tid):
        for bname, sha in branches.items():
            if not bname.lower().endswith("-" + tid.lower()):
                continue
            for head, status_names in integration:
                own = [n for i, n in status_names if i == tid]
                if not own:
                    continue
                for n in own:
                    path = f"company/work/{slug}/tasks/{n}"
                    if (sha, path) not in cache:
                        cache[(sha, path)] = _git_rc(main_dir, "cat-file", "-e", f"{sha}:{path}")[0] == 0
                if not any(cache[(sha, f"company/work/{slug}/tasks/{n}")] for n in own):
                    continue
                if (sha, head) not in cache:
                    cache[(sha, head)] = _git_rc(main_dir, "merge-base", "--is-ancestor", sha, head)[0] == 0
                if cache[(sha, head)]:
                    return True
        return False

    merged = {t for t in ids if is_merged(t)}

    # finished?
    marked = False
    for top in ("REQUEST.md", "SPEC.md", "PLAN.md"):
        if top in view and _DONE_MARK.search("\n".join(text(top).splitlines()[:10])):
            marked = True

    def is_devops(tid):
        return tid.startswith("D") and not tid.startswith("DB") or "devops" in task_files[tid][1].lower()

    answered = {t for t in status_files if _status_state(text(status_files[t]))[0] == "answered"}

    def covered_without_status(tid):
        return ((tid not in status_files or tid in answered) and tid not in merged
                and latest.get(tid, (None, ""))[1] != "approve" and not (is_devops(tid) and deploy_report))

    end_file = any(os.path.dirname(rel) == "" and _END_FILE.match(rel) for rel in view) or qa_pass
    finished = marked or (not live and not live_copies and bool(ids) and (
        not any(covered_without_status(t) for t in ids)
        or (end_file and any(t in status_files for t in ids))))

    # task states
    tasks = []
    for tid in ids:
        rel = task_files[tid][0]
        title = ((text(rel).splitlines() or [""])[0]).strip()
        title = re.sub(r"^#+\s*", "", title)
        if title.startswith(tid):
            title = re.sub(r"^" + re.escape(tid) + r"[^:]*:\s*", "", title)
        verdict = latest.get(tid, (None, None))[1]
        state, note = "pending", ""
        sbody = text(status_files[tid]) if tid in status_files else None
        skind, sline = _status_state(sbody) if sbody is not None else (None, None)
        if skind == "answered":
            sbody = None  # the lead amended the task: it waits for the builder's re-run
        builder_run = [r for r in folder_runs if r["task"] == tid and r["role"] in ("builder", "devops")]
        wt_match = [c for c in live_copies if (c[3] or "").lower().endswith("-" + tid.lower())
                    or os.path.basename(c[1].rstrip("/").rsplit("/company/work/", 1)[0]).lower().endswith("-" + tid.lower())]
        if finished:
            state = "done"
        elif tid in merged:
            state = "done"
            note = "merged; review asked for changes" if verdict == "changes" else "merged"
        elif verdict == "approve":
            state, note = "done", "review APPROVE"
        elif skind == "blocked":
            state, note = "blocked", sline[:120]
        elif sbody is not None and verdict == "changes":
            state, note = "review", "changes asked"
        elif sbody is not None:
            state, note = "done", "lead accepted" if skind == "accepted" else "proof in"
        elif is_devops(tid) and deploy_report:
            state, note = "done", "deploy report"
        elif builder_run:
            state, note = "building", builder_run[0]["role"] + " running"
        elif wt_match:
            state, note = "building", "worktree " + os.path.basename(wt_match[0][1].rstrip("/").rsplit("/company/work/", 1)[0])
        elif skind == "answered":
            note = "BLOCKED answered, re-run next"
        tasks.append({"id": tid, "title": title, "state": state, "note": note, "phase": phases.get(tid)})

    counts = {s: sum(1 for t in tasks if t["state"] == s) for s in STATES}
    counts["total"] = len(tasks)

    # stage
    if finished:
        stage = "done"
    elif counts["blocked"]:
        stage = "blocked"
    elif tasks:
        stage = "build" if counts["building"] or counts["pending"] else (
            "review" if counts["review"] or feature is None else "finishing")
    elif "PLAN.md" in view or "LEAD-TASK.md" in view:
        stage = "plan"
    elif "SPEC.md" in view:
        head = "\n".join(text("SPEC.md").splitlines()[:15])
        stage = "plan" if any(l.startswith("Status:") and "approved" in l for l in head.splitlines()) else "spec"
    else:
        stage = "request"

    percent = 100 if finished else (round(100 * (counts["done"] + 0.5 * counts["review"]) / len(tasks)) if tasks else 0)

    # next step
    def names(pred):
        return ", ".join(t["id"] for t in tasks if pred(t))

    if finished:
        nxt = ""
    elif counts["blocked"]:
        nxt = "lead: answer BLOCKED in " + names(lambda t: t["state"] == "blocked")
    elif any(t["note"] == "changes asked" for t in tasks):
        nxt = "builder: fix %s (review asked for changes)" % names(lambda t: t["note"] == "changes asked")
    elif counts["pending"] and not counts["building"]:
        nxt = "lead: start builders for " + names(lambda t: t["state"] == "pending")
    elif counts["building"]:
        nxt = "builders working: " + names(lambda t: t["state"] == "building")
    elif tasks and counts["done"] == len(tasks) and feature is None:
        nxt = "reviewer: review %s (finish run)" % slug
    elif (tasks and counts["done"] == len(tasks) and feature[2] == "changes"
          and not any(view[task_files[t][0]][1] > feature[0] for t in ids)):
        nxt = "lead: turn %s into fix tasks (finish run)" % feature[1]
    elif tasks and counts["done"] == len(tasks):
        nxt = "lead: merge to main" if qa_pass else "lead: merge, then qa"
    elif tasks:
        nxt = ""
    else:
        nxt = {"request": "route it: pm (SPEC) or lead (PLAN)", "spec": "CEO: approve SPEC.md",
               "plan": "lead: PLAN.md and tasks"}[stage]

    main_dirs = [c[1] for c in copies if c[2]]
    links = {}
    for key, fname in (("request", "REQUEST.md"), ("spec", "SPEC.md"), ("plan", "PLAN.md")):
        ok = bool(main_dirs) and os.path.isfile(os.path.join(main_dirs[0], fname))
        links[key] = "work/%s/%s" % (slug, fname) if ok else None

    return {"slug": slug, "name": slug[11:], "date": slug[:10], "stage": stage, "finished": finished,
            "percent": percent, "counts": counts, "tasks": tasks, "running": folder_runs, "next": nxt,
            "waiting": slug in waiting_slugs, "copies": [c[0] for c in copies], "links": links,
            "log": run_log, "updated": updated, "qa": qa_state, "bugs_open": bugs_open, "released": deploy_report,
            "active_now": live}


def _tokens(main):
    """Tokens by role from the product's token ledger (company/.dispatch/tokens.jsonl, lib/ledger.py); None when it is
    empty or unreadable."""
    try:
        import ledger
        es = ledger.read(ledger.path(main))
        return ledger.by_role(es) if es else None
    except Exception:
        return None


def _v2_cfg(main):
    """company.yml as a dict when it sets `state: v2`, else None (also when PyYAML or the file is missing)."""
    text = _read(os.path.join(main, "company", "company.yml"))
    if not re.search(r"^state:[ \t]*['\"]?v2", text, re.MULTILINE | re.IGNORECASE):
        return None
    try:
        import yaml
        cfg = yaml.safe_load(text) or {}
    except Exception:
        return None
    return cfg if str(cfg.get("state") or "").strip().lower() == "v2" else None


def collect(root, product=None, now=None):
    """The progress model for the product whose checkout (main or any worktree) is `root`. `product` defaults to the
    `product:` line of company/company.yml (read with a regex, no yaml), else the main checkout's folder name.
    `now` is a datetime (tests pass a fixed one; default datetime.now())."""
    now = now or datetime.now()
    root = os.path.abspath(root)
    main = _main_checkout(root)
    cfg = _v2_cfg(main)
    if cfg is not None:  # `state: v2`: the same model, from the recorded state (lib/state_views.py)
        import state_views
        return state_views.progress_model(main, cfg, product, now)
    if not product:
        m = re.search(r"^product:[ \t]*(.+?)[ \t]*$", _read(os.path.join(main, "company", "company.yml")), re.MULTILINE)
        product = m.group(1).strip("'\"") if m else ""
        product = product or os.path.basename(main.rstrip("/"))

    main_head = (_git(main, "rev-parse", "HEAD") or "").strip() or None
    wts = []
    for wt in _worktrees(main):
        touched = _touched(wt["path"], main_head)
        if touched:
            wts.append((wt, touched))

    slugs = set()
    try:
        for name in os.listdir(os.path.join(main, "company", "work")):
            if _FOLDER.match(name) and os.path.isdir(os.path.join(main, "company", "work", name)):
                slugs.add(name)
    except OSError:
        pass
    for wt, touched in wts:
        for s in touched:
            if _FOLDER.match(s) and os.path.isdir(os.path.join(wt["path"], "company", "work", s)):
                slugs.add(s)

    folder_copies = {}
    run_paths = [os.path.join(main, "company", ".dispatch", "RUNS.md")]
    for slug in sorted(slugs):
        copies = []
        d = os.path.join(main, "company", "work", slug)
        if os.path.isdir(d):
            copies.append(("main", d, True, "", False, main_head, True))
            run_paths.append(os.path.join(d, "RUNS.md"))
        for wt, touched in wts:
            d = os.path.join(wt["path"], "company", "work", slug)
            if slug in touched and os.path.isdir(d):
                base = os.path.basename(wt["path"].rstrip("/"))
                label = "%s (%s)" % (base, wt["branch"]) if wt["branch"] else base
                integ = not _TASK_SUFFIX.search(wt["branch"]) and not _TASK_SUFFIX.search(base)
                copies.append((label, d, False, wt["branch"], touched[slug], wt["head"], integ))
                run_paths.append(os.path.join(d, "RUNS.md"))
        folder_copies[slug] = copies

    runs, stopped = _runs(run_paths, now, main)
    waiting = _waiting(os.path.join(main, "company"))
    waiting_slugs = set(w["slug"] for w in waiting if w["slug"])

    merge_ctx = (main, _branches(main), {})
    items = [_folder(slug, folder_copies[slug], runs, waiting_slugs, merge_ctx) for slug in sorted(slugs)]
    active = sorted(sorted((i for i in items if not i["finished"]), key=lambda i: i["slug"]), key=lambda i: i["date"], reverse=True)
    done = sorted(sorted((i for i in items if i["finished"]), key=lambda i: i["slug"]), key=lambda i: i["date"], reverse=True)

    return {"product": product, "root": main, "generated": now.strftime("%Y-%m-%d %H:%M"), "url": URL,
            "waiting": waiting, "running": runs, "stopped": stopped, "items": active + done, "tokens": _tokens(main)}


def table(model, show_all=False):
    """The terminal text (PLAN § Terminal table). Returns a str ending in a newline."""
    lines = ["%s · %s · %s" % (model["product"], model["generated"], model["url"])]
    if model["waiting"]:
        lines += ["", "Waiting for CEO (%d)" % len(model["waiting"])]
        lines += ["  " + _cut(w["text"], 110) for w in model["waiting"]]
    if model["running"]:
        lines += ["", "Running now (%d)" % len(model["running"])]
        for r in model["running"]:
            name = r["slug"][11:] if re.match(r"^\d{4}-\d{2}-\d{2}-", r["slug"]) else r["slug"]
            lines.append(f"  {r['role']:9} {r['task'] or '-':5} {_cut(name, 30):30} {r['seat']}  {r['minutes']} min")
    if model.get("stopped"):
        lines += ["", "Stopped, no exit recorded (%d): `company runs reconcile` closes them" % len(model["stopped"])]
        for r in model["stopped"]:
            name = r["slug"][11:] if re.match(r"^\d{4}-\d{2}-\d{2}-", r["slug"]) else r["slug"]
            lines.append(f"  {r['role']:9} {r['task'] or '-':5} {_cut(name, 30):30} {r['seat']}  since {r['since']}")
    active = [i for i in model["items"] if not i["finished"]]
    finished = [i for i in model["items"] if i["finished"]]
    lines.append("")
    if not active:
        lines.append("No active work.")
    shown = active + (finished if show_all else [])
    if shown:
        lines.append(f"{'Work':30} {'Stage':9} {'%':>4} {'Done':>4} {'Rev':>4} {'Bld':>4} {'Pend':>4} {'Blk':>4}  Next")
        for i in shown:
            c = i["counts"]
            name = _cut(i["name"], 30)
            lines.append(f"{name:30} {i['stage']:9} {i['percent']:>4} {c['done']:>4} {c['review']:>4} {c['building']:>4} "
                         f"{c['pending']:>4} {c['blocked']:>4}  {i['next']}".rstrip())
    if not show_all:
        lines.append("")
        lines.append("%d finished folders (company progress --all lists them)" % len(finished))
    return "\n".join(lines) + "\n"
