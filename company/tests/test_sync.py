"""`company sync` (lib/sync.py): the data repo across machines, never forced. SPEC Acceptance 3: two machines (two
state dirs), one bare remote, events written concurrently on both while both sync → identical DBs, no conflict, no
lost or duplicated event. Also: single-machine mode, a work-document conflict kept for the user, "would be
overwritten" retried, big files kept local, bad remotes refused, the clone on a second machine, the serve thread."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.realpath(os.path.join(HERE, "..", "lib"))
BIN = os.path.realpath(os.path.join(HERE, "..", "bin", "company"))
sys.path.insert(0, LIB)

import compat  # noqa: E402
import progress_serve  # noqa: E402
import sync  # noqa: E402

NAME = "SyncDemo"
N = 200


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True)


# Runs inside one simulated machine (its own COMPANY_STATE_DIR): `write` adds N ideas; `sync` syncs in a loop until
# the stop file exists; `dump` prints the DB's folded tables and event ids as JSON.
DRIVER = textwrap.dedent("""
    import json, os, sys, time
    sys.path.insert(0, {lib!r})
    import state, state_cmds, statedb, sync
    cfg = json.loads(sys.argv[2])
    p = state.Product(cfg["product"], cfg)
    what = sys.argv[1]
    if what == "write":
        for i in range(int(sys.argv[3])):
            state_cmds.add_idea(p, "%s idea %d" % (p.machine["name"], i), "ceo")
            time.sleep(float(sys.argv[4]) if len(sys.argv) > 4 else 0)
    elif what == "sync":
        rounds, states = 0, []
        while not os.path.exists(sys.argv[3]):
            states.append(sync.run(p)["state"])
            rounds += 1
            time.sleep(0.05)
        print(json.dumps({{"rounds": rounds, "states": sorted(set(states))}}))
    elif what == "dump":
        p.ingest()
        print(json.dumps(statedb.dump(p.cx), sort_keys=True))
