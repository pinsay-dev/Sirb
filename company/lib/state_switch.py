"""`company state switch` and `company state adopt <branch>` (work folder 2026-11-18-company-state, PLAN.md
decision 12; SPEC "Settled" 1). The switch is the CEO's one deliberate step that turns a product's recorded state on.

switch (main checkout only; refuses unless the checks pass; without --yes it only prints what it would do):
  checks: not already v2 · tracked files clean · no open worktree whose branch or tree changes company/work or
  company/handoffs (listed; `--force-open` goes on, and `company state adopt <branch>` brings each in afterwards) ·
  no legacy `company run` still running (same flag);
  1. import (state_import.run: copies the work folders and hand-offs into the data repo, writes the events);
  2. `git rm -r -q --cached company/work company/handoffs company/STATUS.md`; the old folders move to
     $COMPANY_STATE_DIR/products/<slug>/before-v2-<stamp>/ (nothing is deleted); the old board is kept in the data
     repo as STATUS-before-v2.md;
  3. `state: v2` in company/company.yml; `company refresh` (the v2 .gitignore lines, the symlinks, agent files);
     company/STATUS.md becomes a link to <data>/views/STATUS.md (git-ignored);
  4. one commit in the product repo, `company: switch state to v2 (data repo <path>)`, by the user's own git identity;
     never pushed;
  5. `company sync` once (commits the data repo; pushes when `data_repo` is set).
adopt (v2 only): copies a branch's changes under company/work and company/handoffs (since its merge base with the
main branch) into the data repo, then commits on that branch the restore of those paths to the merge base, so it
merges into the switched main without conflicts. A file the data repo changed since is never overwritten: it is
listed and stays on the branch. Stdlib + PyYAML.
"""
import datetime
import os
import re
import shutil
import subprocess
import sys

import compat
import env as _env
import datarepo
import progress
import runs as runlog
import state
import state_import

PATHS = ("company/work", "company/handoffs")
MSG = "company: switch state to v2 (data repo %s)"
ADOPT_MSG = "company: work-folder changes moved to the data repo (company state adopt)"


def git(cwd, *args, check=True, binary=False):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=not binary)
    if check and r.returncode != 0:
        err = r.stderr.decode(errors="replace") if binary else r.stderr
        raise state.StateError("git %s failed: %s" % (" ".join(args[:3]), err.strip()[:300]))
    return r


