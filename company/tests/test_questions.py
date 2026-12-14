"""The questions step (REQUEST must-have 9, PLAN D18–D20): "Send to pm" starts with questions (or skips them), `ask`
takes --why and --option and the Command center cards show them, `questions/end` answers the pm's open questions
about an item with ENOUGH, and the dispatcher starts the pm once per complete round."""
import hermetic  # noqa: F401  (first: isolates machine state)
import argparse
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import state  # noqa: E402
import state_cmds  # noqa: E402
import test_api_state  # noqa: E402
import test_dispatch  # noqa: E402


class ToPmTest(test_api_state.Base):
    def idea(self, text="Dark mode\nfor the console"):
        return self.ok("POST", "/api/ideas", {"text": text})

    def handoff_text(self, out):
        with open(os.path.join(self.data, out["handoff"]["path"]), encoding="utf-8") as f:
            return f.read()

    def test_questions_by_default(self):
        a = self.idea()
        out = self.ok("POST", "/api/items/%s/to-pm" % a["id"])
        self.assertEqual(out["item"]["status"], "spec")
        self.assertTrue(out["handoff"]["title"].startswith("Questions: Dark mode"), out["handoff"]["title"])
        body = self.handoff_text(out)
        self.assertIn("Ask the CEO what this idea leaves open (roles/pm.md § Questions first); write no SPEC yet.",
                      body)
        b = self.idea("Export\nas CSV")
        out = self.ok("POST", "/api/items/%s/to-pm" % b["id"], {"questions": True})
        self.assertTrue(out["handoff"]["title"].startswith("Questions: Export"))

    def test_skip_questions(self):
        a = self.idea()
        out = self.ok("POST", "/api/items/%s/to-pm" % a["id"], {"questions": False})
        self.assertTrue(out["handoff"]["title"].startswith(
            "Write the SPEC (no questions: the CEO skipped them): Dark mode"), out["handoff"]["title"])
        self.assertNotIn("write no SPEC yet", self.handoff_text(out))

    def test_bad_flag(self):
        a = self.idea()
        st, obj = self.call("POST", "/api/items/%s/to-pm" % a["id"], {"questions": "yes"})
        self.assertEqual((st, obj["error"]["code"]), (400, "bad_request"))


class AskTest(test_api_state.Base):
    def test_why_and_options_on_the_card(self):
        idea = state_cmds.add_idea(self.p, "Dark mode", "ceo")
        d = state_cmds.ask(self.p, "ceo", "Who is it for?", "pm", about=idea["id"],
                           why="It decides whether the console or the dashboard changes first.",
                           options=["The CEO at night", "Everyone"])
        plain = state_cmds.ask(self.p, "ceo", "Ship on Friday?", "lead")
        cards = {c["id"]: c for c in self.ok("GET", "/api/waiting")}
        c = cards[d["id"]]
        self.assertEqual(c["why"], "It decides whether the console or the dashboard changes first.")
        self.assertEqual(c["options"], ["The CEO at night", "Everyone"])
        self.assertEqual((c["about_title"], c["about_kind"]), ("Dark mode", "idea"))
        self.assertEqual(c["role"], "pm")
        p = cards[plain["id"]]
        self.assertEqual((p["why"], p["options"], p["about_title"], p["about_kind"]), (None, [], None, None))

    def test_limits(self):
        with self.assertRaisesRegex(state.StateError, "at most 5 options"):
            state_cmds.ask(self.p, "ceo", "Q?", "pm", options=["a", "b", "c", "d", "e", "f"])
        with self.assertRaisesRegex(state.StateError, "--why is 1–500 characters"):
            state_cmds.ask(self.p, "ceo", "Q?", "pm", why="x" * 501)
        with self.assertRaisesRegex(state.StateError, "an option is 1–200 characters"):
            state_cmds.ask(self.p, "ceo", "Q?", "pm", options=["x" * 201])
        with self.assertRaisesRegex(state.StateError, "an option is 1–200 characters"):
            state_cmds.ask(self.p, "ceo", "Q?", "pm", options=[" "])
        self.assertEqual(self.ok("GET", "/api/waiting"), [])

    def test_cli_flags(self):
        ap = argparse.ArgumentParser()
        state_cmds.add_parsers(ap.add_subparsers(dest="cmd"))
        a = ap.parse_args(["ask", "ceo", "Who is it for?", "--why", "It decides the scope.", "--option", "A",
                           "--option", "B", "--as", "pm"])
        self.assertEqual((a.why, a.option, a.as_), ("It decides the scope.", ["A", "B"], "pm"))
        a = ap.parse_args(["ask", "ceo", "Plain?"])
        self.assertEqual((a.why, a.option), (None, []))


