"""The console's seat recommender: which model family each hired role should run on, with the rule behind each
choice. Pure functions over data the caller passes in (models.yml, company.yml, index.yml roles, reachability):
no file reads, and no model or family names in code; they all come from rules/models.yml.

Rationale and warning items are {"key": <i18n key>, "params": {...}} so the console can show them in any language.
"""

SEAT_KEYS = {"high": "planning", "mid": "mid", "low": "low"}


def _tiers(spec):
    t = spec.get("tier", "mid")
    return list(t) if isinstance(t, list) else [t]


def _seat_keys(spec):
    return [SEAT_KEYS[t] for t in _tiers(spec) if t in SEAT_KEYS]


def _is_high(spec):
    return "high" in _tiers(spec)


def _spec(idx, cfg, role):
    s = dict(idx.get(role) or {})
    s.update(((cfg.get("roles") or {}).get(role)) or {})
    return s


def orders(M):
    """(high order, implementation order): models.yml `recommend.planning_order` / `implementation_order`, each
    followed by the remaining families in models.yml order."""
    fams = list(M.get("families") or {})
    hi = [f for f in ((M.get("recommend") or {}).get("planning_order") or []) if f in fams]
    lo = [f for f in (M.get("implementation_order") or []) if f in fams]
    return hi + [f for f in fams if f not in hi], lo + [f for f in fams if f not in lo]


def reachable(cli, cfg):
    """{family: {"planning": bool, "mid": bool, "low": bool}}: True when an enabled, working tool runs that family's
    seat and neither the family nor the seat's model is marked down. `cli` is the loaded bin/company module."""
    M = cli.models()
    down, mdown = cli.down_families(), cli.down_models()
    out = {}
    for fam, seats in (M.get("families") or {}).items():
        out[fam] = {}
        for key in ("planning", "mid", "low"):
            seat_id = ((seats or {}).get(key) or {}).get("id") or ""
            out[fam][key] = bool(seat_id) and fam not in down and not cli.model_down(seat_id, mdown) \
                and bool(cli.routes(cfg, fam, key))
    return out


def _ok(reach, fam, keys):
    return bool(keys) and all((reach.get(fam) or {}).get(k) for k in keys)


def _model(M, fam, key):
    return ((M["families"].get(fam) or {}).get(key) or {}).get("id")


def one_family_model(M, fam, lead_var=None):
    """The planning model a not-lead role takes when `fam` (the lead's) is the only reachable family: models.yml
    `one_family_variant` of that seat when it names one and it is not the lead's own `variant:` (`lead_var`), else the
    seat's own model (the same rule as `company seat`)."""
    seat = (M["families"].get(fam) or {}).get("planning") or {}
    alt = (M.get("one_family_variant") or {}).get(fam)
    var = ((seat.get("variants") or {}).get(alt) or {}) if alt and alt != lead_var else {}
    return var.get("id") or seat.get("id")


