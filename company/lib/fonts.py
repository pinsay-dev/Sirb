"""The console's Arabic font (Thmanyah Sans), from a folder on this machine; never from the repo.

Thmanyah's license forbids redistributing, hosting for download, renaming or modifying the files, so the kit ships no
Thmanyah file and no committed CSS points at one (the kit's own fallback, Noto Sans Arabic under the SIL OFL, is in
ui/assets/noto-sans-arabic/ and declared in ui/styles/tokens.css). The owner names a folder holding their own unmodified copy
(`company fonts arabic <dir>`); the setting lives in machine state $COMPANY_STATE_DIR/fonts.yml (0600). `company serve`
then answers GET /app/fonts/<one of NAMES> from that folder (127.0.0.1 only) and /app/fonts.css with the @font-face
rules; with the setting off, fonts.css is empty and every /app/fonts/ request is 404 (PLAN T20, REQUEST.md)."""
import os

import yaml

import env as _env

FAMILY = "Thmanyah Sans"
WEIGHT_NAMES = ("Light", "Regular", "Medium", "Bold", "Black")
NAMES = tuple(f"thmanyahsans-{w}.woff2" for w in WEIGHT_NAMES)  # the only names ever served
USED = (("Regular", 400), ("Medium", 500), ("Bold", 700))       # the weights the console uses (tokens.css, [lang="ar"])
MAGIC = b"wOF2"
LINK = "https://font.thmanyah.com"


class FontError(Exception):
    """A refused setting; the message is safe to show."""


def _state():
    return _env.state_dir()


def path():
    return os.path.join(_state(), "fonts.yml")


def load():
    try:
        with open(path()) as f:
            data = yaml.safe_load(f) or {}
    except (FileNotFoundError, yaml.YAMLError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save(data):
    d = _state()
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = path() + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("# company: fonts the console serves from this machine (never from the repo).\n")
        yaml.safe_dump(data, f, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path())


def missing(folder):
    """The NAMES not found in `folder` as woff2 files (a file that does not start with the woff2 signature counts as
    missing)."""
    out = []
    for name in NAMES:
        try:
            with open(os.path.join(folder, name), "rb") as f:
                ok = f.read(4) == MAGIC
        except OSError:
            ok = False
        if not ok:
            out.append(name)
    return out


def arabic_dir():
    d = load().get("arabic_dir")
    return d if isinstance(d, str) and d else None


def set_arabic(folder):
    """Turn the Arabic font on from `folder` (absolute path kept). Refuses a folder without all five files."""
    folder = os.path.realpath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        raise FontError(f"{folder} is not a folder")
    gone = missing(folder)
    if gone:
        raise FontError(f"{folder} lacks {', '.join(gone)} (use the woff2 folder as Thmanyah ships it, unchanged)")
    data = load()
    data["arabic_dir"] = folder
    _save(data)
    return status()


def off():
    """Turn the Arabic font off. True when it was on."""
    data = load()
    was = "arabic_dir" in data
    data.pop("arabic_dir", None)
    if was:
        _save(data)
    return was


def status():
    """{"on", "found", "missing", "link"}: on = a folder is set; found = it holds all five files."""
    d = arabic_dir()
    gone = missing(d) if d else list(NAMES)
    return {"on": bool(d), "found": bool(d) and not gone, "missing": gone if d else [], "link": LINK}


def file_for(name):
    """The file to serve for /app/fonts/<name>, or None. Only the exact NAMES; the path is built from the fixed name,
    never from the request."""
    d = arabic_dir()
    if not d or name not in NAMES:
        return None
    full = os.path.join(d, NAMES[NAMES.index(name)])
    return full if os.path.isfile(full) else None


def css():
    """/app/fonts.css: the @font-face rules when the font is on and found, else an empty sheet."""
    if not status()["found"]:
        return "/* Arabic font: off (company fonts arabic <folder>) */\n"
    rules = [f'@font-face {{ font-family: "{FAMILY}"; src: '
             f'url(/app/fonts/thmanyahsans-{w}.woff2) format("woff2"); font-weight: {n}; font-style: normal; '
             f'font-display: swap; }}' for w, n in USED]
    return "/* Arabic font: Thmanyah Sans from this machine's folder (company fonts) */\n" + "\n".join(rules) + "\n"
