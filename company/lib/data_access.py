"""Let the CEO's AI tool write the data repo without asking (`state: v2`; work folder 2026-11-29-company-data-access).

In `state: v2`, company/work and company/handoffs are links into the product's data repo (lib/datarepo.py), a folder
outside the project, and Claude Code asks before every write outside the project, even in Auto mode. So the kit adds
that one folder to the product's own Claude Code local settings:

  <checkout>/.claude/settings.local.json   permissions.additionalDirectories += [<data repo>]

- Only the product's own data repo (a folder holding its company-data.yml), never HOME, a drive or a folder that holds
  the project; nothing when the data repo is inside the project.
- A merge: every other key and entry stays, the path is added once, a user's own entry is never removed; written
  atomically (a temp file, then a rename); created when missing; kept out of git (a line in the repo's own
  info/exclude unless git already ignores it; nothing is written into a file git tracks).
- What the kit added is remembered per settings file in $COMPANY_STATE_DIR/products/<slug>.yml `data_access:`, so a
  moved data repo replaces only the kit's own entry, and `company data-access off` removes only that.
- Opt out: company.yml `data_access: false` (`company start --no-data-access`, `company data-access off`).

Other tools (checked 2026-11-29, PLAN.md): opencode allows outside folders without asking by default and has no
untracked project-local config; codex's `.codex/config.toml` is shared project config (writable_roots); agy documents
no such setting. So only Claude Code is set up. Stdlib only.
"""
import contextlib
import json
import ntpath
import os
import posixpath
import subprocess
import tempfile

import yaml

import compat
import state

REL = os.path.join(".claude", "settings.local.json")
REL_GIT = ".claude/settings.local.json"
UNDO = "`company data-access off`"
REDO = "`company data-access on`"
KEY = "data_access"


def _pm(win):
    return ntpath if win else posixpath


def norm(path, root=None, win=None):
    """A path as compared: `~` expanded, relative paths taken from `root`, `..` folded, no trailing separator, and on
    Windows case and slashes folded."""
    win = compat.IS_WIN if win is None else win
    pm = _pm(win)
    p = os.path.expanduser(str(path)) if not win else pm.expanduser(str(path))
    if root and not pm.isabs(p):
        p = pm.join(root, p)
    p = pm.normpath(p)
    return pm.normcase(p) if win else p


def same(a, b, root=None, win=None):
    return norm(a, root, win) == norm(b, root, win)


def _holds(outer, inner, win=None):
    """True when the folder `outer` is `inner` or one of its parents (both already normed)."""
    pm = _pm(compat.IS_WIN if win is None else win)
    if outer == inner:
        return True
    sep = pm.sep
    base = outer if outer.endswith(sep) else outer + sep
    return inner.startswith(base)


def unsafe(path, root, home=None, win=None):
    """Why `path` must not be added (one line), or None. `path` is the data repo's real path."""
    win = compat.IS_WIN if win is None else win
    pm = _pm(win)
    home = home if home is not None else os.path.realpath(os.path.expanduser("~"))
    n, r, h = norm(path, win=win), norm(root, win=win), norm(home, win=win)
    if pm.dirname(n) == n:
        return "%s is a whole drive" % path
    if _holds(n, h, win):
        return "%s is your home folder or holds it" % path
    if _holds(n, r, win):
        return "%s holds the project itself" % path
    return None


# ---------- what the kit added (machine state) ----------
def _atomic(path, text):
    """Write `text` to `path` through a temp file of its own in the same folder (never shared with another writer),
    then a rename; the file keeps its mode."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".company-tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        except OSError:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


@contextlib.contextmanager
def locked(product):
    """One kit writer at a time per product (the settings file and the record of what the kit added): a lock file
    next to products/<slug>.yml."""
    path = state.conf_path(product)[:-len(".yml")] + ".data-access.lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+") as f:
        compat.lock(f)
        try:
            yield
        finally:
            compat.unlock(f)


def _conf_save(product, c):
    _atomic(state.conf_path(product), yaml.safe_dump(c, sort_keys=True))


def added(product, settings):
    """The path the kit added to `settings` (a settings file path), or None."""
    m = state.load_conf(product).get(KEY) or {}
    return m.get(os.path.abspath(settings)) if isinstance(m, dict) else None


def remember(product, settings, path):
    """Record `path` as the kit's entry in `settings` (None forgets it)."""
    c = state.load_conf(product)
    m = c.get(KEY) if isinstance(c.get(KEY), dict) else {}
    k = os.path.abspath(settings)
    if path is None:
        if k not in m:
            return
        m.pop(k)
    else:
        m[k] = path
    if m:
        c[KEY] = m
    else:
        c.pop(KEY, None)
    _conf_save(product, c)


