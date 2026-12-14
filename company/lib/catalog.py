"""What this machine has: the AI tools installed here and the models each one lists today (no fixed list).

Machine-wide state in $COMPANY_STATE_DIR (default ~/.config/company), never in a repo:
- `catalog.json`: the last listing per tool, plus the ids it listed before (`previous`) so a refresh can say what is
  new and what is gone;
- `seats.yml`: the machine's seat map, written only by the owner (Apply, "Use this"); same shape as the kit's
  rules/models.yml `families`, laid over it by `company`'s models();
- `providers/<tool>.yml`: tools the owner added from the console, laid over the kit's providers/*.yml.
The kit's rules/models.yml and providers/*.yml are starting hints. No tool, family or model name appears in this code:
a tool lists its models through its provider file's `models:` block, and a model's family comes from that block's
`family` pattern or, by default, from the first run of letters of its id (`glm-5.4` → `glm`)."""
import contextlib
import datetime
import json
import os
import re
import tempfile

import yaml

import detect
import env as _env

SEATS_HEAD = "# written by the company console; the kit's rules/models.yml stays the hint\n"
SEAT_KEYS = ("planning", "mid", "low")


def state_dir():
    return _env.state_dir()


def catalog_file():
    return os.path.join(state_dir(), "catalog.json")


def seats_file():
    return os.path.join(state_dir(), "seats.yml")


def prov_dir():
    return os.path.join(state_dir(), "providers")


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load():
    try:
        with open(catalog_file()) as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("tools", {})
            return d
    except (OSError, ValueError):
        pass
    return {"tools": {}}


def _atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def save(d):
    _atomic(catalog_file(), json.dumps(d, indent=1, sort_keys=True))


def load_seats():
    try:
        with open(seats_file()) as f:
            return yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return {}


def machine_providers():
    """{name: provider dict} from $COMPANY_STATE_DIR/providers/*.yml (bad files skipped)."""
    out, d = {}, prov_dir()
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".yml"):
            continue
        try:
            with open(os.path.join(d, fn)) as f:
                p = yaml.safe_load(f)
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(p, dict) and p.get("name"):
            out[p["name"]] = p
    return out


def overlay_models(kit_models, seats=None):
    """The kit's models.yml with the machine's seats.yml laid over it: per family, per seat key; `implementation_order`,
    `recommend`, `one_family_variant` replace whole values. No seats.yml → the kit dict itself, unchanged."""
    seats = load_seats() if seats is None else seats
    if not seats:
        return kit_models
    out = dict(kit_models)
    fams = {k: dict(v) for k, v in (kit_models.get("families") or {}).items()}
    for fam, keys in (seats.get("families") or {}).items():
        if isinstance(keys, dict):
            fams.setdefault(fam, {}).update(keys)
    out["families"] = fams
    for k in ("implementation_order", "recommend", "one_family_variant"):
        if k in seats:
            out[k] = seats[k]
    return out


def family_of(model_id, prov=None):
    """A model's family: the provider's `models.family` regex (group `family`) when it matches, else the first run of
    letters of the id's last path part, else that part."""
    last = str(model_id).rsplit("/", 1)[-1]
    pat = ((prov or {}).get("models") or {}).get("family")
    if pat:
        m = re.search(pat, str(model_id))
        if m and m.groupdict().get("family"):
            return m.group("family").lower()
    m = re.match(r"[a-z]+", last.lower())
    return m.group(0) if m else last


_LF = {}


def listed_families(tool):
    """The families of the models `tool` listed at its last refresh (empty when it has not listed): lets a family
    found only on this machine be routed by the tool that offers it (bin/company routes()). Cached per catalog.json
    mtime."""
    path = catalog_file()
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return set()
    if _LF.get("mt") != (path, mt):
        d = load()
        _LF.clear()
        _LF["mt"] = (path, mt)
        _LF["by"] = {t: {m.get("family") for m in (v.get("models") or []) if m.get("family")}
                     for t, v in (d.get("tools") or {}).items() if v.get("listed")}
    return set(_LF["by"].get(tool) or ())


SAFE_ID = re.compile(r"^[\w.:/@+-]{1,200}$")  # a model id goes into a shell line unquoted: nothing else passes


def _norm(s):
    return re.sub(r"[^a-z]", "", s.lower())


