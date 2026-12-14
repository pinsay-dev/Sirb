"""Token use, plan quotas and the company's productivity report (`company usage …`).

Reads what the tools already keep on this machine; nothing is hand-kept:
- Claude Code: ~/.claude/projects/**/*.jsonl (subagent runs carry their role in *.meta.json `agentType`);
- opencode (GLM): ~/.local/share/opencode/opencode.db, table `message` (tokens, modelID, agent, cwd);
- agy (Gemini): ~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript_full.jsonl;
- every product's company/.dispatch/RUNS.md (which role ran on which seat, how it ended).

Usage is counted in API-dollar equivalents (models.yml `prices`). Quotas, reset times and the switch rule are in
models.yml `quotas`. Machine state (calibrations, automatic downs, last report) is in $COMPANY_STATE_DIR/usage/
(default ~/.config/company/usage/).
Stdlib + PyYAML only, Python 3.9.
"""
import glob
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

import yaml
import env as _env

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

KIT = os.path.realpath(os.path.expanduser(_env.get("KIT") or
                                          os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))
HOME = os.path.expanduser("~")
STATE_ROOT = _env.state_dir()
STATE_DIR = os.path.join(STATE_ROOT, "usage")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
CONFIG_FILE = os.path.join(STATE_ROOT, "usage.yml")
REPORT_DIR = os.path.join(STATE_DIR, "reports")
DOWN_FILE = os.path.expanduser(_env.get("DOWN_FILE") or os.path.join(STATE_ROOT, "down.yml"))
COMPANY = os.path.join(KIT, "company", "bin", "company")
CLAUDE_DIR = os.path.join(HOME, ".claude", "projects")
OPENCODE_DB = os.path.join(HOME, ".local", "share", "opencode", "opencode.db")
AGY_GLOB = os.path.join(HOME, ".gemini", "antigravity-cli", "brain", "*", ".system_generated", "logs", "transcript_full.jsonl")
AUTO = "auto-quota"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

DEFAULT_CONFIG = {
    # main checkouts whose RUNS.md and work folders count; `company start` and `company refresh` add theirs
    "products": [],
    "report_start": "2026-10-12",   # the first report period starts here
    "weekly_until": "2026-11-12",   # weekly reports up to this date, then one per month
    "weekly_day": "Thu",            # the last working day of the week; the nightly run on it writes the weekly report
    "analysis_model": "zai-coding-plan/glm-5.3",  # writes the report's analysis section (opencode); null = rules only
}


# ---------------------------------------------------------------- config and state

def load_models():
    with open(os.path.join(KIT, "rules", "models.yml")) as f:
        return yaml.safe_load(f)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            cfg.update(yaml.safe_load(f) or {})
    else:
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        with open(CONFIG_FILE, "w") as f:
            f.write(f"# `company usage` settings for this machine (see {KIT}/company/lib/usage.py).\n"
                    + yaml.safe_dump(cfg, sort_keys=False))
    cfg["products"] = [os.path.expanduser(p) for p in cfg.get("products") or []]
    return cfg


def register_product(root):
    """Add a product's main checkout to usage.yml `products` (once). Best effort: never raises."""
    try:
        root = os.path.realpath(root)
        cfg = load_config()
        if root in {os.path.realpath(p) for p in cfg["products"]}:
            return False
        cfg["products"] = cfg["products"] + [root]
        with open(CONFIG_FILE, "w") as f:
            f.write(f"# `company usage` settings for this machine (see {KIT}/company/lib/usage.py).\n"
                    + yaml.safe_dump(cfg, sort_keys=False))
        return True
    except Exception:
        return False


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    os.replace(tmp, STATE_FILE)


# zones without daylight saving time, for a machine with no tz database (Windows without the tzdata package)
_FIXED_TZ = {"Asia/Riyadh": 3, "Asia/Qatar": 3, "Asia/Kuwait": 3, "Asia/Bahrain": 3, "Asia/Dubai": 4,
             "UTC": 0, "Etc/UTC": 0, "GMT": 0}


def tz_of(q):
    name = (q or {}).get("tz") or "Asia/Riyadh"
    if not ZoneInfo:
        return timezone(timedelta(hours=3))
    try:
        return ZoneInfo(name)
    except Exception:  # ZoneInfoNotFoundError (a KeyError): no tz database on this machine
        if name in _FIXED_TZ:
            return timezone(timedelta(hours=_FIXED_TZ[name]))
        return local_tz()


def local_tz():
    return datetime.now().astimezone().tzinfo


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------- prices

def price_for(model, prices):
    m = (model or "").lower()
    best = None
    for key in prices:
        if m.startswith(key) and (best is None or len(key) > len(best)):
            best = key
    return prices[best] if best else None


def usd(model, prices, inp=0, cw=0, cr=0, out=0):
    p = price_for(model, prices)
    if not p:
        return 0.0
    return (inp * p[0] + cw * p[0] * 1.25 + cr * p[0] * 0.1 + out * p[1]) / 1e6


def family_of(model):
    m = (model or "").lower()
    for fam in ("claude", "glm", "gemini"):
        if m.startswith(fam):
            return fam
    return None


# ---------------------------------------------------------------- collectors
# A record: {"ts", "family", "model", "role", "usd", "tok", "cwd", "run"}; `run` groups the turns of one agent run.
# A limit hit: {"ts", "family", "kind": "weekly"|"short"|"model", "text"}.

_CLAUDE_HIT = re.compile(r"You've hit your ([^·\"\\]+?) limit · resets ([^\"\\(]+?)\s*\(([^)]+)\)")
_GLM_HIT = re.compile(r"Usage limit reached for ([^.\"]+?)\. Your limit will reset at ([0-9: -]+)")


def _recent_files(pattern, since, recursive=False):
    cut = since.timestamp() - 86400
    for f in glob.glob(pattern, recursive=recursive):
        try:
            if os.path.getmtime(f) >= cut:
                yield f
        except OSError:
            pass


def _claude_file(f, since, prices, seen, hits=None):
    """The assistant turns of one Claude Code session file from `since` on (a message id counts once, across files, via
    `seen`). A subagent file (…/<session>/subagents/*.jsonl) carries its role (*.meta.json `agentType`) and its parent
    session file. Limit-hit messages go into `hits` when it is given."""
    role, parent, sub = "session", None, os.sep + "subagents" + os.sep in f
    if sub:
        parent = os.path.dirname(os.path.dirname(f)) + ".jsonl"
        try:
            with open(f[:-len(".jsonl")] + ".meta.json") as mf:
                role = json.load(mf).get("agentType") or "subagent"
        except (OSError, ValueError):
            role = "subagent"
    msgs = {}
    try:
        fh = open(f, errors="ignore")
    except OSError:
        return []
    with fh:
        for line in fh:
            if hits is not None and "You've hit your" in line and '"isApiErrorMessage":true' in line.replace(" ", ""):
                try:
                    d = json.loads(line)
                except ValueError:
                    d = {}
                ts = parse_ts(d.get("timestamp")) if d.get("isApiErrorMessage") else None
                for m in _CLAUDE_HIT.finditer(line):
                    kind = {"weekly": "weekly", "session": "short"}.get(m.group(1).strip(), "model")
                    if ts and ts >= since:
                        hits.append({"ts": ts, "family": "claude", "kind": kind,
                                     "text": "%s limit, resets %s (%s)" % (m.group(1).strip(), m.group(2).strip(), m.group(3))})
            if '"usage"' not in line or '"assistant"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            msg = d.get("message") or {}
            u = msg.get("usage")
            if d.get("type") != "assistant" or not u or not msg.get("id"):
                continue
            msgs[msg["id"]] = (d.get("timestamp"), msg.get("model"), u, d.get("cwd"))
    recs = []
    for mid, (ts, model, u, cwd) in msgs.items():
        if mid in seen:
            continue
        seen.add(mid)
        t = parse_ts(ts)
        if not t or t < since or not model or model.startswith("<"):
            continue
        tok = (u.get("input_tokens", 0), u.get("cache_creation_input_tokens", 0),
               u.get("cache_read_input_tokens", 0), u.get("output_tokens", 0))
        recs.append({"ts": t, "family": "claude", "model": model, "role": role, "cwd": cwd, "run": f, "sub": sub,
                     "parent": parent, "usd": usd(model, prices, *tok), "tok": sum(tok), "parts": tok})
    return recs


