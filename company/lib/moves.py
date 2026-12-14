"""Moves: a role that went to its backup because a tool said its limit is reached. One line per move in
$COMPANY_STATE_DIR/moves.jsonl, so the console can say so (with Switch back / Pick another) until someone hides it."""
import datetime
import json
import os
import time
import uuid

import env as _env


def _file():
    """FILE = <STATE_DIR>/moves.jsonl (read per call: the state folder can change under a test)."""
    return os.path.join(_env.state_dir(), "moves.jsonl")


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _append(rec):
    path = _file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _seat(s):
    return {"family": s.get("family"), "model_id": s.get("model_id"), "provider": s.get("provider")}


def record(product, role, frm, to, said):
    mid = "%012x%s" % (int(time.time() * 1000), uuid.uuid4().hex[:6])
    _append({"id": mid, "at": _now(), "product": os.path.abspath(product), "role": role, "from": _seat(frm),
             "to": _seat(to), "said": said})
    return mid


def dismiss(move_id):
    _append({"dismiss": move_id, "at": _now()})


def returned(move_id):
    """The role went back to the model it left (that model works again: lib/comeback.py)."""
    _append({"returned": move_id, "at": _now()})


def _read():
    try:
        with open(_file(), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def get(move_id):
    return next((m for m in _read() if m.get("id") == move_id), None)


def recent(product, days=7, back_hours=12):
    """This product's moves not hidden, newest first. A move whose role went back carries `back_at` and is shown for
    `back_hours` after that."""
    recs = _read()
    gone = {r["dismiss"] for r in recs if "dismiss" in r}
    back = {r["returned"]: r["at"] for r in recs if "returned" in r}
    now = datetime.datetime.now()
    cut = (now - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    back_cut = (now - datetime.timedelta(hours=back_hours)).isoformat(timespec="seconds")
    root = os.path.abspath(product)
    mine = []
    for m in recs:
        if not m.get("id") or m["id"] in gone or m.get("product") != root or str(m.get("at", "")) < cut:
            continue
        if m["id"] in back:
            if str(back[m["id"]]) <= back_cut:
                continue
            m = dict(m, back_at=back[m["id"]])
        mine.append(m)
    return sorted(mine, key=lambda m: m["at"], reverse=True)
