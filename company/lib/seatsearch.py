"""Seat research: ask one model of each family on this machine which models fit which role (web + what the machine
lists), combine their rankings by Borda count, and let the top-ranked model write the final suggestion.
The suggestion is checked against the seat rules and stored in $COMPANY_STATE_DIR/seat-research/; it is applied only
when the owner presses Apply. No tool, family or model name appears here: they all come from the catalog."""
import concurrent.futures
import copy
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import threading
import uuid

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import catalog  # noqa: E402
import detect  # noqa: E402
import env as _env  # noqa: E402
import oneshot  # noqa: E402
import recommend  # noqa: E402

RESEARCH_S = 900
WRITE_S = 900
FRESH_S = 30 * 60  # a running research older than this counts as lost
SEAT_OF_TIER = {"high": "planning", "mid": "mid", "low": "low"}
TIER_RANK = {"low": 0, "mid": 1, "high": 2}


def _by_rank(tiers):
    return sorted(tiers, key=lambda t: TIER_RANK.get(t, 1))


ID_RX = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")


def research_dir():
    return os.path.join(catalog.state_dir(), "seat-research")


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def new_id():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


def _native(cli, row):
    return row["family"] in (cli.providers_all().get(row["tool"], {}).get("families") or [])


def _native_first(cli, rows):
    return [r for r in rows if _native(cli, r)] + [r for r in rows if not _native(cli, r)]


def machine(cli):
    """[{"tool", "family", "model", "cli"}]: the models the tools that work on this machine offer now."""
    out, seen = [], set()
    M = cli.models()
    down_p, down_f = cli.down_providers(), cli.down_families()
    for tool, prov in sorted(cli.providers_all().items()):
        if not prov.get("enabled", True) or not detect.installed(prov)["installed"] or tool in down_p:
            continue
        if (prov.get("check") or {}).get("signin") and detect.verify(prov)["signed_in"] is False:
            continue
        for m in catalog.models_of(tool, M, prov):
            if m["family"] in down_f or cli.model_down(m["id"]) or (tool, m["id"]) in seen:
                continue
            seen.add((tool, m["id"]))
            out.append({"tool": tool, "family": m["family"], "model": m["id"], "cli": m["cli"]})
    return out


def participants(cli, mach):
    """One researcher per family: the family's planning model when a tool offers it, else its first candidate."""
    planning = {f: ((s or {}).get("planning") or {}).get("id") for f, s in (cli.models().get("families") or {}).items()}
    out = []
    for fam in sorted({r["family"] for r in mach}):
        cands = _native_first(cli, [r for r in mach if r["family"] == fam])
        pick = next((r for r in cands if planning.get(fam) and r["model"] == planning[fam]), cands[0])
        out.append({"family": fam, "model": pick["model"], "tool": pick["tool"], "cli": pick["cli"]})
    return out


def seat_for(row):
    return {"family": row["family"], "model_id": row["model"], "tier": "high", "provider": row["tool"],
            "ids": {f"{row['tool']}_cli": row["cli"]}}


def roles_of(cli, cfg):
    idx = cli.index().get("roles") or {}
    names = list((cfg or {}).get("roles") or {}) if (cfg or {}).get("roles") else list(cli.index().get("core") or [])
    out = []
    for role in names:
        spec = dict(idx.get(role) or {})
        spec.update(((cfg or {}).get("roles") or {}).get(role) or {})
        t = spec.get("tier", "mid")
        out.append({"role": role, "tiers": list(t) if isinstance(t, list) else [t],
                    "not_lead": spec.get("family") == "not-lead"})
    return out


def current_roles(cli, cfg, research_roles):
    """The roles a finished research covered, with their tiers as the product (or the company about to be made)
    has them now: a role whose tiers changed since is checked on its current tiers (fix pass 2, review 5/6)."""
    names = [r["role"] for r in research_roles]
    now = {r["role"]: r for r in roles_of(cli, cfg)}
    return [now.get(n) or r for n, r in zip(names, research_roles)]