def suggest(M, cfg, idx, reach):
    """The proposal for every hired role (company.yml `roles`):
    {"proposal": {"lead_family": f|None, "roles": {role: {"seat_family": f|None, "backup": [f] or []}}},
     "rationale": {role: [item, ...]}, "warnings": [{"level": "warn"|"danger", "key", "params"}]}.
    Rules: the lead on the first reachable family of planning_order; a not-lead role on the first reachable other
    family, or with none (one family) on the lead's family with a warning (models.yml `one_family_variant` names the
    model, a second family stays recommended); other high roles follow the lead (seat_family None); low/mid roles on the first implementation_order
    family reachable at all their tiers; one backup per role on another reachable family (never the lead's family
    for a not-lead role)."""
    hi, lo = orders(M)
    out = {"proposal": {"lead_family": None, "roles": {}}, "rationale": {}, "warnings": []}
    planning = [f for f in hi if _ok(reach, f, ["planning"])]
    if not planning:
        out["warnings"].append({"level": "danger", "key": "rec.no_family", "params": {}})
        return out
    lead = planning[0]
    out["proposal"]["lead_family"] = lead
    if len(planning) < 2:
        out["warnings"].append({"level": "warn", "key": "rec.single_family", "params": {"family": lead}})
    for role in (cfg.get("roles") or {}):
        spec = _spec(idx, cfg, role)
        keys = _seat_keys(spec)
        not_lead = spec.get("family") == "not-lead"
        high = _is_high(spec)
        why = []
        if role == "lead":
            sf, primary = None, lead
            why.append({"key": "rec.lead_strongest", "params": {"family": lead, "model": _model(M, lead, "planning")}})
        elif high and not_lead:
            cands = [f for f in hi if f != lead and _ok(reach, f, keys)]
            sf = primary = cands[0] if cands else None
            if sf:
                why.append({"key": "rec.not_lead", "params": {"family": sf, "model": _model(M, sf, "planning"),
                                                               "lead_family": lead}})
            elif _ok(reach, lead, keys):
                primary = lead  # one family: shares the lead's (no pin: `company seat` picks it), with a warning
                lead_var = ((cfg.get("roles") or {}).get("lead") or {}).get("variant")
                why.append({"key": "rec.not_lead_one_family", "params": {"family": lead,
                                                                          "model": one_family_model(M, lead, lead_var)}})
            else:
                out["warnings"].append({"level": "warn", "key": "rec.needs_second_family", "params": {"role": role}})
        elif high:
            sf, primary = None, lead
            why.append({"key": "rec.follows_lead", "params": {"family": lead, "model": _model(M, lead, "planning")}})
        else:
            cands = [f for f in lo if _ok(reach, f, keys)]
            sf = primary = cands[0] if cands else None
            if sf:
                why.append({"key": "rec.builder_cheap", "params": {"family": sf,
                                                                   "models": [_model(M, sf, k) for k in keys]}})
            else:
                out["warnings"].append({"level": "danger", "key": "rec.no_family_for_role", "params": {"role": role}})
        order = hi if high else lo
        backup = [f for f in order if f != primary and _ok(reach, f, keys) and not (not_lead and f == lead)][:1]
        if backup:
            why.append({"key": "rec.backup", "params": {"family": backup[0],
                                                        "model": _model(M, backup[0], keys[-1])}})
        else:
            out["warnings"].append({"level": "warn", "key": "rec.no_backup", "params": {"role": role}})
        out["proposal"]["roles"][role] = {"seat_family": sf, "backup": backup}
        out["rationale"][role] = why
    return out


def validate(M, cfg, idx, reach):
    """Check a company.yml (or a proposal merged into one) against the rules.
    {"violations": [...], "warnings": [...]}, each {"role", "key", "params"}. Violations block saving."""
    fams = set(M.get("families") or {})
    lead = cfg.get("lead_family")
    v, w = [], []
    if lead not in fams:
        v.append({"role": "lead", "key": "seat.unknown_family", "params": {"family": lead}})
    elif not _ok(reach, lead, ["planning"]):
        w.append({"role": "lead", "key": "seat.unreachable", "params": {"family": lead}})
    alone = lead in fams and _ok(reach, lead, ["planning"]) and not any(
        f != lead and _ok(reach, f, ["planning"]) for f in fams)
    for role in (cfg.get("roles") or {}):
        spec = _spec(idx, cfg, role)
        keys = _seat_keys(spec)
        not_lead = spec.get("family") == "not-lead"
        if not_lead and alone and _is_high(spec):
            w.append({"role": role, "key": "seat.one_family", "params": {"family": lead}})
        sf = spec.get("seat_family")
        backups = list(spec.get("backup") or [])
        for f in ([sf] if sf else []) + backups:
            if f not in fams:
                v.append({"role": role, "key": "seat.unknown_family", "params": {"family": f}})
        if sf and not_lead and sf == lead:
            v.append({"role": role, "key": "seat.violation_lead_family", "params": {"family": sf}})
        primary = sf or (lead if _is_high(spec) and not not_lead else None)
        if primary and primary in backups:
            v.append({"role": role, "key": "seat.backup_same", "params": {"family": primary}})
        if not_lead and lead in backups:
            v.append({"role": role, "key": "seat.backup_lead", "params": {"family": lead}})
        if sf in fams and not _ok(reach, sf, keys):
            w.append({"role": role, "key": "seat.unreachable", "params": {"family": sf}})
    return {"violations": v, "warnings": w}


def changes(cfg, proposal):
    """What applying `proposal` (suggest()["proposal"]) changes in `cfg`: [{"role", "from": {...}, "to": {...}}],
    the lead's family first (role "lead", keys lead_family), then each role whose seat_family or backup differs."""
    out = []
    if proposal.get("lead_family") and proposal["lead_family"] != cfg.get("lead_family"):
        out.append({"role": "lead", "from": {"lead_family": cfg.get("lead_family")},
                    "to": {"lead_family": proposal["lead_family"]}})
    for role, p in (proposal.get("roles") or {}).items():
        cur = ((cfg.get("roles") or {}).get(role)) or {}
        old = {"seat_family": cur.get("seat_family"), "backup": list(cur.get("backup") or [])}
        new = {"seat_family": p.get("seat_family"), "backup": list(p.get("backup") or [])}
        if old != new:
            out.append({"role": role, "from": old, "to": new})
    return out
