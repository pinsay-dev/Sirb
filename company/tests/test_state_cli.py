"""lib/state.py and `company state show|rebuild|doctor`: paths, the product's data repo, write = append + fold."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import events  # noqa: E402
import state  # noqa: E402
import statedb  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")


def make_product(extra="", name="Demo Shop"):
    root = tempfile.mkdtemp(prefix="company-state-")
    subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
    os.makedirs(os.path.join(root, "company"))
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write("product: " + name + "\nlead_family: claude\nproviders: [claude]\nroles: {}\n" + extra)
    return root


def run(root, *args):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env)


class StateLibTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="company-data-")

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def test_slug_and_enabled(self):
        self.assertEqual(state.slug("AcmeApp"), "acmeapp")
        self.assertEqual(state.slug("Demo Shop!"), "demo-shop")
        with self.assertRaises(state.StateError):
            state.slug("  ")
        self.assertTrue(state.enabled({"state": "v2"}))
        self.assertFalse(state.enabled({}))
        self.assertFalse(state.enabled({"state": "v1"}))

    def test_data_dir_default_and_set(self):
        self.assertEqual(state.data_dir("Dir Test"), os.path.join(state.data_home(), "dir-test"))
        saved = os.environ.pop("COMPANY_DATA_HOME", None)   # hermetic.py points it at a temp folder
        try:
            self.assertEqual(state.data_dir("Dir Test"), os.path.join(os.path.expanduser("~/company-data"), "dir-test"))
        finally:
            if saved is not None:
                os.environ["COMPANY_DATA_HOME"] = saved
        state.set_data_dir("Dir Test", self.data)
        self.assertEqual(state.data_dir("Dir Test"), self.data)
        self.assertEqual(state.db_path("Dir Test"),
                         os.path.join(os.environ["COMPANY_STATE_DIR"], "products", "dir-test", "state.db"))

    def test_write_appends_and_folds_in_one_step(self):
        p = state.Product("Writer", {"state": "v2"}, data=self.data)
        ev = p.write("item.created", "i-one", {"kind": "idea", "title": "an idea", "status": "idea"}, actor="ceo")
        row = p.cx.execute("SELECT title, status, machine FROM items WHERE id = 'i-one'").fetchone()
        self.assertEqual(tuple(row), ("an idea", "idea", p.machine["id"]))
        self.assertEqual(events.read_from(events.file_for(self.data, ev))[0], [ev])
        self.assertTrue(statedb.doctor(p.cx, self.data)["ok"])
        p.close()

    def test_rebuild_refolds_everything(self):
        p = state.Product("Rebuild", {"state": "v2"}, data=self.data)
        for i in range(3):
            p.write("item.created", "i-%d" % i, {"kind": "idea", "title": str(i), "status": "idea"})
        p.cx.execute("UPDATE items SET title = 'hand edit'")
        self.assertEqual(state.rebuild(p), {"new": 3, "bad": 0})
        self.assertEqual(sorted(r[0] for r in p.cx.execute("SELECT title FROM items")), ["0", "1", "2"])
        p.close()


class StateCliTest(unittest.TestCase):
    def test_show_off_for_a_product_without_v2(self):
        root = make_product(name="Off Shop")
        r = run(root, "state")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("state: off", r.stdout)
        self.assertIn("(no event log yet)", r.stdout)
        self.assertEqual(run(root, "state", "doctor").returncode, 1)

    def test_show_doctor_rebuild_on_a_v2_product(self):
        root = make_product("state: v2\n")
        data = tempfile.mkdtemp(prefix="company-data-")
        state.set_data_dir("Demo Shop", data)
        p = state.Product("Demo Shop", {"state": "v2"})
        p.write("item.created", "i-a", {"kind": "idea", "title": "a", "status": "idea"}, actor="ceo")
        p.close()
        r = run(root, "state", "show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        s = json.loads(r.stdout)
        self.assertEqual((s["mode"], s["events"], s["items"]), ("v2", 1, {"idea": 1}))
        r = run(root, "state", "doctor")
        self.assertEqual((r.returncode, r.stdout.startswith("doctor: OK — 1 events")), (0, True), r.stdout + r.stderr)
        r = run(root, "state", "rebuild")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 events folded", r.stdout)


if __name__ == "__main__":
    unittest.main()