def tier_changes(cli, cfg, research_roles):
    """[{"key", "params"}]: every covered role whose tiers are not the ones the research proposed (and showed) models
    for. Any change makes the suggestion stale: it is refused, never applied with a model nobody saw (fix pass 3,
    review 6)."""
    out = []
    for now, was in zip(current_roles(cli, cfg, research_roles), research_roles):
        if sorted(now["tiers"]) != sorted(was["tiers"]):
            out.append({"key": "research.tiers_changed", "params": {"role": was["role"]}})
    return out


def parse_json(text):
    """The JSON object a model ended its answer with: the last ```json block, else the outermost object found."""
    text = text or ""
    for blk in reversed(re.findall(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL)):
        try:
            d = json.loads(blk)
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    dec, best = json.JSONDecoder(), None
    for i in [m.start() for m in re.finditer(r"\{", text)][::-1]:
        try:
            d, end = dec.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(d, dict) and (best is None or end >= best[1]):
            best = (d, end)
    return best[0] if best else None


def _points(lst, known):
    seen = []
    for i in lst or []:
        if isinstance(i, str) and i in known and i not in seen:
            seen.append(i)
    return {i: len(seen) - k for k, i in enumerate(seen)}


def borda(findings, known):
    """[(model id, points)] best first: points from every family's `overall` list, ties by `planning`, then id."""
    total, plan = {}, {}
    for f in findings.values():
        for i, p in _points(f.get("overall"), known).items():
            total[i] = total.get(i, 0) + p
        for i, p in _points(f.get("planning"), known).items():
            plan[i] = plan.get(i, 0) + p
    return sorted(total.items(), key=lambda kv: (-kv[1], -plan.get(kv[0], 0), kv[0]))


def seats_yml(prop, mach):
    out = {}
    for fam, keys in (prop.get("seats") or {}).items():
        for key, model in (keys or {}).items():
            out.setdefault(fam, {})[key] = {
                "id": model, "tier": "high" if key == "planning" else key,
                "ids": {f"{r['tool']}_cli": r["cli"] for r in mach if r["model"] == model}}
    return {"families": out}


def to_cfg(cfg, roles, prop, alone=False):
    """`alone`: the lead's family is the only one on this machine, so a not-lead role may share it (no pin)."""
    cfg2 = copy.deepcopy(cfg) if cfg else {"roles": {}}
    cfg2.setdefault("roles", {})
    lead = prop["lead_family"]
    cfg2["lead_family"] = lead
    for r in roles:
        spec = cfg2["roles"].setdefault(r["role"], {})
        e = (prop.get("roles") or {}).get(r["role"]) or {}
        fam = e.get("family")
        follows = fam == lead and (alone if r["not_lead"] else "high" in r["tiers"])
        spec["seat_family"] = None if follows else fam
        bf = e.get("backup_family")
        spec["backup"] = [bf] if bf and bf != fam else []
        for k in ("seat_family", "backup"):
            if spec.get(k) in (None, []):
                spec.pop(k, None)
    return cfg2


_URL = re.compile(r"^https?://\S{1,500}$")


