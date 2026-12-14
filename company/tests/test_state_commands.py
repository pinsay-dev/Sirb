"""lib/state_cmds.py and `company idea|item|task|ask|answer|handoff` (state: v2): status rules, from/to on asks and
hand-offs (decision 16), the task done proof, and refusal in legacy mode."""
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
import state  # noqa: E402
import state_cmds  # noqa: E402
import statedb  # noqa: E402

COMPANY = os.path.join(HERE, "..", "bin", "company")
WORK = "2026-11-18-demo"


def make_product(v2=True, name=None):
    root = tempfile.mkdtemp(prefix="company-cmds-")
    data = tempfile.mkdtemp(prefix="company-cmds-data-")
    name = name or "Cmds " + os.path.basename(root)[-8:]
    subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
    os.makedirs(os.path.join(root, "company"))
    with open(os.path.join(root, "company", "company.yml"), "w") as f:
        f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {pm: {}, lead: {}, builder: {}, "
                "qa: {}}\n%s" % (name, "state: v2\n" if v2 else ""))
    state.set_data_dir(name, data)
    return root, data, name


def run(root, *args, env=None):
    e = dict(os.environ, COMPANY_PROGRESS="0", COMPANY_PROGRESS_OPEN="0")
    for k in ("COMPANY_ROLE", "COMPANY_WORK", "COMPANY_TASK", "COMPANY_RUN"):
        e.pop(k, None)
    e.update(env or {})
    return subprocess.run([sys.executable, COMPANY, *args], cwd=root, capture_output=True, text=True, env=e)


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


