"""`company dashboard`: the company dashboard page with its data inlined, ready to publish as the claude.ai artifact.

The source of truth stays in the product's files (work folders, RUNS.md, company/.dispatch/tokens.jsonl): this only
reads them (progress.collect, ledger.by_role) and writes company/dashboard.html in the main checkout (git-ignored). An
artifact page cannot fetch local files or other hosts, so the data goes inside the page as JSON, in the slot of the
template company/lib/dashboard.html. The same data is also written as company/dashboard.json, which the page polls
when it is served locally by `company serve` (live view). Design: work folder 2026-10-14-role-token-usage, PLAN.md
D7 and D8. Stdlib only.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
from datetime import datetime, timedelta

import ledger
import progress

HERE = os.path.dirname(os.path.realpath(__file__))
TEMPLATE = os.path.join(HERE, "dashboard.html")
SLOT = '<script type="application/json" id="company-data">{}</script>'
ITEM_KEYS = ("slug", "name", "date", "stage", "finished", "percent", "counts", "next", "tasks", "log", "updated", "qa",
             "bugs_open", "released", "waiting", "active_now")
RUN_KEYS = ("slug", "role", "task", "seat", "since", "minutes", "prepare", "dispatch")
LIVE_URL = progress.URL.replace("progress.html", "dashboard.html")

# The map's flow steps and nodes (company/lib/dashboard.html: FLOWS.feature, const N).
STEPS = ("request", "spec", "plan", "build", "review", "qa", "release", "report")
NODE = {"db-architect": "db", "orchestrator": "orch"}
NODE_NAME = {"orch": "orchestrator", "ceo": "CEO", "db": "db-architect"}
ROLE_STEP = {"pm": "spec", "db-architect": "plan", "builder": "build", "reviewer": "review", "qa": "qa",
             "devops": "release", "media": "report"}
STEP_ROLE = {"request": "orch", "spec": "ceo", "plan": "lead", "build": "lead", "review": "reviewer", "qa": "qa",
             "release": "devops", "report": "orch"}

# The map's role cards (const N in dashboard.html) and the company role each one shows.
CARD_ROLES = ("pm", "lead", "qa", "devops", "media", "db-architect", "builder", "reviewer", "security", "scout",
              "runner")
COMPANY_BIN = os.path.join(HERE, "..", "bin", "company")
_CLI = []


def _cli():
    """The `company` script as a module (loaded once), for its seat resolver."""
    if not _CLI:
        loader = importlib.machinery.SourceFileLoader("company_cli", COMPANY_BIN)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", loader))
        loader.exec_module(mod)
        _CLI.append(mod)
    return _CLI[0]


def seats(root):
    """Each hired card role's seat as `company seat <role>` resolves it now (down families and models are skipped
    there): {"roles": {role: {"seat": [[family, model_id, tier], …one per tier], "backup": [model_id, …]}},
    "down": [down family / model names]}. {} when anything cannot be read: the page then shows its fallback cards."""
    try:
        c = _cli()
    except (Exception, SystemExit):
        return {}
    real, parsed = c.load_yaml, {}

    def once(path):  # each file parsed once per call (resolve re-reads them; ~3 s for large repos without this)
        if path not in parsed:
            parsed[path] = real(path)
        return parsed[path]

    c.load_yaml = once
    try:
        cfg = c.load_company(root)
        hired = cfg.get("roles") or {}
        roles = {}
        for role in CARD_ROLES:
            if role not in hired:
                continue
            tier = (hired[role] or {}).get("tier")
            seat, backup = [], []
            for t in (tier if isinstance(tier, list) else [None]):
                try:
                    s = c.resolve(cfg, role, t)
                    bs = c.try_backups(cfg, role, t)
                except (Exception, SystemExit):
                    continue
                seat.append([s["family"], s["model_id"], s["tier"]])
                backup += [b["model_id"] for b in bs if b["model_id"] not in backup]
            if seat:
                roles[role] = {"seat": seat, "backup": backup}
        return {"roles": roles, "down": sorted(c.down_families()) + sorted(c.down_models())}
    except (Exception, SystemExit):
        return {}
    finally:
        c.load_yaml = real


def _cut(s, n=160):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


_LOCAL_PATH = re.compile(r"(?:/Users|/home|/private|/tmp|/var/folders)/[^\s`'\"()<>\[\]]+")


def _unpath(m):
    p = m.group(0)
    core = p.rstrip(".,;:")
    return "…/" + os.path.basename(core.rstrip("/")) + p[len(core):]


def _scrub(v):
    """`v` with every local path in its strings cut to …/<last part>: the data is published (PLAN D7)."""
    if isinstance(v, str):
        return _LOCAL_PATH.sub(_unpath, v)
    if isinstance(v, list):
        return [_scrub(x) for x in v]
    if isinstance(v, dict):
        return {k: _scrub(x) for k, x in v.items()}
    return v


def _stage_step(i):
    """The map step for a folder's progress stage (no run open)."""
    stage = i.get("stage")
    if stage in ("request", "spec", "plan", "build", "review"):
        return stage
    if stage == "blocked":
        return "build"
    if i.get("released"):  # finishing: every task done and the feature review in
        return "report"
    if i.get("qa") == "pass":
        return "release"
    if i.get("qa") or i.get("bugs_open"):
        return "qa"
    return "review"