# ---------- the settings file ----------
class Skip(Exception):
    """The file cannot be merged safely; its message says why (the file is left as it is)."""


def load(settings):
    """The settings file as a dict ({} when missing). Raises Skip when it cannot be read, is not UTF-8 text, is not a
    JSON object or its permissions.additionalDirectories is not a list."""
    try:
        with open(settings, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError:
        raise Skip("%s is not UTF-8 text" % settings)
    except OSError as e:
        raise Skip("%s cannot be read (%s)" % (settings, e.strerror or e))
    if not text.strip():
        return {}
    try:
        s = json.loads(text)
    except ValueError as e:
        raise Skip("%s is not valid JSON (%s)" % (settings, e))
    if not isinstance(s, dict):
        raise Skip("%s is not a JSON object" % settings)
    perms = s.get("permissions")
    if perms is not None and not isinstance(perms, dict):
        raise Skip("%s: `permissions` is not an object" % settings)
    dirs = (perms or {}).get("additionalDirectories")
    if dirs is not None and not isinstance(dirs, list):
        raise Skip("%s: `permissions.additionalDirectories` is not a list" % settings)
    return s


def save(settings, s):
    """Write `s` atomically (a temp file of its own in the same folder, then a rename), keeping the file's mode."""
    _atomic(settings, json.dumps(s, indent=2, ensure_ascii=False) + "\n")


def contained(root):
    """Raises Skip when `.claude` (or the settings file) is a link that leads out of the checkout: the kit writes
    the product's own settings only, never a shared or home Claude folder."""
    real_root = os.path.realpath(root)
    for p in (os.path.join(root, ".claude"), os.path.join(root, REL)):
        if os.path.lexists(p) and not _holds(norm(real_root), norm(os.path.realpath(p))):
            raise Skip("%s leads out of the project (to %s)" % (os.path.relpath(p, root), os.path.realpath(p)))
        if os.path.lexists(p) and (os.path.islink(p) or compat.is_dir_link(p)):
            raise Skip("%s is a link; the kit writes the project's own settings file only" % os.path.relpath(p, root))


def _git(root, *args):
    try:
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    except OSError:
        return None


def tracked(root):
    r = _git(root, "ls-files", "--error-unmatch", "--", REL_GIT)
    return r is not None and r.returncode == 0


def keep_out_of_git(root):
    """Make sure git never picks the settings file up, without touching a tracked file: unless git already ignores it,
    one line in the repo's own `info/exclude` (local to this machine, shared by its worktrees). Raises Skip when git
    already tracks the file (the kit writes no machine path into a tracked file). Returns True when it added the
    line."""
    if tracked(root):
        raise Skip("%s is tracked in git; the kit writes no machine path into it" % REL_GIT)
    r = _git(root, "check-ignore", "-q", "--", REL_GIT)
    if r is None or r.returncode != 1:  # 0: ignored already; 128: not a git checkout
        return False
    r = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return False
    ex = os.path.normpath(r.stdout.strip())
    try:
        with open(ex, encoding="utf-8") as f:
            s = f.read()
    except FileNotFoundError:
        s = ""
    os.makedirs(os.path.dirname(ex), exist_ok=True)
    with open(ex, "w", encoding="utf-8", newline="\n") as f:
        f.write(s.rstrip("\n") + ("\n" if s.strip() else "")
                + "# Claude Code's machine-local settings (company adds the data repo to them)\n/" + REL_GIT + "\n")
    return True


def _dirs(s):
    return s.setdefault("permissions", {}).setdefault("additionalDirectories", [])


def _drop(s, path, root):
    """Remove every entry equal to `path` from `s`. Returns how many."""
    dirs = (s.get("permissions") or {}).get("additionalDirectories") or []
    keep = [d for d in dirs if not (isinstance(d, str) and same(d, path, root))]
    if len(keep) == len(dirs):
        return 0
    s["permissions"]["additionalDirectories"] = keep
    return len(dirs) - len(keep)


def _guard(root):
    """Raises Skip when the kit must not write the settings file at all (a link out of the project, tracked in git)."""
    contained(root)
    if tracked(root):
        raise Skip("%s is tracked in git; the kit writes no machine path into it" % REL_GIT)


def _remove(root, product, out, why=None):
    """Take the kit's own entry out of the settings file (never a user's entry); the caller holds the lock. Returns
    True when it removed it, "skipped" when the file had to be left as it is (the kit's entry may still be in it),
    False when there was nothing of the kit's to remove."""
    settings = os.path.join(root, REL)
    mine = added(product, settings)
    if not mine:
        return False
    try:
        _guard(root)
        s = load(settings)
    except Skip as e:
        out("company: did not remove %s from %s: %s; left as it is" % (mine, REL, e))
        return "skipped"
    n = _drop(s, mine, root)
    if n:
        save(settings, s)
        out(why % (mine, REL) if why else "company: removed %s from %s (permissions.additionalDirectories); %s adds "
            "it back" % (mine, REL, REDO))
    remember(product, settings, None)
    return bool(n)


def remove(root, product, out=print):
    """Take the kit's own entry out of the settings file (never a user's entry). Returns True when it changed it."""
    with locked(product):
        return _remove(root, product, out) is True


def _removed(r):
    """`_remove`'s result as `ensure` reports it."""
    return "removed" if r is True else "skipped" if r == "skipped" else None


def ensure(root, cfg, out=print):
    """Bring the settings file in step with this product: its data repo listed once (a moved repo replaces the kit's
    old entry), or the kit's entry removed when the product opts out (`data_access: false`). Prints one line when it
    changes something or must leave it alone; silent when all is in step. Returns 'added', 'moved', 'removed',
    'skipped' or None (nothing to do)."""
    if not state.enabled(cfg):
        return None
    p = state.for_root(root, cfg)
    with locked(p.product):
        return _ensure(root, cfg, p, out)


def _ensure(root, cfg, p, out):
    settings = os.path.join(root, REL)
    if cfg.get(KEY) is False:
        return _removed(_remove(root, p.product, out))
    if not os.path.isfile(os.path.join(p.data, "company-data.yml")):
        return None  # no data repo here yet: the next refresh adds it
    want = os.path.realpath(p.data)
    if _holds(norm(os.path.realpath(root)), norm(want)):
        # inside the project: nothing to allow; an entry the kit added for an earlier, outside folder goes
        moved = _remove(root, p.product, out, why="company: the data repo moved into the project: removed %s from "
                        "%s (permissions.additionalDirectories)")
        return _removed(moved)
    why = unsafe(want, os.path.realpath(root))
    if why:
        out("company: did not add the data repo to %s: %s" % (REL, why))
        return "skipped"
    mine = added(p.product, settings)
    try:
        contained(root)
        s = load(settings)
        old = mine if mine and not same(mine, want, root) else None
        dropped = _drop(s, old, root) if old else 0
        present = any(isinstance(d, str) and same(d, want, root) for d in _dirs(s))
        if present and not dropped:
            if not tracked(root):
                keep_out_of_git(root)  # a user's own entry too: the file stays out of git either way
            if old:  # the kit's old entry is gone already and the new path is there: forget the old one
                remember(p.product, settings, None)
            return None  # in step (the kit's entry, or the user's own, which the kit never claims)
        keep_out_of_git(root)  # raises Skip when git tracks the file
    except Skip as e:
        out("company: did not add the data repo to %s: %s" % (REL, e))
        return "skipped"
    if not present:
        _dirs(s).append(want)
    save(settings, s)
    remember(p.product, settings, None if present else want)
    if old and dropped:
        out("company: the data repo moved: %s replaces %s in %s (permissions.additionalDirectories), so Claude Code "
            "writes company/work without asking; undo: %s" % (want, old, REL, UNDO))
        return "moved"
    out("company: added %s to %s (permissions.additionalDirectories), so Claude Code writes company/work without "
        "asking; undo: %s" % (want, REL, UNDO))
    return "added"


def show(root, cfg, out=print):
    """`company data-access` (show): the opt-out, the settings file's entries, which one the kit added."""
    if not state.enabled(cfg):
        out("data access: not needed (this product keeps its work in the project; `state: v2` is not set)")
        return 0
    p = state.for_root(root, cfg)
    settings = os.path.join(root, REL)
    mine = added(p.product, settings)
    out("data access: %s" % ("off (company.yml data_access: false; %s turns it on)" % REDO if cfg.get(KEY) is False
                             else "on (undo: %s)" % UNDO))
    out("data repo: %s" % os.path.realpath(p.data))
    try:
        dirs = ((load(settings).get("permissions") or {}).get("additionalDirectories")) or []
    except Skip as e:
        out("settings: %s" % e)
        return 1
    out("%s permissions.additionalDirectories: %s" % (REL, ", ".join(
        str(d) + (" (added by company)" if mine and isinstance(d, str) and same(d, mine, root) else "")
        for d in dirs) or "none"))
    return 0
