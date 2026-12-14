"""Long commands that run on their own (COMPANY.md § Waiting on long commands). `company bg` starts a command
detached with its own log and, when it ends, writes its exit code next to the log; `company wait` blocks silently
until it ends (or --max seconds pass) and then prints only the exit code, the failure lines and the last lines, so
the role that waits spends one model turn per call instead of one per poll.

A job is ended only when its own exit file exists (written by the wrapper after the command) or when no live process
of its process group is left (then `exit unknown`). Each job has an id, and its exit file carries it, so a later job on
the same log never answers for an earlier one."""
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid

import compat
import env as _env

BG_DIR = _env.get("BG_DIR", os.path.join(compat.tmp_dir(), "company-bg"))
WRAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobwrap.py")  # the Windows wrapper
WAIT_MAX = 540        # 9 min: under the ~10 min one headless tool call may block
POLL_S = 5
STILL_RUNNING = 75    # `company wait` exit status while the command still runs (EX_TEMPFAIL)
NO_EXIT = 125         # no process of the job is left but it wrote no exit code (killed, machine restarted)
FAIL_RE = re.compile(r"\b(?:fail(?:s|ed|ure|ures|ing)?|errors?|exception|panic|fatal|traceback|timed out)\b"
                     r"|✘|✗|::error", re.I)
ZERO_RE = re.compile(r"\b0 (?:fail(?:s|ed|ures?)?|errors?)\b|\b(?:failed|failures|errors?): 0\b", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FAIL_MAX = 30
LINE_MAX = 300
PS_ENV = dict(os.environ, LC_ALL="C")  # `ps` start times in one fixed format


def exit_path(rec):
    """The exit file of the job `rec` (`<log>.<id>.exit`; records from before job ids: `<log>.exit`)."""
    return f"{rec['log']}.{rec['id']}.exit" if rec.get("id") else rec["log"] + ".exit"


def job_path(log):
    return log + ".job"


def slug(cmd):
    return re.sub(r"[^A-Za-z0-9]+", "-", cmd).strip("-")[:40] or "job"


def _ps(args):
    try:
        return subprocess.run(["ps"] + args, capture_output=True, text=True, env=PS_ENV, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def start_time(pid):
    """The process's start time as `ps` prints it (`Fri Nov 13 16:08:54 2026`), or None."""
    out = _ps(["-o", "lstart=", "-p", str(pid)])
    return out.strip() or None if out is not None else None


def processes():
    """(pid, pgid, stat, lstart) of every process, or None when `ps` cannot run."""
    out = _ps(["-A", "-o", "pid=,pgid=,stat=,lstart="])
    if out is None:
        return None
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2], parts[3].strip()))
    return rows


