"""The company's recorded state for one product (`state: v2` in company/company.yml; work folder
2026-11-18-company-state, PLAN.md). Where things are, and the one way to write: append an event, then fold it into
the local DB in the same step.

  $COMPANY_STATE_DIR/machine.yml            this machine's id and name (events.machine)
  $COMPANY_STATE_DIR/products/<slug>.yml    {data: <absolute path of this product's data repo on this machine>}
  $COMPANY_STATE_DIR/products/<slug>/state.db   the local read copy (statedb.py)
  <data>/events/<machine>/<yyyy-mm>.jsonl   the event log (events.py)

Until a product sets `state: v2`, nothing here runs on its behalf (every caller checks enabled(cfg)); `company state
show|rebuild|doctor` still work on a data repo that exists (an import before the switch). Stdlib + PyYAML.
"""
import os
import re
import sys

import yaml

import env as _env
import events
import statedb

DEFAULT_DATA = "~/company-data"


class StateError(Exception):
    pass


def slug(product):
    """The product's file-system name: lower case, runs of other characters as one '-' ("My App" → "my-app")."""
    s = re.sub(r"[^a-z0-9]+", "-", str(product or "").lower()).strip("-")
    if not s:
        raise StateError("the product has no name (company/company.yml `product:`)")
    return s


def enabled(cfg):
    """True when the product records its state as events (company.yml `state: v2`)."""
    return str((cfg or {}).get("state") or "").strip().lower() == "v2"


def products_dir():
    return os.path.join(events.state_dir(), "products")


def conf_path(product):
    return os.path.join(products_dir(), slug(product) + ".yml")


def load_conf(product):
    try:
        with open(conf_path(product)) as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return {}


def data_home():
    """The folder new data repos go in: $SIRB_DATA_HOME / $COMPANY_DATA_HOME (tests point it at a temp folder), else ~/company-data."""
    return os.path.abspath(os.path.expanduser(_env.get("DATA_HOME") or DEFAULT_DATA))


def data_dir(product):
    """Where this product's data repo is on this machine: products/<slug>.yml `data:`, else ~/company-data/<slug>."""
    d = load_conf(product).get("data")
    return os.path.abspath(os.path.expanduser(d)) if d else os.path.join(data_home(), slug(product))


def set_data_dir(product, path):
    """Remember `path` as this product's data repo on this machine (atomic write of products/<slug>.yml)."""
    c = load_conf(product)
    c["data"] = os.path.abspath(os.path.expanduser(path))
    p = conf_path(product)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        yaml.safe_dump(c, f, sort_keys=True)
    os.replace(tmp, p)
    return c["data"]


def db_path(product):
    return os.path.join(products_dir(), slug(product), "state.db")


class Product:
    """One product's state on this machine: `product`, `slug`, `data` (data repo path), `remote` (company.yml
    `data_repo`, or None), `machine` ({id, name}), `on` (state: v2). `cx` opens the DB on first use."""

    def __init__(self, product, cfg=None, data=None):
        self.cfg = cfg or {}
        self.product = product
        self.slug = slug(product)
        self.data = os.path.abspath(data) if data else data_dir(product)
        self.remote = self.cfg.get("data_repo") or None
        self.on = enabled(self.cfg)
        self.machine = events.machine()
        self._cx = None
        self.views = True  # keep views/ current after each write (datarepo.after_write); an import turns it off
        self.root = None   # the main checkout, when opened with for_root

    @property
    def cx(self):
        if self._cx is None:
            self._cx = statedb.connect(db_path(self.product))
        return self._cx

    def close(self):
        if self._cx is not None:
            self._cx.close()
            self._cx = None

    def has_data(self):
        return os.path.isdir(os.path.join(self.data, "events"))

    def write(self, type_, item, data=None, actor="system"):
        """Append one event to this machine's log and fold it (with anything else new in that file) into the DB.
        Returns the event."""
        ev = events.make(type_, item, data, actor=actor, machine_id=self.machine["id"])
        path = events.append(self.data, ev)
        statedb.ingest(self.cx, self.data, only=[os.path.relpath(path, self.data).replace(os.sep, "/")])
        if self.views:
            try:
                import datarepo
                datarepo.after_write(self, ev)
            except Exception as e:  # a view is a convenience: never fail the write over it
                print("[company] views not written: %s" % e, file=sys.stderr)
        return ev

    def ingest(self):
        """Fold every event file's new lines (other machines' after a pull, or lines a crashed command left)."""
        return statedb.ingest(self.cx, self.data)


