"""`company sync`: the product's data repo across machines (`state: v2`; work folder
2026-11-18-company-state, PLAN.md decision 11; SPEC §8, Settled 4 and 5). Lead-only code: it pushes.

One round, under products/<slug>/sync.lock (one sync at a time on this machine):
  1. an unfinished merge or unmerged paths → stop: state `conflict` with the files (the console's banner); the
     machine's own commits stay; sync resumes by itself once the user resolved and the tree is clean;
  2. a `sync.marker` when there is a remote (live runs changed, runs are live, or every 30 min); stage `work/`,
     `handoffs/`, `company-data.yml`, `.gitignore`; any staged file over 1 MiB is unstaged, excluded locally
     (.git/info/exclude) and recorded as `file.local`; then this machine's own event files, each under its writers'
     flock (never a torn line); commit when anything is staged;
  3. `git fetch origin`; when origin/<branch> is not in HEAD's history: `git merge --no-edit` (never a rebase: the
     working tree is live, agents write while sync runs; a merge only touches files the other machine changed, and
     events never conflict because each machine owns its folder). A conflict leaves the merge for the user; "would be
     overwritten" (a document changed right now) → state `retry`, nothing changed, next round tries again;
  4. `git push origin HEAD:refs/heads/<branch>` — NEVER forced (no --force, no --force-with-lease, no +refspec);
     rejected → back to 3, at most 3 rounds;
  5. ingest; `meta.sync` = {state: ok|offline|conflict|retry|error, at, ahead, behind, error, conflict, remote}.
No remote (company.yml `data_repo`) → steps 3–4 are skipped: single-machine mode. Stdlib + PyYAML + git.
"""
import os
import re
import subprocess
import sys
import threading
import time

import compat
import events
import state
import statedb

BIG = 1024 * 1024        # files over this size are not synced (Settled 3): file.local
ROUNDS = 3
EVERY_S = 60.0           # `company serve` syncs this often when a remote is set
MARKER_EVERY_S = 1800.0
GIT_TIMEOUT = 120
STAGED = ("work", "handoffs", "company-data.yml", ".gitignore")
# A remote is a URL git fetches over the network or a local path; never a `<transport>::` helper (ext:: runs a
# command), never something git would read as an option.
_REMOTE = re.compile(r"^(?:(?:https?|ssh|git|file)://[^\s]+|[A-Za-z0-9._-]+@[A-Za-z0-9._-]+:[^\s]+|/[^\s]*)$")
_WIN_PATH = re.compile(r"^[A-Za-z]:[\\/][^\s]*$")  # Windows only: an absolute local path (C:\x\data.git)


class SyncError(state.StateError):
    pass


def redact(url):
    """The remote as shown (API, meta, output): a password or token in the URL becomes ***."""
    if not url:
        return url
    def hide(m):
        user, sep, _ = m.group(2).partition(":")
        return m.group(1) + (user + ":***" if sep else (user if user == "git" else "***")) + "@"
    return re.sub(r"(://)([^/@]+)@", hide, url)


def check_remote(url):
    """The data_repo URL if it is one sync may use, else SyncError."""
    url = str(url or "").strip()
    if not url or url.startswith("-") or "::" in url or not (_REMOTE.match(url) or
                                                                 (compat.IS_WIN and _WIN_PATH.match(url))):
        raise SyncError("data_repo %r is not a git URL sync may use (https://, ssh://, git@host:path, file:// or "
                        "an absolute path)" % url)
    return url


IDENTITY_ENV = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE",
                "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE")


def _env():
    # never wait for a password prompt (the serve thread has no terminal); no pager, no editor. The data repo's commits
    # are always the machine's (`-c user.*` in committer()): identity variables in the caller's env would override it.
    env = {k: v for k, v in os.environ.items() if k not in IDENTITY_ENV}
    return dict(env, GIT_TERMINAL_PROMPT="0", GIT_EDITOR="true", GIT_PAGER="cat", LC_ALL="C", LANG="C")


def git(d, *args, check=False, timeout=GIT_TIMEOUT):
    try:
        r = subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, env=_env(), timeout=timeout)
    except subprocess.TimeoutExpired:
        r = subprocess.CompletedProcess(args, 124, "", "git %s timed out after %d s" % (args[0], timeout))
    if check and r.returncode != 0:
        raise SyncError("git %s: %s" % (" ".join(args[:2]), (r.stderr or r.stdout).strip()[:300]))
    return r


