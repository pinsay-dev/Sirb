"""qa acceptance tests for the dispatcher's questions step (work folder 2026-11-19-company-dispatcher, REQUEST.md
must-have 9 = AC9; PLAN.md D18–D22). The console part (cards, round group, buttons) is in
test_qa_dispatcher_console.py. Every run is a real `company run` on the stub of qa_dispatch_kit: no model is called.
Prepared before the build: expected to fail until the feature lands.
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import unittest

import qa_dispatch_kit as kit
from qa_dispatch_kit import FID
from test_qa_dispatcher import Base, held, i18n, stop  # noqa: F401

import state  # noqa: E402,F401
import state_cmds  # noqa: E402

ENOUGH = "Enough questions: write the SPEC now, with your pick for anything still open."


class AC9Questions(Base):
    def idea(self, title="A weekly digest email", text="Sum up the week for the CEO."):
        with self.prod.open() as p:
            return state_cmds.add_idea(p, title + "\n\n" + text if text else title, "ceo")

    def handoff_text(self, h):
        with open(os.path.join(self.prod.data, h["path"]), encoding="utf-8") as f:
            return f.read()

    def ask(self, question, about, who="pm", why="it changes what we build first", options=None):
        args = ["ask", "ceo", question, "--item", about, "--as", who]
        if why:
            args += ["--why", why]
        for o in options or ():
            args += ["--option", o]
        r = self.prod.cli(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        qs = [d for d in self.prod.decisions(about=about) if d["question"] == question]
        self.assertEqual(len(qs), 1)
        return qs[0]

    def cards(self):
        st, obj = self.prod.api("GET", "/api/waiting")
        self.assertEqual(st, 200, obj)
        out = []

        def walk(o):
            if isinstance(o, dict):
                if str(o.get("id", "")).startswith("d-") and ("question" in o or "text" in o):   # /api/waiting: "text"
                    out.append(o)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(obj)
        return {c["id"]: c for c in out}

    # ---------- "Send to pm" starts a questions run ----------
    def test_ac9_send_to_pm_asks_questions_first(self):
        """dispatcher AC9 — "Send to pm" starts a questions run by default: ask the CEO, write no SPEC yet"""
        it = self.idea()
        st, obj = self.prod.api("POST", "/api/items/%s/to-pm" % it["id"])
        self.assertEqual(st, 200, obj)
        h = obj["handoff"]
        self.assertTrue(h["title"].startswith("Questions: A weekly digest email"), h["title"])
        text = self.handoff_text(h)
        self.assertIn("Ask the CEO what this idea leaves open", text)
        self.assertIn("write no SPEC yet", text)
        self.assertEqual(self.prod.item(it["id"])["status"], "spec")
        # the dispatcher's hand-off rule starts the pm with that hand-off (no new rule); the pm asks a round of 2
        self.prod.on("pm", 'company ask ceo "Daily or weekly?" --why "sets the schedule" --option Weekly '
                           '--option Daily --item %s\n'
                           'company ask ceo "Email or console?" --why "sets where you read it" --item %s\n'
                           'H=$(echo "$QA_PROMPT" | grep -o "h-[a-z0-9-]*" | head -1)\n'
                           'company handoff take "$H"\ncompany handoff done "$H"' % (it["id"], it["id"]), n=1)
        self.prod.on("pm", 'company idea add "pm played back the answers"', n=2)
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in self.prod.started()], [("handoff", "pm")])
        self.assertIn("Questions: A weekly digest email", self.prod.calls("pm")[0]["prompt"])
        specs = [f for _, _, fs in os.walk(os.path.join(self.prod.data, "work")) for f in fs if f == "SPEC.md"]
        self.assertEqual(specs, [], "a questions run writes no SPEC")
        # PLAN verification 9: the CEO answers both through the API → one pm dispatch with both answers
        qs = [q for q in self.prod.decisions(about=it["id"]) if q["from_role"] == "pm"]
        self.assertEqual(len(qs), 2, qs)
        self.assertEqual({q["dkind"] for q in qs}, {"other"}, "why/options keep dkind other (D19: no statedb change)")
        for q, a in zip(qs, ("Weekly", "Email, short")):
            st, obj = self.prod.api("POST", "/api/waiting/%s/answer" % q["id"], {"text": a})
            self.assertEqual(st, 200, obj)
        self.run_until(d, self.ended_with("ok", 2))
        self.settle(d, 3)
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in self.prod.started()],
                         [("handoff", "pm"), ("answer", "pm")])
        prompt = self.prod.calls("pm")[1]["prompt"]
        for q, a in zip(qs, ("Weekly", "Email, short")):
            self.assertIn(q["id"], prompt)
            self.assertIn(a, prompt)
        self.assertIn("Continue the work they are about with these answers.", prompt)
        self.assertEqual(self.prod.real_calls(), "")

    def test_ac9_send_without_questions(self):
        """dispatcher AC9 — the CEO can skip the questions for a small, clear idea ("Send, no questions")"""
        it = self.idea("Fix the footer typo", None)
        st, obj = self.prod.api("POST", "/api/items/%s/to-pm" % it["id"], {"questions": False})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["handoff"]["title"].startswith(
            "Write the SPEC (no questions: the CEO skipped them): Fix the footer typo"), obj["handoff"]["title"])
        st, obj = self.prod.api("POST", "/api/items/%s/to-pm" % self.idea("Another")["id"], {"questions": True})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["handoff"]["title"].startswith("Questions: Another"))

    # ---------- one question per decision, why and options ----------
    def test_ac9_question_card_has_why_and_options(self):
        """dispatcher AC9 — one card per decision, with why it matters and the options, the pm's pick first"""
        it = self.idea()
        q = self.ask("Which day does it go out?", it["id"], why="it sets when the job runs",
                     options=["Monday", "Friday", "Sunday"])
        card = self.cards()[q["id"]]
        self.assertEqual(card["why"], "it sets when the job runs")
        self.assertEqual(card["options"], ["Monday", "Friday", "Sunday"])
        self.assertEqual(card["about_title"], "A weekly digest email")
        self.assertEqual(card["about_kind"], "idea")
        # a plain question (no why, no options) still works as today
        q2 = self.ask("Anything else?", it["id"], why=None)
        card2 = self.cards()[q2["id"]]
        self.assertFalse(card2.get("why"))
        self.assertFalse(card2.get("options"))
        # the CEO can always write their own answer
        st, obj = self.prod.api("POST", "/api/waiting/%s/answer" % q["id"], {"text": "Thursday, after the standup"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(self.prod.decisions(id=q["id"])[0]["state"], "answered")

    def test_ac9_question_limits(self):
        """dispatcher AC9 — at most 5 options of 1–200 characters and a why of 1–500 characters"""
        it = self.idea()
        bad = [["--why", "x" * 501], ["--why", "w", *sum((["--option", "o%d" % i] for i in range(6)), [])],
               ["--why", "w", "--option", "y" * 201], ["--why", "w", "--option", ""]]
        for extra in bad:
            r = self.prod.cli("ask", "ceo", "Bad?", "--item", it["id"], "--as", "pm", *extra)
            self.assertNotEqual(r.returncode, 0, extra)
        self.assertEqual(self.prod.decisions(about=it["id"]), [], "a refused question must not be recorded")
        with self.prod.open() as p:
            with self.assertRaises(state.StateError):
                state_cmds.ask(p, "ceo", "Bad?", "pm", about=it["id"], why="x" * 501)
            with self.assertRaises(state.StateError):
                state_cmds.ask(p, "ceo", "Bad?", "pm", about=it["id"], options=["a"] * 6)
            ok = state_cmds.ask(p, "ceo", "Good?", "pm", about=it["id"], why="w" * 500, options=["o"] * 5)
        self.assertTrue(ok["id"].startswith("d-"))

    # ---------- a round of answers starts the pm once ----------
    def test_ac9_round_answered_starts_pm_once_with_all_answers(self):
        """dispatcher AC9 — when the CEO has answered the whole round, the pm runs once with every answer"""
        it = self.idea()
        q1 = self.ask("Daily or weekly?", it["id"], options=["Weekly", "Daily"])
        q2 = self.ask("Email or console?", it["id"], options=["Email", "Console"])
        self.prod.on("pm", 'company idea add "pm played back the answers"')
        d = self.dispatcher()
        self.prod.api("POST", "/api/waiting/%s/answer" % q1["id"], {"text": "Weekly"})
        self.settle(d, 3)
        self.assertEqual(self.prod.started(), [], "half a round starts nothing")
        hs = [h for h in held(self.prod, out=self.last) if h.get("role") == "pm"]
        self.assertTrue(hs, self.last)
        self.assertIn("waiting for 1 more answers", hs[0]["why"])
        self.prod.api("POST", "/api/waiting/%s/answer" % q2["id"], {"text": "Email"})
        self.run_until(d, self.ended_with("ok"))
        self.settle(d, 3)
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("answer", "pm")])
        prompt = self.prod.calls("pm")[0]["prompt"]
        for q, a in ((q1, "Weekly"), (q2, "Email")):
            self.assertIn(q["id"], prompt)
            self.assertIn(q["question"], prompt)
            self.assertIn(a, prompt)
        # a later question, answered later: a new start with only it
        q3 = self.ask("Who else gets it?", it["id"])
        self.prod.api("POST", "/api/waiting/%s/answer" % q3["id"], {"text": "Only me"})
        self.run_until(d, self.ended_with("ok", 2))
        self.assertEqual(len(self.prod.started()), 2)
        p2 = self.prod.calls("pm")[1]["prompt"]
        self.assertIn(q3["id"], p2)
        self.assertNotIn(q1["id"], p2)

    def test_ac9_enough_ends_the_round(self):
        """dispatcher AC9 — "Enough, write the SPEC" answers the pm's open questions and starts the pm once"""
        it = self.idea()
        q1 = self.ask("Daily or weekly?", it["id"])
        q2 = self.ask("Email or console?", it["id"])
        other = self.ask("Which branch?", it["id"], who="lead")
        self.prod.on("pm", 'company idea add "pm writes the SPEC"')
        st, obj = self.prod.api("POST", "/api/items/%s/questions/end" % it["id"])
        self.assertEqual(st, 200, obj)
        for q in (q1, q2):
            d = self.prod.decisions(id=q["id"])[0]
            self.assertEqual((d["state"], d["by"]), ("answered", "ceo"))
        self.assertEqual(self.prod.decisions(id=other["id"])[0]["state"], "open", "only the pm's questions")
        with self.prod.open() as p:
            answers = [r["data"] for r in p.cx.execute(
                "SELECT data FROM events WHERE type = 'waiting.answered' AND item IN (?, ?)", (q1["id"], q2["id"]))]
        self.assertTrue(all(ENOUGH in a for a in answers), answers)
        self.assertEqual(state_cmds.ENOUGH, ENOUGH)
        st, obj = self.prod.api("POST", "/api/items/%s/questions/end" % it["id"])
        self.assertEqual(st, 409, obj)
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        self.settle(d, 3)
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in self.prod.started()], [("answer", "pm")])
        self.assertIn("Enough questions:", self.prod.calls("pm")[0]["prompt"])

    def test_ac9_questions_without_an_item_are_not_grouped(self):
        """dispatcher AC9 — questions about no item are each alone: one answer starts the asker without waiting"""
        with self.prod.open() as p:
            q1 = state_cmds.ask(p, "ceo", "Which logo?", "pm", why="it sets the header")
            q2 = state_cmds.ask(p, "ceo", "Which font?", "pm")
        self.prod.on("pm", 'company idea add "pm noted the answer"')
        d = self.dispatcher()
        self.prod.api("POST", "/api/waiting/%s/answer" % q1["id"], {"text": "The round one"})
        self.run_until(d, self.ended_with("ok"))
        self.settle(d, 3)
        st = self.prod.started()
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in st], [("answer", "pm")])
        self.assertNotIn(q2["id"], self.prod.calls("pm")[0]["prompt"])
        self.assertEqual(self.prod.decisions(id=q2["id"])[0]["state"], "open")

    def test_ac9_spec_changes_asked_start_the_pm(self):
        """dispatcher AC9 — a SPEC answered with changes (not approved) starts the pm again with the CEO's words"""
        self.prod.feature("spec")
        with self.prod.open() as p:
            dec = state_cmds.ask(p, "ceo", "Approve the SPEC of demo?", "pm", about=FID, kind="spec")
        self.prod.on("pm", 'company idea add "pm reworks the SPEC"')
        st, obj = self.prod.api("POST", "/api/waiting/%s/answer" % dec["id"], {"text": "Drop the export, keep it short"})
        self.assertEqual(st, 200, obj)
        d = self.dispatcher()
        self.run_until(d, self.ended_with("ok"))
        self.settle(d, 3)
        self.assertEqual([(s["data"]["rule"], s["data"]["role"]) for s in self.prod.started()], [("answer", "pm")])
        self.assertIn("Drop the export, keep it short", self.prod.calls("pm")[0]["prompt"])
        self.assertEqual(self.prod.calls("lead"), [], "changes asked is not an approval")

    # ---------- kit texts and strings ----------
    def test_ac9_kit_texts(self):
        """dispatcher AC9 — the pm role file, the SPEC template and COMPANY.md say the questions come first"""
        read = lambda *p: open(os.path.join(kit.KIT, "company", *p), encoding="utf-8").read()  # noqa: E731
        pm = read("roles", "pm.md")
        self.assertIn("**Questions first.**", pm)
        self.assertIn("One question per decision", pm)
        self.assertIn("--why", pm)
        self.assertIn("Enough questions:", pm)
        self.assertLess(pm.index("**Questions first.**"), pm.index("## Your job") + 200,
                        "Questions first is the first bullet of Your job")
        spec = read("templates", "SPEC.md")
        self.assertIn("## CEO's answers", spec)
        self.assertLess(spec.index("## CEO's answers"), spec.index("## Acceptance criteria"),
                        "CEO's answers come before the acceptance criteria")
        company = read("COMPANY.md")
        self.assertIn("- **Questions first**", company)
        self.assertLess(company.index("- **Features**"), company.index("- **Questions first**"))
        self.assertLess(company.index("- **Questions first**"), company.index("## Models and tools"),
                        "Questions first is in § How work flows")

    def test_ac9_strings_in_both_languages(self):
        """dispatcher AC9 — why, pick, round, Enough and "Send, no questions" exist in English and Arabic"""
        en, ar = i18n("en"), i18n("ar")
        for k in ("waiting.why", "waiting.pick", "waiting.round", "waiting.enough", "work.to_pm_skip"):
            self.assertTrue(en.get(k), "en " + k)
            self.assertTrue(ar.get(k), "ar " + k)
            self.assertNotEqual(en[k], ar[k], k)
        self.assertIn("{role}", en["waiting.pick"])
        self.assertIn("{title}", en["waiting.round"])


if __name__ == "__main__":
    unittest.main()