def claude_records(since, prices):
    recs, hits, seen = [], [], set()
    for f in _recent_files(os.path.join(CLAUDE_DIR, "**", "*.jsonl"), since, recursive=True):
        recs += _claude_file(f, since, prices, seen, hits)
    return recs, hits


OPENCODE_PROVIDERS = {"zai-coding-plan": "glm"}  # opencode providerID -> family (the plans we pay)


def _opencode_query(sql, params):
    """Rows from opencode.db, read-only; [] when there is no database, None when the query fails."""
    if not os.path.exists(OPENCODE_DB):
        return []
    try:
        con = sqlite3.connect("file:%s?mode=ro" % OPENCODE_DB, uri=True, timeout=10)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None


def _opencode_rows(rows, since, prices, hits=None):
    """Assistant turns from opencode `message` rows (session_id, data) of the plans' providers, from `since` on."""
    recs = []
    for session, data in rows:
        try:
            d = json.loads(data)
        except (TypeError, ValueError):
            continue
        fam = OPENCODE_PROVIDERS.get(d.get("providerID"))
        if not fam or d.get("role") != "assistant":
            continue
        created = (d.get("time") or {}).get("created")
        if not created:
            continue
        t = datetime.fromtimestamp(created / 1000, timezone.utc)
        if t < since:
            continue
        err = d.get("error")
        if err and hits is not None and fam == "glm":
            m = _GLM_HIT.search(json.dumps(err))
            if m:
                period = m.group(1).strip().lower()
                hits.append({"ts": t, "family": "glm", "kind": "weekly" if "week" in period else "short",
                             "text": "%s limit, resets %s" % (m.group(1).strip(), m.group(2).strip())})
        tk = d.get("tokens") or {}
        cache = tk.get("cache") or {}
        tok = (tk.get("input", 0), cache.get("write", 0), cache.get("read", 0), tk.get("output", 0) + tk.get("reasoning", 0))
        if not sum(tok):
            continue
        model = d.get("modelID") or fam
        recs.append({"ts": t, "family": fam, "model": model, "role": d.get("agent") or "build",
                     "cwd": (d.get("path") or {}).get("cwd"), "run": "opencode:%s" % (session or d.get("sessionID")),
                     "sub": False, "parent": None, "usd": usd(model, prices, *tok), "tok": sum(tok), "parts": tok})
    return recs


def glm_records(since, prices):
    """opencode turns on the plan's provider: GLM (zai-coding-plan)."""
    hits = []
    rows = _opencode_query("select session_id, data from message where time_created >= ?",
                           (int(since.timestamp() * 1000),))
    if rows is None:
        rows = _opencode_query("select data from message", ())
        if rows is None:
            print("usage: cannot read opencode.db", file=sys.stderr)
            return [], hits
        rows = [(None, r[0]) for r in rows]
    return _opencode_rows(rows, since, prices, hits), hits


_AGY_TAG = re.compile(r"company run id: ([0-9a-f-]{36})")
_AGY_CWD = re.compile(r"\nWork in (\S+)\. Task:")


def _agy_file(f, since, prices):
    """(turns from `since` on, run id tag, workdir) of one agy transcript. Tag and workdir come from the first user
    message (the `company run` prompt); None when it has none."""
    model, tag, cwd, user_seen, recs = "gemini", None, None, False, []
    try:
        fh = open(f, errors="ignore")
    except OSError:
        return recs, tag, cwd
    with fh:
        for line in fh:
            if '"input_tokens"' not in line:
                if not user_seen and '"USER_INPUT"' in line:
                    user_seen = True
                    try:
                        content = json.loads(line).get("content") or ""
                    except ValueError:
                        content = ""
                    mt, mc = _AGY_TAG.search(content), _AGY_CWD.search(content)
                    tag, cwd = (mt.group(1) if mt else None), (mc.group(1) if mc else None)
                m = re.search(r"Gemini (\d+(?:\.\d+)?) (Flash|Pro|Argon|Hydrogen)", line)
                if m:
                    model = "gemini-%s-%s" % (m.group(1), m.group(2).lower())
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            t = parse_ts(d.get("created_at"))
            if not t or t < since:
                continue
            tok = (d.get("input_tokens", 0), 0, d.get("cache_read_tokens", 0),
                   d.get("output_tokens", 0))
            recs.append({"ts": t, "family": "gemini", "model": model, "role": "agy", "cwd": cwd, "run": f,
                         "sub": False, "parent": None, "usd": usd(model, prices, *tok), "tok": sum(tok), "parts": tok})
    return recs, tag, cwd


def gemini_records(since, prices):
    recs = []
    for f in _recent_files(AGY_GLOB, since):
        recs += _agy_file(f, since, prices)[0]
    return recs, []


def run_tokens(provider, handle, start, prices=None):
    """Tokens of one `company run` attempt, read from its own log. provider 'claude': handle = its --session-id (its
    subagents count too); 'opencode': handle = the session id read back (child sessions count too); 'agy': handle = the
    run id tag at the end of its prompt. Only turns from `start` (naive local time, or aware) minus one minute count: a
    resumed session keeps the earlier run's turns. Returns {input, cache_write, cache_read, output, usd, models}, or
    None when no log or no turn is found."""
    if prices is None:
        prices = load_models().get("prices") or {}
    since = (start if start.tzinfo else start.replace(tzinfo=local_tz())) - timedelta(minutes=1)
    recs = []
    if provider == "claude":
        seen = set()
        for f in sorted(glob.glob(os.path.join(CLAUDE_DIR, "*", handle + ".jsonl"))
                        + glob.glob(os.path.join(CLAUDE_DIR, "*", handle, "subagents", "*.jsonl"))):
            recs += _claude_file(f, since, prices, seen)
    elif provider == "opencode":
        rows = _opencode_query("select session_id, data from message where time_created >= ? and session_id in "
                               "(select id from session where id = ? or parent_id = ?)",
                               (int(since.timestamp() * 1000), handle, handle))
        recs = _opencode_rows(rows or [], since, prices)
    elif provider == "agy":
        for f in _recent_files(AGY_GLOB, since):
            rr, tag, _ = _agy_file(f, since, prices)
            if tag == handle:
                recs += rr
    if not recs:
        return None
    parts = [sum(r["parts"][i] for r in recs) for i in range(4)]
    return {"input": parts[0], "cache_write": parts[1], "cache_read": parts[2], "output": parts[3],
            "usd": round(sum(r["usd"] for r in recs), 4), "models": sorted({r["model"] for r in recs})}


_RUN_ROW = re.compile(r"^\| (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \| `?([^|`]+?)`? \| ([^|]+?) \|"
                      r"(?: ([^|]*?) \|)?\s*$")  # the 7th cell (tokens) since 2026-10-14


