"""The commands that change the company's recorded state (`state: v2`; work folder 2026-11-18-company-state,
PLAN.md decisions 5, 7 and 16). The CLI (`company idea|item|task|ask|answer|handoff`) and, later, the console's API call
these functions; each one appends events through state.Product.write and returns what it made.

Who acts: `--as <role>`, else $COMPANY_ROLE (set by `company run` for its agent), else `ceo`.
Status files (tasks/Txx.status.md) stay proof documents: `task done` checks them, it never parses them for state.
Stdlib + PyYAML.
"""
import datetime
import json
import os
import re
import subprocess

import env as _env
import events
import state

ALLOWED = {
    "idea": ("idea", "backlog", "spec", "dropped"),
    "feature": ("backlog", "spec", "approved", "planned", "in_progress", "blocked", "review", "qa", "done", "dropped"),
    "task": ("planned", "in_progress", "blocked", "review", "done", "dropped"),
    "bug": ("backlog", "in_progress", "blocked", "review", "qa", "done", "dropped"),
    "handoff": ("backlog", "in_progress", "done", "dropped"),
}
EARLY = ("idea", "backlog", "spec", "approved", "planned")   # a feature in one of these moves to in_progress with its tasks
TASK_RE = re.compile(r"^(?:T|D|DB|S)\d{2,3}[a-z]?$")
WORK_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[A-Za-z0-9._-]{1,150}$")
TITLE_MAX = 200
TEXT_MAX = 2000
WHY_MAX = 500
OPTION_MAX = 200
OPTIONS_MAX = 5
# The CEO's "Enough, write the SPEC" (POST /api/items/<id>/questions/end) answers every open pm question with this.
ENOUGH = "Enough questions: write the SPEC now, with your pick for anything still open."


def actor(as_=None):
    """Who is acting: `as_`, else $SIRB_ROLE / $COMPANY_ROLE, else 'ceo'."""
    a = (as_ or _env.get("ROLE") or "ceo").strip().lower()
    if not events.ACTOR_RE.match(a):
        raise state.StateError("bad actor %r (a role name or ceo)" % a)
    return a


def require_on(p, what):
    if not p.on:
        raise state.StateError("`company %s` needs the recorded state (`state: v2` in company/company.yml); this product "
                               "keeps its state in files. `company state switch` turns it on." % what)


def first_line(text, limit=TITLE_MAX):
    line = next((x.strip() for x in str(text).splitlines() if x.strip()), "")
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def get(p, item_id):
    """The item's row as a dict, or None."""
    r = p.cx.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return {k: r[k] for k in r.keys() if not k.endswith("_rev")} if r else None


def get_decision(p, did):
    r = p.cx.execute("SELECT * FROM decisions WHERE id = ?", (did,)).fetchone()
    return {k: r[k] for k in r.keys() if not k.endswith("_rev")} if r else None


def must(p, item_id):
    it = get(p, item_id)
    if not it or not it.get("kind"):
        raise state.StateError("no item %s" % item_id)
    return it


def set_status(p, item_id, status, who, note=None, auto=False):
    """Move an item to `status` (one of events.STATUSES that its kind allows). Same status → nothing written.
    Returns the item."""
    it = must(p, item_id)
    if status not in events.STATUSES:
        raise state.StateError("unknown status %r (one of: %s)" % (status, ", ".join(events.STATUSES)))
    if status not in ALLOWED.get(it["kind"], ()):
        raise state.StateError("a %s cannot be %s (allowed: %s)" % (it["kind"], status,
                                                                   ", ".join(ALLOWED.get(it["kind"], ()))))
    if it["status"] == status:
        return it
    data = {"status": status}
    if note:
        data["note"] = str(note)[:TEXT_MAX]
    if auto:
        data["auto"] = True
    p.write("item.status", item_id, data, actor=who)
    return get(p, item_id)