def _shape_ok(prop, fams):
    """Every nested value of the writer's answer has the type and range the code relies on (T18, review 7)."""
    def opt(v):
        return v is None or isinstance(v, str)
    if not (isinstance(prop, dict) and isinstance(prop.get("lead_family"), str) and prop["lead_family"]
            and isinstance(prop.get("roles"), dict) and isinstance(prop.get("seats"), dict)):
        return False
    for fam, keys in prop["seats"].items():
        if not (isinstance(fam, str) and isinstance(keys, dict) and set(keys) <= set(catalog.SEAT_KEYS)):
            return False
        if not all(isinstance(m, str) and catalog.SAFE_ID.match(m) for m in keys.values()):
            return False
    order = prop.get("order", {})
    if order is None:
        order = {}
    if not (isinstance(order, dict) and set(order) <= {"planning", "implementation"}):
        return False
    for lst in order.values():
        if not (isinstance(lst, list) and all(isinstance(f, str) and f in fams for f in lst)):
            return False
    for role, e in prop["roles"].items():
        if not isinstance(e, dict):
            return False
        if not all(opt(e.get(k)) for k in ("family", "model", "backup_family", "backup_model")):
            return False
        why = e.get("why", "")
        if not (isinstance(why, str) and len(why) <= 300):
            return False
        src = e.get("sources", [])
        if not isinstance(src, list) or len(src) > 20:
            return False
        for x in src:
            if not (isinstance(x, dict) and isinstance(x.get("title"), str) and isinstance(x.get("date"), str)
                    and isinstance(x.get("url"), str) and _URL.match(x["url"])):
                return False
    return True


def merged_seats(prop, mach, base=None):
    """The machine's whole seats dict after this suggestion (nothing written): `base` (default: seats.yml now) with the
    suggestion's seats and orders laid in."""
    s = copy.deepcopy(catalog.load_seats() if base is None else base)
    for fam, keys in seats_yml(prop, mach)["families"].items():
        for key, spec in keys.items():
            catalog.merge_seat(s, fam, key, spec["id"], spec["ids"], spec["tier"])
    order = prop.get("order") or {}
    if order.get("planning") or order.get("implementation"):
        catalog.merge_orders(s, order.get("planning"), order.get("implementation"))
    return s


def proposal_problems(cli, cfg, roles, prop, mach):
    """[{"key", "params"}] (empty = good): the answer's shape, its model ids, then the seat rules on the real routes."""
    bad = [{"key": "research.bad_answer", "params": {}}]
    if not _shape_ok(prop, {r["family"] for r in mach}):
        return bad
    have = {(r["family"], r["model"]) for r in mach}
    out = []
    for fam, keys in prop["seats"].items():
        for k in catalog.SEAT_KEYS:
            if k in keys and (fam, keys[k]) not in have:
                out.append({"key": "research.unknown_model", "params": {"model": keys[k], "family": fam}})
    if out:
        return out
    for r in roles:
        e = prop["roles"].get(r["role"])
        if not e:
            out.append({"key": "research.missing_role", "params": {"role": r["role"]}})
            continue
        for fam, model in ((e.get("family"), e.get("model")), (e.get("backup_family"), e.get("backup_model"))):
            if model is None and fam is None:
                continue
            seats = prop["seats"].get(fam) or {}
            # exactly what Apply resolves: every tier of the role has its seat in the suggestion, and the model shown
            # is the one its top tier runs (T18, review 6; fix pass: the other tiers are shown by `tier_models`)
            want = [seats.get(SEAT_OF_TIER.get(t)) for t in _by_rank(r["tiers"])]
            if None in want or model != want[-1]:
                out.append({"key": "research.unknown_model", "params": {"model": model, "family": fam}})
    if out:
        return out
    cfg2 = to_cfg(cfg, roles, prop, alone={r["family"] for r in mach} == {prop["lead_family"]})
    idx = {r["role"]: {"tier": r["tiers"], **({"family": "not-lead"} if r["not_lead"] else {})} for r in roles}
    with catalog.preview(cli, merged_seats(prop, mach)):
        M2 = cli.models()
        reach = recommend.reachable(cli, cfg2)  # the real routes of the product's tools (T18, review 5)
        v = recommend.validate(M2, cfg2, idx, reach)
    out = [{"key": x["key"], "params": dict(x["params"], role=x["role"])} for x in v["violations"]]
    for r in roles:  # every family the suggestion names must run on one of the product's own tools
        e = prop["roles"].get(r["role"]) or {}
        keys = [SEAT_OF_TIER[t] for t in r["tiers"] if t in SEAT_OF_TIER]
        for fam in (e.get("family"), e.get("backup_family")):
            if fam and not all((reach.get(fam) or {}).get(k) for k in keys):
                out.append({"key": "research.unreachable", "params": {"family": fam, "role": r["role"]}})
    return out