def company_runs(products, since):
    """Finished `company run`s: role, seat, model, backup?, ok?, minutes, start/end, workdir, product."""
    runs = []
    for prod in products:
        path = os.path.join(prod, "company", ".dispatch", "RUNS.md")
        try:
            with open(path, errors="ignore") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        open_rows = {}
        for line in lines:
            m = _RUN_ROW.match(line)
            if not m:
                continue
            when, role, seat, work, workdir, result = (g.strip() for g in m.groups()[:6])
            try:
                t = datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=local_tz())
            except ValueError:
                continue
            key = (role, seat, work, workdir)
            if result == "started":
                open_rows.setdefault(key, []).append(t)
                continue
            starts = open_rows.get(key) or []
            start = starts.pop(0) if starts else t
            if t < since:
                continue
            mm = re.search(r"(\d+) min", result)
            parts = [p.strip() for p in seat.split("·")]
            me = re.search(r"exit (-?\d+)", result)
            runs.append({"product": os.path.basename(prod), "root": prod, "role": role, "seat": seat,
                         "model": parts[1] if len(parts) > 1 else seat, "backup": "backup" in parts,
                         "tier": next((p[5:] for p in parts if p.startswith("tier ")), ""),
                         "ok": result.startswith("exit 0"), "minutes": int(mm.group(1)) if mm else None,
                         "start": start, "end": t, "workdir": workdir, "work": work,
                         "exit": int(me.group(1)) if me else None})
    return runs


def attribute_runs(recs, runs):
    """Headless `company run`s show up in the logs as plain sessions; give their turns the role RUNS.md names."""
    for r in recs:
        if r["role"] not in ("session", "build") or not r.get("cwd"):
            continue
        for run in runs:
            if r["cwd"] == run["workdir"] and run["start"] - timedelta(minutes=1) <= r["ts"] <= run["end"] + timedelta(minutes=1):
                r["role"] = run["role"]
                break


def collect(since, models, products):
    prices = models.get("prices") or {}
    recs, hits = [], []
    for fn in (claude_records, glm_records, gemini_records):
        rr, hh = fn(since, prices)
        recs += rr
        hits += hh
    runs = company_runs(products, since)
    attribute_runs(recs, runs)
    uniq = {}
    for h in sorted(hits, key=lambda h: h["ts"]):  # retries repeat one limit event; its reset time identifies it
        uniq.setdefault((h["family"], h["kind"], h["text"], h["ts"].date()), h)
    return recs, list(uniq.values()), runs


# ---------------------------------------------------------------- tokens per role (the ledger: lib/ledger.py)
# Design: work folder 2026-10-14-role-token-usage, PLAN.md D4 and D5.
EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)


def _roles_known():
    """The company's role names (<kit>/company/roles/*.md)."""
    try:
        return {n[:-3] for n in os.listdir(os.path.join(KIT, "company", "roles")) if n.endswith(".md")}
    except OSError:
        return set()


def log_sessions(recs):
    """Group log turns by session: one Claude Code session file (a subagent file is its own session), one opencode
    session or one agy transcript. Each: key, family, models {model: tokens}, role, sub, parent, cwd, first, last,
    parts [input, cache write, cache read, output], usd."""
    out = {}
    for r in recs:
        s = out.get(r["run"])
        if s is None:
            s = out[r["run"]] = {"key": r["run"], "family": r["family"], "models": {}, "role": r["role"],
                                 "sub": r.get("sub", False), "parent": r.get("parent"), "cwd": r.get("cwd"),
                                 "first": r["ts"], "last": r["ts"], "parts": [0, 0, 0, 0], "usd": 0.0}
        s["cwd"] = s["cwd"] or r.get("cwd")
        s["first"], s["last"] = min(s["first"], r["ts"]), max(s["last"], r["ts"])
        for i, n in enumerate(r.get("parts") or (0, 0, 0, 0)):
            s["parts"][i] += n
        s["usd"] += r["usd"]
        s["models"][r["model"]] = s["models"].get(r["model"], 0) + r["tok"]
    return list(out.values())


def match_runs(runs, sessions):
    """Give each log session to the finished `company run` it belongs to: same workdir, same model family, first turn
    in [start - 2 min, end + 1 min]; among several such runs, the one that started last. A subagent session goes with
    its parent session. Returns ({run index: [sessions]}, the sessions no run owns)."""
    got, left, owner = {}, [], {}
    for s in sorted((s for s in sessions if not s["sub"]), key=lambda s: s["first"]):
        best = None
        for i, run in enumerate(runs):
            if (s["cwd"] == run["workdir"] and family_of(run["model"]) == s["family"]
                    and run["start"] - timedelta(minutes=2) <= s["first"] <= run["end"] + timedelta(minutes=1)
                    and (best is None or run["start"] > runs[best]["start"])):
                best = i
        if best is None:
            left.append(s)
        else:
            got.setdefault(best, []).append(s)
            owner[s["key"]] = best
    for s in sessions:
        if s["sub"]:
            if s["parent"] in owner:
                got.setdefault(owner[s["parent"]], []).append(s)
            else:
                left.append(s)
    return got, left


def _local(t):
    return t.astimezone(local_tz()).strftime("%Y-%m-%d %H:%M")


def _entry_parts(sessions):
    parts = [sum(s["parts"][i] for s in sessions) for i in range(4)]
    models = set()
    for s in sessions:
        models.update(s["models"])
    return {"input": parts[0], "cache_write": parts[1], "cache_read": parts[2], "output": parts[3],
            "usd": round(sum(s["usd"] for s in sessions), 4), "models": sorted(models)}


_WORK_REF = re.compile(r"company/work/(\d{4}-\d{2}-\d{2}-[A-Za-z0-9._-]+)")


def _session_work(f, works):
    """The work folder a subagent session was started on: the first `company/work/<folder>` in its first user message
    that is one of `works` (the product's folder names), else None."""
    try:
        with open(f, errors="ignore") as fh:
            for line in fh:
                if '"user"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") != "user":
                    continue
                c = (d.get("message") or {}).get("content")
                text = c if isinstance(c, str) else " ".join(
                    x.get("text", "") for x in c or [] if isinstance(x, dict))
                for m in _WORK_REF.finditer(text):
                    slug = m.group(1).rstrip(".")
                    if slug in works:
                        return slug
                return None
    except OSError:
        pass
    return None


