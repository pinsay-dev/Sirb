"""lib/state_import.py: `company state import` (SPEC §11, Acceptance 4 and 6): every work folder an item, tasks,
bugs, hand-offs, board lines as decisions, RUNS rows as runs with tokens, binaries kept local; deterministic ids
(a second import or another machine's import adds nothing); the product's repo never changes."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import state  # noqa: E402
import state_import  # noqa: E402
import statedb  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")
GIT = ["-c", "user.name=t", "-c", "user.email=t@t"]
A, B = "2026-11-01-alpha", "2026-11-02-beta"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def company(root, *args, state_dir=None):
    env = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    if state_dir:
        env["COMPANY_STATE_DIR"] = state_dir
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=env)


def fixture(test):
    """A legacy product: two work folders (alpha: request only; beta: approved SPEC, PLAN, T01 accepted, T02 pending,
    a qa bug, a screenshot), one hand-off, two board lines, RUNS rows (one finished with tokens, one never closed)."""
    root = os.path.realpath(tempfile.mkdtemp(prefix="company-imp-"))
    test.addCleanup(shutil.rmtree, root, True)
    c = os.path.join(root, "company")
    name = "Imp " + os.path.basename(root)[-8:]
    write(os.path.join(c, "company.yml"), "product: %s\nlead_family: claude\nproviders: [claude]\nroles: {}\n" % name)
    write(os.path.join(c, "work", A, "REQUEST.md"), "# Alpha request\n\nThe CEO's words.\n")
    w = os.path.join(c, "work", B)
    write(os.path.join(w, "REQUEST.md"), "# Beta: the second feature\n")
    write(os.path.join(w, "SPEC.md"), "# SPEC: beta\n\nStatus: approved by the CEO\n")
    write(os.path.join(w, "PLAN.md"), "# PLAN: beta\n\n| Task | Summary | Phase |\n|---|---|---|\n| T01 | one | 1 |\n"
                                      "| T02 | two | 1 |\n")
    write(os.path.join(w, "tasks", "T01.md"), "# T01: first task\n")
    write(os.path.join(w, "tasks", "T01.status.md"), "ACCEPTED 2026-11-02: re-ran\n")
    write(os.path.join(w, "tasks", "T02-ui.md"), "# T02: second task\n")
    write(os.path.join(w, "QA-BUG-01.md"), "# QA-BUG-01: the button is grey\n\nStatus: fixed abc123 · To: lead\n")
    with open(os.path.join(w, "shot.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
    write(os.path.join(c, "handoffs", "2026-11-03-lead-to-qa-beta.md"),
          "# Hand-off: test beta\n\nFrom: lead · To: qa · Created: 2026-11-03\nStatus: queued\n")
    write(os.path.join(c, "STATUS.md"), "# Board\n\n## Waiting for CEO\n"
          "- 2026-11-02 pm · **SPEC ready** ([SPEC](work/%s/SPEC.md))\n- an old question with no date\n\n## Team\n" % B)
    old = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    seat = "claude · claude-haiku-5-5 · tier low"
    rows = ("| when | role | seat | work | workdir | result | tokens |\n|---|---|---|---|---|---|---|\n"
            "| 2026-11-02 10:00 | builder | %s | %s | `/x/beta-t01` | started | – |\n"
            "| 2026-11-02 10:07 | builder | %s | %s | `/x/beta-t01` | exit 0, 7 min | 1.0k tok |\n"
            "| %s | lead | claude · claude-opus-5-5 · tier high | %s | `/x/beta` | started | – |\n"
            % (seat, B, seat, B, old, B))
    write(os.path.join(c, ".dispatch", "RUNS.md"), rows)
    write(os.path.join(w, "RUNS.md"), rows.split("\n", 2)[0] + "\n|---|\n" + rows.splitlines()[2] + "\n")
    write(os.path.join(c, ".dispatch", "tokens.jsonl"), json.dumps({
        "role": "builder", "seat": seat, "work": B, "workdir": "/x/beta-t01", "end": "2026-11-02 10:07",
        "via": "company run", "input": 10, "cache_write": 20, "cache_read": 30, "output": 40,
        "models": ["claude-haiku-5-5"], "source": "session", "usd": 9.99}) + "\n")
    subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
    subprocess.run(["git", "-C", root, *GIT, "add", "-A"], check=True)
    subprocess.run(["git", "-C", root, *GIT, "commit", "-q", "-m", "init"], check=True)
    data = os.path.realpath(tempfile.mkdtemp(prefix="company-imp-data-"))
    os.rmdir(data)
    test.addCleanup(shutil.rmtree, data, True)
    return root, data, name


def porcelain(root):
    return subprocess.run(["git", "-C", root, "status", "--porcelain", "--ignored"], capture_output=True,
                          text=True).stdout


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.root, self.data, self.name = fixture(self)

    def db(self):
        p = state.Product(self.name)
        self.addCleanup(p.close)
        return p.cx

    def test_import_counts_statuses_and_leaves_the_product_alone(self):
        before = porcelain(self.root)
        r = company(self.root, "state", "import", "--data", self.data)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("features 2 · tasks 2 · bugs 1 · handoffs 1 · decisions 2 · runs 2", r.stdout)
        self.assertEqual(porcelain(self.root), before)
        cx = self.db()
        got = {row["id"]: (row["kind"], row["status"]) for row in cx.execute("SELECT id, kind, status FROM items")}
        self.assertEqual(got["f-" + A], ("feature", "backlog"))
        self.assertEqual(got["f-" + B], ("feature", "in_progress"))
        self.assertEqual(got["t-%s-T01" % B], ("task", "done"))
        self.assertEqual(got["t-%s-T02" % B], ("task", "planned"))
        self.assertEqual(got["b-%s-QA-BUG-01" % B], ("bug", "qa"))
        self.assertEqual(got["h-2026-11-03-lead-to-qa-beta"], ("handoff", "backlog"))
        h = cx.execute("SELECT owner, from_role, imported FROM items WHERE kind = 'handoff'").fetchone()
        self.assertEqual(tuple(h), ("qa", "lead", 1))
        t2 = cx.execute("SELECT parent, path, title FROM items WHERE id = ?", ("t-%s-T02" % B,)).fetchone()
        self.assertEqual(tuple(t2), ("f-" + B, "work/%s/tasks/T02-ui.md" % B, "second task"))
        ds = cx.execute("SELECT to_role, state, imported, about FROM decisions ORDER BY about").fetchall()
        self.assertEqual([tuple(d) for d in ds], [("ceo", "open", 1, None), ("ceo", "open", 1, "f-" + B)])
        runs = {r["role"]: r for r in cx.execute("SELECT * FROM runs")}
        self.assertEqual(runs["builder"]["exit"], 0)
        self.assertEqual(runs["builder"]["task"], "T01")
        self.assertEqual(runs["builder"]["item"], "t-%s-T01" % B)
        self.assertEqual(json.loads(runs["builder"]["tokens"])["output"], 40)
        self.assertNotIn("usd", runs["builder"]["tokens"])
        self.assertEqual(runs["lead"]["lost_reason"], "imported: no exit recorded")
        self.assertEqual(company(self.root, "state", "doctor").stdout.split(" — ")[0], "doctor: OK")

    def test_files_copied_binaries_local_and_ignored(self):
        company(self.root, "state", "import", "--data", self.data)
        for rel in ("work/%s/SPEC.md" % B, "work/%s/shot.png" % B, "handoffs/2026-11-03-lead-to-qa-beta.md"):
            self.assertTrue(os.path.isfile(os.path.join(self.data, rel)), rel)
        lf = self.db().execute("SELECT path FROM local_files").fetchall()
        self.assertEqual([r[0] for r in lf], ["work/%s/shot.png" % B])
        ign = subprocess.run(["git", "-C", self.data, "check-ignore", "-q", "work/%s/shot.png" % B])
        self.assertEqual(ign.returncode, 0)
        with open(os.path.join(self.data, "work", B, "RUNS.md")) as f:
            runs_md = f.read()
        self.assertIn("generated", runs_md)
        self.assertIn("exit 0, 7 min", runs_md)

    def test_second_import_adds_nothing(self):
        company(self.root, "state", "import", "--data", self.data)
        n = self.db().execute("SELECT count(*) FROM events").fetchone()[0]
        r = company(self.root, "state", "import")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("events: 0 new of", r.stdout)
        self.assertIn("files copied 0", r.stdout)
        self.assertEqual(self.db().execute("SELECT count(*) FROM events").fetchone()[0], n)

    def test_a_changed_status_is_written_before_the_switch(self):
        company(self.root, "state", "import", "--data", self.data)
        write(os.path.join(self.root, "company", "work", B, "tasks", "T02.status.md"), "ACCEPTED 2026-11-04: ok\n")
        r = company(self.root, "state", "import")
        self.assertIn("events: 2 new of 15", r.stdout)          # T02 → done, and beta → done (every task accepted)
        cx = self.db()
        self.assertEqual(cx.execute("SELECT status FROM items WHERE id = ?", ("t-%s-T02" % B,)).fetchone()[0], "done")
        self.assertEqual(cx.execute("SELECT status FROM items WHERE id = ?", ("f-" + B,)).fetchone()[0], "done")
        self.assertEqual(company(self.root, "state", "doctor").returncode, 0)

    def test_two_machines_make_the_same_events(self):
        other = tempfile.mkdtemp(prefix="company-imp-st2-")
        self.addCleanup(shutil.rmtree, other, True)
        data2 = self.data + "-2"
        self.addCleanup(shutil.rmtree, data2, True)
        company(self.root, "state", "import", "--data", self.data)
        r = company(self.root, "state", "import", "--data", data2, state_dir=other)
        self.assertEqual(r.returncode, 0, r.stderr)

        def ids(d):
            out = set()
            for rel in state_import.events.files(d):
                out |= set(e["id"] for e in state_import.events.read_from(os.path.join(d, rel))[0]
                           if e["type"] != "import.done")
            return out
        self.assertEqual(ids(self.data), ids(data2))
        self.assertGreater(len(ids(self.data)), 10)

    def test_dry_run_writes_nothing(self):
        r = company(self.root, "state", "import", "--data", self.data, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("would import into " + self.data))
        self.assertFalse(os.path.exists(self.data))

    def test_pair_runs_matches_exit_to_its_start(self):
        t = datetime(2026, 11, 2, 10, 0)
        rows = [(t, "s1", "b", "x", "w", "d", "started"), (t + timedelta(minutes=1), "s2", "b", "x", "w", "d", "started"),
                (t + timedelta(minutes=2), "e2", "b", "x", "w", "d", "exit 0, 1 min")]
        pairs = state_import.pair_runs(rows)
        self.assertEqual([(s[1], e[1] if e else None) for s, e in pairs], [("s1", None), ("s2", "e2")])


if __name__ == "__main__":
    unittest.main()
