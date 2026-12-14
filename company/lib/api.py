"""The console's local JSON API, served by progress_serve under /api/ (127.0.0.1 only).

Design: company/work/2026-11-18-company-v1/PLAN.md ("API contract", "Server and API security"). The server
checks Host, the per-start token, Origin and Content-Type before a request reaches `handle()`; this module routes it,
runs the handler (one at a time unless the route says otherwise) and turns errors into JSON:
{"error": {"code", "message", "details"}}. A `die()` from the company CLI module becomes 409 with its message.
"""
import contextlib
import datetime
import io
import json
import os
import re
import subprocess
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
MAX_BODY = 64 * 1024

_ROUTES = []          # (method, compiled pattern, handler, locked)
_LOCK = threading.Lock()  # handlers run one at a time (file writes, the CLI module's globals, stderr capture)


class ApiError(Exception):
    def __init__(self, status, code, message, details=None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


class Ctx:
    """What a handler gets: the product's main checkout (`root`), its name, the server port, the parsed JSON body
    (a dict; {} when empty) and the query string as a dict of single values."""

    def __init__(self, root, product, port, body, query):
        self.root, self.product, self.port, self.body, self.query = root, product, port, body, query

    def need(self, key, kind=str):
        """The body field `key`, checked to be of `kind`; 400 otherwise."""
        v = self.body.get(key)
        if not isinstance(v, kind) or (kind is bool and not isinstance(v, bool)):
            raise ApiError(400, "bad_request", f"field {key!r} must be {kind.__name__}")
        return v


def route(method, pattern, locked=True):
    """Register a handler for METHOD /api/<pattern> (a regex without anchors; named groups become kwargs).
    `locked=False` for slow, read-only handlers that never call the CLI module (e.g. a network test)."""
    rx = re.compile(r"^/api/" + pattern + r"$")

    def deco(fn):
        _ROUTES.append((method, rx, fn, locked))
        return fn
    return deco


def cli():
    """The `company` script as a module (shared with the dashboard; loaded once)."""
    import dashboard
    return dashboard._cli()


def _err(status, code, message, details=None):
    e = {"code": code, "message": message}
    if details is not None:
        e["details"] = details
    return status, {"error": e}


def handle(root, product, port, method, path, query, body):
    """Route one request. `body`: raw bytes (may be empty). Returns (HTTP status, JSON-able object)."""
    allowed = False
    for m, rx, fn, locked in _ROUTES:
        hit = rx.match(path)
        if not hit:
            continue
        allowed = True
        if m != method:
            continue
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError):
            return _err(400, "bad_json", "the body is not valid JSON")
        if not isinstance(data, dict):
            return _err(400, "bad_json", "the body must be a JSON object")
        ctx = Ctx(root, product, port, data, query)
        err = io.StringIO()
        try:
            if locked:
                with _LOCK, contextlib.redirect_stderr(err):
                    out = fn(ctx, **hit.groupdict())
            else:
                out = fn(ctx, **hit.groupdict())
            return 200, out
        except ApiError as e:
            return _err(e.status, e.code, e.message, e.details)
        except SystemExit:
            msg = err.getvalue().strip().splitlines()
            msg = msg[-1] if msg else "the command refused"
            return _err(409, "refused", re.sub(r"^company: ", "", msg))
        except Exception as e:  # never a traceback to the page
            return _err(500, "internal", f"{type(e).__name__}: {e}")
    if allowed:
        return _err(405, "method_not_allowed", f"{method} is not allowed on {path}")
    return _err(404, "not_found", f"no API at {path}")


# ---------------------------------------------------------------- meta

_VERSION = []


