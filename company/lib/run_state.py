"""What `company run` records in a `state: v2` product (work folder 2026-11-18-company-state, PLAN.md decisions
4, 7 and 8): run.started / run.finished events, the task moving to in_progress, the agent's environment
(COMPANY_RUN, COMPANY_ROLE, COMPANY_WORK, COMPANY_TASK) and a heartbeat every 5 s into the local DB (never synced).

A product without `state: v2` never gets here (bin/company checks state.enabled first), so its runs are recorded
exactly as before. Recording never stops a run: a failure is printed as a warning and the run goes on. Stdlib + PyYAML.
"""
import json
import os
import re
import socket
import sys
import threading
import time

import env as _env
import events
import state
import state_cmds
import statedb

BEAT_S = 5.0
_TASK_PATH = re.compile(r"/work/([^/]+)/tasks/([A-Za-z0-9]+)\.md$")


def _warn(what, e):
    print("[company run] state: %s failed: %s" % (what, e), file=sys.stderr)


def _lstart(pid):
    try:
        import runs
        return runs._lstart(pid)
    except Exception:
        return ""


class Recorder:
    """One `company run` (all its attempts) in a v2 product. `slug` is the work folder runs_paths found ('–' none)."""

    def __init__(self, root, cfg, role, task_file, slug, dispatch=None):
        self.p = state.for_root(root, cfg)
        self.role = role
        self.work = slug if slug and state_cmds.WORK_RE.match(slug) else None
        self.task = None
        if task_file and self.work:
            m = _TASK_PATH.search(os.path.abspath(task_file).replace(os.sep, "/"))  # Windows paths use \\
            if m and m.group(1) == self.work and state_cmds.TASK_RE.match(m.group(2)):
                self.task = m.group(2)
        self.item = None
        if self.task:
            self.item = "t-%s-%s" % (self.work, self.task)
        elif self.work:
            self.item = "f-" + self.work
        self.dispatch = self._dispatch(dispatch) if dispatch else None
        self.last_output = None
        self._stop = None
        self._thread = None

    def _dispatch(self, did):
        """`company run --dispatch <id>` (the dispatcher started this run): {"id", "rule", "why"} from its
        dispatch.started event (only {"id"} when that event is not in the DB). A run with no task and no work folder
        takes the event's item (e.g. the hand-off h-… it was started for)."""
        out = {"id": did}
        try:
            r = self.p.cx.execute("SELECT item, data FROM events WHERE id = ? AND type = 'dispatch.started'",
                                  (did,)).fetchone()
            if r:
                d = json.loads(r["data"])
                out.update({k: d[k] for k in ("rule", "why") if d.get(k)})
                if not self.item and r["item"]:
                    self.item = r["item"]
        except Exception as e:
            _warn("dispatch", e)
        return out

    def env(self, run_id):
        """The variables the agent gets (so `company task done` / `handoff` / `ask` inside it need no arguments)."""
        out = {}
        _env.set_both(out, "RUN", run_id)
        _env.set_both(out, "ROLE", self.role)
        _env.set_both(out, "WORK", self.work or "")
        _env.set_both(out, "TASK", self.task or "")
        return out

    def output(self, _line=None):
        self.last_output = time.time()

    def started(self, seat, label, workdir):
        """Before an attempt: the task to in_progress, run.started, the heartbeat. Returns the run id, or None when
        recording failed (the run still goes on)."""
        run_id = events.ulid()
        try:
            if self.task:
                state_cmds.task_start(self.p, self.work, self.task, self.role)
            elif self.work:
                state_cmds.ensure_feature(self.p, self.work, self.role)
            pid = os.getpid()
            lstart = _lstart(pid)
            data = {"run": run_id, "role": self.role, "label": label, "work": self.work, "task": self.task,
                    "seat": {"provider": seat.get("provider"), "model_id": seat.get("model_id"),
                             "tier": seat.get("tier"), "family": seat.get("family")},
                    "workdir": workdir, "pid": pid, "lstart": lstart, "host": socket.gethostname()}
            if self.dispatch:
                data["dispatch"] = self.dispatch
            self.p.write("run.started", self.item or "r-" + run_id.lower(), data, actor=self.role)
        except Exception as e:
            _warn("run.started", e)
            return None
        self.last_output = None
        self._beat_start(run_id, pid, lstart)
        return run_id

    def finished(self, run_id, rc, minutes, outage, tok):
        """After an attempt: stop the heartbeat, write run.finished (tokens without money)."""
        self._beat_stop()
        if not run_id:
            return
        try:  # the last beat carries the last output time (a short run ends before its second beat)
            statedb.beat(self.p.cx, run_id, output=self.last_output)
        except Exception as e:
            _warn("heartbeat", e)
        data = {"run": run_id, "exit": rc, "minutes": round(minutes, 2), "outage": bool(outage)}
        if tok:
            data["tokens"] = {k: tok.get(k, 0) for k in ("input", "cache_write", "cache_read", "output")}
            data["tokens"]["source"] = tok.get("source") or "session"
            data["tokens"]["models"] = list(tok.get("models") or [])
        try:
            self.p.write("run.finished", self.item or "r-" + run_id.lower(), data, actor=self.role)
        except Exception as e:
            _warn("run.finished", e)
        if self.work:  # the run may have made a fact true (merged, QA PASS, finish run done)
            try:
                import facts
                facts.apply(self.p, self.p.root, ["f-" + self.work])
            except Exception as e:
                _warn("facts", e)

    def close(self):
        self._beat_stop()
        self.p.close()

    # ---- heartbeat: a thread with its own connection (local DB only, never an event) ----
    def _beat_start(self, run_id, pid, lstart):
        stop = threading.Event()
        path = state.db_path(self.p.product)

        def loop():
            cx = None
            try:
                cx = statedb.connect(path)
                while True:
                    try:
                        statedb.beat(cx, run_id, pid=pid, lstart=lstart, output=self.last_output)
                    except Exception as e:  # a busy DB skips one beat
                        _warn("heartbeat", e)
                    if stop.wait(BEAT_S):
                        break
            except Exception as e:
                _warn("heartbeat", e)
            finally:
                if cx is not None:
                    cx.close()

        self._stop = stop
        self._thread = threading.Thread(target=loop, name="company-heartbeat", daemon=True)
        self._thread.start()

    def _beat_stop(self):
        if self._stop is not None:
            self._stop.set()
            self._thread.join(timeout=15)
            self._stop = self._thread = None