def main_branch(main):
    return git(main, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def _changed_paths(cwd, base, tip):
    out = git(cwd, "diff", "--name-only", "--no-renames", base, tip, "--", *PATHS, check=False).stdout
    return [x for x in out.splitlines() if x]


def open_branches(main):
    """Worktrees whose branch (since its merge base with main) or whose working tree changes company/work or
    company/handoffs: [(path, branch, n files)]."""
    head = main_branch(main)
    out = []
    for wt in progress._worktrees(main):
        n = set()
        if wt["branch"] and wt["head"]:
            mb = git(main, "merge-base", head, wt["head"], check=False).stdout.strip()
            if mb:
                n |= set(_changed_paths(main, mb, wt["head"]))
        st = git(wt["path"], "status", "--porcelain", "--", *PATHS, check=False).stdout
        n |= set(line[3:] for line in st.splitlines() if line.strip())
        if n:
            out.append((wt["path"], wt["branch"] or "(detached)", len(n)))
    return out


def running_runs(main):
    """Legacy `company run`s still running (RUNS.md rows with no end whose process lives)."""
    rows = runlog.open_rows(runlog.run_paths(main))
    if rows:
        runlog.judge(rows, main, runlog.processes())
    return [r for r in rows if r.get("state") == "running"]


def _set_v2(yml):
    with open(yml) as f:
        s = f.read()
    if re.search(r"^state:.*$", s, re.M):
        s = re.sub(r"^state:.*$", "state: v2", s, count=1, flags=re.M)
    else:
        s = s.rstrip("\n") + "\n# company: the state is recorded as events in the data repo (`company state switch`)\n" \
                              "state: v2\n"
    with open(yml, "w") as f:
        f.write(s)


def _untracked(root):
    return set(git(root, "ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0")) - {""}


def checks(root, cfg, force_open=False):
    """The reasons the switch must not run now (empty: it may)."""
    main = progress._main_checkout(os.path.abspath(root))
    out = []
    if state.enabled(cfg):
        return ["this product is already on `state: v2`"]
    if os.path.realpath(root) != os.path.realpath(main):
        out.append("run the switch in the main checkout (%s), not in a worktree" % main)
    dirty = git(main, "status", "--porcelain", "--untracked-files=no").stdout.strip()
    if dirty:
        out.append("the main checkout has uncommitted changes to tracked files; commit or stash them first:\n  "
                   + "\n  ".join(dirty.splitlines()[:10]))
    if not git(main, "ls-files", "--", *PATHS).stdout.strip():
        out.append("company/work is not tracked in git here: nothing to switch")
    if not force_open:
        for path, branch, n in open_branches(main):
            out.append("worktree %s (%s) changes %d work-folder file(s): merge or remove it, or switch with "
                       "--force-open and run `company state adopt %s` afterwards" % (path, branch, n, branch))
        for r in running_runs(main):
            out.append("a `company run %s` is still running (%s, started %s); wait for it, or use --force-open"
                       % (r["role"], r["work"], r["when"].strftime("%Y-%m-%d %H:%M")))
    return out


def switch(root, cfg, company_bin, yes=False, force_open=False, data=None, out=print):
    """Returns the exit code."""
    main = progress._main_checkout(os.path.abspath(root))
    if data:
        state.set_data_dir(state.for_root(main, cfg).product, data)
    p = state.for_root(main, cfg)
    try:
        problems = checks(root, cfg, force_open)
        if problems:
            out("company state switch: not now:\n- " + "\n- ".join(problems))
            return 1
        out("The switch of %s to recorded state (v2):" % p.product)
        out("  1. import company/work, company/handoffs, the board and the run logs into %s" % p.data)
        out("  2. untrack company/work, company/handoffs and company/STATUS.md; their folders move to %s"
            % os.path.join(state.products_dir(), p.slug, "before-v2-<time>"))
        out("  3. `state: v2` in company/company.yml, `company refresh` (links, .gitignore), STATUS.md → the view")
        out("  4. one commit in %s (never pushed), then `company sync`" % main)
        if not yes:
            out("Nothing changed. Run `company state switch --yes` to do it.")
            return 0
    finally:
        p.close()

    res = state_import.run(main, cfg)
    out(state_import.report(res))
    before = _untracked(main)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    keep = os.path.join(state.products_dir(), p.slug, "before-v2-" + stamp)
    os.makedirs(keep, exist_ok=True)
    board = os.path.join(main, "company", "STATUS.md")
    if os.path.isfile(board) and not os.path.islink(board):
        shutil.copy2(board, os.path.join(p.data, "STATUS-before-v2.md"))
        git(p.data, "add", "STATUS-before-v2.md")
        git(p.data, *datarepo.committer(p), "commit", "-q", "-m", "company data: the board before v2", "--",
            "STATUS-before-v2.md")
    # only what git tracks: a product with no tracked company/handoffs (or board) is untracked the same (QA-BUG-01)
    untrack = [x for x in PATHS + ("company/STATUS.md",) if git(main, "ls-files", "--", x).stdout.strip()]
    git(main, "rm", "-r", "-q", "--cached", "--", *untrack)
    for name in ("work", "handoffs", "STATUS.md"):
        src = os.path.join(main, "company", name)
        if os.path.lexists(src):
            shutil.move(src, os.path.join(keep, name))
    out("the old folders are kept in %s" % keep)
    _set_v2(os.path.join(main, "company", "company.yml"))
    env = _env.mirror(dict(os.environ))
    _env.set_both(env, "PROGRESS", "0")
    _env.set_both(env, "PROGRESS_OPEN", "0")
    r = subprocess.run(compat.python_cmd() + [company_bin, "refresh"], cwd=main, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        out("company refresh failed (the switch is not committed; fix it and run `company refresh`, then commit):\n"
            + (r.stderr or r.stdout).strip()[-1500:])
        return 1
    import yaml
    with open(os.path.join(main, "company", "company.yml")) as f:
        cfg2 = yaml.safe_load(f) or {}
    p2 = state.for_root(main, cfg2)
    try:
        problems = datarepo.ensure_links(main, p2)
        if problems:
            out("links not made:\n- " + "\n- ".join(problems))
            return 1
        datarepo.link_board(main, p2, out=out)
        git(main, "add", "-u")
        new = sorted(_untracked(main) - before)
        if new:
            out("new files in the switch commit:\n- " + "\n- ".join(new))
            git(main, "add", "--", *new)
        git(main, "commit", "-q", "-m", MSG % p2.data)
        sha = git(main, "rev-parse", "--short", "HEAD").stdout.strip()
        out("switched: commit %s in %s (not pushed)" % (sha, main))
        import sync
        res = sync.run(p2)
        out("sync: %s%s" % (res.get("state"), (" — " + res["error"]) if res.get("error") else ""))
        return 0
    finally:
        p2.close()


def _unsafe_dst(data, path):
    """True when a branch's path would write outside the data repo: `..`, an absolute or empty part, a control
    character, or a link anywhere on the way (git trees can be hand-made; the data repo's own folders are links-free)."""
    rel = path[len("company/"):]
    parts = rel.split("/")
    if any(x in ("", ".", "..") for x in parts) or re.search(r"[\x00-\x1f\\]", rel):
        return True
    cur = data
    for part in parts:
        cur = os.path.join(cur, part)
        if compat.is_dir_link(cur):
            return True
        if not os.path.exists(cur):
            break
    real = os.path.realpath(data)
    return not os.path.realpath(os.path.join(data, rel)).startswith(real + os.sep)


def adopt(root, cfg, branch, out=print):
    """Returns the exit code."""
    main = progress._main_checkout(os.path.abspath(root))
    p = state.for_root(main, cfg)
    try:
        if not p.on:
            out("company state adopt: this product is not on `state: v2` yet (`company state switch` first)")
            return 1
        if git(main, "rev-parse", "--verify", "-q", "refs/heads/" + branch, check=False).returncode != 0:
            out("company state adopt: no branch %r" % branch)
            return 1
        head = main_branch(main)
        mb = git(main, "merge-base", head, branch).stdout.strip()
        paths = _changed_paths(main, mb, branch)
        if not paths:
            out("%s has no work-folder changes: nothing to adopt" % branch)
            return 0
        wt = next((w["path"] for w in progress._worktrees(main) if w["branch"] == branch), None)
        if wt and git(wt, "status", "--porcelain", "--", *PATHS).stdout.strip():
            out("company state adopt: %s has uncommitted work-folder changes; commit them on %s first" % (wt, branch))
            return 1

        def blob(rev, path):
            r = git(main, "cat-file", "-e", "%s:%s" % (rev, path), check=False)
            return git(main, "show", "%s:%s" % (rev, path), binary=True).stdout if r.returncode == 0 else None

        bad = [path for path in paths if _unsafe_dst(p.data, path)]
        if bad:
            out("company state adopt: refusing paths that leave the data repo or go through a link:\n- "
                + "\n- ".join(bad))
            return 1
        moved, kept = [], []
        for path in paths:
            dst = os.path.join(p.data, path[len("company/"):])
            theirs, base = blob(branch, path), blob(mb, path)
            mine = None
            if os.path.isfile(dst):
                with open(dst, "rb") as f:
                    mine = f.read()
            if mine is not None and mine not in (base, theirs):
                kept.append(path)          # changed in the data repo since: never overwritten
                continue
            if theirs is None:
                if mine is not None:
                    os.remove(dst)
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(theirs)
            moved.append(path)
        if moved:
            tmp = None
            cwd = wt
            if not cwd:
                tmp = os.path.join(state.products_dir(), p.slug, "adopt-tmp")
                if os.path.exists(tmp):
                    git(main, "worktree", "remove", "--force", tmp, check=False)
                    shutil.rmtree(tmp, True)
                git(main, "worktree", "add", "-q", tmp, branch)
                cwd = tmp
            try:
                at_base = [x for x in moved if blob(mb, x) is not None]
                gone = [x for x in moved if blob(mb, x) is None]
                if at_base:
                    git(cwd, "checkout", "-q", mb, "--", *at_base)
                if gone:
                    git(cwd, "rm", "-q", "--", *gone)
                git(cwd, "commit", "-q", "-m", ADOPT_MSG, "--", *moved)
                sha = git(cwd, "rev-parse", "--short", "HEAD").stdout.strip()
            finally:
                if tmp:
                    git(main, "worktree", "remove", "--force", tmp, check=False)
            out("adopted %d file(s) from %s into %s; commit %s on %s restores them to the merge base"
                % (len(moved), branch, p.data, sha, branch))
        if kept:
            out("changed in the data repo since, left on the branch (merge them by hand):\n  " + "\n  ".join(kept))
            return 1
        return 0
    finally:
        p.close()