class EndTest(test_api_state.Base):
    def test_end_answers_only_the_pms_open_questions(self):
        idea = state_cmds.add_idea(self.p, "Dark mode", "ceo")
        other = state_cmds.add_idea(self.p, "Export", "ceo")
        q1 = state_cmds.ask(self.p, "ceo", "Who is it for?", "pm", about=idea["id"])
        q2 = state_cmds.ask(self.p, "ceo", "Default on?", "pm", about=idea["id"])
        lead_q = state_cmds.ask(self.p, "ceo", "Keep the old page?", "lead", about=idea["id"])
        other_q = state_cmds.ask(self.p, "ceo", "Which columns?", "pm", about=other["id"])
        out = self.ok("POST", "/api/items/%s/questions/end" % idea["id"])
        self.assertEqual(sorted(out["answered"]), sorted([q1["id"], q2["id"]]))
        for d in (q1, q2):
            got = state_cmds.get_decision(self.p, d["id"])
            self.assertEqual((got["state"], got["answer"], got["by"]), ("answered", state_cmds.ENOUGH, "ceo"))
        for d in (lead_q, other_q):
            self.assertEqual(state_cmds.get_decision(self.p, d["id"])["state"], "open")
        self.assertEqual(sorted(c["id"] for c in out["waiting"]), sorted([lead_q["id"], other_q["id"]]))
        st, obj = self.call("POST", "/api/items/%s/questions/end" % idea["id"])
        self.assertEqual((st, obj["error"]["code"]), (409, "refused"))
        self.assertEqual(self.call("POST", "/api/items/i-nothing/questions/end")[0], 422)   # as to-pm


class RoundTest(test_dispatch.Base):
    def test_enough_completes_the_round(self):
        idea = state_cmds.add_idea(self.p, "dark mode", "ceo")
        q1 = state_cmds.ask(self.p, "ceo", "Who is it for?", "pm", about=idea["id"], why="It sets the scope.",
                            options=["the CEO", "everyone"])
        q2 = state_cmds.ask(self.p, "ceo", "Default on?", "pm", about=idea["id"])
        state_cmds.answer(self.p, q1["id"], "the CEO", "ceo")
        d = self.disp()
        out = self.tick(d)
        self.assertEqual((out["started"], out["held"][0]["held"]), ([], "waiting for 1 more answers"))
        state_cmds.answer(self.p, q2["id"], state_cmds.ENOUGH, "ceo")
        out = self.tick(d)
        self.assertEqual([(t["rule"], t["role"]) for t in out["started"]], [("answer", "pm")])
        b = self.brief_of()
        self.assertIn("Who is it for?\nThe CEO's answer:\nthe CEO", b)
        self.assertIn("Default on?\nThe CEO's answer:\n" + state_cmds.ENOUGH, b)
        self.assertEqual(json.loads(json.dumps(sorted(self.started()[0]["decisions"]))), sorted([q1["id"], q2["id"]]))
        self.assertEqual(self.tick(d)["started"], [])


if __name__ == "__main__":
    unittest.main()
