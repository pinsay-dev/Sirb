"""The console API of the recorded state (`state: v2`; work folder 2026-11-18-company-state, PLAN.md decision
14). Registered on api.py's router when api.py loads (its last line imports this module); every handler runs under
api's lock like the others. A legacy product gets 409 `state_off` from every route here except GET /api/state.
The old routes (/api/overview, /api/waiting, /api/runs) keep their shapes and read the DB in v2 (api.py calls
v2_waiting / v2_runs)."""
import contextlib
import os
import re

import api
from api import ApiError, route

ID = r"[a-z]-[A-Za-z0-9._-]{1,200}"
DID = r"d-[A-Za-z0-9._-]{1,200}"


def _cfg(ctx):
    import yaml
    try:
        with open(os.path.join(api._main(ctx), "company", "company.yml")) as f:
            return yaml.safe_load(f) or {}
    except (OSError, ValueError):
        return {}


def is_v2(ctx):
    import state
    return state.enabled(_cfg(ctx))


@contextlib.contextmanager
def product(ctx):
    """The Product of this server's checkout (v2 only), its DB brought up to date; StateError → 422."""
    import state
    cfg = _cfg(ctx)
    if not state.enabled(cfg):
        raise ApiError(409, "state_off", "this product keeps its state in files (`state: v2` is not set)")
    p = state.for_root(api._main(ctx), cfg)
    try:
        if p.has_data():
            p.ingest()
        yield p
    except state.StateError as e:
        raise ApiError(422, "invalid", str(e))
    finally:
        p.close()


def _opt_text(ctx, key, limit=2000):
    v = ctx.body.get(key)
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > limit:
        raise ApiError(400, "bad_request", "field %r must be a string of at most %d characters" % (key, limit))
    return v


# ---------- read ----------
@route("GET", "state")
def get_state(ctx):
    import events
    import state
    import statedb
    cfg = _cfg(ctx)
    m = events.machine()
    if not state.enabled(cfg):
        return {"mode": "off", "machine": m, "now": events.now_ts()}
    with product(ctx) as p:
        sync = statedb.meta_get(p.cx, "sync", None) or {}
        return {"mode": "v2", "machine": p.machine, "data": p.data, "remote": _redact(p.remote),
                "sync": {"state": sync.get("state") or ("none" if not p.remote else "pending"), "at": sync.get("at"),
                         "ahead": sync.get("ahead"), "behind": sync.get("behind"), "error": sync.get("error"),
                         "conflict": sync.get("conflict") or []},
                "seq": p.cx.execute("SELECT coalesce(max(seq), 0) FROM events").fetchone()[0],
                "now": events.now_ts()}


@route("GET", "items")
def get_items(ctx):
    import state_views
    view = ctx.query.get("view") or "waiting"
    kind = ctx.query.get("kind") or None
    with product(ctx) as p:
        return state_views.item_rows(p, view, kind)


@route("GET", "live")
def get_live(ctx):
    import state_views
    with product(ctx) as p:
        return state_views.live(p)


@route("GET", r"items/(?P<item>" + ID + ")")
def get_item(ctx, item):
    import state_views
    with product(ctx) as p:
        out = state_views.item_detail(p, item)
    if out is None:
        raise ApiError(404, "not_found", "no item %s" % item)
    return out


# ---------- write ----------
@route("POST", "ideas")
def post_idea(ctx):
    import state_cmds
    text = ctx.need("text")
    if not text.strip() or len(text) > 2000:
        raise ApiError(400, "bad_request", "an idea is 1–2000 characters")
    with product(ctx) as p:
        return state_cmds.add_idea(p, text, "ceo")


@route("POST", r"items/(?P<item>" + ID + ")/status")
def post_status(ctx, item):
    import state_cmds
    import state_views
    status = ctx.need("status")
    note = _opt_text(ctx, "note")
    with product(ctx) as p:
        state_cmds.set_status(p, item, status, "ceo", note=note)
        return state_views.item_detail(p, item)


@route("POST", r"items/(?P<item>" + ID + ")/dismiss")
def post_dismiss(ctx, item):
    """Dismiss the watcher's suggestion on an item (the Work view's Dismiss): an `item.suggested` with no status,
    which the views read as no suggestion. The item itself does not change."""
    import state_cmds
    import state_views
    with product(ctx) as p:
        state_cmds.must(p, item)
        p.write("item.suggested", item, {"status": None, "reason": None, "dismissed": True}, actor="ceo")
        return state_views.item_detail(p, item)


