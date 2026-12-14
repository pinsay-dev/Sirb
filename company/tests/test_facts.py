"""lib/facts.py: an open feature's stage follows the facts (REQUEST done, QA PASS, finish run done, branch merged,
every task done); forward only; the watcher applies once; the cleanup table and loading a proposal."""
import hermetic  # noqa: F401  (first: isolates machine state)
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import facts  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402
import statedb  # noqa: E402
import watcher  # noqa: E402

W = "2026-01-02-demo"
F = "f-" + W


def git(cwd, *a):
    subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                            GIT_COMMITTER_EMAIL="t@t"))


class FactsTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="facts-root-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="facts-data-"))
        self.name = "Facts " + os.path.basename(self.root)[-8:]
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "base")
        self.cfg = {"product": self.name, "roles": {"lead": {}}, "state": "v2"}
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        self.p = state.Product(self.name, self.cfg)
        self.p.root = self.root
        self.wdir = os.path.join(self.data, "work", W)
        os.makedirs(self.wdir)
        self.feature(F, "in_progress")

    def tearDown(self):
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def feature(self, iid, status, title="demo"):
        self.p.write("item.created", iid, {"kind": "feature", "title": title, "status": status}, actor="lead")

    def put(self, name, text):
        with open(os.path.join(self.wdir, name), "w") as f:
            f.write(text)

    def status(self, iid=F):
        return state_cmds.get(self.p, iid)["status"]

    def last_note(self, iid=F):
        r = self.p.cx.execute("SELECT data FROM events WHERE item = ? AND type = 'item.status' ORDER BY seq DESC LIMIT 1",
                              (iid,)).fetchone()
        return r["data"] if r else ""

    def test_request_done(self):
        self.put("REQUEST.md", "# Request\n\nStatus: done (closed by the CEO)\n")
        self.assertEqual(facts.apply(self.p, self.root), [(F, "done", "REQUEST.md says Status: done")])
        self.assertEqual(self.status(), "done")
        self.assertIn("fact: REQUEST.md", self.last_note())
        self.assertIn('"auto": true', self.last_note())

    def test_qa_pass(self):
        self.put("QA.md", "# QA\n\nVerdict: PASS\n")
        facts.apply(self.p, self.root)
        self.assertEqual(self.status(), "done")

    def test_runlog_done_wrapped(self):
        self.put("PLAN.md", "# P\n\n## Run log\n- 2026-01-01 plan run: done · next: phase 1 run · status: ok\n"
                            "- 2026-01-02 finish run: done, merged\n  at abc · status: done\n")
        facts.apply(self.p, self.root)
        self.assertEqual(self.status(), "qa")

    def test_branch_merged(self):
        self.put("PLAN.md", "Branch `task/demo`, lane task/demo-x.\n")
        git(self.root, "checkout", "-q", "-b", "task/demo")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "work")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "branch", "task/demo-x")   # no commits of its own: never "merged"
        self.assertEqual(facts.check(self.p, self.root), [])
        git(self.root, "merge", "-q", "--no-ff", "-m", "merge", "task/demo")
        self.assertEqual(facts.check(self.p, self.root), [(F, "in_progress", "qa", "branch task/demo merged into main")])

    def test_all_tasks_done(self):
        for t, st in (("T01", "done"), ("T02", "dropped")):
            self.p.write("item.created", "t-%s-%s" % (W, t), {"kind": "task", "title": t, "parent": F, "status": st},
                         actor="lead")
        facts.apply(self.p, self.root)
        self.assertEqual(self.status(), "review")

    def test_forward_only_and_closed_untouched(self):
        self.put("PLAN.md", "## Run log\n- x run: done · status: done\n")
        self.feature("f-2026-01-03-later", "done")
        os.makedirs(os.path.join(self.data, "work", "2026-01-03-later"))
        self.p.write("item.status", F, {"status": "qa"}, actor="lead")
        self.assertEqual(facts.check(self.p, self.root), [])          # qa → qa is not forward
        self.assertFalse(facts.forward("done", "qa"))
        self.assertFalse(facts.forward("dropped", "done"))
        self.assertFalse(facts.forward("blocked", "qa"))
        self.assertTrue(facts.forward("blocked", "done"))
        self.assertTrue(facts.forward("waiting_ceo", "done"))
        self.assertFalse(facts.forward("review", "in_progress"))

    def test_blocked_moves_only_to_done(self):
        self.p.write("item.status", F, {"status": "blocked"}, actor="lead")
        self.put("PLAN.md", "## Run log\n- x run: done · status: done\n")
        self.assertEqual(facts.check(self.p, self.root), [])
        self.put("QA.md", "Result: passed\n")
        self.assertEqual(facts.check(self.p, self.root)[0][2], "done")

    def test_watcher_applies_once(self):
        self.put("PLAN.md", "## Run log\n- x run: done · status: done\n")
        made = watcher.selfcheck(self.p, self.root)
        self.assertIn((F, "qa", "fact: PLAN.md run log ends status: done"), made)
        self.p.write("item.status", F, {"status": "in_progress"}, actor="lead")   # someone moved it back
        self.assertEqual([m for m in watcher.selfcheck(self.p, self.root) if m[0] == F], [])
        self.assertEqual(self.status(), "in_progress")

    def test_cleanup_out_and_load(self):
        old = "2025-10-01T10:00:00+00:00"
        self.p.write("item.created", "i-old-idea", {"kind": "idea", "title": "an old | idea", "status": "backlog"},
                     actor="ceo")
        self.p.cx.execute("UPDATE items SET created = ?, updated = ? WHERE id IN (?, ?)", (old, old, "i-old-idea", F))
        self.p.cx.execute("UPDATE events SET ts = ? WHERE item IN (?, ?)", (old, "i-old-idea", F))
        self.put("QA.md", "Verdict: PASS\n")
        rows = {r["id"]: r for r in facts.cleanup_rows(self.p, self.root, older=14)}
        self.assertEqual(rows[F]["suggest"], "done")
        self.assertEqual(rows["i-old-idea"]["suggest"], "close")
        table = facts.cleanup_table(list(rows.values()))
        self.assertIn("| id | kind | title | status | age (days) | last event | facts | rule suggests |", table)
        self.assertIn("an old / idea", table)
        made = facts.load_proposal(self.p, "| i-old-idea | close | nobody asked again |\n| %s | keep | x |\n"
                                           "| i-missing | done | x |\n" % F)
        self.assertEqual(made, [("i-old-idea", "dropped", "nobody asked again")])
        it = state_cmds.get(self.p, "i-old-idea")
        self.assertIn("cleanup: nobody asked again", str(it.get("suggestion")))
        self.assertEqual(it["status"], "backlog")   # only a suggestion: the owner confirms

    def test_cli_item_facts_and_cleanup(self):
        self.put("PLAN.md", "## Run log\n- x run: done · status: done\n")
        out = tempfile.mktemp(suffix=".md")
        ns = argparse.Namespace
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), unittest.mock.patch.object(state, "for_root", lambda r, c: self.p):
            state_cmds.cli(ns(cmd="item", action="facts", id=None, status=None, note=None, json=False, apply=False,
                              as_="lead"), self.root, self.cfg)
            self.assertEqual(self.status(), "in_progress")
            state_cmds.cli(ns(cmd="item", action="facts", id=F, status=None, note=None, json=False, apply=True,
                              as_="lead"), self.root, self.cfg)
            state_cmds.cli(ns(cmd="items", action="cleanup", out=out, load=None, older=0, as_="lead"), self.root,
                           self.cfg)
        self.assertIn("%s  in_progress → qa  PLAN.md run log ends status: done" % F, buf.getvalue())
        self.assertEqual(self.status(), "qa")
        with open(out) as f:
            self.assertIn(F, f.read())
        os.remove(out)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