def _committer(p):
    import datarepo
    return datarepo.committer(p)


def lock_path(p):
    return os.path.join(state.products_dir(), p.slug, "sync.lock")


def _git_dir(d):
    r = git(d, "rev-parse", "--absolute-git-dir")
    return r.stdout.strip() if r.returncode == 0 else os.path.join(d, ".git")


def _unmerged(d):
    r = git(d, "diff", "--name-only", "--diff-filter=U", "-z")
    return sorted(f for f in r.stdout.split("\0") if f)


def _branch(d):
    r = git(d, "symbolic-ref", "--quiet", "--short", "HEAD")
    b = r.stdout.strip()
    if r.returncode != 0 or not b:
        raise SyncError("the data repo is not on a branch (detached HEAD); check out its branch (main)")
    return b


def ensure_origin(d, remote):
    """origin = `remote` (added when missing). A different origin is an error: sync never re-points it."""
    remote = check_remote(remote)
    r = git(d, "remote", "get-url", "origin")
    if r.returncode != 0:
        git(d, "remote", "add", "origin", remote, check=True)
    elif r.stdout.strip() != remote:
        raise SyncError("the data repo's origin is %s but company.yml data_repo is %s; fix one of them"
                        % (r.stdout.strip(), remote))


def _owner_item(rel):
    """The item a data-repo file belongs to (for file.local)."""
    parts = rel.split("/")
    if parts[0] == "work" and len(parts) > 2 and re.match(r"^\d{4}-\d{2}-\d{2}-[A-Za-z0-9._-]{1,150}$", parts[1]):
        return "f-" + parts[1]
    if parts[0] == "handoffs" and len(parts) == 2 and parts[1].endswith(".md"):
        import state_cmds
        return "h-" + state_cmds._slug(parts[1][:-3], 180)
    return "x-files"


def _keep_big_local(p, d):
    """Files over BIG are not synced (Settled 3): a newly added one is unstaged and excluded locally; a tracked one
    that grew keeps its last synced version in git (the change is unstaged). Each is recorded as file.local (once per
    size). Returns the paths."""
    r = git(d, "diff", "--cached", "--no-renames", "--name-status", "--diff-filter=AM", "-z")
    parts = [x for x in r.stdout.split("\0") if x]
    big = []
    for status, rel in zip(parts[0::2], parts[1::2]):
        try:
            size = os.path.getsize(os.path.join(d, rel))
        except OSError:
            continue
        if size > BIG:
            big.append((status, rel, size))
    if not big:
        return []
    added = [rel for st, rel, _ in big if st == "A"]
    grown = [rel for st, rel, _ in big if st != "A"]
    if added:
        git(d, "rm", "--cached", "-q", "--", *added, check=True)
        ex = os.path.join(_git_dir(d), "info", "exclude")
        os.makedirs(os.path.dirname(ex), exist_ok=True)
        try:
            with open(ex) as f:
                have = set(f.read().splitlines())
        except OSError:
            have = set()
        with open(ex, "a") as f:
            for rel in added:
                if re.search(r"[\x00-\x1f]", rel):
                    continue   # a name with a newline would add its own exclude line; such a file stays untracked
                line = "/" + re.sub(r"([\\*?\[\]!# ])", r"\\\1", rel)
                if line not in have:
                    f.write(line + "\n")
    if grown:
        git(d, "reset", "-q", "--", *grown, check=True)
    for _, rel, size in big:
        row = p.cx.execute("SELECT machine, size FROM local_files WHERE path = ?", (rel,)).fetchone()
        if row is None or row["machine"] != p.machine["id"] or row["size"] != size:
            p.write("file.local", _owner_item(rel), {"path": rel, "size": size}, actor="system")
    return [b[1] for b in big]


def _live_runs(p):
    import watcher
    return sorted(rid for rid, s in watcher.run_states(p).items()
                  if s["machine_name"] is None and s["state"] in ("running", "stalled"))