def add_idea(p, text, who):
    """A new idea at the end of the backlog. Returns the item."""
    text = str(text or "").strip()
    if not text or len(text) > TEXT_MAX:
        raise state.StateError("an idea is 1–%d characters" % TEXT_MAX)
    iid = "i-" + events.ulid().lower()
    data = {"kind": "idea", "title": first_line(text), "status": "idea",
            "rank": round(datetime.datetime.now(datetime.timezone.utc).timestamp(), 3)}
    if text != data["title"]:
        data["text"] = text
    p.write("item.created", iid, data, actor=who)
    return get(p, iid)


# ---------- features and tasks ----------
def work_slug(work=None):
    w = (work or _env.get("WORK") or "").strip().strip("/")
    w = os.path.basename(w)
    if not WORK_RE.match(w):
        raise state.StateError("which work folder? give --work <yyyy-mm-dd-slug> (or run inside `company run`)")
    return w


def task_id(tid=None):
    t = (tid or _env.get("TASK") or "").strip()
    if not TASK_RE.match(t):
        raise state.StateError("which task? give its id, e.g. T05 (or run inside `company run --task-file`)")
    return t


def work_dir(p, work):
    return os.path.join(p.data, "work", work)


def _heading(path, fallback):
    """The text after 'Txx:' / '# ' on the file's first heading line, else `fallback`."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("#"):
                    t = re.sub(r"^#+\s*", "", line).strip()
                    t = re.sub(r"^[A-Z]{1,2}\d{2,3}[a-z]?\s*[:—-]\s*", "", t)
                    t = re.sub(r"^(SPEC|PLAN|REQUEST)\s*:\s*", "", t)
                    return first_line(t) or fallback
    except OSError:
        pass
    return fallback


def ensure_feature(p, work, who):
    """The feature item of work folder `work` (f-<work>), created (status backlog) when missing."""
    fid = "f-" + work
    if not get(p, fid) or not get(p, fid).get("kind"):
        d = work_dir(p, work)
        title = _heading(os.path.join(d, "SPEC.md"), "") or _heading(os.path.join(d, "REQUEST.md"), work)
        p.write("item.created", fid, {"kind": "feature", "title": title, "status": "backlog",
                                      "path": "work/" + work}, actor=who)
    return get(p, fid)


def ensure_task(p, work, tid, who):
    """The task item t-<work>-<Txx> (status planned, parent f-<work>), created when missing."""
    ensure_feature(p, work, who)
    iid = "t-%s-%s" % (work, tid)
    if not get(p, iid) or not get(p, iid).get("kind"):
        rel = "work/%s/tasks/%s.md" % (work, tid)
        title = _heading(os.path.join(p.data, rel), tid)
        p.write("item.created", iid, {"kind": "task", "title": title, "status": "planned", "parent": "f-" + work,
                                      "path": rel}, actor=who)
    return get(p, iid)


def task_start(p, work, tid, who):
    it = ensure_task(p, work, tid, who)
    it = set_status(p, it["id"], "in_progress", who)
    f = get(p, "f-" + work)
    if f and f.get("status") in EARLY:
        set_status(p, f["id"], "in_progress", who, note="a task started", auto=True)
    return it


def committed(workdir, tid):
    """True when a commit on the workdir's current branch has a subject starting '<Txx>:'."""
    try:
        out = subprocess.run(["git", "-C", workdir, "log", "--format=%s", "-n", "500", "HEAD"], capture_output=True,
                             text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return any(s.startswith(tid + ":") for s in out.splitlines())


def task_done(p, work, tid, who, workdir=None):
    """The builder's 'done': needs tasks/<Txx>.status.md and a '<Txx>: …' commit on the workdir's branch → review."""
    it = ensure_task(p, work, tid, who)
    sf = os.path.join(work_dir(p, work), "tasks", tid + ".status.md")
    if not os.path.isfile(sf):
        raise state.StateError("no status file %s: write your proof there first" % sf)
    wd = workdir or os.getcwd()
    if not committed(wd, tid):
        raise state.StateError("no commit '%s: …' on the branch of %s: commit the task first" % (tid, wd))
    return set_status(p, it["id"], "review", who)


def task_accept(p, work, tid, who):
    return set_status(p, ensure_task(p, work, tid, who)["id"], "done", who)


def task_block(p, work, tid, question, who):
    """blocked + a decision to the lead about the task. Returns (item, decision)."""
    question = str(question or "").strip()
    if not question:
        raise state.StateError("`task block` needs the question")
    it = ensure_task(p, work, tid, who)
    d = ask(p, "lead", question, who, about=it["id"], kind="blocked", check_role=False)
    return set_status(p, it["id"], "blocked", who, note=first_line(question)), d


def task_answer(p, work, tid, text, who):
    """Answer the task's open decisions with `text` and put the task back to planned. Returns the item."""
    it = ensure_task(p, work, tid, who)
    for r in p.cx.execute("SELECT id FROM decisions WHERE about = ? AND state = 'open' ORDER BY opened",
                          (it["id"],)).fetchall():
        answer(p, r["id"], text, who)
    return set_status(p, it["id"], "planned", who, note=first_line(text))


# ---------- asks and hand-offs (decision 16: from and to) ----------
def _check_to(p, to, check_role=True):
    to = str(to or "").strip().lower()
    if not events.ACTOR_RE.match(to):
        raise state.StateError("bad receiver %r (a role name or ceo)" % to)
    roles = set((p.cfg.get("roles") or {}).keys())
    if check_role and to != "ceo" and to not in roles:
        raise state.StateError("%s is not hired here (roles: %s, or ceo)" % (to, ", ".join(sorted(roles)) or "none"))
    return to


def ask(p, to, question, who, about=None, kind="other", href=None, check_role=True, why=None, options=None, re_=None, fyi=False):
    """Open a decision for `to` (a hired role or ceo). Returns the decision. `why` (what the answer changes, 1–500
    characters) and `options` (0–5 answers of 1–200 characters, the asker's pick first) ride in the event's data.
    `re_`: the answered decision this one replies to (a thread: the console shows the earlier turns on the card)."""
    to = _check_to(p, to, check_role)
    if fyi and to != "ceo":
        raise state.StateError("--fyi is for the CEO only")
    if re_:
        prev = get_decision(p, re_)
        if not prev or not prev.get("question"):
            raise state.StateError("no decision %s to reply to" % re_)
        if prev["state"] != "answered":
            raise state.StateError("%s is %s; reply to an answered decision" % (re_, prev["state"]))
        about = about or prev.get("about")
    question = str(question or "").strip()
    if not question or len(question) > TEXT_MAX:
        raise state.StateError("a question is 1–%d characters" % TEXT_MAX)
    if kind not in ("spec", "blocked", "other"):
        raise state.StateError("--kind is spec, blocked or other")
    if why is not None:
        why = str(why).strip()
        if not why or len(why) > WHY_MAX:
            raise state.StateError("--why is 1–%d characters" % WHY_MAX)
    options = [str(o).strip() for o in (options or [])]
    if len(options) > OPTIONS_MAX:
        raise state.StateError("at most %d options" % OPTIONS_MAX)
    if any(not o or len(o) > OPTION_MAX for o in options):
        raise state.StateError("an option is 1–%d characters" % OPTION_MAX)
    if about:
        must(p, about)
    did = "d-" + events.ulid().lower()
    data = {"question": question, "to": to, "from": who, "kind": kind}
    if about:
        data["about"] = about
    if href:
        data["href"] = href
    if why:
        data["why"] = why
    if options:
        data["options"] = options
    if re_:
        data["re"] = re_
    p.write("waiting.opened", did, data, actor=who)
    if fyi:
        p.write("waiting.closed", did, {"reason": "fyi"}, actor=who)
    return get_decision(p, did)


def asks_back(text):
    """True when an answer reads as a question back (it ends in "?" or the Arabic "؟"): the asker replies to it."""
    return str(text or "").rstrip().rstrip(")\"'»").endswith(("?", "؟"))


def reply(p, did, text, who, fyi=False):
    """The asker's reply to the answer of `did` (the CEO answered with a question): a new decision to whoever
    answered, in the same thread (`re`), about the same item. Returns the new decision."""
    d = get_decision(p, did)
    if not d or not d.get("question"):
        raise state.StateError("no decision %s" % did)
    if d["state"] != "answered" or not d.get("by"):
        raise state.StateError("%s is %s; only an answered decision gets a reply" % (did, d["state"]))
    return ask(p, d["by"], text, who, about=d.get("about"), kind="other", check_role=False, re_=did, fyi=fyi)


def thread(p, did):
    """The earlier turns of `did`'s thread, oldest first: [{id, who, text, turn: question|answer, asks}]. Empty
    for a decision that replies to nothing."""
    out, seen = [], set()
    d = get_decision(p, did)
    cur = _re_of(p, did) if d else None
    while cur and cur not in seen and len(seen) < 50:
        seen.add(cur)
        prev = get_decision(p, cur)
        if not prev:
            break
        turn = []
        turn.append({"id": cur, "who": prev.get("from_role"), "text": prev.get("question") or "", "turn": "question"})
        if prev.get("answer") is not None:
            turn.append({"id": cur, "who": prev.get("by"), "text": prev.get("answer") or "", "turn": "answer",
                         "asks": _asked(p, cur)})
        out[:0] = turn
        cur = _re_of(p, cur)
    return out


def _event_data(p, did, etype):
    r = p.cx.execute("SELECT data FROM events WHERE item = ? AND type = ? ORDER BY seq DESC LIMIT 1",
                     (did, etype)).fetchone()
    try:
        return json.loads(r["data"]) if r and r["data"] else {}
    except ValueError:
        return {}


def _re_of(p, did):
    v = _event_data(p, did, "waiting.opened").get("re")
    return v if isinstance(v, str) else None


def _asked(p, did):
    return bool(_event_data(p, did, "waiting.answered").get("asks"))


def answer(p, did, text, who, asks=None):
    d = get_decision(p, did)
    if not d or not d.get("question"):
        raise state.StateError("no decision %s" % did)
    if d["state"] != "open":
        raise state.StateError("%s is already %s" % (did, d["state"]))
    text = str(text or "").strip()
    if not text or len(text) > TEXT_MAX:
        raise state.StateError("an answer is 1–%d characters" % TEXT_MAX)
    asks = asks_back(text) if asks is None else bool(asks)
    data = {"text": text, "to": d["from_role"]}
    if asks:
        data["asks"] = True   # a question back: the asker replies (`company reply`), the thread returns to `who`
    p.write("waiting.answered", did, data, actor=who)
    return get_decision(p, did)


def _slug(text, n=40):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return (s[:n].rstrip("-") or "handoff")


HANDOFF_TEXT = """# Hand-off: {title}

Status: queued
From: {frm} · To: {to} · Created: {date}
Picked up:

## What changed / what is needed
{text}

## Work done by the receiver
<filled by the receiver>

## Result
<filled by the receiver: links, anything for the CEO>
"""


def handoff(p, to, what, who, file=None, about=None):
    """Hand work to `to`: write <data>/handoffs/<date>-<from>-to-<to>-<slug>.md (or link an existing `file` inside
    the data repo's handoffs/), and record item h-<file stem> (kind handoff, status backlog, owner = to, from = who).
    Returns the item."""
    to = _check_to(p, to)
    what = str(what or "").strip()
    if not what or len(what) > TEXT_MAX:
        raise state.StateError("a hand-off says what is needed in 1–%d characters" % TEXT_MAX)
    if about:
        must(p, about)
    hdir = os.path.join(p.data, "handoffs")
    if file:   # a hand-off file, a review or a QA bug: any existing file in the data repo (work/ or handoffs/)
        real = os.path.realpath(file)
        ok = any(real.startswith(os.path.realpath(os.path.join(p.data, d)) + os.sep) for d in ("work", "handoffs"))
        if not ok or not os.path.isfile(real):
            raise state.StateError("--file must be an existing file in %s/work or %s/handoffs" % (p.data, p.data))
        path = real
    else:
        os.makedirs(hdir, exist_ok=True)
        day = datetime.date.today().isoformat()
        stem = "%s-%s-to-%s-%s" % (day, who, to, _slug(what))
        path, n = os.path.join(hdir, stem + ".md"), 2
        while os.path.exists(path):
            path, n = os.path.join(hdir, "%s-%d.md" % (stem, n)), n + 1
        with open(path, "x", encoding="utf-8") as f:
            f.write(HANDOFF_TEXT.format(title=first_line(what, 120), frm=who, to=to, date=day, text=what))
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(p.data)).replace(os.sep, "/")
    if rel.startswith("handoffs/"):
        hid = "h-" + _slug(os.path.splitext(os.path.basename(path))[0], 180)
    else:   # work/<folder>/<file>: the folder is part of the id
        hid = "h-" + _slug(os.path.splitext(rel[len("work/"):])[0].replace("/", "-"), 180)
    if get(p, hid) and get(p, hid).get("kind"):
        raise state.StateError("%s is already recorded as %s" % (rel, hid))
    data = {"kind": "handoff", "title": first_line(what), "status": "backlog", "owner": to, "from": who, "path": rel}
    if about:
        data["parent"] = about
    p.write("item.created", hid, data, actor=who)
    return get(p, hid)


