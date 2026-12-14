"""The board's Waiting for CEO lines as console items, and the CEO's answers to them (work folder
2026-11-18-company-v1, PLAN "Other decisions": SPEC approval, BLOCKED answers).

A line is one `- …` bullet under `## Waiting for CEO` in company/STATUS.md (main checkout). Its id is the first 12 hex
digits of the SHA-1 of the whole line as written, so it changes when the line changes and a stale page cannot act
on a changed line. Kinds: `spec` (a linked SPEC.md whose `Status:` line says draft), `blocked` (a linked
tasks/<ID>.status.md that is blocked now), `other`. Every action removes the line from the board and writes one
hand-off (company/handoffs/, from the kit's templates/HANDOFF.md shape) to the role that acts next.
"""
import datetime
import hashlib
import os
import re

LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
SECTION = re.compile(r"^## Waiting for CEO[^\n]*\n(.*?)(?=^## |\Z)", re.M | re.S)
ROLE_MARK = re.compile(r"<!--\s*role:([a-z][a-z-]*)\s*-->")
ROLE_LEAD = re.compile(r"^\d{4}-\d{2}-\d{2}\s+([a-z][a-z-]*)\s+·")
TASK_STATUS = re.compile(r"(?:^|/)work/([^/]+)/tasks/([A-Z]+\d+[a-z]?)\.status\.md$")
SPEC_FILE = re.compile(r"(?:^|/)work/([^/]+)/SPEC\.md$")
STATUS_LINE = re.compile(r"^Status:.*$", re.M)
TEXT_MAX = 4000


class BoardError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def board_path(main):
    return os.path.join(main, "company", "STATUS.md")


def line_id(raw):
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _inside(main, href):
    """The file a board link points at (links are relative to company/), or None when it leaves company/work/,
    is absolute, or has a URL scheme."""
    href = href.split("#")[0].strip()
    if not href or href.startswith("/") or re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I):
        return None
    base = os.path.realpath(os.path.join(main, "company"))
    full = os.path.realpath(os.path.join(base, href))
    if not full.startswith(os.path.join(base, "work") + os.sep):
        return None
    return full


def _status_kind(text):
    """("blocked", the BLOCKED line) when a status file is blocked now (same rule as progress._status_state)."""
    import progress
    kind, line = progress._status_state(text)
    return (kind, line) if kind == "blocked" else (None, None)


def _spec_draft(text):
    m = STATUS_LINE.search(text)
    return bool(m) and "draft" in m.group(0).lower()


def items(main):
    """The Waiting for CEO lines, in board order: [{id, kind, text, href, slug, role, raw, task?}]. `text` has the
    links reduced to their labels and HTML comments removed; `task` (kind blocked): {folder, id, question}."""
    m = SECTION.search(_read(board_path(main)))
    if not m:
        return []
    out = []
    for raw in m.group(1).splitlines():
        if not raw.startswith("- "):
            continue
        body = re.sub(r"<!--.*?-->", "", raw[2:]).strip()
        links = LINK.findall(body)
        rm = ROLE_MARK.search(raw) or ROLE_LEAD.match(body)
        it = {"id": line_id(raw), "kind": "other", "text": LINK.sub(lambda mm: mm.group(1), body).strip(),
              "href": links[0][1] if links else None, "slug": None, "role": rm.group(1) if rm else None, "raw": raw}
        for _, href in links:
            full = _inside(main, href)
            if not full or not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, os.path.join(main, "company")).replace(os.sep, "/")
            sm = SPEC_FILE.search(rel)
            tm = TASK_STATUS.search(rel)
            if sm and _spec_draft(_read(full)):
                it.update(kind="spec", href=href, slug=sm.group(1))
                break
            if tm:
                kind, q = _status_kind(_read(full))
                if kind:
                    it.update(kind="blocked", href=href, slug=tm.group(1),
                              task={"folder": tm.group(1), "id": tm.group(2), "question": q})
                    break
            if not it["slug"]:
                s = re.search(r"work/([^/]+)/", rel)
                it["slug"] = s.group(1) if s else None
        out.append(it)
    return out


def find(main, item_id):
    for it in items(main):
        if it["id"] == item_id:
            return it
    raise BoardError(404, "not_found", "that line is no longer on the board (reload)")


def remove_line(main, raw):
    """Remove one exact line from the board. False when it is not there any more."""
    p = board_path(main)
    s = _read(p)
    lines = s.splitlines(keepends=True)
    for i, l in enumerate(lines):
        if l.rstrip("\r\n") == raw:
            del lines[i]
            _write(p, "".join(lines))
            return True
    return False


