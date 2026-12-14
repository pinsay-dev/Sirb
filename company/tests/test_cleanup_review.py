"""Review old work: cleanup_start (table, brief, one run at a time), suggestions counted and approved in one go."""
import hermetic  # noqa: F401  (first: isolates machine state)
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import facts  # noqa: E402
import jobs  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402
import state_views  # noqa: E402

OLD = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=40)).isoformat()


class CleanupReviewTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="cleanup-root-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="cleanup-data-"))
        self.sdir = os.path.realpath(tempfile.mkdtemp(prefix="cleanup-state-"))
        self.name = "Cleanup " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {pm: {}, lead: {}}\nstate: v2\n"
                    % self.name)
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        self.p = state.Product(self.name, {"product": self.name, "roles": {"pm": {}, "lead": {}}, "state": "v2"})
        self.env = mock.patch.dict(os.environ, {"COMPANY_STATE_DIR": self.sdir})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        for d in (self.root, self.data, self.sdir):
            shutil.rmtree(d, ignore_errors=True)

    def old(self, iid, status="backlog", ts=OLD):
        self.p.write("item.created", iid, {"kind": "feature", "title": "old " + iid, "status": status}, actor="lead")
        self.p.cx.execute("UPDATE items SET created = ?, updated = ? WHERE id = ?", (ts, ts, iid))
        self.p.cx.commit()

    def call(self, method, path, body=None):
        st, obj = api.handle(self.root, self.name, 8795, method, path, {},
                             json.dumps(body).encode() if body is not None else b"")
        return st, obj

    def test_start_writes_table_and_brief(self):
        self.old("f-a")
        self.old("f-b", "spec")
        with mock.patch.object(jobs, "start", return_value={"pid": 1}) as st:
            facts.cleanup_start(self.p, self.root, self.sdir)
        cmd, kw = st.call_args[0][0], st.call_args[1]
        brief = cmd[cmd.index("--task") + 1]
        table = brief.split("\n")[0].split(": ", 1)[1]
        with open(table) as f:
            text = f.read()
        self.assertIn("f-a", text)
        self.assertIn("f-b", text)
        self.assertIn(table, brief)
        self.assertIn(table[:-3] + "-proposal.md", brief)
        self.assertIn("company items cleanup --load", brief)
        home = os.path.expanduser("~")
        stripped = brief.replace(table, "").replace(table[:-3] + "-proposal.md", "")
        self.assertNotIn(home, stripped)
        self.assertEqual(kw["cwd"], self.root)

    def test_nothing_old(self):
        self.old("f-new", ts=datetime.datetime.now(datetime.timezone.utc).isoformat())
        with mock.patch.object(jobs, "start") as st:
            self.assertEqual(facts.cleanup_start(self.p, self.root, self.sdir), {"count": 0})
        st.assert_not_called()

    def test_second_start_refused_while_running(self):
        self.old("f-a")
        with mock.patch.object(jobs, "start", return_value={"pid": 1}), \
                mock.patch.object(jobs, "load", return_value={"pid": 1}), \
                mock.patch.object(jobs, "read_exit", return_value=None), \
                mock.patch.object(jobs, "running", return_value=True):
            facts.cleanup_start(self.p, self.root, self.sdir)
            with self.assertRaises(RuntimeError):
                facts.cleanup_start(self.p, self.root, self.sdir)
            self.assertEqual(self.call("POST", "/api/items/cleanup", {})[0], 409)
            st, obj = self.call("GET", "/api/items/cleanup")
            self.assertEqual(st, 200)
            self.assertTrue(obj["job"]["running"])

    def test_suggestions_approved(self):
        self.old("f-a")
        self.old("f-b", "spec")
        self.old("f-c")
        proposal = ("| f-a | done | merged |\n| f-b | close | abandoned |\n| f-c | keep | still wanted |\n")
        made = facts.load_proposal(self.p, proposal)
        self.assertEqual(len(made), 2)          # keep writes nothing
        self.assertEqual(state_views.counts(self.p)["suggested"], 2)
        self.assertEqual({i["id"] for i in state_views.suggested_items(self.p)}, {"f-a", "f-b"})
        st, obj = self.call("GET", "/api/items/cleanup")
        self.assertEqual((st, obj), (200, {"job": None}))
        st, obj = self.call("POST", "/api/items/suggestions/approve", {})
        self.assertEqual(st, 200, obj)
        self.assertEqual((sorted(obj["approved"]), obj["skipped"]), (["f-a", "f-b"], []))
        self.assertEqual(state_cmds.get(self.p, "f-a")["status"], "done")
        self.assertEqual(state_cmds.get(self.p, "f-b")["status"], "dropped")
        self.assertEqual(state_cmds.get(self.p, "f-c")["status"], "backlog")
        note = self.p.cx.execute("SELECT data FROM events WHERE item = 'f-a' AND type = 'item.status' "
                                 "ORDER BY seq DESC LIMIT 1").fetchone()["data"]
        self.assertIn("approved suggestion: cleanup: merged", note)
        self.assertEqual(state_views.counts(self.p)["suggested"], 0)


if __name__ == "__main__":
    unittest.main()