def for_root(root, cfg):
    """The Product of the checkout at `root` whose company.yml is `cfg`."""
    p = Product(cfg.get("product") or os.path.basename(os.path.abspath(root)), cfg)
    p.root = os.path.abspath(root)
    return p


def summary(p):
    """What `company state show` prints: mode, machine, data path, event count, items per status, open decisions,
    runs not finished."""
    out = {"mode": "v2" if p.on else "off", "product": p.product, "machine": p.machine, "data": p.data,
           "remote": p.remote, "db": db_path(p.product), "has_data": p.has_data()}
    if not p.has_data():
        return out
    p.ingest()
    cx = p.cx
    out["events"] = cx.execute("SELECT count(*) FROM events").fetchone()[0]
    out["items"] = {r[0] or "?": r[1] for r in cx.execute("SELECT status, count(*) FROM items GROUP BY status")}
    out["decisions_open"] = cx.execute("SELECT count(*) FROM decisions WHERE state = 'open'").fetchone()[0]
    out["runs_open"] = cx.execute("SELECT count(*) FROM runs WHERE ended IS NULL AND lost IS NULL").fetchone()[0]
    return out


def rebuild(p):
    """Empty the folded tables, the event copy and the file offsets in one transaction (heartbeats and meta stay),
    then ingest every event file again. Safe while other commands run: they append to the files first."""
    cx = p.cx
    cx.execute("BEGIN IMMEDIATE")
    try:
        for t in list(statedb.FOLDED) + ["events", "files"]:
            cx.execute("DELETE FROM %s" % t)
        cx.execute("COMMIT")
    except BaseException:
        cx.execute("ROLLBACK")
        raise
    return p.ingest()


def cli(action, root, cfg, as_json=False):
    """`company state show|rebuild|doctor`. Returns the exit code."""
    import json
    p = for_root(root, cfg)
    if action == "show":
        s = summary(p)
        if as_json:
            print(json.dumps(s, indent=1, sort_keys=True))
            return 0
        if s["mode"] == "off":
            print("state: off (this product keeps state in files; `state: v2` is not set in company/company.yml)")
        else:
            print("state: v2 (recorded as events)")
        print("machine: %s (%s)" % (s["machine"]["name"], s["machine"]["id"]))
        print("data: %s%s" % (s["data"], "" if s["has_data"] else " (no event log yet)"))
        print("remote: %s" % (s["remote"] or "none (this machine only)"))
        if s["has_data"]:
            print("events: %d · open decisions: %d · runs not finished: %d" % (s["events"], s["decisions_open"],
                                                                          s["runs_open"]))
            print("items: " + (", ".join("%s %d" % kv for kv in sorted(s["items"].items())) or "none"))
        return 0
    if not p.has_data():
        print("company: no event log at %s (nothing to %s)" % (p.data, action))
        return 1
    if action == "rebuild":
        r = rebuild(p)
        print("rebuilt %s: %d events folded%s" % (db_path(p.product), r["new"],
                                                 ", %d bad lines skipped" % r["bad"] if r["bad"] else ""))
        return 0
    if action == "doctor":
        r = statedb.doctor(p.cx, p.data)
        if as_json:
            print(json.dumps(r, indent=1, sort_keys=True))
        elif r["ok"]:
            print("doctor: OK — %d events; the DB equals their replay%s" % (
                r["events"], " (%d bad lines skipped)" % r["bad"] if r["bad"] else ""))
        else:
            print("doctor: %d difference(s) between the DB and the replay of %d events:" % (len(r["diffs"]),
                                                                                       r["events"]))
            for d in r["diffs"]:
                print("  " + d)
            print("fix: `company state rebuild`")
        return 0 if r["ok"] else 1
    raise StateError("unknown action %r" % action)