@route("POST", "items/cleanup")
def post_cleanup(ctx):
    import events
    import facts
    with product(ctx) as p:
        try:
            return facts.cleanup_start(p, ctx.root, events.state_dir())
        except RuntimeError:
            raise ApiError(409, "running", "a review of old work is already running")


@route("GET", "items/cleanup")
def get_cleanup(ctx):
    import events
    import facts
    return {"job": facts.cleanup_job(events.state_dir())}


@route("GET", "items/suggestions")
def get_suggestions(ctx):
    import state_views
    with product(ctx) as p:
        return {"items": state_views.suggested_items(p)}


@route("POST", "items/suggestions/approve")
def post_approve_suggestions(ctx):
    """Apply the suggestions on the items (all of them, or only `ids`) as the CEO."""
    import state_cmds
    import state_views
    ids = ctx.body.get("ids")
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
        raise ApiError(400, "bad_request", "field 'ids' must be a list of item ids")
    approved, skipped = [], []
    with product(ctx) as p:
        for it in state_views.suggested_items(p):
            if ids is not None and it["id"] not in ids:
                continue
            sug = it["suggestion"]
            try:
                state_cmds.set_status(p, it["id"], sug["status"], "ceo",
                                      note="approved suggestion: " + (sug.get("reason") or ""))
                approved.append(it["id"])
            except Exception as e:  # noqa: BLE001  (an item that refuses is skipped and listed)
                skipped.append({"id": it["id"], "why": str(e)})
    return {"approved": approved, "skipped": skipped}


@route("POST", r"items/(?P<item>" + ID + ")/move")
def post_move(ctx, item):
    """Put a backlog item before `before` (an id in the backlog) or last (`before: null`): rank = the midpoint of
    its new neighbours. Returns the backlog view."""
    import state_cmds
    import state_views
    before = ctx.body.get("before")
    if before is not None and (not isinstance(before, str) or not re.match("^" + ID + "$", before)):
        raise ApiError(400, "bad_request", "field 'before' must be an item id or null")
    with product(ctx) as p:
        it = state_cmds.must(p, item)
        if it["status"] not in state_views.VIEWS["backlog"]:
            raise ApiError(422, "invalid", "%s is not in the backlog" % item)
        rows = [r for r in state_views.item_rows(p, "backlog")["items"] if r["id"] != item]
        ranks = [r["rank"] for r in rows]
        if before is None:
            known = [x for x in ranks if x is not None]
            rank = (max(known) if known else 0.0) + 1.0
        else:
            idx = next((i for i, r in enumerate(rows) if r["id"] == before), None)
            if idx is None:
                raise ApiError(422, "invalid", "%s is not in the backlog" % before)
            here = ranks[idx] if ranks[idx] is not None else (max([x for x in ranks if x is not None] or [0.0]) + 1.0)
            prev = ranks[idx - 1] if idx > 0 and ranks[idx - 1] is not None else here - 2.0
            rank = (prev + here) / 2.0
        p.write("item.edited", item, {"rank": rank}, actor="ceo")
        return state_views.item_rows(p, "backlog")


@route("POST", r"items/(?P<item>" + ID + ")/to-pm")
def post_to_pm(ctx, item):
    """Send an idea (or a backlog feature) to the pm: a hand-off to pm about it, a link, and status spec. Body
    `{"questions": true|false}` (default true): true starts with the pm's questions to the CEO (roles/pm.md
    § Questions first), false skips them and asks for the SPEC right away."""
    import state_cmds
    questions = ctx.body.get("questions", True)
    if not isinstance(questions, bool):
        raise ApiError(400, "bad_request", "field 'questions' must be bool")
    with product(ctx) as p:
        it = state_cmds.must(p, item)
        if "spec" not in state_cmds.ALLOWED.get(it["kind"], ()):
            raise ApiError(422, "invalid", "a %s cannot go to the pm" % it["kind"])
        if questions:
            what = "Questions: %s" % it["title"]
        else:
            what = "Write the SPEC (no questions: the CEO skipped them): %s" % it["title"]
        if it.get("text"):
            what += "\n\n" + it["text"]
        if questions:
            what = what[:1850] + ("\n\nAsk the CEO what this idea leaves open (roles/pm.md § Questions first); "
                                  "write no SPEC yet.")
        h = state_cmds.handoff(p, "pm", what[:2000], "ceo", about=item)
        p.write("item.linked", item, {"to": h["id"], "rel": "pm"}, actor="ceo")
        return {"item": state_cmds.set_status(p, item, "spec", "ceo"), "handoff": h}