def _idle_what(i, step, task):
    c = i.get("counts") or {}
    if step == "build":
        if i.get("stage") == "blocked":
            return "Blocked: " + ((task.get("note") or task.get("id") or "a task") if task else "a task")
        if c.get("building"):
            return "%s is being built" % (task["id"] if task else "a task")
        return "Between runs: %d of %d tasks done" % (c.get("done", 0), c.get("total", 0))
    if step == "review":
        return ("Feature review in; the lead turns it into fixes or merges" if i.get("stage") == "finishing"
                else "Every task done; waits for the feature review")
    if step == "qa":
        n = i.get("bugs_open") or 0
        return "In qa" + (" · %d bug%s open" % (n, "" if n == 1 else "s") if n else "")
    return {"request": "Request written; not routed yet", "spec": "SPEC written; waits for your approval",
            "plan": "Plan being written (PLAN.md and tasks)", "release": "qa passed; the release waits for your OK",
            "report": "Released; hand-offs and the report"}[step]


def where(i):
    """Where an unfinished work folder stands on the map: {step, roles (map node ids, the main one first), gate (waits
    for the CEO), label, brief {what, seat, since, next, last}}. Reads only the item (the progress model + its runs)."""
    tasks = i.get("tasks") or []
    by_id = {t["id"]: t for t in tasks}
    every = i.get("running") or []
    # a qa prepare run (roles/qa.md) shows qa working beside the step the feature is at; it never moves it to qa
    prep = [x for x in every if progress.prepares(x.get("role"), x.get("task"), i.get("qa") or i.get("bugs_open"))]
    runs = [x for x in every if x not in prep]
    if runs:
        r = runs[0]
        step = ROLE_STEP.get(r["role"]) or _stage_step(i)
        roles = []
        for x in runs:
            node = NODE.get(x["role"], x["role"])
            if node not in roles:
                roles.append(node)
        task = r.get("task")
        what = "%s runs %s" % (r["role"], task) + (": " + by_id[task]["title"] if task in by_id else "") if task \
            else "%s run in progress" % r["role"]
        by_lead = r["role"] != "lead" and any(x["role"] == "lead" for x in runs[1:])
        if by_lead:  # a run the open lead run started (nested `company run`)
            what += ", started by lead"
        seat, since = r.get("seat"), "%s (%s min)" % (r.get("since"), r.get("minutes"))
    else:
        by_lead = False
        step = _stage_step(i)
        node = STEP_ROLE[step]
        if step == "build" and (i.get("counts") or {}).get("building"):
            node = "builder"
        if step == "review" and i.get("stage") == "finishing":
            node = "lead"
        roles = [node]
        pick = next((t for st in ("blocked", "building", "review", "pending") for t in tasks if t["state"] == st), None)
        task = pick["id"] if pick and step == "build" else None
        what = _idle_what(i, step, pick if step == "build" else None)
        seat, since = None, ("%s (last change)" % i["updated"]) if i.get("updated") else None
    if prep:
        if "qa" not in roles:
            roles.append("qa")
        if runs:
            what += "; qa prepares the tests"
        else:
            what = "qa prepares the tests (QA-PLAN.md) while the feature is built"
            seat, since = prep[0].get("seat"), "%s (%s min)" % (prep[0].get("since"), prep[0].get("minutes"))
    gate = bool(i.get("waiting")) or (not runs and step in ("spec", "release"))
    if gate and "ceo" not in roles:
        roles.append("ceo")
    phase = by_id[task].get("phase") if task in by_id else None
    label = " · ".join(x for x in (NODE_NAME.get(roles[0], roles[0]), task, "phase %s" % phase if phase else None,
                                   "started by lead" if runs and by_lead else None) if x)
    return {"step": step, "roles": roles, "gate": gate, "label": label,
            "brief": {"what": _cut(what), "seat": seat, "since": since, "next": _cut(i.get("next")) or None,
                      "last": _cut(i.get("log"), 200) or None}}