def _marker(p, d, now):
    """Write this machine's sync.marker when the live-run set changed, when runs are live, or every 30 min."""
    live = _live_runs(p)
    last = statedb.meta_get(p.cx, "sync_marker") or {}
    if last and live == last.get("live") and not live and now - last.get("at", 0) < MARKER_EVERY_S:
        return False
    head = git(d, "rev-parse", "--verify", "-q", "HEAD").stdout.strip()
    p.write("sync.marker", "m-" + p.machine["id"], {"name": p.machine["name"], "live_runs": live, "head": head},
            actor="system")
    statedb.meta_set(p.cx, "sync_marker", {"live": live, "at": now})
    return True


def _stage_and_commit(p, d):
    """Step 2 (after the marker). Returns {"committed": bool, "local": [big paths]}."""
    present = [x for x in STAGED if os.path.lexists(os.path.join(d, x))]
    if present:
        git(d, "add", "-A", "--", *present, check=True)
    local = _keep_big_local(p, d)
    mine = os.path.join(d, "events", p.machine["id"])
    try:
        names = sorted(n for n in os.listdir(mine) if n.endswith(".jsonl"))
    except OSError:
        names = []
    for n in names:
        path = os.path.join(mine, n)
        with events.locked(path):  # the writers' lock: the staged copy ends on a whole line
            git(d, "add", "--", os.path.relpath(path, d), check=True)
    if git(d, "diff", "--cached", "--quiet").returncode == 0:
        return {"committed": False, "local": local}
    git(d, *_committer(p), "commit", "-q", "--no-verify", "-m",
        "sync %s %s" % (p.machine["name"], events.now_ts()), check=True)
    return {"committed": True, "local": local}


def _counts(d, branch):
    r = git(d, "rev-list", "--left-right", "--count", "HEAD...refs/remotes/origin/" + branch)
    try:
        a, b = r.stdout.split()
        return int(a), int(b)
    except ValueError:
        return None, None


def _merge(p, d, branch):
    """Bring origin/<branch> in. Returns None when merged (or nothing to merge), else a result dict."""
    ref = "refs/remotes/origin/" + branch
    if git(d, "rev-parse", "--verify", "-q", ref).returncode != 0:
        return None  # an empty remote: nothing to bring in
    if git(d, "merge-base", "--is-ancestor", ref, "HEAD").returncode == 0:
        return None
    r = git(d, *_committer(p), "merge", "--no-edit", "--no-verify", "--allow-unrelated-histories", ref)
    if r.returncode == 0:
        return None
    files = _unmerged(d)
    if files:
        return {"state": "conflict", "conflict": files, "error": "merge conflict"}
    text = (r.stderr + r.stdout).strip()
    if "would be overwritten" in text:
        return {"state": "retry", "error": "a file the other machine changed is being edited here; next round "
                                           "tries again"}
    return {"state": "error", "error": "git merge: " + text[:300]}


def _push(d, branch):
    """True when pushed, False when rejected (the remote moved), else SyncError. Never forced."""
    r = git(d, "push", "-q", "--no-verify", "origin", "HEAD:refs/heads/" + branch)
    if r.returncode == 0:
        return True
    text = (r.stderr + r.stdout)
    if "rejected" in text or "fetch first" in text or "non-fast-forward" in text:
        return False
    raise SyncError("git push: " + text.strip()[:300])


