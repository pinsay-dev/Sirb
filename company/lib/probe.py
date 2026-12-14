"""Models, families and tools marked down on this machine: list them and test one again with one short prompt."""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import detect  # noqa: E402
import oneshot  # noqa: E402

TEST = "This is a connection test from the company console. Reply with exactly one word: OK"
KEYS = {"family": "down", "model": "down_models", "provider": "down_providers"}
SEATS = ("planning", "mid", "low")


def downs(cli):
    out = []
    state = cli.down_state()
    for kind, key in KEYS.items():
        for name, e in (state.get(key) or {}).items():
            e = e or {}
            out.append({"name": name, "kind": kind, "since": e.get("since"), "reason": e.get("reason") or "",
                        "auto": str(e.get("reason") or "").startswith("auto-quota"), "checked": e.get("checked"),
                        "check_detail": e.get("check_detail") or ""})
    return sorted(out, key=lambda d: str(d["since"] or ""))


def _seat(fam, seat_key, spec, prov):
    return {"family": fam, "model_id": spec["id"], "tier": spec.get("tier") or ("high" if seat_key == "planning" else seat_key),
            "provider": prov, "ids": spec.get("ids") or {}}


def target(cli, cfg, name, kind, provider=None):
    """The seat a check of `name` runs on: through `provider` when it is one of its routes (the tool that hit the
    limit), otherwise the product's first route."""
    M = cli.models()["families"]
    if kind == "model":
        for fam, seats in M.items():
            for seat_key in SEATS:
                seat = seats.get(seat_key)
                if not isinstance(seat, dict):
                    continue
                for spec in [seat] + list((seat.get("variants") or {}).values()):
                    if spec.get("id") == name or str(spec.get("id", "")).startswith(name + "-"):
                        r = cli.routes(cfg, fam, seat_key)
                        if provider in r:
                            r = [provider]
                        return _seat(fam, seat_key, spec, r[0]) if r else None
        return None
    if kind == "family":
        for seat_key in SEATS:
            seat = (M.get(name) or {}).get(seat_key)
            if isinstance(seat, dict):
                r = cli.routes(cfg, name, seat_key)
                return _seat(name, seat_key, seat, r[0]) if r else None
        return None
    p = cli.providers_all().get(name)
    if not p:
        return None
    fam = (p.get("families") or [None])[0]
    for seat_key in ("low", "mid", "planning"):
        seat = (M.get(fam) or {}).get(seat_key)
        if isinstance(seat, dict):
            return _seat(fam, seat_key, seat, name)
    return None


def check(cli, cfg, name, kind, provider=None):
    seat = target(cli, cfg, name, kind, provider)
    if seat is None:
        return {"ok": False, "detail": "no_tool", "seconds": 0, "still_down": True}
    r = oneshot.ask(cli, seat, TEST, 120)
    ok = r["rc"] == 0 and not r["outage"] and re.search(r"\bOK\b", r["out"]) is not None
    if ok:
        cli.set_down(KEYS[kind], name, None)
        return {"ok": True, "detail": "", "seconds": r["seconds"], "still_down": False}
    cur = (cli.down_state().get(KEYS[kind]) or {}).get(name)
    if cur is None:  # someone else brought it back meanwhile (another console, `company up`): leave it so
        return {"ok": False, "detail": detect._detail(r["out"]) or f"exit {r['rc']}", "seconds": r["seconds"],
                "still_down": False}
    e = dict(cur)
    e["checked"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    e["check_detail"] = detect._detail(r["out"]) or f"exit {r['rc']}"
    cli.set_down(KEYS[kind], name, e)
    return {"ok": False, "detail": e["check_detail"], "seconds": r["seconds"], "still_down": True}
