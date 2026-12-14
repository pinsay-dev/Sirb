"""The company's token ledger: one JSON line per agent run, with its tokens and API-equivalent cost.

File: company/.dispatch/tokens.jsonl in the product's main checkout (git-ignored, next to the central RUNS.md).
Writers: `company run` (one entry per finished attempt, read from the run's own log: source "session") and
`company usage sync` (past runs matched to their logs afterwards: "estimate"; runs with no log: "unknown"; Claude Code
orchestrator sessions and their subagents: "session", replaced as they grow). Readers: `company usage --by-role`, the
progress page, `company dashboard`. Design: work folder 2026-10-14-role-token-usage, PLAN.md D1.
Stdlib only, Python 3.9.
"""
import json
import os

import compat

FIELDS = ("input", "cache_write", "cache_read", "output")


def path(main):
    """The ledger of the product whose main checkout is `main`."""
    return os.path.join(main, "company", ".dispatch", "tokens.jsonl")


def total(e):
    return sum(e.get(k) or 0 for k in FIELDS)


def key(e):
    """An entry's identity: a subagent or orchestrator entry is its session; a `company run` entry is its RUNS.md
    finish row."""
    if e.get("via") not in (None, "company run") and e.get("session"):
        return ("session", e["via"], e["session"])
    return ("run", e.get("role"), e.get("seat"), e.get("work"), e.get("workdir"), e.get("end"))


def read(p):
    out = []
    try:
        with open(p, errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _lock(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    f = open(p + ".lock", "w")
    compat.lock(f)
    return f


def _unlock(lk):
    # Windows may drop a lock some time after its file is closed (LockFileEx docs), so unlock first
    compat.unlock(lk)
    lk.close()


def append(p, entry):
    lk = _lock(p)
    try:
        with open(p, "a") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
    finally:
        _unlock(lk)


def merge(p, entries, replace=False):
    """Add `entries` to the ledger at `p`. An entry whose key is already there is skipped, or, with `replace`, replaces
    the old one when it differs (sessions grow until they end). Returns how many were added or replaced."""
    lk = _lock(p)
    try:
        old = read(p)
        idx = {key(e): i for i, e in enumerate(old)}
        n = 0
        for e in entries:
            k = key(e)
            if k in idx:
                if replace and old[idx[k]] != e:
                    old[idx[k]] = e
                    n += 1
                continue
            idx[k] = len(old)
            old.append(e)
            n += 1
        if n:
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                f.write("".join(json.dumps(e, sort_keys=True) + "\n" for e in old))
            os.replace(tmp, p)
        return n
    finally:
        _unlock(lk)


def short(n):
    """1234 -> 1.2k, 1500000 -> 1.5M."""
    n = n or 0
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if n >= div:
            return "%.1f%s" % (n / div, unit)
    return str(int(n))


def cell(e):
    """The RUNS.md `tokens` cell of a finished run."""
    if not e or e.get("source") == "unknown":
        return "unknown"
    return "%s%s tok · $%.2f" % ("~" if e.get("source") == "estimate" else "", short(total(e)), e.get("usd") or 0)


def _seat_name(seat):
    """'claude · claude-opus-5-5 · tier high · backup' -> 'claude · claude-opus-5-5 · tier high' (run labels dropped)."""
    parts = [s.strip() for s in (seat or "").split("·")]
    return " · ".join(parts[:3]) if len(parts) > 3 else (seat or "")


def _group(entries, keyf):
    groups = {}
    for e in entries:
        groups.setdefault(keyf(e), []).append(e)
    rows = []
    for k, es in groups.items():
        known = [e for e in es if e.get("source") != "unknown"]
        tok = sum(total(e) for e in known)
        usd = sum(e.get("usd") or 0 for e in known)
        rows.append({"key": k, "runs": len(es), "known": len(known),
                     "estimated": sum(1 for e in known if e.get("source") == "estimate"),
                     "unknown": len(es) - len(known), "tokens": tok,
                     "cache_read": sum(e.get("cache_read") or 0 for e in known),
                     "avg_tokens": tok / len(known) if known else None,
                     "usd": round(usd, 4), "avg_usd": usd / len(known) if known else None})
    rows.sort(key=lambda r: -r["usd"])
    return rows


def by_role(entries, since=None, top=10):
    """Per role, per seat and per work folder: runs, tokens, average per run, cost. `since`: 'YYYY-MM-DD' (entries
    whose `end` is on or after it) or None for all. Averages are over runs with token data."""
    es = [e for e in entries if not since or (e.get("end") or "") >= since]
    tot_usd = sum(e.get("usd") or 0 for e in es if e.get("source") != "unknown")
    role = lambda e: e.get("role") or "?"
    roles = _group(es, role)
    for r in roles:
        r["role"] = r.pop("key")
        r["via"] = sorted({e.get("via") or "company run" for e in es if role(e) == r["role"]})
        r["share"] = r["usd"] / tot_usd if tot_usd else 0
    seats = _group(es, lambda e: (role(e), _seat_name(e.get("seat"))))
    for r in seats:
        r["role"], r["seat"] = r.pop("key")
    runs = [e for e in es if (e.get("via") or "company run") == "company run" or e.get("work")]
    work = _group(runs, lambda e: e.get("work") or "–")
    for r in work:
        r["work"] = r.pop("key")
        r["roles"] = {}
        for e in runs:
            if (e.get("work") or "–") == r["work"] and e.get("source") != "unknown":
                r["roles"][role(e)] = round(r["roles"].get(role(e), 0) + (e.get("usd") or 0), 4)
    first = min((e.get("start") or e.get("end") or "" for e in es), default="")
    return {"since": since or (first[:10] or None), "runs": len(es),
            "known": sum(r["known"] for r in roles), "estimated": sum(r["estimated"] for r in roles),
            "unknown": sum(r["unknown"] for r in roles), "tokens": sum(r["tokens"] for r in roles),
            "usd": round(tot_usd, 2), "roles": roles, "seats": seats, "work": work[:top]}