def run(p, now=None):
    """One sync round for Product `p`. Returns the result dict (also stored as meta `sync`)."""
    now = time.time() if now is None else now
    d = p.data
    if not os.path.isdir(os.path.join(d, ".git")):
        raise SyncError("no data repo at %s (`company state init`)" % d)
    os.makedirs(os.path.dirname(lock_path(p)), exist_ok=True)
    fd = os.open(lock_path(p), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if not compat.lock(fd, blocking=False):
            return {"state": "busy", "error": "another sync is running on this machine"}
        try:
            res = _round(p, d, now)
        finally:
            compat.unlock(fd)
    finally:
        os.close(fd)  # closing the descriptor drops the lock (Windows: unlocked above first)
    res["at"] = events.now_ts()
    res["remote"] = redact(p.remote)
    try:
        statedb.meta_set(p.cx, "sync", res)
    except Exception as e:  # the result is still returned and printed
        print("[company sync] could not store the sync state: %s" % e, file=sys.stderr)
    return res


def _round(p, d, now):
    res = {"state": "ok", "ahead": None, "behind": None, "error": None, "conflict": [], "committed": False,
           "local": [], "pushed": False}
    try:
        if os.path.exists(os.path.join(_git_dir(d), "MERGE_HEAD")) or _unmerged(d):
            files = _unmerged(d)
            res.update(state="conflict", conflict=files,
                       error="an unfinished merge%s" % (": resolve the files" if files else ": commit it"))
            return res
        branch = _branch(d)
        if p.remote:
            ensure_origin(d, p.remote)
            _marker(p, d, now)
        st = _stage_and_commit(p, d)
        res.update(committed=st["committed"], local=st["local"])
        if not p.remote:
            p.ingest()
            return res
        for _ in range(ROUNDS):
            f = git(d, "fetch", "-q", "origin")
            if f.returncode != 0:
                res.update(state="offline", error=(f.stderr or f.stdout).strip()[:300] or "git fetch failed")
                break
            m = _merge(p, d, branch)
            if m:
                res.update(m)
                break
            ref = "refs/remotes/origin/" + branch
            has_ref = git(d, "rev-parse", "--verify", "-q", ref).returncode == 0
            if has_ref and git(d, "merge-base", "--is-ancestor", "HEAD", ref).returncode == 0:
                break  # nothing of ours to push
            if _push(d, branch):
                res["pushed"] = True
                break
        else:
            res.update(state="retry", error="the remote kept moving (%d rounds); next round tries again" % ROUNDS)
        if res["state"] in ("ok", "retry", "conflict", "offline"):
            res["ahead"], res["behind"] = _counts(d, branch)
    except SyncError as e:
        res.update(state="error", error=str(e))
    p.ingest()
    return res


def report(res, data):
    """The lines `company sync` prints."""
    st = res["state"]
    if st == "ok":
        if not res.get("remote"):
            head = "sync: ok (no remote: this machine only%s)" % ("; committed" if res.get("committed") else "")
        else:
            head = "sync: ok (%s; ahead %s, behind %s%s)" % (res["remote"], res.get("ahead"), res.get("behind"),
                                                            "; pushed" if res.get("pushed") else "")
        out = [head]
    elif st == "conflict":
        out = ["sync: conflict — sync waits until it is resolved in %s (your commits are kept):" % data]
        out += ["  %s" % f for f in res.get("conflict") or []]
        if res.get("conflict"):
            out += ["keep mine:   git -C %s checkout --ours -- <file> && git -C %s add <file> && "
                    "git -C %s commit --no-edit" % (data, data, data),
                    "keep theirs: git -C %s checkout --theirs -- <file> && git -C %s add <file> && "
                    "git -C %s commit --no-edit" % (data, data, data)]
        else:
            out += ["finish it: git -C %s commit --no-edit" % data]
    else:
        out = ["sync: %s (%s)" % (st, res.get("error") or "")]
    for f in res.get("local") or []:
        out.append("kept on this machine (over 1 MiB, not synced): %s" % f)
    return "\n".join(out)


def cli(root, cfg):
    """`company sync`. Exit 0 for ok, busy and retry; 1 otherwise."""
    p = state.for_root(root, cfg)
    try:
        if not p.on:
            print("company sync: this product still keeps its state in files (`state: v2` is not set); "
                  "`company state switch` turns it on")
            return 1
        try:
            res = run(p)
        except SyncError as e:
            print("sync: error (%s)" % e)
            return 1
        print(report(res, p.data))
        return 0 if res["state"] in ("ok", "busy", "retry") else 1
    finally:
        p.close()


class Syncer:
    """`company serve`'s sync thread for a v2 product with a remote: run() every EVERY_S (first after 5 s)."""

    def __init__(self, root, cfg, every_s=EVERY_S, first_s=5.0):
        self.root, self.cfg, self.every_s, self.first_s = root, cfg, every_s, first_s
        self._stop = threading.Event()
        self._thread = None

    def _loop(self):
        p = state.for_root(self.root, self.cfg)
        try:
            wait = self.first_s
            while not self._stop.wait(wait):
                wait = self.every_s
                try:
                    if p.has_data():
                        run(p)
                except Exception as e:
                    print("[company serve] sync: %s" % e, file=sys.stderr, flush=True)
        finally:
            p.close()

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="company-sync", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout=GIT_TIMEOUT + 5):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
