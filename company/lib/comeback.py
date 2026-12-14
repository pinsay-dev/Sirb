"""A model marked down because its tool said a limit is reached comes back on its own.

When the tool's words name a reset time ("resets 1:20pm (Asia/Riyadh)", "try again at 15:05", "try again in 2 hours")
the console checks the model again a little after that time; when they name none, or a check still fails, it checks
again after RECHECK, doubling after each failed automatic check up to MAX_WAIT. A check is one short test run
(lib/probe.py) through the tool that hit the limit when the product can use it; a pass makes the model available
again. Every move away from a model that is no longer down (a pass here, "Check again", `company up`) is marked
returned once the product's seats are refreshed, and the console says the role is back. Several consoles on one
machine share down.yml: a check is claimed first (a lock file, then `checked` written), so one console runs it.
Nothing here knows any tool, family or model by name."""
import datetime
import hashlib
import os
import re
import time

RECHECK = datetime.timedelta(minutes=30)
MAX_WAIT = datetime.timedelta(hours=4)
GRACE = datetime.timedelta(minutes=2)
EVERY_S = 60
CLAIM_STALE_S = 600
REFRESH_RETRY_S = 600
_REFRESH_FAILED = {}  # product root → when its last refresh failed (retried after REFRESH_RETRY_S)

_WORD = r"(?:resets?|reset at|try again|retry|available again|renews?)"
_ZONE = r"(?:\s*\(([A-Za-z_]+(?:/[A-Za-z_+-]+)*)\))?"
_CLOCK = re.compile(_WORD + r"(?:\s+(?:at|on))?\s+(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?\b" + _ZONE +
                    r"|" + _WORD + r"(?:\s+(?:at|on))?\s+(\d{1,2}):(\d{2})\b" + _ZONE, re.I)
_IN = re.compile(_WORD + r"\s+in\s+((?:\d+\s*[a-z]+[\s,]*(?:and\s+)?)+)", re.I)
_PART = re.compile(r"(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])", re.I)
_UNIT = {"d": "days", "h": "hours", "m": "minutes", "s": "seconds"}
_UTC = {"utc", "gmt", "z"}


def _when(text):
    try:
        return datetime.datetime.strptime(str(text), "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


def _zone(name):
    """A tzinfo for `name`, or None when it cannot be resolved."""
    if name.lower() in _UTC:
        return datetime.timezone.utc
    try:
        import zoneinfo
        return zoneinfo.ZoneInfo(name)
    except Exception:
        return None


def reset_at(said, since):
    """The local (naive) time the tool's words `said` name for the reset, after `since`; None when they name none
    (or name a zone this machine cannot resolve)."""
    said = said or ""
    m = _IN.search(said)
    if m:
        total = datetime.timedelta()
        for n, unit in _PART.findall(m.group(1)):
            total += datetime.timedelta(**{_UNIT[unit[0].lower()]: int(n)})
        return since + total if total else None
    m = _CLOCK.search(said)
    if not m:
        return None
    if m.group(1):
        h, mi, ap, zone = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower(), m.group(4)
        if 1 <= h <= 12:
            h = h % 12 + (12 if ap == "p" else 0)
    else:
        h, mi, zone = int(m.group(5)), int(m.group(6)), m.group(7)
    if h > 23 or mi > 59:
        return None
    start = since.astimezone()  # naive local → aware local
    if zone:
        tz = _zone(zone)
        if tz is None:
            return None
        start = start.astimezone(tz)
    at = start.replace(hour=h, minute=mi, second=0, microsecond=0)
    if at <= start:
        at += datetime.timedelta(days=1)
    return at.astimezone().replace(tzinfo=None)


def next_check(entry):
    """When a down_models entry is due for its next check; None when it is not down for a limit (or has no date)."""
    reason = str((entry or {}).get("reason") or "")
    since = _when((entry or {}).get("since"))
    if not reason.startswith("limit:") or since is None:
        return None
    first = reset_at(reason[len("limit:"):], since)
    first = first + GRACE if first else since + RECHECK
    checked = _when(entry.get("checked"))
    if not checked or checked < since:
        return first
    n = int(entry.get("auto_checks") or 0)
    wait = min(RECHECK * (2 ** max(n - 1, 0)), MAX_WAIT)
    return max(first, checked + wait)


def _claim(state_dir, name):
    """A lock file for checking `name`; None when another console holds a fresh one."""
    path = os.path.join(state_dir, "checking-%s.lock" % hashlib.sha1(name.encode()).hexdigest()[:12])
    try:
        if time.time() - os.path.getmtime(path) > CLAIM_STALE_S:
            os.remove(path)
    except OSError:
        pass
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return path
    except OSError:
        return None


def _lock():
    try:
        import api
        return api._LOCK
    except Exception:
        import threading
        return threading.Lock()


def tick(cli, root, now=None, check=None, lock=None):
    """One round for the product at `root`: check every model down for a limit whose time has come, then mark
    returned each of this product's moves whose model is no longer down, once its seats are refreshed. Returns
    {"checked": [names], "returned": [move ids]}."""
    import moves
    import probe
    key = probe.KEYS["model"]
    now = now or datetime.datetime.now()
    check = check or probe.check
    lock = lock or _lock()
    state_dir = os.path.dirname(cli.DOWN_FILE) if getattr(cli, "DOWN_FILE", None) else os.path.dirname(moves._file())
    tool_of = {}
    for m in moves.recent(root):
        if not m.get("back_at"):
            tool_of.setdefault((m.get("from") or {}).get("model_id"), (m.get("from") or {}).get("provider"))
    checked = []
    for name in list((cli.down_state().get(key) or {})):
        claim = _claim(state_dir, name)
        if claim is None:
            continue
        try:
            entry = (cli.down_state().get(key) or {}).get(name)  # read again: another console may have checked it
            due = next_check(entry if isinstance(entry, dict) else {})
            if due is None or now < due:
                continue
            with lock:
                again = (cli.down_state().get(key) or {}).get(name)
                if not isinstance(again, dict) or again.get("since") != entry.get("since"):
                    continue  # brought back, or a newer limit was recorded meanwhile: its own time applies
                cfg = cli.load_company(root)
                if probe.target(cli, cfg, name, "model") is None:
                    continue  # this product cannot run it; another product's console checks it
                e = dict(again)
                e["checked"] = now.strftime("%Y-%m-%d %H:%M")
                e["auto_checks"] = int(e.get("auto_checks") or 0) + 1
                cli.set_down(key, name, e)
            check(cli, cfg, name, "model", tool_of.get(name))
            checked.append(name)
        finally:
            try:
                os.remove(claim)
            except OSError:
                pass
    mine = [m for m in moves.recent(root) if not m.get("back_at") and (m.get("from") or {}).get("model_id")]
    down = cli.down_state().get(key) or {}  # read after the moves: a move recorded meanwhile has its model down
    back = [m["id"] for m in mine if m["from"]["model_id"] not in down]
    if not back or time.time() - _REFRESH_FAILED.get(root, 0) < REFRESH_RETRY_S:
        return {"checked": checked, "returned": []}
    with lock:
        try:
            cli.cmd_refresh(root, quiet=True)
        except SystemExit as e:
            if e.code not in (None, 0):
                _REFRESH_FAILED[root] = time.time()
                return {"checked": checked, "returned": []}  # seats not refreshed: try again later
        _REFRESH_FAILED.pop(root, None)
        for mid in back:
            moves.returned(mid)
    return {"checked": checked, "returned": back}