def _list_of(f):
    return isinstance(f, dict) and isinstance(f.get("overall"), list)


def run(cli, cfg, out_path, ask=oneshot.ask):
    """The whole job; writes the state file `out_path` after every change."""
    lock = threading.Lock()
    st = {"id": os.path.basename(out_path)[:-5] if out_path.endswith(".json") else os.path.basename(out_path),
          "started": _now(), "status": "running", "families": {}, "writer": None, "ranking": [], "proposal": None,
          "problems": [], "finished": None, "roles": []}

    def save():
        with lock:
            catalog._atomic(out_path, json.dumps(st, indent=1))

    def end(status, problems=None):
        st["status"], st["finished"] = status, _now()
        st["problems"] = (problems or []) + [x for x in st["problems"] if x["key"] == "research.list_failed"
                                             and x not in (problems or [])]
        save()
        return st

    try:
        return _run(cli, cfg, st, save, end, ask)
    except Exception:  # a job never stays "running" (T18)
        return end("failed", [{"key": "research.bad_answer", "params": {}}])


def _run(cli, cfg, st, save, end, ask):
    listed = catalog.refresh(cli)  # research what the tools list now, not an old listing (T18, review 4)
    for tool, t in sorted((listed.get("tools") or {}).items()):
        if t.get("error"):
            st["problems"].append({"key": "research.list_failed", "params": {"tool": tool}})
    mach = machine(cli)
    parts = participants(cli, mach)
    if not parts:
        return end("failed", [{"key": "research.no_family", "params": {}}])
    roles = roles_of(cli, cfg)
    st["roles"] = roles
    for p in parts:
        st["families"][p["family"]] = {"model": p["model"], "tool": p["tool"], "state": "researching", "detail": ""}
    save()
    shown = json.dumps([{k: r[k] for k in ("tool", "family", "model")} for r in mach], indent=1)
    shown_roles = json.dumps(roles, indent=1)
    with open(os.path.join(cli.TPL_DIR, "SEAT-RESEARCH.md"), encoding="utf-8") as f:
        prompt = f.read().replace("{machine}", shown).replace("{roles}", shown_roles)
    findings = {}

    def one(p):
        try:
            r = ask(cli, seat_for(p), prompt, RESEARCH_S)
        except Exception as e:  # a tool that cannot start is that family's failure, not the job's
            r = {"rc": 1, "out": str(e)}
        d = parse_json(r["out"]) if r["rc"] == 0 else None
        fam = st["families"][p["family"]]
        if _list_of(d):
            known = {r["model"] for r in mach}
            findings[p["family"]] = dict(d, **{k: [i for i in d[k] if isinstance(i, str) and i in known]
                                              for k in ("overall", "planning") if isinstance(d.get(k), list)})
            fam["state"] = "done"
        else:
            fam["state"] = "failed"
            fam["detail"] = "timed out" if r["rc"] == 124 else detect._detail(r["out"]) or f"exit {r['rc']}"
        save()

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(parts)) as ex:
        list(ex.map(one, parts))
    if not findings:
        return end("failed", [{"key": "research.all_failed", "params": {}}])
    st["ranking"] = [[i, p] for i, p in borda(findings, {r["model"] for r in mach})]
    if not st["ranking"]:
        return end("failed", [{"key": "research.no_ranking", "params": {}}])
    top = st["ranking"][0][0]
    row = _native_first(cli, [r for r in mach if r["model"] == top])[0]
    st["writer"] = {"family": row["family"], "model": row["model"], "tool": row["tool"]}
    save()
    with open(os.path.join(cli.TPL_DIR, "SEAT-WRITE.md"), encoding="utf-8") as f:
        wprompt = f.read().replace("{machine}", shown).replace("{roles}", shown_roles).replace(
            "{findings}", json.dumps({fam: fd for fam, fd in findings.items()}, indent=1))
    try:
        r = ask(cli, seat_for(row), wprompt, WRITE_S)
    except Exception as e:
        r = {"rc": 1, "out": str(e)}
    prop = parse_json(r["out"]) if r["rc"] == 0 else None
    if prop is None:
        detail = "timed out" if r["rc"] == 124 else detect._detail(r["out"]) or f"exit {r['rc']}"
        return end("failed", [{"key": "research.writer_failed", "params": {"detail": detail}}])
    st["proposal"] = prop
    problems = proposal_problems(cli, cfg, roles, prop, mach)
    if problems:
        return end("failed", problems)
    tier_models(prop, roles)
    return end("done")