class CommandsTest(unittest.TestCase):
    def setUp(self):
        self.root, self.data, self.name = make_product()
        os.makedirs(os.path.join(self.data, "work", WORK, "tasks"))
        with open(os.path.join(self.data, "work", WORK, "SPEC.md"), "w") as f:
            f.write("# SPEC: a demo feature\n")
        with open(os.path.join(self.data, "work", WORK, "tasks", "T01.md"), "w") as f:
            f.write("# T01: make the thing\n")
        self.p = state.Product(self.name, {"state": "v2", "roles": {"pm": {}, "lead": {}, "qa": {}}}, data=self.data)

    def tearDown(self):
        self.p.close()
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def test_idea_and_status_rules(self):
        it = state_cmds.add_idea(self.p, "Dark mode for the console\nmore words", "ceo")
        self.assertTrue(it["id"].startswith("i-"))
        self.assertEqual((it["kind"], it["status"], it["title"]), ("idea", "idea", "Dark mode for the console"))
        self.assertEqual(it["text"], "Dark mode for the console\nmore words")
        self.assertIsNotNone(it["rank"])
        with self.assertRaises(state.StateError):
            state_cmds.set_status(self.p, it["id"], "in_progress", "ceo")      # an idea is never in progress
        with self.assertRaises(state.StateError):
            state_cmds.set_status(self.p, it["id"], "nonsense", "ceo")
        with self.assertRaises(state.StateError):
            state_cmds.set_status(self.p, "i-missing", "backlog", "ceo")
        n = self.p.cx.execute("SELECT count(*) FROM events").fetchone()[0]
        self.assertEqual(state_cmds.set_status(self.p, it["id"], "backlog", "ceo", note="ok")["status"], "backlog")
        state_cmds.set_status(self.p, it["id"], "backlog", "ceo")                  # same status: nothing written
        self.assertEqual(self.p.cx.execute("SELECT count(*) FROM events").fetchone()[0], n + 1)
        with self.assertRaises(state.StateError):
            state_cmds.add_idea(self.p, "  ", "ceo")

    def test_task_flow_and_feature_follows(self):
        it = state_cmds.task_start(self.p, WORK, "T01", "builder")
        self.assertEqual((it["id"], it["status"], it["title"], it["parent"]),
                         ("t-%s-T01" % WORK, "in_progress", "make the thing", "f-" + WORK))
        f = state_cmds.get(self.p, "f-" + WORK)
        self.assertEqual((f["kind"], f["status"], f["title"], f["path"]),
                         ("feature", "in_progress", "a demo feature", "work/" + WORK))
        auto = self.p.cx.execute("SELECT data FROM events WHERE item = ? AND type = 'item.status'",
                                 ("f-" + WORK,)).fetchone()[0]
        self.assertTrue(json.loads(auto)["auto"])
        it, d = state_cmds.task_block(self.p, WORK, "T01", "Which file?", "builder")
        self.assertEqual(it["status"], "blocked")
        self.assertEqual((d["to_role"], d["from_role"], d["dkind"], d["about"], d["state"]),
                         ("lead", "builder", "blocked", it["id"], "open"))
        it = state_cmds.task_answer(self.p, WORK, "T01", "Use a.py", "lead")
        self.assertEqual(it["status"], "planned")
        d = state_cmds.get_decision(self.p, d["id"])
        self.assertEqual((d["state"], d["answer"], d["by"]), ("answered", "Use a.py", "lead"))
        self.assertEqual(state_cmds.task_accept(self.p, WORK, "T01", "lead")["status"], "done")

    def test_task_done_needs_status_file_and_commit(self):
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        with self.assertRaisesRegex(state.StateError, "no status file"):
            state_cmds.task_done(self.p, WORK, "T01", "builder", workdir=self.root)
        with open(os.path.join(self.data, "work", WORK, "tasks", "T01.status.md"), "w") as f:
            f.write("T01 done\n")
        with self.assertRaisesRegex(state.StateError, "no commit 'T01: …'"):
            state_cmds.task_done(self.p, WORK, "T01", "builder", workdir=self.root)
        git(self.root, "commit", "-q", "--allow-empty", "-m", "T01: make the thing")
        self.assertEqual(state_cmds.task_done(self.p, WORK, "T01", "builder", workdir=self.root)["status"], "review")

    def test_ask_answer_from_to(self):
        d = state_cmds.ask(self.p, "ceo", "Ship it?", "lead", about=None, kind="other")
        self.assertEqual((d["to_role"], d["from_role"], d["state"]), ("ceo", "lead", "open"))
        ev = json.loads(self.p.cx.execute("SELECT data FROM events WHERE item = ?", (d["id"],)).fetchone()[0])
        self.assertEqual((ev["to"], ev["from"]), ("ceo", "lead"))
        with self.assertRaisesRegex(state.StateError, "not hired"):
            state_cmds.ask(self.p, "devops", "x", "lead")
        d = state_cmds.answer(self.p, d["id"], "Yes", "ceo")
        self.assertEqual((d["state"], d["by"]), ("answered", "ceo"))
        ans = self.p.cx.execute("SELECT actor, data FROM events WHERE item = ? AND type = 'waiting.answered'",
                                (d["id"],)).fetchone()
        self.assertEqual((ans[0], json.loads(ans[1])["to"]), ("ceo", "lead"))
        with self.assertRaisesRegex(state.StateError, "already answered"):
            state_cmds.answer(self.p, d["id"], "again", "ceo")

    def test_handoff_writes_file_and_item(self):
        it = state_cmds.handoff(self.p, "qa", "Check the new Work screen", "lead")
        self.assertTrue(it["id"].startswith("h-"))
        self.assertIn("-lead-to-qa-check-the-new-work-screen", it["id"])
        self.assertEqual((it["kind"], it["status"], it["owner"], it["from_role"]), ("handoff", "backlog", "qa", "lead"))
        self.assertRegex(it["path"], r"^handoffs/\d{4}-\d{2}-\d{2}-lead-to-qa-check-the-new-work-screen\.md$")
        with open(os.path.join(self.data, it["path"])) as f:
            body = f.read()
        self.assertIn("Status: queued\nFrom: lead · To: qa", body)
        self.assertIn("Check the new Work screen", body)
        again = state_cmds.handoff(self.p, "qa", "Check the new Work screen", "lead")   # same day, same words
        self.assertNotEqual(again["id"], it["id"])
        self.assertEqual(state_cmds.set_status(self.p, it["id"], "in_progress", "qa")["status"], "in_progress")
        with self.assertRaisesRegex(state.StateError, "already recorded"):
            state_cmds.handoff(self.p, "qa", "x", "lead", file=os.path.join(self.data, it["path"]))
        outside = os.path.join(self.root, "x.md")
        with open(outside, "w") as f:
            f.write("x")
        with self.assertRaisesRegex(state.StateError, "--file must be"):
            state_cmds.handoff(self.p, "qa", "x", "lead", file=outside)
        with self.assertRaisesRegex(state.StateError, "not hired"):
            state_cmds.handoff(self.p, "media", "x", "lead")

    def test_handoff_of_a_review_or_bug_file_in_a_work_folder(self):
        ids = []
        for folder in ("2026-11-18-a", "2026-11-18-b"):
            d = os.path.join(self.data, "work", folder)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "REVIEW-feature-gemini.md"), "w") as f:
                f.write("Verdict: APPROVE\n")
            it = state_cmds.handoff(self.p, "lead", "review APPROVE: " + folder, "reviewer",
                                    file=os.path.join(d, "REVIEW-feature-gemini.md"))
            self.assertEqual((it["owner"], it["from_role"], it["path"]),
                             ("lead", "reviewer", "work/%s/REVIEW-feature-gemini.md" % folder))
            ids.append(it["id"])
        self.assertEqual(ids, ["h-2026-11-18-a-review-feature-gemini", "h-2026-11-18-b-review-feature-gemini"])

    def test_doctor_ok_after_commands(self):
        state_cmds.add_idea(self.p, "one", "ceo")
        state_cmds.task_start(self.p, WORK, "T01", "builder")
        state_cmds.handoff(self.p, "qa", "two", "lead")
        state_cmds.ask(self.p, "ceo", "three?", "pm")
        self.assertTrue(statedb.doctor(self.p.cx, self.data)["ok"])