def kit_version():
    if not _VERSION:
        try:
            v = subprocess.run(["git", "-C", KIT, "describe", "--tags", "--always", "--dirty"], capture_output=True,
                               text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            v = ""
        _VERSION.append(v or "unknown")
    return _VERSION[0]


def modules(cfg):
    """company.yml `modules`, with the default: the agency is on when the media role is filled under contract."""
    m = dict(cfg.get("modules") or {})
    if "agency" not in m:
        m["agency"] = bool(((cfg.get("roles") or {}).get("media") or {}).get("contract"))
    return {"agency": bool(m["agency"])}


@route("GET", "update", locked=False)
def get_update(ctx):
    return {"kind": "git", "current": kit_version(), "has_update": False, "latest": None, "previous": None,
            "whats_new": {}, "checked": None, "error": None, "job": None}


def _start_update(back):
    raise ApiError(409, "git_checkout", "this kit is a git checkout; update with git pull or company update")


@route("POST", "update")
def post_update(ctx):
    return _start_update(False)


@route("POST", "update/back")
def post_update_back(ctx):
    return _start_update(True)


@route("GET", "meta")
def get_meta(ctx):
    """`setup`: true while the folder has no company yet (the console shows only "Start a company")."""
    c = cli()
    setup = not c.has_company(ctx.root)
    cfg = {} if setup else c.load_company(ctx.root)
    return {"product": cfg.get("product") or ctx.product, "kit": c.kit_path(), "version": kit_version(),
            "port": ctx.port, "lead_family": cfg.get("lead_family"), "modules": modules(cfg), "setup": setup}


# ---------------------------------------------------------------- read endpoints (T08)
# No money anywhere: token counts, runs, minutes and % of quota only (PLAN "Decisions"). Seats are resolved by the
# CLI module exactly as `company seat` does; a role with no seat gets {"error": <the CLI's message>} instead.

DEPT = {"pm": "plan", "lead": "plan", "db-architect": "plan", "designer": "plan", "backend-lead": "plan",
        "frontend-lead": "plan", "builder": "build", "scout": "build", "runner": "build", "reviewer": "check",
        "qa": "check", "security": "check", "devops": "ship", "docs": "ship", "media": "ship", "growth": "ship"}
FIRST_OPTIONAL = ("db-architect", "security")
SEAT_KEY = {"high": "planning", "mid": "mid", "low": "low"}
RUNS_MAX = 300
_TOK = re.compile(r"^~?(\d+(?:\.\d+)?)([kMB]?) tok\b")
_MINS = re.compile(r"\b(\d+) min\b")


@contextlib.contextmanager
def yaml_cache(c):
    """Parse each YAML file once while resolving many seats (resolve() re-reads models.yml and providers/*.yml)."""
    real, parsed = c.load_yaml, {}

    def once(path):
        if path not in parsed:
            parsed[path] = real(path)
        return parsed[path]
    c.load_yaml = once
    try:
        yield
    finally:
        c.load_yaml = real


def _last(buf):
    lines = buf.getvalue().strip().splitlines()
    return re.sub(r"^company: ", "", lines[-1]) if lines else "no seat"


def tiers(spec):
    t = (spec or {}).get("tier") or "mid"
    return list(t) if isinstance(t, list) else [t]


def seat_of(c, cfg, role, tier=None):
    """{"family", "model_id", "tier", "provider", "variant", "one_family"} of the role's seat now, or {"tier", "error"}.
    `one_family`: the lead's family when this not-lead seat shares it (no second family reachable), else None."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf):
            s = c.resolve(cfg, role, tier)
        return {"family": s["family"], "model_id": s["model_id"], "tier": s["tier"], "provider": s["provider"],
                "variant": s.get("variant"), "one_family": s.get("one_family")}
    except SystemExit:
        return {"tier": tier, "error": _last(buf)}


def seats_of(c, cfg, role, spec):
    """(seats, backup model ids) for every tier of a hired role."""
    seats, backups = [], []
    for t in tiers(spec):
        s = seat_of(c, cfg, role, t)
        seats.append(s)
        if "error" not in s:
            for b in c.try_backups(cfg, role, t):
                if b["model_id"] not in backups:
                    backups.append(b["model_id"])
    return seats, backups


def role_spec(c, cfg, role):
    s = dict((c.index().get("roles") or {}).get(role) or {})
    s.update(((cfg.get("roles") or {}).get(role)) or {})
    return s


def open_work_map(c, root, roles):
    """{role: [paths]} exactly like c.open_work(root, role) for each role, reading every file once (open_work walks
    the whole company/work tree per role: ~1 s per role on a product with 400+ work folders)."""
    out = {r: [] for r in roles}
    if not out:
        return out
    names = "|".join(re.escape(r) for r in sorted(out, key=len, reverse=True))
    pat = re.compile(rf"\b(?:to|owner|assigned|role)\s*:\s*({names})\b", re.I)
    done = re.compile(r"^Status:\s*done", re.M | re.I)
    base = c.cdir(root)
    for sub in ("work", "handoffs"):
        for dp, _, fns in os.walk(os.path.join(base, sub)):
            for fn in fns:
                if not fn.endswith(".md"):
                    continue
                p = os.path.join(dp, fn)
                try:
                    with open(p, errors="replace") as f:
                        t = f.read()
                except OSError:
                    continue
                hits = {m.group(1).lower() for m in pat.finditer(t)}
                if hits and not done.search(t):
                    for r in hits:
                        if r in out:
                            out[r].append(os.path.relpath(p, base).replace(os.sep, "/"))
    return {r: sorted(v) for r, v in out.items()}


def team(ctx):
    c = cli()
    cfg = c.load_company(ctx.root)
    idx = c.index()
    hired = cfg.get("roles") or {}
    agency = modules(cfg)["agency"]
    work = open_work_map(c, ctx.root, list(hired))
    out = []
    with yaml_cache(c):
        for role in idx.get("roles") or {}:
            spec = role_spec(c, cfg, role)
            is_hired = role in hired
            contract = ((hired.get(role) or {}).get("contract")) if is_hired else None
            row = {"role": role, "dept": DEPT.get(role, "plan"), "core": role in (idx.get("core") or []),
                   "hired": is_hired, "contract": contract, "module": "agency" if role == "media" else None,
                   "tier": tiers(spec), "description": spec.get("description") or "", "description_ar": description_ar(role),
                   "first_optional": role in FIRST_OPTIONAL, "seat": None, "backups": [], "open_work": []}
            if role == "media" and not agency and not is_hired:
                row["hidden"] = True
            if is_hired:
                row["seat"], row["backups"] = seats_of(c, cfg, role, spec)
                row["open_work"] = work.get(role, [])
            out.append(row)
    return {"roles": out}


def _role_or_404(c, role):
    if not c.role_known(role):
        raise ApiError(404, "unknown_role", f"no role {role!r} in this kit")


def _tok_rows(entries, keyf, name):
    """Runs and tokens per key (no money), most tokens first. Runs with no token data count in `unknown`."""
    import ledger
    rows = {}
    for e in entries:
        k = keyf(e)
        r = rows.setdefault(k, {name: k, "runs": 0, "tokens": 0, "unknown": 0})
        r["runs"] += 1
        if e.get("source") == "unknown":
            r["unknown"] += 1
        else:
            r["tokens"] += ledger.total(e)
    return sorted(rows.values(), key=lambda r: (-r["tokens"], str(r[name])))


def _family_of(e):
    return ((e.get("seat") or "").split("·")[0]).strip() or "?"


def tokens_view(main, since=None):
    """{"since", "runs", "tokens", "by_role", "by_family", "by_work"} from the token ledger (main checkout)."""
    import ledger
    es = [e for e in ledger.read(ledger.path(main)) if not since or (e.get("end") or "") >= since]
    known = [e for e in es if e.get("source") != "unknown"]
    return {"since": since, "runs": len(es), "tokens": sum(ledger.total(e) for e in known),
            "by_role": _tok_rows(es, lambda e: e.get("role") or "?", "role"),
            "by_family": _tok_rows(es, _family_of, "family"),
            "by_work": _tok_rows([e for e in es if e.get("work")], lambda e: e.get("work"), "work")[:20]}


def quotas_view(c):
    """[{family, plan, percent, resets, updated, down}] from models.yml `quotas` and the nightly quota status file
    ($COMPANY_STATE_DIR/usage/status.json); percent/resets are None until `company usage` has run."""
    st = {}
    try:
        with open(os.path.join(c.STATE_ROOT, "usage", "status.json")) as f:
            st = json.load(f) or {}
    except (OSError, ValueError):
        pass
    fams = st.get("families") or {}
    down = c.down_families()
    out = []
    for fam, q in (c.models().get("quotas") or {}).items():
        s = fams.get(fam) or {}
        out.append({"family": fam, "plan": (q or {}).get("plan") or s.get("plan"), "percent": s.get("percent"),
                    "resets": s.get("resets"), "down": fam in down})
    return out, st.get("updated")


def run_family(c, seat):
    """The model family of a RUNS.md seat ("agy · gemini-3.8-flash-high · tier high · backup", or the
    `company seat` form "agy · gemini · gemini-3.8-flash-low · tier low"): the first part after the tool that is a
    family name or a models.yml seat or variant id; None when nothing matches. Reads only rules/models.yml."""
    fams = (c.models() or {}).get("families") or {}
    ids = {}
    for fam, seats in fams.items():
        ids[fam] = fam
        for spec in (seats or {}).values():
            if isinstance(spec, dict) and spec.get("id"):
                ids.setdefault(spec["id"], fam)
                for v in (spec.get("variants") or {}).values():
                    if v.get("id"):
                        ids.setdefault(v["id"], fam)
    for part in [p.strip() for p in str(seat or "").split("·")][1:]:
        if part in ids:
            return ids[part]
    return None


def _fresh(iso):
    """True when the ISO time `iso` (may end in +00:00) is within the last 24 h; unparsable or None -> False."""
    try:
        t = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone.utc)
        return datetime.timedelta(0) <= datetime.datetime.now(datetime.timezone.utc) - t < datetime.timedelta(hours=24)
    except (ValueError, TypeError):
        return False


@route("GET", "overview")
def get_overview(ctx):
    import dashboard
    import progress
    d = dashboard.data(ctx.root, ctx.product)
    d.pop("tokens", None)
    d.pop("tokens_30d", None)
    main = progress._main_checkout(os.path.abspath(ctx.root))
    since = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    d["tokens"] = tokens_view(main)
    d["tokens_30d"] = tokens_view(main, since)
    c = cli()
    qs, updated = quotas_view(c)
    fresh = _fresh(updated)
    for r in d.get("running") or []:
        r["family"] = run_family(c, r.get("seat"))
    d["quick"] = {"running": len(d.get("running") or []), "stopped": len(d.get("stopped") or []),
                  "quota": [{"family": q["family"], "percent": q["percent"], "measured": updated,
                             "stale": not fresh or q["percent"] is None}
                            for q in qs if q["percent"] is not None and q["percent"] >= 80]}
    return d


@route("GET", "team")
def get_team(ctx):
    return team(ctx)


def onboarding(c, root, role, scan=None, sources=None):
    """A role's onboarding questions, each with its marked default (detect.prefill_marked): `default` (the text),
    `source` ("files" | "suggestion" | ""), `files` (the repo files a "files" answer came from) and `note`
    ("scaffold": a build/test answer the lead sets when the project is scaffolded)."""
    import detect
    if scan is None:
        sources = {}
        scan = detect.repo_scan(root, sources)
    qs = c.questions(role)
    marks = detect.prefill_marked(qs, scan, sources)
    ar = (arabic().get("questions") or {}).get(role) or {}
    return [{"n": i, "text": q, "label": detect.label(q), "label_ar": ar.get(detect.label(q), ""),
             "default": m["value"], "source": m["source"], "files": m["files"], "note": m["note"]}
            for i, (q, m) in enumerate(zip(qs, marks), 1)]


def arabic():
    """<kit>/company/roles/onboarding.ar.yml: Arabic role descriptions and questions for the wizards ({} if absent)."""
    try:
        return cli().load_yaml(os.path.join(KIT, "company", "roles", "onboarding.ar.yml")) or {}
    except (OSError, ValueError):
        return {}


def description_ar(role):
    return str((arabic().get("descriptions") or {}).get(role) or "")


@route("GET", r"roles/(?P<role>[a-z][a-z-]{0,31})/onboarding")
def get_onboarding(ctx, role):
    import detect
    c = cli()
    _role_or_404(c, role)
    sources = {}
    scan = detect.repo_scan(ctx.root, sources)
    return {"role": role, "questions": onboarding(c, ctx.root, role, scan, sources), "detected": scan,
            "sources": {k: sources[k] for k in ("stack", "commands", "ci")}, "description_ar": description_ar(role)}


@route("GET", r"roles/(?P<role>[a-z][a-z-]{0,31})/fire-check")
def get_fire_check(ctx, role):
    c = cli()
    _role_or_404(c, role)
    cfg = c.load_company(ctx.root)
    return {"role": role, "hired": role in (cfg.get("roles") or {}), "core": role in (c.index().get("core") or []),
            "open_work": c.open_work(ctx.root, role)}


def providers_view(ctx):
    import detect
    import keystore
    import probe
    import recommend
    c = cli()
    cfg = c.load_company(ctx.root)
    provs, cat = c.providers_all(), c.key_catalogue()
    enabled = list(cfg.get("providers") or [])
    meta = keystore.load_meta()
    used = {}
    with yaml_cache(c):
        for role, spec in (cfg.get("roles") or {}).items():
            for t in tiers(role_spec(c, cfg, role)):
                s = seat_of(c, cfg, role, t)
                if s.get("provider") and role not in used.setdefault(s["provider"], []):
                    used[s["provider"]].append(role)
    tools = []
    for name, p in provs.items():
        tools.append({"name": name, "label": p.get("label") or name, "links": p.get("links") or {},
                      "enabled": name in enabled, "families": list(p.get("families") or []),
                      "api_key": p.get("api_key"), "signin": keystore.signin(name),
                      "installed": detect.installed(p)["installed"], "used_by": used.get(name, [])})
    keys = []
    for kid, k in cat.items():
        e = meta["keys"].get(kid)
        keys.append({"id": kid, "label": (k or {}).get("label") or kid, "tools": list((k or {}).get("tools") or []),
                     "signup": (k or {}).get("signup"), "testable": bool((k or {}).get("test")),
                     "saved": keystore.public(kid, e) if e else None})
    hi, lo = recommend.orders(c.models())
    by_fam = lambda f: [n for n, p in provs.items() if f in (p.get("families") or [])]
    starter = {"needed": not any(t["enabled"] and t["installed"] for t in tools),
               "planning": [{"family": f, "tools": by_fam(f)} for f in hi if by_fam(f)],
               "implementation": [{"family": f, "tools": by_fam(f)} for f in lo if by_fam(f)]}
    return {"tools": tools, "keys": keys, "storage": {"backend": keystore.backend()}, "starter": starter,
            "downs": probe.downs(c)}


@route("GET", "providers")
def get_providers(ctx):
    return providers_view(ctx)


def seats_view(ctx, cfg=None):
    """{"lead_family", "families", "rows", "warnings", "violations"}. `families`: {family: {"seats": {seat key:
    model id}, "variants": {seat key: [names]}, "reach": {seat key: bool}}}. `rows`: one per hired role:
    {role, dept, tier: [..], not_lead, seat_family, variant, backup (company.yml), seats: [seat_of per tier],
    backups: [model ids]}."""
    import recommend
    c = cli()
    cfg = cfg or c.load_company(ctx.root)
    M = c.models()
    idx = c.index().get("roles") or {}
    with yaml_cache(c):
        reach = recommend.reachable(c, cfg)
        fams = {}
        for f, seats in (M.get("families") or {}).items():
            fams[f] = {"seats": {k: ((seats or {}).get(k) or {}).get("id") for k in ("planning", "mid", "low")},
                       "variants": {k: sorted((((seats or {}).get(k) or {}).get("variants") or {}))
                                    for k in ("planning", "mid", "low")},
                       "reach": reach.get(f) or {}}
        rows = []
        for role in (cfg.get("roles") or {}):
            spec = role_spec(c, cfg, role)
            seats, backups = seats_of(c, cfg, role, spec)
            rows.append({"role": role, "dept": DEPT.get(role, "plan"), "tier": tiers(spec),
                         "not_lead": spec.get("family") == "not-lead", "seat_family": spec.get("seat_family"),
                         "variant": spec.get("variant"), "backup": list(spec.get("backup") or []),
                         "seats": seats, "backups": backups})
        v = recommend.validate(M, cfg, idx, reach)
    return {"lead_family": cfg.get("lead_family"), "families": fams, "rows": rows, "warnings": v["warnings"],
            "violations": v["violations"]}


@route("GET", "seats")
def get_seats(ctx):
    return seats_view(ctx)


@route("GET", "models")
def get_models(ctx):
    import catalog
    return {"catalog": catalog.load()}


@route("POST", "models/find")
def post_models_find(ctx):
    import catalog
    c = cli()
    cfg = c.load_company(ctx.root)
    r = catalog.refresh(c)
    with yaml_cache(c):
        used = {}  # model id -> [{"role", "as"}]
        for role in (cfg.get("roles") or {}):
            for t in tiers(role_spec(c, cfg, role)):
                s = seat_of(c, cfg, role, t)
                if s.get("model_id"):
                    used.setdefault(s["model_id"], []).append({"role": role, "as": "primary"})
                try:
                    b = c.try_backup(cfg, role, t)
                except SystemExit:
                    b = None
                if b:
                    used.setdefault(b["model_id"], []).append({"role": role, "as": "backup"})
    for a in r["affected"]:
        seen, roles = set(), []
        for u in used.get(a["model"], []):
            if (u["role"], u["as"]) not in seen:
                seen.add((u["role"], u["as"]))
                roles.append(u)
        a["roles"] = roles
        a["choices"] = [m["id"] for m in catalog.models_of(a["tool"]) if m["family"] == a["family"]]
    return r


@route("POST", "seats/model")
def post_seats_model(ctx):
    import catalog
    c = cli()
    family, seat, model = ctx.need("family"), ctx.need("seat"), ctx.need("model")
    if seat not in catalog.SEAT_KEYS:
        raise ApiError(400, "bad_request", f"seat must be one of {', '.join(catalog.SEAT_KEYS)}")
    M, d = c.models(), catalog.load()
    for tool, prov in c.providers_all().items():
        if family not in (prov.get("families") or []):
            continue
        for m in catalog.models_of(tool, M, prov, d):
            if (m["id"] == model and m.get("family") == family
                    and catalog.SAFE_ID.match(str(m.get("cli") or ""))):  # T18: only under its own family
                catalog.write_seat(family, seat, model, {f"{tool}_cli": m["cli"]})
                try:
                    c.cmd_refresh(ctx.root)
                except SystemExit:
                    pass
                return {"ok": True}
    raise ApiError(400, "unknown_model", f"no installed tool of family {family!r} offers {model!r}")


def _seat_parts(cell):
    parts = [p.strip() for p in (cell or "").split("·")]
    fam = parts[0] if parts else ""
    model = parts[1] if len(parts) > 1 else ""
    tier = parts[2].replace("tier", "").strip() if len(parts) > 2 else ""
    return fam, model, tier, " ".join(parts[3:])


def _tokens_cell(cell):
    m = _TOK.match((cell or "").strip())
    if not m:
        return None
    return int(float(m.group(1)) * {"": 1, "k": 1e3, "M": 1e6, "B": 1e9}[m.group(2)])


def _status(result):
    r = (result or "").strip()
    if r == "started":
        return "started"
    if r.startswith("stopped"):
        return "stopped"
    if r.startswith("exit 0"):
        return "ok"
    return "failed"


def runs_view(ctx):
    """The central RUNS.md (company/.dispatch/RUNS.md, main checkout) newest first, at most RUNS_MAX rows, and how
    many open runs still run or were stopped from outside. A `state: v2` product: from the DB (api_state)."""
    import api_state
    if api_state.is_v2(ctx):
        return api_state.v2_runs(ctx)
    import progress
    import runs
    main = progress._main_checkout(os.path.abspath(ctx.root))
    rows = []
    try:
        with open(os.path.join(main, "company", ".dispatch", "RUNS.md"), errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        m = runs.ROW.match(line)
        if not m:
            continue
        when, role, seat, work, _wd, result, tok = (g.strip() if g else "" for g in m.groups())
        fam, model, tier, kind = _seat_parts(seat)
        mm = _MINS.search(result)
        rows.append({"when": when, "role": role, "family": fam, "model_id": model, "tier": tier,
                     "work": work.rstrip("._-"), "result": result, "status": _status(result), "kind": kind or "run",
                     "minutes": int(mm.group(1)) if mm else None, "tokens": _tokens_cell(tok)})
    rows.reverse()
    procs = runs.processes()
    opened = runs.judge(runs.open_rows(runs.run_paths(main)), main, procs) if procs is not None else []
    return {"rows": rows[:RUNS_MAX], "total": len(rows),
            "open": {"running": sum(1 for r in opened if r["state"] != "stopped"),
                     "stopped": sum(1 for r in opened if r["state"] == "stopped")}}


@route("GET", "runs")
def get_runs(ctx):
    return runs_view(ctx)


def usage_view(ctx):
    import progress
    main = progress._main_checkout(os.path.abspath(ctx.root))
    t = tokens_view(main)
    qs, updated = quotas_view(cli())
    return {"runs": t["runs"], "tokens": t["tokens"], "by_role": t["by_role"], "by_family": t["by_family"],
            "by_work": t["by_work"], "quotas": qs, "updated": updated}


@route("GET", "usage")
def get_usage(ctx):
    return usage_view(ctx)


def settings_view(ctx):
    import dispatch
    import fonts
    cfg = cli().load_company(ctx.root)
    d = dispatch.config(cfg)
    return {"modules": modules(cfg), "fonts": {"arabic": fonts.status()},
            "dispatcher": {k: d[k] for k in ("max_runs", "max_per_family", "quota_stop", "daily_cap", "never")},
            "roles": sorted((cfg.get("roles") or {}).keys())}


@route("GET", "settings")
def get_settings(ctx):
    return settings_view(ctx)


# ---------------------------------------------------------------- write endpoints (T09)
# Every write goes through the same functions as the CLI (do_hire, do_fire, save_company + refresh, keystore,
# runs.reconcile), so the console and the terminal can never disagree. Secrets arrive only in PUT
# /api/keys/<id> and are never echoed back.

ANSWER_MAX = 2000
_USAGE_LOCK = threading.Lock()


def _company_cfg(ctx):
    return cli().load_company(ctx.root)


def _save(ctx, cfg):
    c = cli()
    c.save_company(ctx.root, cfg)
    c.cmd_refresh(ctx.root, quiet=True)


@route("POST", r"roles/(?P<role>[a-z][a-z-]{0,31})/hire")
def post_hire(ctx, role):
    c = cli()
    _role_or_404(c, role)
    answers = ctx.body.get("answers") or {}
    if not isinstance(answers, dict) or not all(
            isinstance(k, str) and k.isdigit() and isinstance(v, str) and len(v) <= ANSWER_MAX for k, v in answers.items()):
        raise ApiError(400, "bad_request", f"answers must map question numbers to text (at most {ANSWER_MAX} characters)")
    given = {int(k): v.strip() or None for k, v in answers.items()}
    _, waiting = c.do_hire(ctx.root, role, given)
    out = team(ctx)
    out.update(hired=role, waiting=waiting)
    return out


@route("POST", r"roles/(?P<role>[a-z][a-z-]{0,31})/fire")
def post_fire(ctx, role):
    c = cli()
    _role_or_404(c, role)
    if ctx.body.get("confirm") != role:
        raise ApiError(422, "confirm", f"type the role name {role!r} to confirm")
    force = ctx.body.get("force") is True
    r = c.do_fire(ctx.root, role, force=force)
    out = team(ctx)
    out.update(fired=role, archive=r["archive"], open_work=r["open_work"])
    return out


def _tool_or_404(c, tool):
    provs = c.providers_all()
    if tool not in provs:
        raise ApiError(404, "unknown_tool", f"no tool {tool!r} in this kit")
    return provs[tool]


@route("GET", "moves")
def get_moves(ctx):
    import moves
    return {"moves": moves.recent(ctx.root)}


def _move_or_404(move_id, root):
    import moves
    m = moves.get(move_id)
    if not m or m.get("product") != os.path.abspath(root):
        raise ApiError(404, "not_found", "no such move")
    return m


@route("POST", r"moves/(?P<move_id>[0-9a-f]{12,40})/dismiss")
def post_move_dismiss(ctx, move_id):
    import moves
    _move_or_404(move_id, ctx.root)
    moves.dismiss(move_id)
    return {"ok": True}


@route("POST", r"moves/(?P<move_id>[0-9a-f]{12,40})/back")
def post_move_back(ctx, move_id):
    import moves
    import probe
    c = cli()
    m = _move_or_404(move_id, ctx.root)
    name = m["from"]["model_id"]
    if name not in (c.down_state().get(probe.KEYS["model"]) or {}):
        moves.dismiss(move_id)
        return {"ok": True}
    out = probe.check(c, c.load_company(ctx.root), name, "model", (m.get("from") or {}).get("provider"))
    if out["ok"]:
        moves.dismiss(move_id)
        try:
            c.cmd_refresh(ctx.root)
        except SystemExit:
            pass
    return out


@route("POST", r"providers/(?P<tool>[a-z][a-z0-9-]{0,31})/verify", locked=False)
def post_verify(ctx, tool):
    import detect
    with _LOCK:
        prov = _tool_or_404(cli(), tool)
    return detect.verify(prov)


@route("POST", "downs/check")
def post_downs_check(ctx):
    import probe
    c = cli()
    name, kind = str(ctx.body.get("name") or ""), str(ctx.body.get("kind") or "")
    if kind not in probe.KEYS or name not in (c.down_state().get(probe.KEYS[kind]) or {}):
        raise ApiError(404, "not_down", f"{name!r} is not marked down as a {kind or '?'}")
    out = probe.check(c, c.load_company(ctx.root), name, kind)
    if out["ok"]:
        try:
            c.cmd_refresh(ctx.root)
        except SystemExit:
            pass
    return out


@route("POST", "tools/add", locked=False)
def post_tools_add(ctx):
    import addtool
    b = ctx.body or {}
    bin_ = str(b.get("bin") or "").strip()
    model = str(b.get("model") or "").strip() or None
    with _LOCK:
        c = cli()
        cfg = c.load_company(ctx.root)
    try:
        out = addtool.add(c, cfg, bin_, model)
    except addtool.AddError as e:
        raise ApiError(422, e.code, e.code, {"params": e.params})
    with _LOCK:
        try:
            c.cmd_refresh(ctx.root)
        except SystemExit:
            pass
        out["providers"] = providers_view(ctx)
    return out


@route("POST", r"providers/(?P<tool>[a-z][a-z0-9-]{0,31})/enable")
def post_enable(ctx, tool):
    c = cli()
    _tool_or_404(c, tool)
    on = ctx.need("enabled", bool)
    cfg = _company_cfg(ctx)
    provs = list(cfg.get("providers") or [])
    if on and tool not in provs:
        provs.append(tool)
    elif not on and tool in provs:
        used = next((t["used_by"] for t in providers_view(ctx)["tools"] if t["name"] == tool), [])
        if used:
            raise ApiError(409, "in_use", f"{tool} runs these roles' seats now: {', '.join(used)}",
                           {"used_by": used})
        provs.remove(tool)
    cfg["providers"] = provs
    _save(ctx, cfg)
    return providers_view(ctx)


@route("POST", r"providers/(?P<tool>[a-z][a-z0-9-]{0,31})/signin")
def post_signin(ctx, tool):
    import keystore
    c = cli()
    _tool_or_404(c, tool)
    mode = ctx.need("mode")
    if mode not in keystore.MODES:
        raise ApiError(400, "bad_request", f"mode must be one of {', '.join(keystore.MODES)}")
    try:
        keystore.set_signin(tool, mode, c.providers_all())
    except keystore.KeyError_ as e:
        raise ApiError(409, "refused", str(e))
    return providers_view(ctx)


def _key_or_404(c, kid):
    cat = c.key_catalogue()
    if kid not in cat:
        raise ApiError(404, "unknown_key", f"no key {kid!r} in providers/keys.yml")
    return cat


@route("PUT", r"keys/(?P<kid>[a-z][a-z0-9-]{0,31})")
def put_key(ctx, kid):
    import keystore
    cat = _key_or_404(cli(), kid)
    secret = ctx.need("secret")
    try:
        return keystore.save(kid, secret, cat)
    except keystore.KeyError_ as e:
        raise ApiError(422, "bad_key", str(e))


@route("DELETE", r"keys/(?P<kid>[a-z][a-z0-9-]{0,31})")
def delete_key(ctx, kid):
    import keystore
    c = cli()
    cat = _key_or_404(c, kid)
    using = [t for t, p in c.providers_all().items() if p.get("api_key") == kid and keystore.signin(t) == "api_key"]
    if using:
        raise ApiError(409, "in_use", f"switch {', '.join(using)} back to its own sign-in first", {"tools": using})
    keystore.delete(kid, cat)
    return providers_view(ctx)


@route("POST", r"keys/(?P<kid>[a-z][a-z0-9-]{0,31})/test", locked=False)
def post_key_test(ctx, kid):
    import keystore
    with _LOCK:
        cat = _key_or_404(cli(), kid)
    return keystore.test(kid, cat)


@route("GET", "seats/research")
def get_seats_research(ctx):
    import seatsearch
    return {"research": seatsearch.latest()}


@route("POST", "seats/research")
def post_seats_research(ctx):
    import seatsearch
    c = cli()
    try:
        rid = seatsearch.start(c, ctx.root)
    except RuntimeError:
        raise ApiError(409, "running", "a seat research is already running")
    return {"research": seatsearch.load(rid)}


@route("POST", "seats/research/apply")
def post_seats_research_apply(ctx):
    import seatsearch
    c = cli()
    r = seatsearch.load(ctx.need("id"))
    if not r or r.get("status") != "done":
        raise ApiError(409, "not_done", "that research has no finished suggestion")
    import catalog
    cfg = _company_cfg(ctx)
    # fix pass (review 5): the finished research is checked again against the product as it is now (its tools, the
    # catalog, every tier, reachability as a refusal, not a warning) before anything is written
    problems = seatsearch.tier_changes(c, cfg, r["roles"]) or seatsearch.proposal_problems(
        c, cfg, seatsearch.current_roles(c, cfg, r["roles"]), r["proposal"], seatsearch.machine(c))
    if problems:
        raise ApiError(422, "research_stale", "the suggestion no longer fits this product", {"problems": problems})
    seats, new = seatsearch.plan(c, cfg, r)
    hired = cfg.get("roles") or {}
    ctx.body = {"lead_family": new.get("lead_family"),
                "roles": {role: {"seat_family": (new["roles"].get(role) or {}).get("seat_family"),
                                 "backup": (new["roles"].get(role) or {}).get("backup") or []} for role in hired}}
    # T18: both files are checked together on the new seats before either is written; a refusal writes nothing
    with catalog.preview(c, seats):
        checked = _seats_checked(ctx, c)
    _commit_seats(c, ctx.root, seats, checked)
    failed = _refresh_quiet(c, ctx.root)
    out = seats_view(ctx)
    if failed:
        out["refresh_failed"] = failed
    return out


def _commit_seats(c, root, seats, cfg):
    """Write the machine seats.yml and the product's company.yml as one pair: if either write fails, both files get
    their old text back (fix pass, review 3 / N1). Wrappers are generated afterwards, outside this pair."""
    import catalog
    _save_paired(c, root, cfg, catalog.save_seats(seats))


def _save_paired(c, root, cfg, old_seats):
    """Save company.yml after seats.yml was written (its old text `old_seats`); if the save fails, seats.yml and
    company.yml both get their old text back."""
    import catalog
    yml = os.path.join(c.cdir(root), "company.yml")
    try:
        with open(yml, encoding="utf-8") as f:
            old_cfg = f.read()
    except OSError:
        old_cfg = None
    try:
        c.save_company(root, cfg)
    except BaseException:
        catalog.restore_seats(old_seats)
        if old_cfg is None:
            try:
                os.remove(yml)
            except OSError:
                pass
        else:
            catalog._atomic(yml, old_cfg)
        raise


def _refresh_quiet(c, root):
    """Regenerate the wrappers after a committed seat change; a failure is reported, never rolled back half-way
    (both files already hold the new pair). Returns the failure text, or None."""
    try:
        c.cmd_refresh(root, quiet=True)
    except SystemExit as e:
        return None if e.code in (None, 0) else f"refresh exited {e.code}"
    except Exception as e:
        return str(e) or type(e).__name__
    return None


@route("POST", "seats/suggest")
def post_seats_suggest(ctx):
    import recommend
    c = cli()
    cfg = _company_cfg(ctx)
    with yaml_cache(c):
        reach = recommend.reachable(c, cfg)
        s = recommend.suggest(c.models(), cfg, c.index().get("roles") or {}, reach)
    s["changes"] = recommend.changes(cfg, s["proposal"])
    return s


def _opt_str(v, what):
    if v is not None and not (isinstance(v, str) and re.match(r"^[a-z][a-z0-9_.-]{0,31}$", v)):
        raise ApiError(400, "bad_request", f"{what} must be a name or null")
    return v


@route("POST", "seats/apply")
def post_seats_apply(ctx):
    _save(ctx, _seats_checked(ctx, cli()))
    return seats_view(ctx)


def _seats_checked(ctx, c):
    """The company.yml the body asks for, checked against the seat rules (422 with the violations); nothing written."""
    import copy
    import recommend
    cfg = _company_cfg(ctx)
    new = copy.deepcopy(cfg)
    if "lead_family" in ctx.body:
        new["lead_family"] = _opt_str(ctx.need("lead_family"), "lead_family")
    roles = ctx.body.get("roles") or {}
    if not isinstance(roles, dict):
        raise ApiError(400, "bad_request", "roles must be an object")
    M = c.models()
    unknown = [r for r in roles if r not in (new.get("roles") or {})]
    if unknown:
        raise ApiError(422, "not_hired", f"not hired: {', '.join(unknown)}",
                       {"violations": [{"role": r, "key": "seat.not_hired", "params": {}} for r in unknown]})
    extra = []
    for role, ch in roles.items():
        if not isinstance(ch, dict):
            raise ApiError(400, "bad_request", f"roles.{role} must be an object")
        spec = new["roles"].get(role) or {}
        if "seat_family" in ch:
            spec["seat_family"] = _opt_str(ch["seat_family"], "seat_family")
        if "variant" in ch:
            spec["variant"] = _opt_str(ch["variant"], "variant")
        if "backup" in ch:
            b = ch["backup"]
            if not isinstance(b, list) or len(b) > 2 or not all(isinstance(x, str) for x in b):
                raise ApiError(400, "bad_request", f"roles.{role}.backup must be a list of at most 2 family names")
            spec["backup"] = b
        for k in ("seat_family", "variant", "backup"):
            if spec.get(k) in (None, []):
                spec.pop(k, None)
        var = spec.get("variant")
        if var:
            keys = [SEAT_KEY[t] for t in tiers(role_spec(c, new, role)) if t in SEAT_KEY]
            if not any(var in ((((f or {}).get(k) or {}).get("variants")) or {})
                       for f in (M.get("families") or {}).values() for k in keys):
                extra.append({"role": role, "key": "seat.unknown_variant", "params": {"variant": var}})
        new["roles"][role] = spec
    with yaml_cache(c):
        v = recommend.validate(M, new, c.index().get("roles") or {}, recommend.reachable(c, new))
    violations = extra + v["violations"]
    if violations:
        raise ApiError(422, "violations", "the seats break a rule", {"violations": violations})
    return new


@route("POST", "runs/reconcile")
def post_reconcile(ctx):
    import progress
    import runs
    closed = runs.reconcile(progress._main_checkout(os.path.abspath(ctx.root)))
    out = runs_view(ctx)
    out["closed"] = len(closed)
    return out


@route("POST", "usage/refresh", locked=False)
def post_usage_refresh(ctx):
    """Recompute this week's quota status from the tools' logs (slow: reads them) and write it where the nightly job
    does; then the usage view."""
    import usage
    with _USAGE_LOCK:
        now = datetime.datetime.now(datetime.timezone.utc)
        models, cfg, state = usage.load_models(), usage.load_config(), usage.load_state()
        recs, _, _ = usage.collect(now - datetime.timedelta(days=8), models, cfg["products"])
        usage.write_status(usage.quota_status(recs, usage.effective_quotas(models, state), state, now), now)
    with _LOCK:
        return usage_view(ctx)


@route("PUT", "settings")
def put_settings(ctx):
    """{"modules": {"agency": bool}} and/or {"dispatcher": {max_runs, max_per_family, quota_stop, daily_cap,
    never}} (the dispatcher's limits, PLAN D8/D12; its mode is PUT /api/dispatch)."""
    import dispatch
    if set(ctx.body) - {"modules", "dispatcher"} or not ctx.body:
        raise ApiError(400, "bad_request", "send modules and/or dispatcher")
    cfg = _company_cfg(ctx)
    if "modules" in ctx.body:
        mods = ctx.body.get("modules")
        if not isinstance(mods, dict) or not isinstance(mods.get("agency"), bool) or set(mods) - {"agency"}:
            raise ApiError(400, "bad_request", "modules must be {\"agency\": true|false}")
        cfg["modules"] = {"agency": mods["agency"]}
    if "dispatcher" in ctx.body:
        try:
            lim = dispatch.check_limits(ctx.body["dispatcher"], set((cfg.get("roles") or {}).keys()))
        except ValueError as e:
            raise ApiError(400, "bad_request", str(e))
        d = dict(cfg.get("dispatcher") or {}) if isinstance(cfg.get("dispatcher"), dict) else {}
        d.update(lim)
        cfg["dispatcher"] = d
    _save(ctx, cfg)
    return settings_view(ctx)


# ---------------------------------------------------------------- waiting for the CEO (T10)

# ---------------------------------------------------------------- start a company (no company.yml yet)
# `company open` / `company start` in a folder with no company: the console shows one wizard. GET setup gives what it
# needs (the product name, a PRODUCT.md draft, the AI tools in order, the lead's family, the core roles' questions with
# marked defaults); POST setup/create does what `company start --answers <file> --yes` does.

PRODUCT_MAX = 80
PRODUCT_MD_MAX = 20000


def _need_setup(c, ctx):
    if c.has_company(ctx.root):
        raise ApiError(409, "exists", "this folder already has a company (company/company.yml); open Get started")


def setup_tools(c):
    """Every tool of the kit, installed ones first, then by label: {name, label, installed, families}."""
    import detect
    provs = c.providers_all()
    rows = [{"name": n, "label": p.get("label") or n, "installed": detect.installed(p)["installed"],
             "families": list(p.get("headless_families", p.get("families")) or p.get("families") or [])}
            for n, p in provs.items() if p.get("enabled", True)]
    rows.sort(key=lambda r: (not r["installed"], r["label"].lower(), r["name"]))
    return rows


def lead_families(c):
    """The families that can seat the lead (a planning seat in models.yml), sorted by name (no ranking: the AI seat
    research suggests one)."""
    m = c.models()
    return sorted(f for f, v in (m.get("families") or {}).items() if (v or {}).get("planning"))


def product_draft(root, name, scan, sources):
    """A PRODUCT.md draft from the kit's template, filled only with what the repo shows: the README's first paragraph
    (What it is) and the detected stack (Projects). Returns {"exists", "text", "files"}; `files` names what was read."""
    c = cli()
    if os.path.exists(os.path.join(root, "PRODUCT.md")):
        return {"exists": True, "text": "", "files": ["PRODUCT.md"]}
    text = c.read(os.path.join(c.TPL_DIR, "PRODUCT.md")).replace("<name>", name)
    files = []
    for fn in ("README.md", "README", "readme.md"):
        path = os.path.join(root, fn)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    body = f.read(20000)
            except OSError:
                break
            paras = [p.strip() for p in re.split(r"\n\s*\n", body)]
            para = next((p for p in paras if p and not p.startswith(("#", "<", "!", "[", "```", "|", "-", "*"))), "")
            if para:
                text = text.replace("<one paragraph>", " ".join(para.split())[:1200], 1)
                files.append(fn)
            break
    rows = []
    for item in scan.get("stack") or []:
        m = re.match(r"^(.*) \((.*)\)$", item)
        if m:
            folder = os.path.dirname(m.group(2)) or "."
            rows.append(f"| {folder} | | {m.group(1)} |")
    if rows:
        text = text.replace("|---|---|---|\n", "|---|---|---|\n" + "\n".join(dict.fromkeys(rows)) + "\n", 1)
        files += [f for f in sources.get("stack") or [] if f not in files]
    return {"exists": False, "text": text, "files": files}


@route("GET", "setup")
def get_setup(ctx):
    import detect
    c = cli()
    if c.has_company(ctx.root):
        return {"setup": False}
    sources = {}
    scan = detect.repo_scan(ctx.root, sources)
    name = os.path.basename(os.path.realpath(ctx.root))
    core = list(c.index().get("core") or [])
    roles = c.index().get("roles") or {}
    import seatsearch
    import state
    return {"setup": True, "root": ctx.root, "product": name, "product_md": product_draft(ctx.root, name, scan, sources),
            "data_home": state.data_home(), "data_default": setup_data(ctx.root, name, None),
            "tools": setup_tools(c), "families": lead_families(c),
            "research": seatsearch.fresh(),
            "roles": [{"role": r, "description": (roles.get(r) or {}).get("description", ""),
                       "description_ar": description_ar(r),
                       "questions": onboarding(c, ctx.root, r, scan, sources)} for r in core],
            "detected": scan, "sources": {k: sources[k] for k in ("stack", "commands", "ci")}}


def setup_data(root, product, data):
    """Where a new company's data repo would go (state: v2, the default) and why not there: {path, problem, files}.
    `files` is True when the company must start on files (company/work already tracked in git here)."""
    import datarepo, state
    if datarepo.tracked(root):
        return {"path": None, "problem": None, "files": True, "why": "tracked"}
    try:
        path = os.path.abspath(os.path.expanduser(data)) if data else state.data_dir(product)
    except state.StateError:
        return {"path": None, "problem": None, "files": True, "why": "name"}
    why = datarepo.check_new_code(product, path, root)
    # problem: the English text (CLI, API callers); problem_code + problem_args: the console says it in its language
    return {"path": path, "problem": None if why is None else datarepo.PROBLEMS[why[0]].format(**why[1]),
            "problem_code": why and why[0], "problem_args": why and why[1], "files": False, "why": None}


@route("GET", "setup/data")
def get_setup_data(ctx):
    """?product=<name>&data=<folder>: the data repo the Review step shows, and why it cannot be used (or null)."""
    product = (ctx.query.get("product") or "").strip()
    if not product:
        raise ApiError(400, "bad_request", "product is required")
    data = (ctx.query.get("data") or "").strip() or None
    return setup_data(ctx.root, product, data)


@route("POST", "setup/create")
def post_setup_create(ctx):
    """Body: {product, providers: [tool, …] (preference order), lead_family, product_md (text or null: the template),
    roles: {role: {"1": "answer", …}}}. Same result as `company start --answers <file> --yes`; unanswered questions go
    to the board."""
    c = cli()
    _need_setup(c, ctx)
    b = ctx.body
    product = b.get("product")
    if not isinstance(product, str) or not product.strip() or len(product) > PRODUCT_MAX or "\n" in product:
        raise ApiError(400, "bad_request", f"product must be a name of 1 to {PRODUCT_MAX} characters on one line")
    provs = b.get("providers")
    known = c.providers_all()
    if (not isinstance(provs, list) or not provs or not all(isinstance(p, str) and p in known for p in provs)
            or len(set(provs)) != len(provs)):
        raise ApiError(400, "bad_request", "providers must list one or more of the kit's tools, each once: "
                       + ", ".join(sorted(known)))
    rid, res = b.get("research"), None
    if rid is not None:
        import seatsearch
        res = seatsearch.load(rid)
        if not res or res.get("status") != "done":
            raise ApiError(400, "bad_request", "research must be a finished seat research id")
        import catalog
        new_seats = seatsearch.merged_seats(res["proposal"], seatsearch.machine(c))
    fam = b.get("lead_family")
    with (catalog.preview(c, new_seats) if res else contextlib.nullcontext()):
        fams_ok = lead_families(c)
    if fam not in fams_ok:
        raise ApiError(400, "bad_request", "lead_family must be one of " + ", ".join(lead_families(c)))
    md = b.get("product_md")
    if md is not None and (not isinstance(md, str) or len(md) > PRODUCT_MD_MAX):
        raise ApiError(400, "bad_request", f"product_md must be text of at most {PRODUCT_MD_MAX} characters, or null")
    given = b.get("roles", {})
    core = list(c.index().get("core") or [])
    if not isinstance(given, dict) or not all(r in core and isinstance(a, dict) for r, a in given.items()):
        raise ApiError(400, "bad_request", "roles must map core roles to their answers")
    files = b.get("files", False)
    if not isinstance(files, bool):
        raise ApiError(400, "bad_request", "files must be true (keep the state in files) or false (recorded state)")
    data = b.get("data")
    if data is not None and (not isinstance(data, str) or not data.strip() or len(data) > 1000 or "\n" in data):
        raise ApiError(400, "bad_request", "data must be a folder path on one line, or null for the default")
    if not files:
        where = setup_data(ctx.root, product.strip(), data.strip() if data else None)
        if where["problem"]:
            raise ApiError(400, "bad_data", where["problem"])
    ans = {"roles": {}}
    for r, a in given.items():
        nums = {str(i) for i in range(1, len(c.questions(r)) + 1)}
        if not all(isinstance(k, str) and k in nums and isinstance(v, str) and len(v) <= ANSWER_MAX
                   for k, v in a.items()):
            raise ApiError(400, "bad_request", f"{r}: answers must map its question numbers ({len(nums)}) to text "
                                               f"(at most {ANSWER_MAX} characters)")
        ans["roles"][r] = {int(k): v.strip() for k, v in a.items() if v.strip()}
    use = bool(res) and fam == res["proposal"]["lead_family"]
    if use:  # fix pass (review 3, 5): the research must fit the company about to be made, before anything is written
        pros = {"providers": provs, "lead_family": fam}
        problems = seatsearch.tier_changes(c, pros, res["roles"]) or seatsearch.proposal_problems(
            c, pros, seatsearch.current_roles(c, pros, res["roles"]), res["proposal"], seatsearch.machine(c))
        if problems:
            raise ApiError(422, "research_stale", "the suggestion does not fit these tools", {"problems": problems})
    old_seats = catalog.save_seats(new_seats) if use else None  # written only once every field checked out
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            out = c.do_start(ctx.root, product.strip(), provs, fam, ans, given_all=True, product_md=md, files=files,
                             data=data.strip() if data else None)
    except BaseException:
        if use:
            catalog.restore_seats(old_seats)
        raise
    applied = False
    if use:
        import recommend
        cfg = c.load_company(ctx.root)
        new = seatsearch.to_cfg(cfg, res["roles"], res["proposal"])
        new["roles"] = {k: v for k, v in new["roles"].items() if k in (cfg.get("roles") or {})}
        new["lead_family"] = fam
        with yaml_cache(c):
            bad = recommend.validate(c.models(), new, c.index().get("roles") or {},
                                     recommend.reachable(c, new))["violations"]
        if bad:  # cannot happen after the check above; keep the machine seats paired with the product anyway
            catalog.restore_seats(old_seats)
        else:
            _save_paired(c, ctx.root, new, old_seats)  # fix pass 2 (review 3): a failed save restores both files
            failed = _refresh_quiet(c, ctx.root)
            if failed:  # fix pass 2: the pair is kept, the failure is shown with the other problems
                out["problems"].append(("refresh", f"refresh failed after the suggestion was applied: {failed}; "
                                                   "run `company refresh`"))
            applied = True
    c.register_for_usage(ctx.root)
    c.progress_refresh(ctx.root)  # the progress page and dashboard of the new company (this server serves them)
    return {"created": True, "research_applied": applied, "product": product.strip(), "wrappers": len(out["files"]),
            "problems": [msg for _, msg in out["problems"]], "notes": out["notes"], "state": out["state"],
            "data": out["data"]}


def _board_call(fn, *args):
    import board
    try:
        return fn(*args)
    except board.BoardError as e:
        raise ApiError(e.status, e.code, e.message)


def _main(ctx):
    import progress
    return progress._main_checkout(os.path.abspath(ctx.root))


@route("GET", "waiting")
def get_waiting(ctx):
    import api_state
    if api_state.is_v2(ctx):
        return api_state.v2_waiting(ctx)
    import board
    return [{k: v for k, v in it.items() if k != "raw"} for it in board.items(_main(ctx))]


@route("POST", r"waiting/(?P<item>[0-9a-f]{12})/approve")
def post_waiting_approve(ctx, item):
    import board
    return _board_call(board.approve, _main(ctx), item)


@route("POST", r"waiting/(?P<item>[0-9a-f]{12})/answer")
def post_waiting_answer(ctx, item):
    import board
    import api_state
    return _board_call(board.answer, _main(ctx), item, ctx.need("text"), None, api_state._asks(ctx))


import api_state  # noqa: E402,F401  (the v2 routes register themselves on this router)