def sync(since, models, products):
    """Bring each product's token ledger (company/.dispatch/tokens.jsonl) up to date from the logs since `since`:
    every finished `company run` with no entry yet (its matched sessions: "estimate"; none: "unknown"), and the Claude
    Code sessions run in the product's main checkout that no run owns (the orchestrator) with their subagents, each
    re-read whole and replaced as it grows ("session"; a subagent whose type is a company role counts as that role,
    any other as the orchestrator). Returns {product folder: (runs added, of which unknown, sessions added or updated)}."""
    import ledger
    prices = models.get("prices") or {}
    recs, _, runs = collect(since, models, products)
    got, left = match_runs(runs, log_sessions(recs))
    roles = _roles_known()
    out = {}
    for prod in products:
        root = os.path.realpath(prod)
        run_entries, sess_entries = [], []
        try:
            works = set(os.listdir(os.path.join(prod, "company", "work")))
        except OSError:
            works = set()
        for i, run in enumerate(runs):
            if run["root"] != prod:
                continue
            ss = got.get(i) or []
            e = {"start": _local(run["start"]), "end": _local(run["end"]), "role": run["role"], "seat": run["seat"],
                 "provider": run["seat"].split("·")[0].strip(), "model_id": run["model"], "tier": run["tier"],
                 "work": run["work"], "workdir": run["workdir"], "exit": run["exit"], "via": "company run",
                 "session": None, "source": "estimate" if ss else "unknown"}
            e.update(_entry_parts(ss))
            run_entries.append(e)
        for s in left:
            if s["family"] != "claude" or not s["cwd"] or os.path.realpath(s["cwd"]) != root:
                continue
            whole = log_sessions(_claude_file(s["key"], EPOCH, prices, set()))
            if whole:
                s = dict(s, **{k: whole[0][k] for k in ("first", "last", "parts", "usd", "models")})
            top = max(s["models"], key=s["models"].get)
            e = {"start": _local(s["first"]), "end": _local(s["last"]),
                 "role": s["role"] if s["sub"] and s["role"] in roles else "orchestrator",
                 "seat": "claude · %s" % top, "provider": "claude", "model_id": top, "tier": None,
                 "work": _session_work(s["key"], works) if s["sub"] else None,
                 "workdir": s["cwd"], "exit": None, "via": "subagent" if s["sub"] else "orchestrator",
                 "session": os.path.basename(s["key"])[:-len(".jsonl")], "source": "session"}
            e.update(_entry_parts([s]))
            sess_entries.append(e)
        p = ledger.path(prod)
        before = {ledger.key(x) for x in ledger.read(p)}
        added = ledger.merge(p, run_entries)
        unknown = sum(1 for e in run_entries if e["source"] == "unknown" and ledger.key(e) not in before)
        out[prod] = (added, unknown, ledger.merge(p, sess_entries, replace=True))
    return out


def by_role_text(name, br):
    """`company usage --by-role` for one product (br = ledger.by_role(...)): per role, per seat, the most expensive
    work folders."""
    import ledger
    if not br["runs"]:
        return "%s: no runs in the token ledger yet (run `company usage sync --all`).\n" % name
    t = lambda n: "–" if n is None else ledger.short(n)
    m = lambda x: "–" if x is None else _money(x)
    est = lambda r: "~" if r["estimated"] else ""
    out = ["%s: tokens by role since %s · %d runs (%d estimated from past logs, %d without token data) · %s tokens · %s"
           % (name, br["since"], br["runs"], br["estimated"], br["unknown"], t(br["tokens"]), _money(br["usd"])), "",
           _table(["role", "via", "runs", "unknown", "tokens", "cache read", "avg tokens/run", "cost", "avg cost/run",
                   "share"],
                  [[r["role"], ", ".join(r["via"]), r["runs"], r["unknown"], t(r["tokens"]),
                    _pct(r["cache_read"] / r["tokens"]) if r["tokens"] else "–", est(r) + t(r["avg_tokens"]),
                    _money(r["usd"]), est(r) + m(r["avg_usd"]), _pct(r["share"])] for r in br["roles"]]),
           "", "By seat", "",
           _table(["role", "seat", "runs", "unknown", "avg tokens/run", "cost", "avg cost/run"],
                  [[r["role"], r["seat"], r["runs"], r["unknown"], est(r) + t(r["avg_tokens"]), _money(r["usd"]),
                    est(r) + m(r["avg_usd"])] for r in br["seats"]]),
           "", "Most expensive work folders", "",
           _table(["work", "runs", "cost", "by role"],
                  [[r["work"], r["runs"], _money(r["usd"]),
                    ", ".join("%s %s" % (k, _money(v)) for k, v in sorted(r["roles"].items(), key=lambda kv: -kv[1])[:4])]
                   for r in br["work"]]),
           "", "~ = includes estimates from past session logs. Cost = API-equivalent at models.yml prices, not the plan bill."]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- quota windows

def _reset_spec(q):
    spec = (q or {}).get("resets")
    if not spec:
        return None
    day, hm = spec.split()
    h, m = (int(x) for x in hm.split(":"))
    return DAYS.index(day[:3].title()), h, m


def effective_quotas(models, state):
    """models.yml quotas with the reset times learned from readings (`company usage reading`) filled in."""
    out = {}
    for fam, q in (models.get("quotas") or {}).items():
        q = dict(q or {})
        learned = (state.get("resets") or {}).get(fam)
        if learned and not q.get("resets"):
            q["resets"] = learned
        out[fam] = q
    return out


def _duration(text):
    m = re.fullmatch(r"\s*(?:(\d+)\s*d(?:ays?)?)?\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?\s*", text or "")
    if not m or not any(m.groups()):
        raise SystemExit("--refreshes-in: use e.g. 43h29m, 1d23h or 47h")
    d, h, mi = (int(x or 0) for x in m.groups())
    return timedelta(days=d, hours=h, minutes=mi)


def reading(fam, remaining, refreshes_in, note=None):
    """A reading from the tool's own quota screen: % of the weekly limit remaining and the time to the refresh.
    It fixes the family's weekly reset time and calibrates its budget: used so far / share used."""
    models, cfg, state = load_models(), load_config(), load_state()
    if fam not in (models.get("quotas") or {}):
        raise SystemExit("unknown family %r (models.yml quotas: %s)" % (fam, ", ".join(models.get("quotas") or {})))
    q = (models.get("quotas") or {})[fam]
    now = datetime.now(timezone.utc)
    reset = (now + _duration(refreshes_in)).astimezone(tz_of(q)).replace(second=0, microsecond=0)
    spec = "%s %02d:%02d" % (DAYS[reset.weekday()], reset.hour, reset.minute)
    if not q.get("resets"):
        state.setdefault("resets", {})[fam] = spec
    start = reset - timedelta(days=7)
    recs, _, _ = collect(start, models, cfg["products"])
    used = sum(r["usd"] for r in recs if counted(fam, q, r) and r["ts"] >= start)
    share = 1 - float(remaining) / 100
    line = "%s: %.2f%% remaining, refreshes %s (%s); used since %s: %s" % (
        fam, float(remaining), reset.strftime("%a %d %b %H:%M"), spec, start.strftime("%a %d %b %H:%M"), _money(used))
    if share >= 0.2 and used > 0:
        b = used / share
        state.setdefault("calibrations", {}).setdefault(fam, []).append(
            {"family": fam, "ts": now.isoformat(), "usd": round(b, 2), "text": "reading: " + (note or line)})
        line += "; weekly budget = %s / %.0f%% = %s" % (_money(used), share * 100, _money(b))
    else:
        line += "; too little used to calibrate the budget"
    state.setdefault("readings", []).append({"ts": now.isoformat(), "family": fam, "remaining": float(remaining),
                                             "reset": reset.isoformat(), "note": note})
    msg = sync_check_job(models, state)
    save_state(state)
    if msg:
        print(msg)
    print(line)


def window(q, now):
    """(start, next_reset) of the family's current weekly window; a rolling 7 days when the reset is unknown."""
    spec = _reset_spec(q)
    if not spec:
        return now - timedelta(days=7), None
    wd, h, m = spec
    tz = tz_of(q)
    local = now.astimezone(tz)
    start = (local - timedelta(days=(local.weekday() - wd) % 7)).replace(hour=h, minute=m, second=0, microsecond=0)
    if start > local:
        start -= timedelta(days=7)
    return start, start + timedelta(days=7)


def budget_of(fam, q, state):
    cal = [c["usd"] for c in (state.get("calibrations") or {}).get(fam, [])][-3:]
    if cal:
        return statistics.median(cal)
    return (q or {}).get("budget")