""")


class Machine:
    """A simulated machine: its own state dir (machine id), data repo path and product checkout."""

    def __init__(self, test, name, remote):
        self.t = test
        self.name = name
        self.state = test.tmp("company-sync-state-%s-" % name)
        self.data = os.path.join(test.tmp("company-sync-data-%s-" % name), "data")
        os.makedirs(os.path.join(self.state, "products"))
        with open(os.path.join(self.state, "machine.yml"), "w") as f:
            f.write("id: %s\nname: %s\n" % (("a" if name == "alpha" else "b") * 12, name))
        with open(os.path.join(self.state, "products", "syncdemo.yml"), "w") as f:
            f.write("data: %s\n" % self.data)
        self.cfg = {"product": NAME, "state": "v2", "roles": {"builder": {}}}
        if remote:
            self.cfg["data_repo"] = remote
        self.root = test.tmp("company-sync-root-%s-" % name)
        git(self.root, "init", "-q", "-b", "main")
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nstate: v2\nlead_family: claude\nproviders: [claude]\nroles: {builder: {}}\n%s"
                    % (NAME, "data_repo: %s\n" % remote if remote else ""))
        self.env = dict(os.environ, COMPANY_STATE_DIR=self.state, COMPANY_PROGRESS="0")

    def py(self, *args, wait=True):
        cmd = [sys.executable, self.t.driver] + [str(a) for a in args[:1]] + [json.dumps(self.cfg)] + \
              [str(a) for a in args[1:]]
        if not wait:
            return subprocess.Popen(cmd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        r = subprocess.run(cmd, env=self.env, capture_output=True, text=True, timeout=300)
        self.t.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def company(self, *args):
        return subprocess.run([sys.executable, BIN, *args], cwd=self.root, env=self.env, capture_output=True,
                              text=True, timeout=300)

    def dump(self):
        return json.loads(self.py("dump"))


class Base(unittest.TestCase):
    def setUp(self):
        self.dirs = []
        self.driver = os.path.join(self.tmp("company-sync-drv-"), "driver.py")
        with open(self.driver, "w") as f:
            f.write(DRIVER.format(lib=LIB))

    def tearDown(self):
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def tmp(self, prefix):
        d = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.dirs.append(d)
        return d

    def bare(self):
        b = os.path.join(self.tmp("company-sync-remote-"), "data.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", b], check=True)
        return b

    def two(self):
        remote = self.bare()
        a, b = Machine(self, "alpha", remote), Machine(self, "beta", remote)
        for m in (a, b):
            r = m.company("state", "init")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = m.company("sync")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return remote, a, b


class TwoMachinesTest(Base):
    """SPEC Acceptance 3."""

    def test_concurrent_writes_and_syncs_converge(self):
        remote, a, b = self.two()
        stop = os.path.join(self.tmp("company-sync-stop-"), "stop")
        writers = [m.py("write", N, 0.02, wait=False) for m in (a, b)]
        syncers = [m.py("sync", stop, wait=False) for m in (a, b)]
        for w in writers:
            out, err = w.communicate(timeout=300)
            self.assertEqual(w.returncode, 0, err)
        open(stop, "w").close()
        loops = []
        for s in syncers:
            out, err = s.communicate(timeout=300)
            self.assertEqual(s.returncode, 0, err)
            loops.append(json.loads(out))
        for loop in loops:  # they really ran while the writers wrote, and never hit a conflict or an error
            self.assertGreater(loop["rounds"], 1)
            self.assertFalse(set(loop["states"]) & {"conflict", "error", "offline"}, loop)
        for m in (a, b, a, b):
            r = m.company("sync")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(r.stdout.startswith("sync: ok"), r.stdout)
        da, db = a.dump(), b.dump()
        self.assertEqual(da, db)
        ideas = [r for r in da["items"] if r[1] == "idea"]
        self.assertEqual(len(ideas), 2 * N)
        self.assertEqual(len(da["event_ids"]), len(set(da["event_ids"])))
        lines = 0
        for m in (a, b):  # every event line on disk, on both machines, once in the DB
            for root, _, files in os.walk(os.path.join(m.data, "events")):
                for f in files:
                    with open(os.path.join(root, f)) as fh:
                        ids = [json.loads(x)["id"] for x in fh if x.strip()]
                    self.assertEqual(len(ids), len(set(ids)))
                    lines += len(ids) if m is a else 0
        self.assertEqual(lines, len(da["event_ids"]))
        types = {}
        for m in (a, b):
            r = m.company("state", "doctor")
            self.assertEqual(r.returncode, 0, r.stdout)
        for m in (a, b):
            for line in subprocess.run(["git", "-C", m.data, "log", "--format=%s"], capture_output=True,
                                       text=True).stdout.splitlines():
                types[line.split(" ")[0]] = 1
            self.assertEqual(git(m.data, "status", "--porcelain").stdout, "")
        self.assertLessEqual(set(types), {"sync", "Merge", "company"})
        heads = {git(m.data, "rev-parse", "HEAD").stdout for m in (a, b)}
        heads.add(subprocess.run(["git", "-C", remote, "rev-parse", "main"], capture_output=True, text=True).stdout)
        self.assertEqual(len(heads), 1)
        print("\nAC3: %d events on both machines, identical DBs, sync rounds during writes: %s"
              % (len(da["event_ids"]), [x["rounds"] for x in loops]), file=sys.stderr)


class ConflictTest(Base):
    def test_work_doc_conflict_is_kept_for_the_user(self):
        remote, a, b = self.two()
        for m, text in ((a, "alpha's line\n"), (b, "beta's line\n")):
            os.makedirs(os.path.join(m.data, "work", "2026-11-18-x"), exist_ok=True)
            with open(os.path.join(m.data, "work", "2026-11-18-x", "SPEC.md"), "w") as f:
                f.write(text)
        self.assertEqual(a.company("sync").returncode, 0)
        r = b.company("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("sync: conflict", r.stdout)
        self.assertIn("  work/2026-11-18-x/SPEC.md", r.stdout)
        self.assertIn("checkout --ours", r.stdout)
        log = git(b.data, "log", "--format=%s", "-1", "HEAD").stdout
        self.assertTrue(log.startswith("sync beta"), log)  # beta's commit is kept
        r = b.company("sync")  # still unresolved: stops at once, changes nothing
        self.assertEqual(r.returncode, 1)
        self.assertIn("sync: conflict", r.stdout)
        git(b.data, "checkout", "--theirs", "--", "work/2026-11-18-x/SPEC.md")
        git(b.data, "add", "work/2026-11-18-x/SPEC.md")
        git(b.data, "commit", "-q", "--no-edit")
        r = b.company("sync")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("sync: ok"), r.stdout)
        self.assertEqual(a.company("sync").returncode, 0)
        with open(os.path.join(a.data, "work", "2026-11-18-x", "SPEC.md")) as f:
            self.assertEqual(f.read(), "alpha's line\n")

    def test_would_be_overwritten_is_retried(self):
        remote, a, b = self.two()
        doc = os.path.join("work", "2026-11-18-y", "PLAN.md")
        os.makedirs(os.path.join(a.data, "work", "2026-11-18-y"))
        with open(os.path.join(a.data, doc), "w") as f:
            f.write("v1\n")
        self.assertEqual(a.company("sync").returncode, 0)
        self.assertEqual(b.company("sync").returncode, 0)
        with open(os.path.join(a.data, doc), "w") as f:
            f.write("v2 from alpha\n")
        self.assertEqual(a.company("sync").returncode, 0)
        # beta edits the same file "right now": after its staging step, before its merge
        sys.path.insert(0, LIB)
        os.environ["COMPANY_STATE_DIR"], saved = b.state, os.environ["COMPANY_STATE_DIR"]
        try:
            import state
            p = state.Product(NAME, b.cfg)
            self.assertEqual(sync.git(b.data, "fetch", "-q", "origin").returncode, 0)
            with open(os.path.join(b.data, doc), "w") as f:
                f.write("beta typing\n")
            res = sync._merge(p, b.data, "main")
            p.close()
        finally:
            os.environ["COMPANY_STATE_DIR"] = saved
        self.assertEqual(res["state"], "retry", res)
        with open(os.path.join(b.data, doc)) as f:
            self.assertEqual(f.read(), "beta typing\n")  # nothing overwritten
        self.assertFalse(os.path.exists(os.path.join(b.data, ".git", "MERGE_HEAD")))


class SingleMachineTest(Base):
    def test_no_remote_commits_locally(self):
        m = Machine(self, "alpha", None)
        self.assertEqual(m.company("state", "init").returncode, 0)
        m.py("write", 3)
        r = m.company("sync")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "sync: ok (no remote: this machine only; committed)"))
        self.assertEqual(git(m.data, "status", "--porcelain").stdout, "")
        self.assertEqual(git(m.data, "remote").stdout, "")
        r = m.company("sync")
        self.assertEqual(r.stdout.strip(), "sync: ok (no remote: this machine only)")

    def test_big_files_stay_local(self):
        m = Machine(self, "alpha", None)
        self.assertEqual(m.company("state", "init").returncode, 0)
        d = os.path.join(m.data, "work", "2026-11-18-z")
        os.makedirs(d)
        with open(os.path.join(d, "notes.txt"), "w") as f:
            f.write("small\n")
        with open(os.path.join(d, "dump.txt"), "w") as f:
            f.write("x" * (sync.BIG + 1))
        r = m.company("sync")
        self.assertIn("kept on this machine (over 1 MiB, not synced): work/2026-11-18-z/dump.txt", r.stdout)
        tracked = git(m.data, "ls-files").stdout.split()
        self.assertIn("work/2026-11-18-z/notes.txt", tracked)
        self.assertNotIn("work/2026-11-18-z/dump.txt", tracked)
        self.assertEqual(git(m.data, "status", "--porcelain").stdout, "")  # excluded locally
        dump = m.dump()
        self.assertEqual([r[0] for r in dump["local_files"]], ["work/2026-11-18-z/dump.txt"])
        r = m.company("sync")  # recorded once
        self.assertEqual(len(m.dump()["local_files"]), 1)
        self.assertNotIn("kept on this machine", r.stdout)

    @unittest.skipIf(compat.IS_WIN, "Windows forbids a newline in a file name")
    def test_big_file_with_a_newline_in_its_name_adds_no_exclude_line(self):
        m = Machine(self, "alpha", None)
        self.assertEqual(m.company("state", "init").returncode, 0)
        d = os.path.join(m.data, "work", "2026-11-18-z")
        os.makedirs(d)
        with open(os.path.join(d, "big\n!keep.md"), "w") as f:
            f.write("x" * (sync.BIG + 1))
        m.company("sync")
        self.assertNotIn("work/2026-11-18-z/big\n!keep.md", git(m.data, "ls-files", "-z").stdout.split("\0"))
        with open(os.path.join(m.data, ".git", "info", "exclude")) as f:
            self.assertNotIn("!keep.md", f.read())

    def test_legacy_refuses(self):
        m = Machine(self, "alpha", None)
        with open(os.path.join(m.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {builder: {}}\n" % NAME)
        r = m.company("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("`state: v2` is not set", r.stdout)


class SafetyTest(Base):
    def test_bad_remotes_are_refused(self):
        for bad in ("ext::sh -c touch% /tmp/pwned", "-uhelp", "--upload-pack=touch /tmp/x", "fd::3", "relative/path",
                    "", "https://x y"):
            with self.assertRaises(sync.SyncError, msg=bad):
                sync.check_remote(bad)
        for good in ("git@github.com:acme/company-data.git", "https://github.com/o/r.git",
                     "ssh://git@host/r.git", "file:///tmp/r.git", "/tmp/r.git"):
            self.assertEqual(sync.check_remote(good), good)
        m = Machine(self, "alpha", "ext::sh -c touch% /tmp/company-pwned")
        r = m.company("state", "init")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not a git URL sync may use", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.exists("/tmp/company-pwned"))

    def test_remote_credentials_never_shown(self):
        self.assertEqual(sync.redact("https://oauth2:ghp_x@github.com/o/r.git"), "https://oauth2:***@github.com/o/r.git")
        self.assertEqual(sync.redact("https://ghp_x@github.com/o/r"), "https://***@github.com/o/r")
        for same in ("git@github.com:o/r.git", "ssh://git@host/r.git", "/tmp/r.git", "", None):
            self.assertEqual(sync.redact(same), same)

    def test_push_runs_no_hooks_and_secrets_are_ignored(self):
        with open(os.path.join(LIB, "sync.py")) as f:
            self.assertIn('"push", "-q", "--no-verify"', f.read())
        import datarepo
        for pat in (".env", "*.pem", "*.key"):
            self.assertIn("\n%s\n" % pat, datarepo.GITIGNORE)

    def test_never_forces(self):
        with open(os.path.join(LIB, "sync.py")) as f:
            code = f.read().split('"""', 2)[2]  # the code, not the docstring that names what is never done
        code = "\n".join(l.split("#")[0] for l in code.splitlines())
        calls = re.findall(r'git\(d, [^\n]*', code)
        pushes = [c for c in calls if '"push"' in c]
        self.assertEqual(len(pushes), 1, pushes)
        self.assertNotRegex(code, r'"--force|"-f"|force-with-lease|"\+|\+refs/')

    def test_other_origin_is_not_repointed(self):
        remote, a, b = self.two()
        other = self.bare()
        a.cfg["data_repo"] = other
        with open(os.path.join(a.root, "company", "company.yml"), "a") as f:
            f.write("data_repo: %s\n" % other)
        r = a.company("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("origin is %s but company.yml data_repo is %s" % (remote, other), r.stdout)
        self.assertEqual(git(a.data, "remote", "get-url", "origin").stdout.strip(), remote)

    def test_offline(self):
        remote, a, b = self.two()
        def writable(fn, path, _exc):  # git's objects are read-only: Windows refuses to delete them as they are
            os.chmod(path, stat.S_IWRITE)
            fn(path)
        shutil.rmtree(remote, onerror=writable)
        r = a.company("sync")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.startswith("sync: offline ("), r.stdout)