def signed_in_groups(text):
    """Normalised names of the signed-in groups a `groups_from` command prints ("●  Z.AI Coding Plan oauth" →
    `zaicodingplan`): box drawing, bullets and a trailing kind word (oauth, api, wellknown) removed."""
    out = set()
    for line in text.splitlines():
        line = re.sub(r"[^\w\s.\-/]", " ", line).strip()
        line = re.sub(r"\s+(oauth|api|wellknown|well-known)\s*$", "", line, flags=re.I)
        if re.search(r"[^\W\d_]{2}", line):
            n = _norm(line)
            if n:
                out.add(n)
    return out


def list_models(prov):
    """(models, error) from the provider's `models.list` command; ([], "no list") when it has none."""
    spec = prov.get("models") or {}
    if not spec.get("list") or not spec.get("pattern"):
        return [], "no list"
    rc, text = detect._run(list(spec["list"]))
    pat = re.compile(spec["pattern"])
    groups = None
    if spec.get("groups_from"):
        grc, gtext = detect._run(list(spec["groups_from"]))
        groups = signed_in_groups(gtext) if grc == 0 else set()
    out, seen = [], set()
    for line in text.splitlines():
        m = pat.match(line.rstrip("\r"))
        if not m:
            continue
        g = m.groupdict()
        mid = g.get("id")
        if not mid or mid in seen or not SAFE_ID.match(mid) or not SAFE_ID.match(g.get("cli") or mid):
            continue
        group = g.get("group") or ""
        if groups is not None and _norm(group) not in groups:
            continue
        seen.add(mid)
        out.append({"id": mid, "cli": g.get("cli") or mid, "label": (g.get("label") or "").strip(), "group": group,
                    "family": family_of(g.get("cli") or mid, prov)})
    if rc != 0 or not out:
        if rc != 0 or groups is None or not text.strip():
            return [], detect._detail(text) or f"exit {rc}"
        return [], "no signed-in models listed"
    return out, ""


def _seats(M):
    """(family, seat key, variant or None, seat dict) for every seat and variant of a models dict."""
    for fam, keys in (M.get("families") or {}).items():
        for key, seat in (keys or {}).items():
            if isinstance(seat, dict) and seat.get("id"):
                yield fam, key, None, seat
                for vname, v in (seat.get("variants") or {}).items():
                    if isinstance(v, dict) and v.get("id"):
                        yield fam, key, vname, v


def hints(M, tool, prov):
    """The kit's models for a tool that cannot list its own: every seat or variant id of `M` in a family the tool runs
    (or a headless family with a `<tool>_cli` id), marked `hint`."""
    fams = set(prov.get("families") or [])
    head = set(prov.get("headless_families") or [])
    out, seen = [], set()
    for fam, _key, _v, seat in _seats(M):
        ids = seat.get("ids") or {}
        if fam in fams or (fam in head and f"{tool}_cli" in ids):
            if seat["id"] in seen:
                continue
            seen.add(seat["id"])
            out.append({"id": seat["id"], "cli": ids.get(f"{tool}_cli") or seat["id"], "family": fam, "hint": True})
    return out


def models_of(tool, M=None, prov=None, d=None):
    """A tool's models: what it listed at the last refresh, else the kit's hints (needs `M` and `prov`)."""
    d = load() if d is None else d
    t = d.get("tools", {}).get(tool) or {}
    if t.get("listed"):
        return t.get("models") or []
    out = hints(M or {}, tool, prov or {}) if prov is not None else []
    have = {m["id"] for m in out}
    return out + [m for m in t.get("models") or [] if m.get("id") not in have]  # a proven model of a tool that cannot list