# ---------- CLI (bin/company) ----------
def add_parsers(sub):
    """The v2 commands' argparse entries (called from bin/company main())."""
    def as_(p):
        p.add_argument("--as", dest="as_", metavar="ROLE")
        return p
    p = as_(sub.add_parser("idea"))
    p.add_argument("action", choices=["add"])
    p.add_argument("text")
    p = as_(sub.add_parser("item"))
    p.add_argument("action", choices=["status", "show", "facts"])
    p.add_argument("id", nargs="?")
    p.add_argument("status", nargs="?")
    p.add_argument("--note")
    p.add_argument("--json", action="store_true")
    p.add_argument("--apply", action="store_true", help="facts: record the moves (default: only print them)")
    p = as_(sub.add_parser("items"))
    p.add_argument("action", choices=["cleanup"])
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--out", metavar="FILE", help="write the table of old open items")
    g.add_argument("--load", metavar="FILE", help="read a proposal (| id | done|close|keep | why |) as suggestions")
    p.add_argument("--older", type=int, default=14, metavar="DAYS")
    p = as_(sub.add_parser("task"))
    p.add_argument("action", choices=["start", "done", "block", "answer", "accept"])
    p.add_argument("task", nargs="?")
    p.add_argument("text", nargs="?")
    p.add_argument("--work")
    p = as_(sub.add_parser("ask"))
    p.add_argument("to")
    p.add_argument("question")
    p.add_argument("--item")
    p.add_argument("--kind", default="other", choices=["spec", "blocked", "other"])
    p.add_argument("--why", help="what the answer changes (1-500 characters)")
    p.add_argument("--option", action="append", default=[], help="a possible answer, your pick first (at most 5)")
    p.add_argument("--re", dest="re_", metavar="D-ID", help="the answered decision this question replies to")
    p.add_argument("--fyi", action="store_true", help="information only: recorded, closed at once, never on the Decisions list, starts no run")
    p = as_(sub.add_parser("answer"))
    p.add_argument("id")
    p.add_argument("text")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--question", dest="asks", action="store_const", const=True, default=None,
                   help="the answer is a question back: the asker replies in the same thread")
    g.add_argument("--settled", dest="asks", action="store_const", const=False,
                   help="the answer settles it (even if it ends in ?)")
    p = as_(sub.add_parser("reply"))
    p.add_argument("id", help="the answered decision whose answer was a question")
    p.add_argument("text")
    p.add_argument("--fyi", action="store_true", help="information only: recorded, closed at once, never on the Decisions list, starts no run")
    p = as_(sub.add_parser("handoff"))
    p.add_argument("to", help="the receiving role (or ceo), or `take` / `done` with a hand-off id")
    p.add_argument("what")
    p.add_argument("--file")
    p.add_argument("--item")