def calibrate(state, hits, recs, quotas, since):
    """Each new weekly-limit message gives the usage at which the limit was hit; keep it for budget_of.
    Only hits whose whole window lies inside the collected records (from `since`) count."""
    cals = state.setdefault("calibrations", {})
    known = {(c["family"], c["ts"][:16]) for fam in cals for c in cals[fam]}
    added = []
    for h in sorted((h for h in hits if h["kind"] == "weekly"), key=lambda h: h["ts"]):
        key = (h["family"], h["ts"].isoformat()[:16])
        if key in known:
            continue
        q = quotas.get(h["family"]) or {}
        start, _ = window(q, h["ts"])
        if start < since:
            continue
        used = sum(r["usd"] for r in recs if counted(h["family"], q, r) and start <= r["ts"] <= h["ts"])
        if used <= 0:
            continue
        c = {"family": h["family"], "ts": h["ts"].isoformat(), "usd": round(used, 2), "text": h["text"]}
        cals.setdefault(h["family"], []).append(c)
        known.add(key)
        added.append(c)
    return added


def counted(fam, q, r):
    """Whether record `r` counts toward family `fam`'s weekly quota `q`: every record of the family, or with
    `models:` in the quota only those models (model ids or id prefixes ending at a `-`, e.g. gemini's
    [gemini-4-argon]: agy's weekly limit binds Argon only)."""
    if r["family"] != fam:
        return False
    names = (q or {}).get("models") or []
    m = r.get("model") or ""
    return not names or any(m == n or m.startswith(n + "-") for n in names)


def quota_status(recs, quotas, state, now):
    out = {}
    for fam, q in quotas.items():
        start, reset = window(q, now)
        used = sum(r["usd"] for r in recs if counted(fam, q, r) and r["ts"] >= start)
        b = budget_of(fam, q, state)
        out[fam] = {"plan": q.get("plan"), "used": used, "budget": b, "pct": (used / b) if b else None,
                    "start": start, "reset": reset, "models": list(q.get("models") or []),
                    "hours_left": ((reset - now).total_seconds() / 3600) if reset else None}
    return out


# ---------------------------------------------------------------- down / up

def down_state():
    try:
        with open(DOWN_FILE) as f:
            return yaml.safe_load(f) or {}
    except OSError:
        return {}


def _company(args, cwd=None):
    p = subprocess.run([sys.executable, COMPANY] + args, cwd=cwd, capture_output=True, text=True,
                       env=_env.mirror(dict(os.environ)))
    return p.returncode, (p.stdout + p.stderr).strip()


def _since(d):
    try:
        return datetime.strptime(str(d.get("since", "")), "%Y-%m-%d %H:%M").replace(tzinfo=local_tz())
    except ValueError:
        return None


def lift_after_reset(quotas, state, now, dry=False):
    """Mark a family (or a model a quota's `models:` lists) up once its weekly limit has reset since it was marked
    down, whoever marked it (by hand or by the switch rule). Ones with an unknown reset come back at the time the
    switch rule recorded."""
    events = []
    ds = down_state()
    autos = state.setdefault("auto_down", {})
    items = [(fam, d, quotas.get(fam) or {}, []) for fam, d in (ds.get("down") or {}).items()]
    items += [(m, d, next((q for q in quotas.values() if m in ((q or {}).get("models") or [])), None) or {}, ["--model"])
              for m, d in (ds.get("down_models") or {}).items()]
    for name, d, q, flag in items:
        since = _since(d or {})
        last_reset, _ = window(q, now) if q.get("resets") else (None, None)
        due = datetime.fromisoformat(autos[name]) if name in autos else None
        if (last_reset and since and last_reset > since) or (due and now >= due):
            why = "weekly limit reset %s (down since %s: %s)" % (
                (last_reset or due).astimezone(tz_of(q)).strftime("%a %d %b %H:%M"), (d or {}).get("since"),
                (d or {}).get("reason", ""))
            events.append(("up", name, why))
            if not dry:
                _company(["up", name] + flag)
                autos.pop(name, None)
    return events


def refresh_products(products):
    for prod in products:
        if os.path.exists(os.path.join(prod, "company", "company.yml")):
            _company(["refresh"], cwd=prod)


def apply_switches(status, quotas, state, products, now, dry=False):
    """Quota never moves a seat (CEO 2026-12-01): only real limit messages do (`company run`). This only lifts
    the old `auto-quota` downs after their reset."""
    events = lift_after_reset(quotas, state, now, dry)
    if events and not dry:
        refresh_products(products)
    return events


def check(dry=False):
    """Hourly: only the lift after a weekly reset (cheap: no log reading)."""
    now = datetime.now(timezone.utc)
    models, cfg, state = load_models(), load_config(), load_state()
    events = lift_after_reset(effective_quotas(models, state), state, now, dry)
    for action, fam, why in events:
        print("%s %s: %s" % (action, fam, why))
        if not dry:
            state.setdefault("events", []).append({"ts": now.isoformat(), "action": action, "family": fam, "why": why})
            notify("company: %s %s" % (fam, action), why)
    if events and not dry:
        refresh_products(cfg["products"])
    if not dry:
        msg = sync_check_job(models, state)
        if msg:
            print(msg)
        save_state(state)
    if not events:
        ds = down_state()
        print("nothing to lift: %s" % (", ".join(
            ["%s down since %s" % (f, (d or {}).get("since")) for f, d in (ds.get("down") or {}).items()]
            + ["%s (model) down since %s" % (m, (d or {}).get("since")) for m, d in (ds.get("down_models") or {}).items()])
            or "all up"))


# ---------------------------------------------------------------- report

def _money(x):
    return "$%s" % format(int(round(x)), ",") if x >= 10 else "$%.2f" % x


def _pct(x):
    return "–" if x is None else "%.0f%%" % (x * 100)


def _sum_by(recs, key):
    out = {}
    for r in recs:
        k = key(r)
        a = out.setdefault(k, [0.0, 0, set()])
        a[0] += r["usd"]
        a[1] += r["tok"]
        a[2].add(r["run"])
    return out