@route("POST", r"items/(?P<item>" + ID + ")/questions/end")
def post_questions_end(ctx, item):
    """The CEO ends the pm's questions about an item: every open CEO decision about it from the pm is answered with
    state_cmds.ENOUGH, which completes the round (the dispatcher then starts the pm once, to write the SPEC)."""
    import state_cmds
    import state_views
    with product(ctx) as p:
        state_cmds.must(p, item)
        ids = [r[0] for r in p.cx.execute("SELECT id FROM decisions WHERE state = 'open' AND to_role = 'ceo' AND "
                                          "from_role = 'pm' AND about = ? ORDER BY opened, id", (item,))]
        if not ids:
            raise ApiError(409, "refused", "the pm has no open questions about %s" % item)
        for did in ids:
            state_cmds.answer(p, did, state_cmds.ENOUGH, "ceo")
        return {"answered": ids, "waiting": state_views.waiting(p)}


def _open_decision(p, did):
    import state_cmds
    d = state_cmds.get_decision(p, did)
    if not d or not d.get("question"):
        raise ApiError(404, "not_found", "no decision %s" % did)
    if d["state"] != "open":
        raise ApiError(409, "refused", "%s is already %s" % (did, d["state"]))
    return d


@route("POST", r"decisions/(?P<did>" + DID + ")/answer")
def post_answer(ctx, did):
    return v2_answer(ctx, did, ctx.need("text"), _asks(ctx))


@route("POST", r"decisions/(?P<did>" + DID + ")/keep")
def post_keep(ctx, did):
    import state_views
    with product(ctx) as p:
        _open_decision(p, did)
        p.write("waiting.kept", did, {}, actor="ceo")
        return state_views.item_detail(p, did)


@route("POST", r"decisions/(?P<did>" + DID + ")/drop")
def post_drop(ctx, did):
    import state_views
    with product(ctx) as p:
        _open_decision(p, did)
        p.write("waiting.closed", did, {"reason": "dropped"}, actor="ceo")
        return state_views.item_detail(p, did)


def _redact(url):
    import sync
    return sync.redact(url)


@route("POST", "sync")
def post_sync(ctx):
    import sync
    with product(ctx) as p:
        if not p.remote:
            raise ApiError(409, "no_remote", "no data repo remote (`data_repo:` in company/company.yml)")
        try:
            sync.run(p)
        except sync.SyncError as e:
            raise ApiError(409, "refused", str(e))
    return get_state(ctx)


# ---------- the old routes, v2 ----------
def v2_waiting(ctx):
    import state_views
    with product(ctx) as p:
        return state_views.waiting(p)


def v2_runs(ctx):
    import state_views
    with product(ctx) as p:
        return state_views.runs_view(p, api.RUNS_MAX)


def v2_answer(ctx, did, text, asks=None):
    """The CEO answers a decision. A blocked task it is about goes back to planned. `asks`: the answer is a question
    back (None: it ends in "?"/"؟"); the asker replies in the same thread."""
    import state_cmds
    import state_views
    with product(ctx) as p:
        d = _open_decision(p, did)
        state_cmds.answer(p, did, text, "ceo", asks=asks)
        about = state_cmds.get(p, d["about"]) if d.get("about") else None
        if d.get("dkind") == "blocked" and about and about.get("kind") == "task" and about["status"] == "blocked":
            state_cmds.set_status(p, about["id"], "planned", "ceo", note="answered: " + text[:200])
        return dict(state_views.item_detail(p, did), ok=True)


def _asks(ctx):
    asks = (ctx.body or {}).get("asks") if isinstance(ctx.body, dict) else None
    if asks is not None and not isinstance(asks, bool):
        raise ApiError(400, "bad_request", "asks must be true, false or left out")
    return asks


