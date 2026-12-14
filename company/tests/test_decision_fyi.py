"""--fyi: an information-only ask/reply to the CEO is recorded and closed at once; it never lands on the Decisions
list and starts no run (the dispatcher reacts to waiting.answered only)."""
import hermetic  # noqa: F401  (first: isolates machine state)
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
import state_views  # noqa: E402
import dispatch  # noqa: E402


class FyiTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-fyi-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="company-fyi-data-"))
        self.name = "Fyi " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {pm: {}, lead: {}}\nstate: v2\n"
                    % self.name)
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        self.p = state.Product(self.name, {"product": self.name, "roles": {"pm": {}, "lead": {}}, "state": "v2"})

    def tearDown(self):
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def waiting_ids(self):
        return [w["id"] for w in state_views.waiting(self.p)]

    def answered_with_question(self):
        d = state_cmds.ask(self.p, "ceo", "Which port?", "lead")
        state_cmds.answer(self.p, d["id"], "Which do you prefer?", "ceo", asks=True)
        return d["id"]

    def test_ask_fyi_is_closed_at_once_and_not_waiting(self):
        d = state_cmds.ask(self.p, "ceo", "Re-check done: nothing left.", "lead", fyi=True)
        self.assertEqual(d["state"], "fyi")
        self.assertEqual(self.waiting_ids(), [])
        self.assertEqual(state_cmds.get_decision(self.p, d["id"])["question"], "Re-check done: nothing left.")

    def test_reply_fyi_is_closed_at_once_and_threads(self):
        first = self.answered_with_question()
        r = state_cmds.reply(self.p, first, "Port 8080, nothing needed from you.", "lead", fyi=True)
        self.assertEqual(r["state"], "fyi")
        self.assertEqual(self.waiting_ids(), [])
        # the fyi reply carries the earlier turns of its thread
        self.assertEqual([(t["id"], t["turn"]) for t in state_cmds.thread(self.p, r["id"])],
                         [(first, "question"), (first, "answer")])
        # the dispatcher plans nothing for it (it reacts to answered decisions only, and `first` is used)
        self.assertEqual(dispatch.rules(self.p, self.root, self.p.cfg, used={first}), [])

    def test_ask_fyi_starts_nothing(self):
        state_cmds.ask(self.p, "ceo", "Nothing left to release.", "lead", fyi=True)
        self.assertEqual(dispatch.rules(self.p, self.root, self.p.cfg), [])

    def test_reply_fyi_to_a_role_is_refused(self):
        d = state_cmds.ask(self.p, "pm", "Which copy?", "lead")
        state_cmds.answer(self.p, d["id"], "Which tone?", "pm", asks=True)
        with self.assertRaises(state.StateError):
            state_cmds.reply(self.p, d["id"], "Friendly.", "lead", fyi=True)

    def test_cli_flag(self):
        import argparse, contextlib, io
        ap = argparse.ArgumentParser()
        state_cmds.add_parsers(ap.add_subparsers(dest="cmd"))
        a = ap.parse_args(["ask", "ceo", "Nothing left.", "--fyi", "--as", "lead"])
        self.assertTrue(a.fyi)
        self.assertFalse(ap.parse_args(["reply", "d-x", "t"]).fyi)

    def test_fyi_to_a_role_is_refused(self):
        with self.assertRaises(state.StateError) as c:
            state_cmds.ask(self.p, "pm", "FYI", "lead", fyi=True)
        self.assertIn("--fyi is for the CEO only", str(c.exception))

    def test_a_normal_reply_still_opens_a_decision(self):
        first = self.answered_with_question()
        r = state_cmds.reply(self.p, first, "Port 8080?", "lead")
        self.assertEqual(r["state"], "open")
        self.assertEqual(self.waiting_ids(), [r["id"]])


if __name__ == "__main__":
    unittest.main()
