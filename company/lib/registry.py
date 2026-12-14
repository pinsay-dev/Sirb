"""The machine's list of companies, for the one console (kit work folder 2026-12-07-company-one-console, PLAN.md
D2, D9). products/<slug>.yml (state.conf_path) gains `root` (the product's main checkout), `name` (company.yml
`product`), `seen` (the day of the last run/refresh/serve/open that wrote it) and `opened` (the day its console was
first opened at /p/<slug>/ in a shared console). $COMPANY_STATE_DIR/console.yml holds `default: <slug>`.
Listed: entries whose root exists, has company/company.yml and gives the same slug. Nothing is ever deleted.
Stdlib + PyYAML."""
import datetime
import os

import yaml

import events
import state

CONSOLE = "console.yml"


def _today():
    return datetime.date.today().isoformat()


def _save(product, changes):
    """Merge `changes` into products/<slug>.yml under the per-product lock (data_access.locked); atomic."""
    import data_access
    with data_access.locked(product):
        c = state.load_conf(product)
        if all(c.get(k) == v for k, v in changes.items()):
            return False
        c.update(changes)
        os.makedirs(state.products_dir(), exist_ok=True)
        data_access._conf_save(product, c)
        return True


def _read_cfg(root):
    """(cfg, error): company/company.yml of `root`; error is a message when it cannot be read or parsed."""
    try:
        with open(os.path.join(root, "company", "company.yml")) as f:
            cfg = yaml.safe_load(f) or {}
        if not isinstance(cfg, dict):
            return {}, "company/company.yml is not a mapping"
        return cfg, None
    except (OSError, ValueError, yaml.YAMLError) as e:
        return {}, "company/company.yml: %s" % (str(e).splitlines()[0] if str(e) else type(e).__name__)


def remember(root, cfg=None):
    """Record `root`'s main checkout for its product. Returns the slug, or None (no company there). Never raises."""
    try:
        import progress
        main = os.path.realpath(progress._main_checkout(os.path.abspath(root)))
        if cfg is None or not cfg.get("product"):
            cfg, err = _read_cfg(main)
            if err:
                return None
        name = cfg.get("product")
        if not name:
            return None
        _save(name, {"root": main, "name": str(name), "seen": _today()})
        return state.slug(name)
    except Exception:
        return None


def mark_opened(slug):
    """The day this company's console was first opened at /p/<slug>/ (kept once set). Never raises."""
    try:
        if not _conf(slug).get("opened"):
            _save(slug, {"opened": _today()})
    except Exception:
        pass


def _usage_roots():
    """usage.yml `products` (read only: usage.load_config() would write the file when it is missing); only the
    entries that are strings."""
    try:
        with open(os.path.join(events.state_dir(), "usage.yml")) as f:
            items = (yaml.safe_load(f) or {}).get("products") or []
        return [os.path.realpath(os.path.expanduser(p)) for p in items if isinstance(p, str)]
    except (OSError, ValueError, TypeError, yaml.YAMLError, AttributeError):
        return []


def _conf(slug):
    """products/<slug>.yml as a mapping; {} when it cannot be read or is not a mapping (one bad file never breaks
    the list: PLAN D7)."""
    try:
        c = state.load_conf(slug)
    except (OSError, ValueError, yaml.YAMLError, state.StateError):
        return {}
    return c if isinstance(c, dict) else {}


def entries():
    """Every products/<slug>.yml as {"slug","name","root","opened","error","why"}; `why` is None when listed,
    else why not ("no checkout recorded", "folder missing", "no company here", "another product's folder")."""
    d = state.products_dir()
    try:
        names = sorted(n[:-4] for n in os.listdir(d) if n.endswith(".yml") and not n.startswith("."))
    except OSError:
        names = []
    backfill = {}
    for r in _usage_roots():
        cfg, err = _read_cfg(r)
        if not err and cfg.get("product"):
            try:
                backfill.setdefault(state.slug(cfg["product"]), r)
            except state.StateError:
                pass
    out = []
    for s in sorted(set(names) | set(backfill)):
        c = _conf(s) if s in names else {}
        root = c.get("root") if isinstance(c.get("root"), str) else None
        root = root or backfill.get(s)
        e = {"slug": s, "name": str(c.get("name") or s), "root": root, "opened": c.get("opened"), "error": None,
             "why": None}
        if not root:
            e["why"] = "no checkout recorded"
        elif not os.path.isdir(root):
            e["why"] = "folder missing"
        elif not os.path.isfile(os.path.join(root, "company", "company.yml")):
            e["why"] = "no company here"
        else:
            cfg, err = _read_cfg(root)
            if err:
                e["error"] = err
            else:
                try:
                    same = state.slug(cfg.get("product")) == s
                except state.StateError:
                    same = False
                if not same:
                    e["why"] = "another product's folder"
                else:
                    e["name"] = str(cfg["product"])
        out.append(e)
    return out


def _console_path():
    return os.path.join(events.state_dir(), CONSOLE)


def _default_raw():
    try:
        with open(_console_path()) as f:
            return ((yaml.safe_load(f) or {}).get("default") or None)
    except (OSError, ValueError, yaml.YAMLError, AttributeError):
        return None


def listed():
    """The companies the console shows: the default first, then by name (case-insensitive)."""
    items = [e for e in entries() if e["why"] is None]
    d = _default_raw()
    return sorted(items, key=lambda e: (e["slug"] != d, e["name"].casefold(), e["slug"]))


def find(slug):
    return next((e for e in listed() if e["slug"] == slug), None)


def default():
    """The default company's slug while it is set and listed, else None."""
    d = _default_raw()
    return d if d and find(d) else None


def set_default(slug):
    """Set (or with None, clear) the default company. ValueError when `slug` is not listed."""
    if slug is not None and find(slug) is None:
        raise ValueError("no listed company %r (see `company console list --all`)" % slug)
    p = _console_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        yaml.safe_dump({"default": slug} if slug else {}, f, sort_keys=True)
    os.replace(tmp, p)