class CloneTest(Base):
    def test_second_machine_clones_and_sees_the_first(self):
        remote, a, b = self.two()
        a.py("write", 2)
        self.assertEqual(a.company("sync").returncode, 0)
        c = Machine(self, "gamma", remote)
        with open(os.path.join(c.state, "machine.yml"), "w") as f:
            f.write("id: %s\nname: gamma\n" % ("c" * 12))
        r = c.company("state", "init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git(c.data, "remote", "get-url", "origin").stdout.strip(), remote)
        self.assertEqual(len([x for x in c.dump()["items"] if x[1] == "idea"]), 2)
        self.assertEqual(c.company("sync").returncode, 0)


class ServeTest(Base):
    def test_syncer_only_with_v2_and_a_remote(self):
        self.assertIsNone(progress_serve.start_syncer("/x", {"product": "X", "data_repo": "/r"}))
        self.assertIsNone(progress_serve.start_syncer("/x", {"product": "X", "state": "v2"}))
        remote, a, b = self.two()
        a.py("write", 1)
        before = subprocess.run(["git", "-C", remote, "rev-parse", "main"], capture_output=True, text=True).stdout
        os.environ["COMPANY_STATE_DIR"], saved = a.state, os.environ["COMPANY_STATE_DIR"]
        try:
            s = sync.Syncer(a.root, a.cfg, every_s=0.2, first_s=0.05).start()
            deadline = time.time() + 30
            pushed = False
            while time.time() < deadline and not pushed:
                time.sleep(0.2)
                pushed = subprocess.run(["git", "-C", remote, "rev-parse", "main"], capture_output=True,
                                        text=True).stdout != before
            s.stop()
        finally:
            os.environ["COMPANY_STATE_DIR"] = saved
        self.assertTrue(pushed)
        self.assertFalse(s._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