def tier_models(prop, roles):
    """Each role's model per tier, for the primary and the backup family, exactly as Apply resolves them (fix pass,
    review 6): a builder on low and mid shows both models, not one."""
    for r in roles:
        e = prop["roles"].get(r["role"])
        if not e:
            continue
        for fam_k, out_k in (("family", "tier_models"), ("backup_family", "backup_tier_models")):
            seats = prop["seats"].get(e.get(fam_k)) or {}
            e[out_k] = {t: seats[SEAT_OF_TIER[t]] for t in _by_rank(r["tiers"])
                        if e.get(fam_k) and SEAT_OF_TIER.get(t) in seats}


def _load_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def latest():
    files = sorted(glob.glob(os.path.join(research_dir(), "*.json")))
    d = _load_file(files[-1]) if files else None
    if d and d.get("status") == "running":
        try:
            age = (datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(d["started"])).total_seconds()
        except (KeyError, ValueError):
            age = FRESH_S + 1
        if age > FRESH_S:
            d["status"], d["problems"] = "failed", [{"key": "research.lost", "params": {}}]
    return d


def load(rid):
    if not isinstance(rid, str) or not ID_RX.match(rid):
        return None
    return _load_file(os.path.join(research_dir(), rid + ".json"))


def start(cli, root):
    """Begin a research in the background and return its id; RuntimeError("running") when one already runs."""
    cur = latest()
    if cur and cur.get("status") == "running":
        raise RuntimeError("running")
    rid = new_id()
    path = os.path.join(research_dir(), rid + ".json")
    catalog._atomic(path, json.dumps({"id": rid, "started": _now(), "status": "running", "families": {},
                                      "writer": None, "ranking": [], "proposal": None, "problems": [],
                                      "finished": None, "roles": []}, indent=1))
    if os.name == "nt":
        cfg = cli.load_company(root) if os.path.exists(os.path.join(cli.cdir(root), "company.yml")) else {}
        threading.Thread(target=run, args=(cli, cfg, path), daemon=True).start()
        return rid
    with open(path + ".log", "w") as log:
        subprocess.Popen([sys.executable, os.path.join(cli.KIT, "company", "bin", "company"), "seats", "research",
                          "--out", path], cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                         start_new_session=True, env=_env.mirror(dict(os.environ)))
    return rid


def plan(cli, cfg, research):
    """(the machine's whole new seats dict, the new company.yml) for a finished research; nothing is written: the
    caller validates both together and then writes them (T18, review 1/3)."""
    if research.get("status") != "done":
        raise ValueError("not done")
    prop = research["proposal"]
    mach = machine(cli)
    alone = {r["family"] for r in mach} == {prop["lead_family"]}
    return merged_seats(prop, mach), to_cfg(cfg, research["roles"], prop, alone=alone)


def fresh(max_days=7):
    """The latest research when it finished (done) less than `max_days` days ago, else None."""
    d = latest()
    if not d or d.get("status") != "done":
        return None
    try:
        age = datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(d["finished"])
    except (KeyError, TypeError, ValueError):
        return None
    return d if age < datetime.timedelta(days=max_days) else None