def _item(i):
    d = {k: i.get(k) for k in ITEM_KEYS}
    d["running"] = [{k: r.get(k) for k in RUN_KEYS} for r in i.get("running") or []]
    d["live"] = None if i.get("finished") else where(d)
    return d


def data(root, product=None, now=None, model=None):
    """The page's data (schema 1): product, generated, live_url, tokens (all time), tokens_30d, waiting, running, stopped,
    items (each unfinished one with `live`), seats (the role cards' real seats). `model`: an already collected progress
    model (skips a second collect). Local paths in any text are cut to …/<last part>."""
    now = now or datetime.now()
    model = model or progress.collect(root, product, now)
    entries = ledger.read(ledger.path(model["root"]))
    d = {"schema": 1, "product": model["product"], "generated": model["generated"], "live_url": LIVE_URL,
         "tokens": ledger.by_role(entries),
         "tokens_30d": ledger.by_role(entries, since=(now - timedelta(days=30)).strftime("%Y-%m-%d")),
         "waiting": [{"text": w.get("text"), "slug": w.get("slug")} for w in model["waiting"]],
         "running": [{k: r.get(k) for k in RUN_KEYS} for r in model["running"]],
         "stopped": [{k: r.get(k) for k in RUN_KEYS} for r in model.get("stopped") or []],
         "items": [_item(i) for i in model["items"]],
         "seats": seats(model["root"])}
    return _scrub(d)


def render(d):
    """The template with `d` in its data slot (`</` escaped so no value can close the script tag)."""
    with open(TEMPLATE) as f:
        page = f.read()
    if page.count(SLOT) != 1:
        raise SystemExit("company dashboard: %s must hold the data slot exactly once" % TEMPLATE)
    return page.replace(SLOT, SLOT.replace("{}", json.dumps(d, sort_keys=True).replace("</", "<\\/")))


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def build(root, product=None, out=None, now=None, model=None):
    """Write the page and its data file (same name, .json); returns (the page's path, its size in bytes). Default
    path: <main checkout>/company/dashboard.html."""
    d = data(root, product, now, model)
    html = render(d)
    out = out or os.path.join(progress._main_checkout(os.path.abspath(root)), "company", "dashboard.html")
    _write(os.path.splitext(out)[0] + ".json", json.dumps(d, sort_keys=True))
    _write(out, html)
    return out, len(html.encode())