def boot_id():
    """This boot of the machine: Linux's boot_id, macOS's kern.bootsessionuuid (both fixed for the whole boot; not
    kern.boottime, which moves when the clock is set). None when unknown: then the boot is not checked."""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        pass
    try:
        r = subprocess.run(["sysctl", "-n", "kern.bootsessionuuid"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    out = r.stdout.strip()
    return out if r.returncode == 0 and re.fullmatch(r"[0-9A-Fa-f-]{32,36}", out) else None


def running(rec, procs=None, boot=None):
    """True while a live process of the job is left: a non-zombie in its process group (the wrapper started it as the
    leader of a new session, so the group id is the recorded pid). Not the job's: a record from an earlier boot, and a
    group whose leader (live or zombie) has another start time than the recorded one (a reused pid). Known limit: once
    the job's wrapper and its leader row are gone, a group is taken as the job's (a pid is not reused while its group
    exists; only a reused pid whose new leader also died while its children run would fool this). Without `ps`:
    whether the recorded pid exists. Windows (no process groups, no `ps`): the wrapper (jobwrap.py, which waits for
    the command) is alive and has the recorded creation time."""
    if compat.IS_WIN:
        return compat.pid_alive(rec["pid"]) and (not rec.get("ctime")
                                                  or compat.started_at(rec["pid"]) == rec["ctime"])
    if rec.get("boot"):
        now_boot = boot or boot_id()
        if now_boot and now_boot != rec["boot"]:
            return False
    procs = processes() if procs is None else procs
    if procs is None:
        try:
            os.kill(rec["pid"], 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    leader = [p for p in procs if p[0] == rec["pid"]]  # any state: a zombie leader still names its group
    if leader and rec.get("lstart") and leader[0][3] != rec["lstart"]:
        return False
    return any(p[1] == rec["pid"] and not p[2].startswith("Z") for p in procs)


def read_exit(rec):
    """The job's exit code from its own exit file (`<id> <code>`), or None."""
    try:
        with open(exit_path(rec)) as f:
            parts = f.read().split()
    except OSError:
        return None
    try:
        if rec.get("id"):
            return int(parts[1]) if len(parts) == 2 and parts[0] == rec["id"] else None
        return int(parts[0])
    except (ValueError, IndexError):
        return None


def load(log):
    """The job record of `log` (the log path, or its .job file), or None when it was not started by `company bg`."""
    log = os.path.abspath(log)
    if log.endswith(".job"):
        log = log[:-4]
    try:
        with open(job_path(log)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def start(cmd, log=None, cwd=None, now=None, env=None):
    """Start `cmd` (one shell string, or an argv list: POSIX joins it with shlex, Windows runs it without a shell;
    `env`: the child's environment, default this process's) detached in its own session, output to `log`; when it ends, `<id> <exit code>`
    goes to its exit file. Returns the job record, also saved as `<log>.job`. Raises RuntimeError if a job still runs
    on `log`. A lock on `<log>.lock` makes the check, the start and the record one step, so two starts on one log
    cannot both run."""
    now = now or datetime.datetime.now()
    cwd = os.path.abspath(cwd or os.getcwd())
    if not log:
        os.makedirs(BG_DIR, exist_ok=True)
        log = os.path.join(BG_DIR, f"{now:%Y%m%d-%H%M%S}-{slug(cmd if isinstance(cmd, str) else ' '.join(cmd))}.log")
    log = os.path.abspath(log)
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log + ".lock", "a") as lock:
        compat.lock(lock)
        try:
            old = load(log)
            if old and read_exit(old) is None and running(old):
                raise RuntimeError(f"a job is still writing {log} (pid {old['pid']}): company wait {log}")
            jid = uuid.uuid4().hex[:12]
            env = _env.mirror(dict(os.environ if env is None else env))
            if compat.IS_WIN:
                return _start_win(cmd, log, cwd, now, env, jid)
            if not isinstance(cmd, str):
                cmd = shlex.join(cmd)
            ex = shlex.quote(f"{log}.{jid}.exit")
            # the newline: a trailing `# comment` in cmd; the subshell: `exit` or `set -e` in cmd still reach the echo
            wrapper = f"( {cmd}\n) ; echo \"{jid} $?\" > {ex}.tmp && mv {ex}.tmp {ex}"
            with open(log, "w") as out:
                p = subprocess.Popen(["/bin/sh", "-c", wrapper], cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                                     stderr=subprocess.STDOUT, start_new_session=True, env=env)
            rec = {"id": jid, "pid": p.pid, "lstart": start_time(p.pid), "boot": boot_id(), "cmd": cmd, "cwd": cwd, "log": log,
                   "started": now.isoformat(timespec="seconds")}
            tmp = f"{job_path(log)}.{jid}.tmp"
            with open(tmp, "w") as f:
                json.dump(rec, f)
            os.replace(tmp, job_path(log))
            return rec
        finally:
            compat.unlock(lock)  # Windows may drop a lock only some time after its file is closed


def _start_win(cmd, log, cwd, now, env, jid):
    """start() on Windows, under the caller's lock: jobwrap.py runs the command (a string through cmd.exe, a list
    directly, its program found through PATHEXT) and writes the exit file; it runs in its own process group with no
    console window, so closing the terminal does not end it."""
    shown = cmd if isinstance(cmd, str) else subprocess.list2cmdline(cmd)
    tail = ["--shell", cmd] if isinstance(cmd, str) else ["--"] + compat.resolve(cmd)
    with open(log, "w") as out:
        p = compat.popen_detached(compat.python_cmd() + [WRAP, f"{log}.{jid}.exit", jid] + tail, cwd=cwd,
                                  stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env)
    rec = {"id": jid, "pid": p.pid, "ctime": compat.started_at(p.pid), "lstart": None, "boot": None, "cmd": shown,
           "cwd": cwd, "log": log, "started": now.isoformat(timespec="seconds")}
    tmp = f"{job_path(log)}.{jid}.tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, job_path(log))
    return rec


def wait(rec, max_s=WAIT_MAX, poll=POLL_S, clock=time.monotonic, sleep=time.sleep):
    """Block until the job ends or `max_s` seconds pass (0: no limit). Returns its exit code, NO_EXIT (no process of
    it is left and it wrote no exit code), or None (still running)."""
    t0 = clock()
    while True:
        code = read_exit(rec)
        if code is not None:
            return code
        if not running(rec):
            code = read_exit(rec)  # it may have written the file just before it ended
            return NO_EXIT if code is None else code
        if max_s and clock() - t0 >= max_s:
            return None
        sleep(poll if clock() - t0 > 10 else 0.5)  # quick commands end quickly; then every `poll` seconds


def _lines(log):
    try:
        with open(log, errors="replace") as f:
            return [ANSI_RE.sub("", l.rstrip("\n")) for l in f]
    except OSError:
        return []


def _cut(line):
    return line if len(line) <= LINE_MAX else line[:LINE_MAX] + " …"


def failure_lines(lines, grep=None):
    """(number, line) of the last FAIL_MAX distinct lines matching `grep` (default: the failure pattern), and how
    many earlier matches were left out."""
    pat = re.compile(grep) if grep else FAIL_RE
    seen, hits = set(), []
    for i, l in enumerate(lines, 1):
        s = l.strip()
        if not s or s in seen or not pat.search(l) or (not grep and ZERO_RE.search(l)):
            continue
        seen.add(s)
        hits.append((i, l))
    return hits[-FAIL_MAX:], max(0, len(hits) - FAIL_MAX)


def _mins(rec, end):
    start = datetime.datetime.fromisoformat(rec["started"])
    return max(0, round((end - start).total_seconds() / 60))


def report(rec, code, waited_s=0, tail=15, grep=None, now=None):
    """The text `company wait` prints for the job `rec` whose wait returned `code` (see wait())."""
    now = now or datetime.datetime.now()
    if code is None:
        return (f"STILL RUNNING · waited {round(waited_s / 60)} min · {_mins(rec, now)} min since start · "
                f"pid {rec['pid']} · {rec['cmd']}\nrun again: company wait {rec['log']}\n")
    try:
        end = datetime.datetime.fromtimestamp(os.path.getmtime(exit_path(rec)))
    except OSError:
        end = now
    lines = _lines(rec["log"])
    if code == NO_EXIT and read_exit(rec) is None:
        head = (f"exit unknown · {_mins(rec, end)} min · {rec['cmd']} — no process of it is left and it wrote no exit "
                f"code (killed, or the machine restarted): treat as FAILED")
    else:
        head = f"exit {code} · {_mins(rec, end)} min · {rec['cmd']}"
    out = [head, f"log: {rec['log']} ({len(lines)} lines)"]
    if code != 0:
        hits, more = failure_lines(lines, grep)
        if hits:
            out.append(f"failure lines ({len(hits)}{f', {more} earlier not shown' if more else ''}"
                       f"{'' if grep else '; --grep RE to choose others'}):")
            out += [f"  {n}: {_cut(l)}" for n, l in hits]
        else:
            out.append("failure lines: none matched")
    if tail:
        out.append(f"last {min(tail, len(lines))} lines:")
        out += [f"  {_cut(l)}" for l in lines[-tail:]]
    return "\n".join(out) + "\n"