def _table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _features(products, start, end):
    """Work folders started in the period, and how many of them are finished (progress model)."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    try:
        import progress
    except ImportError:
        return []
    out = []
    for prod in products:
        try:
            model = progress.collect(prod)
        except Exception as e:  # a broken product must not stop the report
            print("usage: progress for %s failed: %s" % (prod, e), file=sys.stderr)
            continue
        for it in model.get("items", []):
            try:
                d = datetime.strptime(it["date"], "%Y-%m-%d").replace(tzinfo=local_tz())
            except ValueError:
                continue
            if start <= d < end:
                tasks = it.get("tasks") or []
                out.append({"product": os.path.basename(prod), "slug": it["slug"], "finished": it["finished"],
                            "tasks": len(tasks),
                            "blocked": sum(1 for t in tasks if (t.get("state") if isinstance(t, dict) else None) == "blocked")})
    return out


def build_report(kind, start, end, recs, hits, runs, quotas, state, products, prev):
    cur = [r for r in recs if start <= r["ts"] < end]
    hit = [h for h in hits if start <= h["ts"] < end]
    run = [r for r in runs if start <= r["end"] < end]
    total = sum(r["usd"] for r in cur) or 1e-9
    fmt = "%Y-%m-%d"
    L = ["# Company structure report: %s, %s to %s" % (kind, start.strftime(fmt), (end - timedelta(seconds=1)).strftime(fmt)), "",
         "Generated %s by `company usage report`. Usage is in API-dollar equivalents (models.yml `prices`): what the "
         "work would have cost at list prices, which is how it weighs on each plan's limit." % datetime.now().strftime("%Y-%m-%d %H:%M"), ""]

    # 1. families
    fam_prev = _sum_by(prev, lambda r: r["family"])
    L += ["## 1. Usage and quota by family", ""]
    rows = []
    for fam, (u, tok, rr) in sorted(_sum_by(cur, lambda r: r["family"]).items(), key=lambda kv: -kv[1][0]):
        q = quotas.get(fam) or {}
        b = budget_of(fam, q, state)
        weeks = max((end - start).days / 7.0, 1 / 7.0)
        p = fam_prev.get(fam, [0])[0]
        uq = sum(r["usd"] for r in cur if counted(fam, q, r))
        rows.append([fam, q.get("plan", "–"), _money(u), "%.0f%%" % (100 * u / total), "%.1fM" % (tok / 1e6),
                     _pct(uq / weeks / b) if b else "budget unknown",
                     sum(1 for h in hit if h["family"] == fam and h["kind"] == "weekly"),
                     sum(1 for h in hit if h["family"] == fam and h["kind"] != "weekly"),
                     ("%+.0f%%" % (100 * (u - p) / p)) if p else "–"])
    L += [_table(["family", "plan", "usage", "share", "tokens", "avg % of weekly budget", "weekly-limit hits",
                  "short-limit hits", "vs previous period"], rows), ""]
    switches = [e for e in state.get("events", []) if start.isoformat() <= e["ts"] < end.isoformat()]
    if switches:
        L += ["Automatic switches: " + "; ".join("%s %s %s (%s)" % (e["ts"][:16], e["action"], e["family"], e["why"]) for e in switches), ""]

    # 2. models
    L += ["## 2. Models: who consumed and who worked", ""]
    by_model = _sum_by(cur, lambda r: r["model"])
    work = {}
    for r in run:
        w = work.setdefault(r["model"], [0, 0, 0, []])
        w[0] += 1
        w[1] += r["ok"]
        w[2] += r["backup"]
        if r["minutes"] is not None:
            w[3].append(r["minutes"])
    rows = []
    for model, (u, tok, rr) in sorted(by_model.items(), key=lambda kv: -kv[1][0])[:15]:
        short = model.replace("claude-", "")
        w = [0, 0, 0, []]
        for wm, ww in work.items():  # RUNS.md names the seat (e.g. gemini-3.8-flash-high), the logs the model
            if wm in (model, short) or wm.startswith(model + "-") or wm.startswith(short + "-"):
                w = [w[0] + ww[0], w[1] + ww[1], w[2] + ww[2], w[3] + ww[3]]
        rows.append([model, _money(u), "%.0f%%" % (100 * u / total), len(rr), w[0],
                     _pct(w[1] / w[0]) if w[0] else "–", (statistics.median(w[3]) if w[3] else "–")])
    L += [_table(["model", "usage", "share", "agent runs/sessions", "company runs", "company runs exit 0",
                  "median minutes"], rows), ""]

    # 3. roles
    L += ["## 3. Roles", ""]
    by_role = _sum_by(cur, lambda r: r["role"])
    rows = []
    for role, (u, tok, rr) in sorted(by_role.items(), key=lambda kv: -kv[1][0])[:16]:
        rr_runs = [x for x in run if x["role"] == role]
        rows.append([role, _money(u), "%.0f%%" % (100 * u / total), len(rr), _money(u / max(len(rr), 1)),
                     len(rr_runs), _pct(sum(x["ok"] for x in rr_runs) / len(rr_runs)) if rr_runs else "–",
                     _pct(sum(x["backup"] for x in rr_runs) / len(rr_runs)) if rr_runs else "–"])
    L += [_table(["role", "usage", "share", "runs in logs", "per run", "company runs", "exit 0", "on backup seat"], rows), "",
          "`session` = a main session (the orchestrator, or your own work); `general-purpose`/`fork` = generic Claude "
          "subagents, i.e. work that did not go through a company role.", ""]

    # 4. effectiveness
    feats = _features(products, start, end)
    lead_turns = [len([r for r in cur if r["run"] == rid]) for rid in {r["run"] for r in cur if r["role"] == "lead"}]
    bypass = sum(u for role, (u, _, _) in by_role.items() if role in ("general-purpose", "fork"))
    builders = sum(u for role, (u, _, _) in by_role.items() if role == "builder")
    finished = sum(1 for f in feats if f["finished"])
    task_n = sum(f["tasks"] for f in feats)
    blocked = sum(f["blocked"] for f in feats)
    L += ["## 4. How well the structure works", "",
          "- Features started: %d, finished: %d; tasks: %d, blocked now: %d." % (len(feats), finished, task_n, blocked),
          "- Usage per finished feature: %s." % (_money(total / finished) if finished else "– (none finished)"),
          "- Company runs: %d, exit 0: %s, on a backup seat: %s." % (
              len(run), _pct(sum(r["ok"] for r in run) / len(run)) if run else "–",
              _pct(sum(r["backup"] for r in run) / len(run)) if run else "–"),
          "- Work outside the company (generic subagents): %s, %s of all usage (builder role: %s)." % (
              _money(bypass), "%.0f%%" % (100 * bypass / total), _money(builders)),
          "- Lead runs: %d, median %s turns (the context budget aims at 80 or fewer)." % (
              len(lead_turns), int(statistics.median(lead_turns)) if lead_turns else "–"), ""]

    # 5. suggestions
    sug = []
    for fam in {h["family"] for h in hit}:
        n_short = sum(1 for h in hit if h["family"] == fam and h["kind"] != "weekly")
        n_week = sum(1 for h in hit if h["family"] == fam and h["kind"] == "weekly")
        plan = (quotas.get(fam) or {}).get("plan", "")
        if n_week:
            sug.append("**%s hit its weekly limit %d time(s).** Move more of its work to the other families (builder "
                       "`Family:` in task files, sub-leads on Sonnet/GLM) or raise the plan." % (fam, n_week))
        if n_short >= 3:
            sug.append("**%s (%s) hit its short limit %d times.** Its short usage window (e.g. 5 hours), not the "
                       "weekly quota, is the bottleneck: spread builders across families, or upgrade the plan if this keeps happening." % (fam, plan, n_short))
    if bypass / total > 0.3:
        sug.append("**%.0f%% of usage was generic subagents, not company roles.** Route builder work through "
                   "`company run builder` so the lead's tier choice applies and GLM/Haiku take it." % (100 * bypass / total))
    if lead_turns and statistics.median(lead_turns) > 80:
        sug.append("**Lead runs are long (median %d turns).** Enforce the context budget: searches to the scout, "
                   "long commands to the runner, a fresh run after planning." % statistics.median(lead_turns))
    for model, w in work.items():
        if w[0] >= 5 and w[1] / w[0] < 0.8:
            sug.append("**%s finished only %s of its %d company runs with exit 0.** Check its failures in RUNS.md; "
                       "give it fewer or simpler tasks, or move its tier to another model." % (model, _pct(w[1] / w[0]), w[0]))
    if run and sum(r["backup"] for r in run) / len(run) > 0.2:
        sug.append("**%s of company runs ran on a backup seat.** The primary seats are often out of quota: rebalance "
                   "`implementation_order` or the plans." % _pct(sum(r["backup"] for r in run) / len(run)))
    for fam, q in quotas.items():
        b = budget_of(fam, q, state)
        u = sum(r["usd"] for r in cur if counted(fam, q, r))
        weeks = max((end - start).days / 7.0, 1 / 7.0)
        if b and u / weeks / b < 0.3:
            sug.append("**%s used only %s of its weekly budget on average.** There is room to route more work there." % (fam, _pct(u / weeks / b)))
        if not b:
            sug.append("%s's weekly budget is still unknown (no weekly-limit message yet); its percentages appear "
                       "after the first one." % fam)
    if blocked and task_n and blocked / task_n > 0.2:
        sug.append("**%d of %d tasks are blocked.** Task files may be too vague for their tier; the lead should add "
                   "exact steps or raise the tier." % (blocked, task_n))
    L += ["## 5. Suggestions", ""] + (["- " + s for s in sug] if sug else ["- Nothing stands out this period."]) + [""]
    return "\n".join(L)


def analysis(report, model):
    """A short reading of the report by a cheap model (opencode); the report stands without it."""
    if not model:
        return None
    prompt = ("You review how a small 'AI company' of coding agents performed. Below is its usage and productivity "
              "report. In at most 12 bullet points: say what worked, what did not, and the 3 most valuable concrete "
              "changes (to roles, model seats, plans or routing). Use only numbers that are in the report.\n\n" + report)
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        p = subprocess.run(["opencode", "run", "-m", model, prompt], capture_output=True, text=True, timeout=420,
                           stdin=subprocess.DEVNULL, cwd=STATE_DIR,
                           env=_env.mirror(dict(os.environ, PATH=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin")))
    except (OSError, subprocess.TimeoutExpired) as e:
        print("usage: analysis skipped: %s" % e, file=sys.stderr)
        return None
    text = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout).strip()
    text = re.sub(r"^\s*>\s*\w+ · \S+\s*", "", text)  # opencode's "> build · model" banner
    return text if p.returncode == 0 and text else None


def write_report(kind, start, end, models, cfg, state, with_analysis=True):
    span = end - start
    since = start - span
    recs, hits, runs = collect(since, models, cfg["products"])
    prev = [r for r in recs if since <= r["ts"] < start]
    quotas = effective_quotas(models, state)
    text = build_report(kind, start, end, recs, hits, runs, quotas, state, cfg["products"], prev)
    note = analysis(text, cfg.get("analysis_model")) if with_analysis else None
    if note:
        text += "\n## 6. Analysis (%s)\n\n%s\n" % (cfg.get("analysis_model"), note)
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, "%s-%s.md" % ((end - timedelta(seconds=1)).strftime("%Y-%m-%d"), kind))
    with open(path, "w") as f:
        f.write(text)
    return path


def report_due(cfg, state, now):
    """(kind, start, end) when tonight's run should write a report, else None."""
    tz = local_tz()
    first = datetime.strptime(cfg["report_start"], "%Y-%m-%d").replace(tzinfo=tz)
    until = datetime.strptime(cfg["weekly_until"], "%Y-%m-%d").replace(tzinfo=tz)
    last = datetime.fromisoformat(state["last_report_end"]) if state.get("last_report_end") else first
    today_end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if now < until + timedelta(days=1):
        if DAYS[now.weekday()] == str(cfg.get("weekly_day", "Thu"))[:3].title() and today_end > last:
            return "weekly", last, today_end
        return None
    if (now + timedelta(days=1)).day == 1 and today_end > last:  # last day of the month
        return "monthly", max(last, now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)), today_end
    return None