def _slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "item"


def write_handoff(main, to, title, lines, today=None):
    """company/handoffs/<date>-ceo-<slug>.md (‑2, ‑3… when taken), Status: queued. Returns its path relative to
    company/."""
    today = today or datetime.date.today().isoformat()
    d = os.path.join(main, "company", "handoffs")
    base = f"{today}-ceo-{_slugify(title)}"
    name, n = base + ".md", 2
    while os.path.exists(os.path.join(d, name)):
        name, n = f"{base}-{n}.md", n + 1
    text = (f"# Hand-off: {title}\n\nStatus: queued\nFrom: CEO (console) · To: {to} · Created: {today}\nPicked up:\n\n"
            "## What changed / what is needed\n" + "".join(f"- {l}\n" for l in lines) +
            "\n## Work done by the receiver\n<filled by the receiver>\n\n"
            "## Result\n<filled by the receiver: links, anything for the CEO>\n")
    _write(os.path.join(d, name), text)
    return "handoffs/" + name


def _clean(text):
    text = (text or "").strip()
    if not text or len(text) > TEXT_MAX:
        raise BoardError(400, "bad_request", f"the answer must be 1–{TEXT_MAX} characters")
    return text


def approve(main, item_id, today=None):
    """Approve the draft SPEC a `spec` line links: its Status line becomes `Status: approved by the CEO (<date>)`,
    the line leaves the board, and the lead gets a hand-off for the plan run."""
    today = today or datetime.date.today().isoformat()
    it = find(main, item_id)
    if it["kind"] != "spec":
        raise BoardError(409, "not_a_spec", "only a line that links a draft SPEC can be approved")
    p = _inside(main, it["href"])
    s = _read(p)
    _write(p, STATUS_LINE.sub(f"Status: approved by the CEO ({today})", s, count=1))
    remove_line(main, it["raw"])
    h = write_handoff(main, "lead", f"SPEC approved: {it['slug']}", [
        f"Work folder: work/{it['slug']}/ · SPEC: {it['href']}",
        f"The CEO approved the SPEC in the console on {today}.",
        "Needed: the lead's plan run (PLAN.md and tasks) for this work folder."], today)
    return {"ok": True, "handoff": h}


def answer(main, item_id, text, today=None, asks=None):
    """The CEO's answer to any line. blocked: the status file's first line becomes
    `ANSWERED <date>: CEO: <answer> (was BLOCKED: <question>)` (its BLOCKED line removed) and the lead gets a
    hand-off to amend the task and re-run it. spec: the answer goes to the pm (changes to the SPEC). other: to the
    line's role (from `<!-- role:x -->` or the `<date> <role> ·` prefix), else the lead. The line leaves the board."""
    today = today or datetime.date.today().isoformat()
    text = _clean(text)
    one = re.sub(r"\s+", " ", text)
    it = find(main, item_id)
    lines = [f"Board line: {it['text']}"] + ([f"Link: {it['href']}"] if it["href"] else []) + [f"CEO's answer: {one}"]
    if it["kind"] == "blocked":
        t = it["task"]
        p = _inside(main, it["href"])
        body = [l for l in _read(p).splitlines(keepends=True) if l.lstrip("#*> ").strip() != (t["question"] or "").strip()]
        q = re.sub(r"^BLOCKED:?\s*", "", t["question"] or "")
        _write(p, f"ANSWERED {today}: CEO: {one} (was BLOCKED: {q})\n" + "".join(body))
        to, title = "lead", f"{t['id']} answered: {t['folder']}"
        lines.append(f"Needed: amend tasks/{t['id']}.md in work/{t['folder']}/ by this answer and re-run the builder.")
    elif it["kind"] == "spec":
        to, title = "pm", f"SPEC changes: {it['slug']}"
        lines.append("Needed: change the SPEC by this answer and put it back on the board for approval.")
    else:
        to, title = it["role"] or "lead", f"CEO answer: {it['text'][:40]}"
        lines.append("Needed: act on this answer; put a new line on the board if the CEO must decide again.")
    import state_cmds
    if (state_cmds.asks_back(one) if asks is None else asks) and it["kind"] != "blocked":
        title = f"CEO question: {it['text'][:40]}"
        lines.append("The CEO's answer is a question back: it is not settled. Reply with a new board line that "
                     "quotes the question, the CEO's question and your reply in full (each open question numbered, "
                     "with its default); never only in chat.")
    remove_line(main, it["raw"])
    return {"ok": True, "handoff": write_handoff(main, to, title, lines, today)}