def _line(it):
    return "%s  %s  %s  %s" % (it["id"], it.get("kind") or "?", it.get("status") or "?", it.get("title") or "")


def cli(a, root, cfg):
    """Run one v2 command (a.cmd in idea, item, task, ask, answer, handoff). Returns the exit code; raises
    state.StateError with a one-line message on a refusal."""
    p = state.for_root(root, cfg)
    require_on(p, a.cmd)
    who = actor(a.as_)
    try:
        if a.cmd == "idea":
            print(_line(add_idea(p, a.text, who)))
        elif a.cmd == "items":
            import facts
            if a.out:
                rows = facts.cleanup_rows(p, root, older=a.older)
                with open(a.out, "w", encoding="utf-8") as f:
                    f.write(facts.cleanup_table(rows))
                print("%d open items older than %d days → %s" % (len(rows), a.older, a.out))
            else:
                with open(a.load, encoding="utf-8") as f:
                    made = facts.load_proposal(p, f.read(), who)
                for iid, st, why in made:
                    print("%s  suggest %s  %s" % (iid, st, why))
                print("%d suggestions written; the owner confirms them in the console" % len(made))
        elif a.cmd == "item" and a.action == "facts":
            import facts
            ids = [a.id] if a.id else None
            rows = facts.check(p, root, ids)
            for iid, cur, st, why in rows:
                print("%s  %s → %s  %s" % (iid, cur, st, why))
            if a.apply:
                facts.apply(p, root, ids)
                print("%d moved" % len(rows))
            elif not rows:
                print("no fact moves anything")
        elif a.cmd == "item":
            if not a.id:
                raise state.StateError("usage: company item %s <id>" % a.action)
            if a.action == "show":
                it = must(p, a.id)
                it["events"] = [dict(r) for r in p.cx.execute(
                    "SELECT ts, actor, type, data FROM events WHERE item = ? ORDER BY ts, id", (a.id,))]
                if a.json:
                    print(json.dumps(it, indent=1, sort_keys=True, default=str))
                else:
                    print(_line(it))
                    for e in it["events"]:
                        print("  %s  %-8s %-14s %s" % (e["ts"], e["actor"], e["type"], e["data"]))
            else:
                if not a.status:
                    raise state.StateError("usage: company item status <id> <status> [--note TEXT]")
                print(_line(set_status(p, a.id, a.status, who, note=a.note)))
        elif a.cmd == "task":
            work, tid = work_slug(a.work), task_id(a.task)
            if a.action == "start":
                print(_line(task_start(p, work, tid, who)))
            elif a.action == "done":
                print(_line(task_done(p, work, tid, who)))
            elif a.action == "accept":
                print(_line(task_accept(p, work, tid, who)))
            elif a.action == "block":
                it, d = task_block(p, work, tid, a.text, who)
                print(_line(it))
                print("%s  asks lead: %s" % (d["id"], d["question"]))
            else:
                if not a.text:
                    raise state.StateError("`task answer` needs the answer text")
                print(_line(task_answer(p, work, tid, a.text, who)))
        elif a.cmd == "ask":
            d = ask(p, a.to, a.question, who, about=a.item, kind=a.kind, why=a.why, options=a.option, re_=a.re_, fyi=a.fyi)
            print("%s  %s asks %s: %s%s" % (d["id"], d["from_role"], d["to_role"], d["question"],
                                          " (for information, closed)" if a.fyi else ""))
        elif a.cmd == "answer":
            d = answer(p, a.id, a.text, who, asks=a.asks)
            print("%s  answered by %s%s" % (d["id"], d["by"], " (a question back: the asker replies)"
                                            if _asked(p, d["id"]) else ""))
        elif a.cmd == "reply":
            d = reply(p, a.id, a.text, who, fyi=a.fyi)
            print("%s  %s replies to %s (thread of %s): %s%s" % (d["id"], d["from_role"], d["to_role"], a.id,
                                                                d["question"],
                                                                " (for information, closed)" if a.fyi else ""))
        elif a.cmd == "handoff":
            if a.to in ("take", "done"):
                it = must(p, a.what)
                if it["kind"] != "handoff":
                    raise state.StateError("%s is not a hand-off" % a.what)
                print(_line(set_status(p, a.what, "in_progress" if a.to == "take" else "done", who)))
            else:
                it = handoff(p, a.to, a.what, who, file=a.file, about=a.item)
                print(_line(it))
                print("  file: %s" % os.path.join(p.data, it["path"]))
    finally:
        p.close()
    return 0