def refresh(cli):
    """Ask every installed tool that can list its models for them now; store the result; return
    {"tools": {tool: {"listed", "at", "error", "count", "new", "gone"}}, "affected": [{family, seat, variant, model,
    tool}]}. `affected`: every seat or variant of the effective models whose model a listing tool no longer lists.
    Nothing else changes."""
    M, provs = cli.models(), cli.providers_all()
    d = load()
    prev = dict(d.get("previous") or {})
    res, now = {}, _now()
    for tool, prov in provs.items():
        if not prov.get("enabled", True) or not detect.installed(prov)["installed"]:
            continue
        if not (prov.get("models") or {}).get("list"):
            res[tool] = {"listed": False, "at": now, "error": "", "count": len(hints(M, tool, prov)), "new": [],
                         "gone": [], "hint": True}
            proven = (prov.get("proof") or {}).get("model")
            kept = ([{"id": proven, "cli": proven, "family": (prov.get("families") or [family_of(proven)])[0]}]
                    if isinstance(proven, str) and SAFE_ID.match(proven) else [])
            d["tools"][tool] = {"listed": False, "at": now, "error": "", "models": kept}
            continue
        models, err = list_models(prov)
        old = d["tools"].get(tool) or {}
        before = [m["id"] for m in old.get("models") or []] if old.get("listed") else prev.get(tool) or []
        if err:
            res[tool] = {"listed": False, "at": now, "error": err, "count": 0, "new": [], "gone": []}
            d["tools"][tool] = dict(old, listed=bool(old.get("listed")), error=err, checked=now)
            continue
        ids = [m["id"] for m in models]
        if before:
            prev[tool] = before
        new = [i for i in ids if before and i not in before]
        gone = [i for i in before if i not in ids]
        d["tools"][tool] = {"listed": True, "at": now, "error": "", "models": models}
        res[tool] = {"listed": True, "at": now, "error": "", "count": len(ids), "new": new, "gone": gone}
    d["previous"], d["updated"] = prev, now
    save(d)
    affected = []
    for tool, r in res.items():
        if not r["listed"]:
            continue
        prov = provs[tool]
        listed = set()
        for m in d["tools"][tool]["models"]:
            listed |= {m["id"], m["cli"]}
        fams = set(prov.get("families") or []) | set(prov.get("headless_families") or [])
        for fam, key, var, seat in _seats(M):
            if fam not in fams:
                continue
            ids = seat.get("ids") or {}
            cli_id = ids.get(f"{tool}_cli")
            if fam not in (prov.get("families") or []) and not cli_id:
                continue
            want = cli_id or seat["id"]
            if want not in listed and seat["id"] not in listed:
                affected.append({"family": fam, "seat": key, "variant": var, "model": seat["id"], "tool": tool})
    return {"tools": res, "affected": affected}


def merge_seat(s, family, seat_key, model_id, ids=None, tier=None):
    """Lay one seat into the seats dict `s` (in memory) and return it."""
    if seat_key not in SEAT_KEYS:
        raise ValueError(f"seat must be one of {', '.join(SEAT_KEYS)}")
    fam = s.setdefault("families", {}).setdefault(family, {})
    seat = {"id": model_id, "tier": tier or {"planning": "high"}.get(seat_key, seat_key)}
    if ids:
        seat["ids"] = dict(ids)
    fam[seat_key] = seat
    return s


def merge_orders(s, planning=None, implementation=None):
    if planning is not None:
        s.setdefault("recommend", {})["planning_order"] = list(planning)
    if implementation is not None:
        s["implementation_order"] = list(implementation)
    return s


def save_seats(s):
    """Write the whole seats.yml at once; return its old text (None when there was none) for `restore_seats`."""
    try:
        with open(seats_file(), encoding="utf-8") as f:
            old = f.read()
    except OSError:
        old = None
    _atomic(seats_file(), SEATS_HEAD + yaml.safe_dump(s, sort_keys=False, allow_unicode=True, width=120))
    return old


def restore_seats(old):
    if old is None:
        try:
            os.remove(seats_file())
        except OSError:
            pass
    else:
        _atomic(seats_file(), old)


@contextlib.contextmanager
def preview(cli, seats):
    """Inside: `cli.models()` (and so routes / resolve / reachable) sees the seats dict `seats` instead of seats.yml.
    For checking a change before anything is written; callers hold the CLI module's lock."""
    real = cli.models
    kit = cli.load_yaml(os.path.join(cli.KIT, "rules", "models.yml"))
    cli.models = lambda: overlay_models(kit, seats)
    try:
        yield
    finally:
        cli.models = real


def write_seat(family, seat_key, model_id, ids=None, tier=None):
    """Merge one seat into the machine's seats.yml (the owner's choice: "Use this")."""
    s = merge_seat(load_seats(), family, seat_key, model_id, ids, tier)
    save_seats(s)
    return s


def write_orders(planning=None, implementation=None):
    """Set the machine's family orders in seats.yml (`recommend.planning_order`, `implementation_order`)."""
    s = merge_orders(load_seats(), planning, implementation)
    save_seats(s)
    return s
