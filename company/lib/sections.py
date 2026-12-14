"""The questions of a file section a waiting decision points to (stdlib only).

`find(href, question)` names the section (file, heading); `questions(path, heading)` reads it from a markdown file."""
import os
import re

MAX = 512 * 1024
# The Python form of ui/lib/text.js DEF: a trailing "(default: X)", "Default: X" or "(الافتراضي: X)".
DEF = re.compile(r"\s*[(\[]?\s*(?:default|الافتراضي)\s*(?:is\b|:|=|→)?\s*([^()\[\]]+?)\s*[)\]]?\s*[.;]?\s*$",
                 re.I | re.U)
_HEAD = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:(\d{1,3})[.)]|[-*])\s+(\S.*)$")
_SECT = re.compile(r"§\s*([^\n.;]+)")


def slug(text):
    """GitHub's heading anchor: lower case, spaces to '-', characters outside [\\w-] dropped."""
    return re.sub(r"[^\w-]", "", re.sub(r"\s", "-", str(text).strip().lower()), flags=re.U)


def find(href, question):
    """(file, heading) the decision points to, or None: `path#anchor`, or a "§ Heading" in the question with a path."""
    href = (href or "").strip()
    if not href:
        return None
    if "#" in href:
        path, anchor = href.split("#", 1)
        return (path, anchor) if path and anchor else None
    m = _SECT.search(question or "")
    if m and m.group(1).strip():
        return (href, m.group(1).strip())
    return None


def _strip(s):
    return re.sub(r"[\s;,:—–-]+$", "", s)


def _one(n, lines):
    """One numbered item from its lines: the default may close the whole item or any one of its lines (e.g. the
    first line, before an explanation line); the explanation stays in the question text."""
    if isinstance(lines, str):
        lines = [lines]
    lines = [re.sub(r"\s+", " ", l).strip() for l in lines if l.strip()]
    s = " ".join(lines)
    m = DEF.search(s)
    if m and m.start() > 0:
        return {"n": n, "text": _strip(s[:m.start()]), "default": m.group(1).strip()}
    for i, l in enumerate(lines):
        m = DEF.search(l)
        if m and (m.start() > 0 or i > 0):
            rest = lines[:i] + ([_strip(l[:m.start()])] if m.start() > 0 else []) + lines[i + 1:]
            return {"n": n, "text": " ".join(x for x in rest if x), "default": m.group(1).strip()}
    return {"n": n, "text": s, "default": None}


def questions(path, heading):
    """{"title", "questions": [{"n", "text", "default"}]} for the section `heading` of the markdown file, or None."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > MAX:
            return None
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    want = slug(heading)
    low = str(heading).strip().lower()
    start, level, title = None, 0, ""
    for i, l in enumerate(lines):
        m = _HEAD.match(l)
        if m and (slug(m.group(2)) == want or m.group(2).strip().lower() == low):
            start, level, title = i, len(m.group(1)), m.group(2).strip()
            break
    if start is None:
        return None
    body = []
    for l in lines[start + 1:]:
        m = _HEAD.match(l)
        if m and len(m.group(1)) <= level:
            break
        body.append(l)
    if re.sub(r"[\s.*_`-]", "", " ".join(body)).lower() == "none":
        return None
    items = []
    for l in body:
        m = _ITEM.match(l)
        if m:
            items.append([m.group(2)])
        elif items and l.strip():
            items[-1].append(l.strip())
    qs = [_one(i + 1, t) for i, t in enumerate(items)]
    return {"title": title, "questions": qs} if qs else None