def notify(title, text):
    try:
        subprocess.run(["osascript", "-e", 'display notification "%s" with title "%s"' % (text.replace('"', "'"), title)],
                       capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


# ---------------------------------------------------------------- commands

def print_status(status):
    rows = []
    ds = down_state()
    for fam, s in status.items():
        down = (ds.get("down") or {}).get(fam)
        mdown = [(m, (ds.get("down_models") or {})[m] or {}) for m in s.get("models") or []
                 if m in (ds.get("down_models") or {})]
        state = ("DOWN: " + str((down or {}).get("reason", ""))[:60]) if fam in (ds.get("down") or {}) else (
            "DOWN %s: %s" % (", ".join(m for m, _ in mdown), str(mdown[0][1].get("reason", ""))[:60]) if mdown else "up")
        plan = (s["plan"] or "–") + (" (counts %s)" % ", ".join(s["models"]) if s.get("models") else "")
        rows.append([fam, plan, _money(s["used"]), _money(s["budget"]) if s["budget"] else "unknown",
                     _pct(s["pct"]), s["reset"].strftime("%a %d %b %H:%M") if s["reset"] else "rolling 7 days", state])
    print(_table(["family", "plan", "used this week", "weekly budget", "%", "resets", "state"], rows))


def write_status(status, now):
    os.makedirs(STATE_DIR, exist_ok=True)
    data = {"updated": now.isoformat(), "families": {
        fam: {"plan": s["plan"], "used_usd": round(s["used"], 2), "budget_usd": s["budget"],
              "percent": round(s["pct"] * 100, 1) if s["pct"] is not None else None,
              "window_start": s["start"].isoformat(), "resets": s["reset"].isoformat() if s["reset"] else None}
        for fam, s in status.items()}}
    with open(os.path.join(STATE_DIR, "status.json"), "w") as f:
        json.dump(data, f, indent=1)


def nightly(dry=False, force_report=None):
    now = datetime.now(timezone.utc)
    models, cfg, state = load_models(), load_config(), load_state()
    if not dry:
        try:
            sync(now - timedelta(days=8), models, cfg["products"])
        except Exception as e:  # the ledger must never stop the quota switch
            print("usage: token ledger sync failed: %s" % e, file=sys.stderr)
    for prod in cfg["products"]:  # close runs killed from outside (no exit row): runs.py
        try:
            import runs
            closed = runs.reconcile(prod, dry=dry)
            if closed:
                print("%s: %s %d run(s) whose process is gone (no exit recorded)"
                      % (os.path.basename(prod), "would close" if dry else "closed", len(closed)))
        except Exception as e:
            print("usage: run reconcile failed for %s: %s" % (prod, e), file=sys.stderr)
    quotas = effective_quotas(models, state)
    since = now - timedelta(days=15)
    recs, hits, _ = collect(since, models, cfg["products"])
    for c in calibrate(state, hits, recs, quotas, since):
        print("calibrated %s weekly budget from a limit hit: %s at %s" % (c["family"], _money(c["usd"]), c["ts"][:16]))
    status = quota_status(recs, quotas, state, now)
    events = apply_switches(status, quotas, state, cfg["products"], now, dry=dry)
    for action, fam, why in events:
        print("%s %s: %s" % (action, fam, why))
        state.setdefault("events", []).append({"ts": now.isoformat(), "action": action, "family": fam, "why": why})
        if not dry:
            notify("company: %s %s" % (fam, action), why)
    print_status(status)
    if not dry:
        write_status(status, now)
    due = force_report or report_due(cfg, state, datetime.now().astimezone())
    if due and not dry:
        kind, start, end = due
        path = write_report(kind, start, end, models, cfg, state)
        state["last_report_end"] = end.isoformat()
        print("report: %s" % path)
        notify("company: %s report ready" % kind, path)
    if not dry:
        msg = sync_check_job(models, state)
        if msg:
            print(msg)
        save_state(state)


LABEL = "dev.sirb.usage"
LABEL_CHECK = "dev.sirb.usage-check"
PLIST = os.path.join(HOME, "Library", "LaunchAgents", LABEL + ".plist")
PLIST_CHECK = os.path.join(HOME, "Library", "LaunchAgents", LABEL_CHECK + ".plist")


def _plist(label, action, entries, log):
    path = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + os.path.join(HOME, ".local", "bin")
    env = [("PATH", path)]
    for suffix in _env.VARS:
        val = _env.get(suffix)
        if val is not None:
            env.append((f"SIRB_{suffix}", val))
            env.append((f"COMPANY_{suffix}", val))
    env_xml = "".join("<key>%s</key><string>%s</string>" % (k, escape(v)) for k, v in env)
    return """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>%s</string>
  <key>ProgramArguments</key>
  <array><string>%s</string><string>%s</string><string>usage</string><string>%s</string></array>
  <key>StartCalendarInterval</key>%s
  <key>EnvironmentVariables</key><dict>%s</dict>
  <key>StandardOutPath</key><string>%s</string>
  <key>StandardErrorPath</key><string>%s</string>
</dict>
</plist>
""" % (label, sys.executable, COMPANY, action, _intervals(entries), env_xml, log, log)


NIGHTLY = (23, 30)
CHECK_DELAY = timedelta(minutes=5)


def check_schedule(models, state):
    """When `check` runs: 5 minutes after every family's weekly reset (models.yml `quotas`, or learned from a
    reading), plus the one-off return times the switch rule recorded for families whose reset is unknown.
    launchd entries: Weekday 0 = Sunday."""
    entries = []
    for fam, q in sorted(effective_quotas(models, state).items()):
        spec = _reset_spec(q)
        if not spec:
            continue
        wd, h, m = spec
        base = datetime(2026, 1, 5, h, m, tzinfo=tz_of(q)) + timedelta(days=wd) + CHECK_DELAY  # 2026-01-05 is a Monday
        t = base.astimezone(local_tz())
        entries.append({"Weekday": (t.weekday() + 1) % 7, "Hour": t.hour, "Minute": t.minute})
    for fam, due in sorted((state.get("auto_down") or {}).items()):
        t = (datetime.fromisoformat(due) + CHECK_DELAY).astimezone(local_tz())
        entries.append({"Month": t.month, "Day": t.day, "Hour": t.hour, "Minute": t.minute})
    uniq = []
    for e in entries:
        if e not in uniq:
            uniq.append(e)
    return uniq


def _intervals(entries):
    return "<array>" + "".join("<dict>" + "".join("<key>%s</key><integer>%d</integer>" % kv for kv in e.items()) + "</dict>"
                               for e in entries) + "</array>"


def _load(path, label, action, entries, log):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(_plist(label, action, entries, log))
    subprocess.run(["launchctl", "unload", path], capture_output=True)
    p = subprocess.run(["launchctl", "load", path], capture_output=True, text=True)
    return "" if p.returncode == 0 else "; launchctl said " + p.stderr.strip()


def describe(entries):
    out = []
    for e in entries:
        if "Weekday" in e:
            out.append("%s %02d:%02d" % (DAYS[(e["Weekday"] - 1) % 7], e["Hour"], e["Minute"]))
        else:
            out.append("%02d-%02d %02d:%02d (once)" % (e["Month"], e["Day"], e["Hour"], e["Minute"]))
    return ", ".join(out) or "never (no reset time known)"


def sync_check_job(models, state, force=False):
    """Reschedule the check job when the reset times changed (called by install, nightly, check and reading).
    The check job exists only after `company usage install`; reading or nightly code never creates launchd jobs."""
    if not force and not os.path.exists(PLIST):
        return None
    entries = check_schedule(models, state)
    if not force and state.get("check_schedule") == entries and os.path.exists(PLIST_CHECK):
        return None
    err = _load(PLIST_CHECK, LABEL_CHECK, "check", entries, os.path.join(STATE_DIR, "check.log"))
    state["check_schedule"] = entries
    return "check job: %s%s" % (describe(entries), err)


def install():
    """Two launchd jobs: `nightly` at 23:30 (usage, switch rule, reports) and `check` 5 minutes after each weekly
    reset (lift the families that were down). launchd runs a missed time when the Mac wakes."""
    os.makedirs(STATE_DIR, exist_ok=True)
    models, state = load_models(), load_state()
    err = _load(PLIST, LABEL, "nightly", [{"Hour": NIGHTLY[0], "Minute": NIGHTLY[1]}],
                os.path.join(STATE_DIR, "nightly.log"))
    print("nightly job: every day %02d:%02d%s" % (NIGHTLY[0], NIGHTLY[1], err))
    print(sync_check_job(models, state, force=True))
    save_state(state)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="company usage", description="Token use, plan quotas and the structure report.")
    ap.add_argument("action", nargs="?", default="status",
                    choices=["status", "nightly", "check", "report", "install", "reading", "sync"])
    ap.add_argument("family", nargs="?", help="reading: the model family (claude, glm, gemini)")
    ap.add_argument("--remaining", type=float, help="reading: %% of the weekly limit remaining, as the tool shows it")
    ap.add_argument("--refreshes-in", help="reading: time to the weekly refresh, e.g. 43h29m")
    ap.add_argument("--note")
    ap.add_argument("--dry-run", action="store_true", help="nightly: show what would switch, change nothing")
    ap.add_argument("--kind", choices=["weekly", "monthly"], default="weekly")
    ap.add_argument("--from", dest="start", help="report: first day (YYYY-MM-DD)")
    ap.add_argument("--to", dest="end", help="report: last day (YYYY-MM-DD)")
    ap.add_argument("--no-analysis", action="store_true")
    ap.add_argument("--by-role", action="store_true", help="tokens and cost per role, seat and work folder (token ledger)")
    ap.add_argument("--since", help="--by-role: runs that ended on or after YYYY-MM-DD; sync: logs from that day on")
    ap.add_argument("--all", action="store_true", help="sync: every log still on disk (the backfill)")
    ap.add_argument("--no-sync", action="store_true", help="--by-role: read the ledger as it is, without a sync first")
    a = ap.parse_args(argv)
    if a.action == "install":
        return install()
    if a.action == "nightly":
        return nightly(dry=a.dry_run)
    if a.action == "check":
        return check(dry=a.dry_run)
    if a.action == "reading":
        if not (a.family and a.remaining is not None and a.refreshes_in):
            raise SystemExit("usage: company usage reading FAMILY --remaining PCT --refreshes-in 43h29m")
        return reading(a.family, a.remaining, a.refreshes_in, a.note)
    models, cfg, state = load_models(), load_config(), load_state()
    if a.action == "sync":
        since = (EPOCH if a.all else datetime.strptime(a.since, "%Y-%m-%d").replace(tzinfo=local_tz()) if a.since
                 else datetime.now(timezone.utc) - timedelta(days=8))
        for prod, (added, unknown, sessions) in sync(since, models, cfg["products"]).items():
            print("%s: %d runs added (%d without a log), %d orchestrator/subagent sessions added or updated"
                  % (os.path.basename(prod), added, unknown, sessions))
        return
    if a.by_role:
        import ledger
        if not a.no_sync:
            sync(datetime.now(timezone.utc) - timedelta(days=8), models, cfg["products"])
        for prod in cfg["products"]:
            print(by_role_text(os.path.basename(prod), ledger.by_role(ledger.read(ledger.path(prod)), a.since)))
        return
    if a.action == "report":
        tz = local_tz()
        end = (datetime.strptime(a.end, "%Y-%m-%d").replace(tzinfo=tz) if a.end else datetime.now(tz)) + timedelta(days=1)
        end = end.replace(hour=0, minute=0, second=0, microsecond=0)
        start = datetime.strptime(a.start, "%Y-%m-%d").replace(tzinfo=tz) if a.start else end - timedelta(days=7 if a.kind == "weekly" else 30)
        print(write_report(a.kind, start, end, models, cfg, state, with_analysis=not a.no_analysis))
        return
    now = datetime.now(timezone.utc)
    recs, hits, _ = collect(now - timedelta(days=8), models, cfg["products"])
    print_status(quota_status(recs, effective_quotas(models, state), state, now))