def v2_approve(ctx, did):
    """Approve the SPEC a `spec` decision is about: the decision answered "approved", the feature `approved`, the
    SPEC's Status line (when the file is in the data repo), and a hand-off to the lead for the plan run."""
    import datetime
    import board
    import state_cmds
    with product(ctx) as p:
        d = _open_decision(p, did)
        if d.get("dkind") != "spec":
            raise ApiError(409, "not_a_spec", "only a decision about a draft SPEC can be approved")
        today = datetime.date.today().isoformat()
        state_cmds.answer(p, did, "approved", "ceo")
        about = d.get("about") or ""
        it = state_cmds.get(p, about) if about else None
        h = None
        if it and it.get("kind") == "feature":
            if it["status"] != "approved" and "approved" in state_cmds.ALLOWED["feature"]:
                state_cmds.set_status(p, about, "approved", "ceo")
            spec = os.path.join(p.data, "work", about[2:], "SPEC.md")
            if os.path.isfile(spec):
                with open(spec, encoding="utf-8") as f:
                    s = f.read()
                with open(spec, "w", encoding="utf-8") as f:
                    f.write(board.STATUS_LINE.sub("Status: approved by the CEO (%s)" % today, s, count=1))
            h = state_cmds.handoff(p, "lead", "SPEC approved: %s. Needed: the lead's plan run (PLAN.md and tasks)."
                                   % about[2:], "ceo", about=about)
        return {"ok": True, "handoff": h["path"] if h else None}


@route("POST", r"waiting/(?P<did>" + DID + ")/approve")
def post_waiting_approve_v2(ctx, did):
    return v2_approve(ctx, did)


@route("POST", r"waiting/(?P<did>" + DID + ")/answer")
def post_waiting_answer_v2(ctx, did):
    return v2_answer(ctx, did, ctx.need("text"), _asks(ctx))


@route("GET", "desks")
def get_desks(ctx):
    """The diagram's live data (decision 16); a legacy product: {"mode": "off"} (the diagram keeps today's view)."""
    import state_views
    if not is_v2(ctx):
        return {"mode": "off"}
    with product(ctx) as p:
        return state_views.desks(p)


@route("GET", r"trail/(?P<run>[0-9A-Za-z]{10,40})")
def get_trail(ctx, run):
    """One run's trail for the live floor's Follow; a legacy product: {"mode": "off"} (the floor shows no trail)."""
    import state_views
    if not is_v2(ctx):
        return {"mode": "off"}
    with product(ctx) as p:
        out = state_views.trail(p, run)
    if out is None:
        raise ApiError(404, "not_found", "no run %s" % run)
    return dict(out, mode="v2")


# ---------------------------------------------------------------- the dispatcher (PLAN D12, D16)
FILE_MODE = "The dispatcher needs the recorded state (state: v2); this product keeps its state in files."


def dispatch_view(ctx):
    """GET /api/dispatch: file mode {"mode": "file"}; v2: the switch, the limits, and the last tick's status."""
    import time
    import dispatch
    import events
    import state
    cfg = _cfg(ctx)
    if not state.enabled(cfg):
        return {"mode": "file", "message": FILE_MODE}
    d = dispatch.config(cfg)
    p = state.for_root(api._main(ctx), cfg)
    try:
        st = dispatch.read_status(p)
        me = p.machine
    finally:
        p.close()
    try:
        alive = time.time() - events.parse_ts(st.get("ticked")).timestamp() < dispatch.ALIVE_S
    except (TypeError, ValueError):
        alive = False
    return {"mode": d["mode"], "since": d["since"], "machine": d["machine"], "this_machine": me["id"],
            "elsewhere": bool(d["machine"] and d["machine"] != me["id"]),
            "limits": {k: d[k] for k in ("max_runs", "max_per_family", "quota_stop", "daily_cap", "never")},
            "alive": alive, "status": st}


@route("GET", "dispatch")
def get_dispatch(ctx):
    return dispatch_view(ctx)


@route("PUT", "dispatch")
def put_dispatch(ctx):
    """The CEO's switch: {"mode": "off"|"on"|"pause"}; Off → On records since and this machine (D6)."""
    import dispatch
    import events
    import state
    cfg = _cfg(ctx)
    if not state.enabled(cfg):
        raise ApiError(409, "file_mode", FILE_MODE)
    mode = ctx.body.get("mode")
    if mode not in dispatch.MODES:
        raise ApiError(400, "bad_request", "mode is off, on or pause")
    api._save(ctx, dispatch.set_mode(api._company_cfg(ctx), mode, events.machine()["id"]))
    return dispatch_view(ctx)