class MonotonicUlidTest(unittest.TestCase):
    def test_same_millisecond_ulids_increase(self):
        import events
        ids = [events.ulid() for _ in range(2000)]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(len(events.ulid(1700000000000)), 26)


class CliTest(unittest.TestCase):
    def setUp(self):
        self.root, self.data, self.name = make_product()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def test_cli_round_trip(self):
        r = run(self.root, "idea", "add", "A phone view")
        self.assertEqual(r.returncode, 0, r.stderr)
        iid = r.stdout.split()[0]
        self.assertRegex(iid, r"^i-[0-9a-z]{26}$")
        self.assertIn("idea  idea  A phone view", r.stdout)
        r = run(self.root, "item", "status", iid, "backlog", "--note", "later")
        self.assertIn("idea  backlog  A phone view", r.stdout)
        r = run(self.root, "item", "show", iid, "--json")
        self.assertEqual([e["type"] for e in json.loads(r.stdout)["events"]], ["item.created", "item.status"])
        r = run(self.root, "ask", "ceo", "Which colour?", "--as", "pm")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pm asks ceo: Which colour?", r.stdout)
        did = r.stdout.split()[0]
        r = run(self.root, "answer", did, "Blue")
        self.assertIn("answered by ceo", r.stdout)
        r = run(self.root, "handoff", "qa", "Test the phone view", env={"COMPANY_ROLE": "lead"})
        self.assertEqual(r.returncode, 0, r.stderr)
        hid = r.stdout.split()[0]
        self.assertIn("-lead-to-qa-", hid)
        self.assertEqual(run(self.root, "handoff", "take", hid, "--as", "qa").stdout.split()[2], "in_progress")
        self.assertEqual(run(self.root, "handoff", "done", hid, "--as", "qa").stdout.split()[2], "done")
        r = run(self.root, "task", "start", "T01", "--work", WORK, env={"COMPANY_ROLE": "builder"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("t-%s-T01  task  in_progress  T01" % WORK, r.stdout)
        r = run(self.root, "task", "start", env={"COMPANY_WORK": WORK, "COMPANY_TASK": "T02"})
        self.assertIn("t-%s-T02" % WORK, r.stdout)
        r = run(self.root, "task", "done", "T01", "--work", WORK)
        self.assertEqual(r.returncode, 1)
        self.assertIn("company task: no status file", r.stderr)
        r = run(self.root, "task", "start")
        self.assertIn("which work folder?", r.stderr)
        r = run(self.root, "state", "doctor")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_legacy_refuses(self):
        root, data, _ = make_product(v2=False)
        try:
            for args in (["idea", "add", "x"], ["ask", "ceo", "q"], ["handoff", "qa", "x"], ["task", "start", "T01"]):
                r = run(root, *args)
                self.assertEqual(r.returncode, 1, args)
                self.assertIn("needs the recorded state (`state: v2`", r.stderr)
            self.assertEqual(os.listdir(data), [])
        finally:
            shutil.rmtree(root, ignore_errors=True)
            shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
