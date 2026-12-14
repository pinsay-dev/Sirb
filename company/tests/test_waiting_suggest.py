"""T07: questions with suggested answers. sections.py (a file section's questions), GET /api/waiting's `section`,
the text.js helpers the suggestion chips and "Accept all suggestions" use (node), and the checkbox being gone."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
UI = os.path.join(ROOT, "ui")
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import sections  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402

PLAN = ("# Plan\n\n## Open questions\n\n1. Which font? (default: Plex)\n2. Ship the beta\n   now? (default: yes)\n\n"
        "## Next\n\n- later\n")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class SectionsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="company-sect-")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.f = os.path.join(self.d, "PLAN.md")
        write(self.f, PLAN)

    def test_questions_with_defaults(self):
        q = sections.questions(self.f, "open-questions")
        self.assertEqual(q["title"], "Open questions")
        self.assertEqual([(x["n"], x["text"], x["default"]) for x in q["questions"]],
                         [(1, "Which font?", "Plex"), (2, "Ship the beta now?", "yes")])
        self.assertEqual(sections.questions(self.f, "Open Questions")["questions"][0]["n"], 1)

    def test_none_and_missing(self):
        write(self.f, "## Open questions\n\nnone\n\n## Next\n- x\n")
        self.assertIsNone(sections.questions(self.f, "open-questions"))
        self.assertIsNone(sections.questions(self.f, "nope"))
        self.assertIsNone(sections.questions(os.path.join(self.d, "gone.md"), "x"))

    def test_bullets(self):
        write(self.f, "# T\n## Qs\n- A? (default: a)\n- B?\n")
        q = sections.questions(self.f, "qs")
        self.assertEqual([x["default"] for x in q["questions"]], ["a", None])

    def test_find(self):
        self.assertEqual(sections.find("work/x/PLAN.md#open-questions", "Q"), ("work/x/PLAN.md", "open-questions"))
        self.assertEqual(sections.find("work/x/PLAN.md", "Answer § Open questions. Thanks"),
                         ("work/x/PLAN.md", "Open questions"))
        self.assertIsNone(sections.find("work/x/PLAN.md", "no section"))
        self.assertIsNone(sections.find(None, "§ X"))


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-sugg-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="company-sugg-data-"))
        self.name = "Sugg " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        write(os.path.join(self.root, "company", "company.yml"),
              "product: %s\nlead_family: claude\nproviders: [claude]\nroles: {lead: {}}\nstate: v2\n" % self.name)
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        write(os.path.join(self.data, "work", "f1", "PLAN.md"), PLAN)
        write(os.path.join(self.root, "secret.md"), PLAN)
        self.p = state.Product(self.name, {"product": self.name, "roles": {"lead": {}}, "state": "v2"})

    def tearDown(self):
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def waiting(self):
        st, w = api.handle(self.root, self.name, 8795, "GET", "/api/waiting", {}, b"")
        self.assertEqual(st, 200)
        return w

    def test_section_on_a_decision(self):
        state_cmds.ask(self.p, "ceo", "Answer the plan's open questions", "lead", href="work/f1/PLAN.md#open-questions")
        s = self.waiting()[0]["section"]
        self.assertEqual(s["file"], "work/f1/PLAN.md")
        self.assertEqual([q["default"] for q in s["questions"]], ["Plex", "yes"])

    def test_no_section_and_no_escape(self):
        state_cmds.ask(self.p, "ceo", "Plain?", "lead")
        state_cmds.ask(self.p, "ceo", "Escape?", "lead", href="../../../etc/passwd#x")
        state_cmds.ask(self.p, "ceo", "Abs?", "lead", href=os.path.join(self.root, "secret.md") + "#open-questions")
        self.assertTrue(all("section" not in w for w in self.waiting()[:2]))
        self.assertEqual(sections.questions(os.path.join(self.root, "secret.md"), "open-questions")["title"], "Open questions")


SCRIPT = r"""
const ui = process.argv[1];
const t = await import(`file://${ui}/lib/text.js`);
const qs = t.splitQuestions("Intro 1. Font? (default: Plex) 2. Beta? (default: yes)");
console.log(JSON.stringify({
  one: t.defaultOf("Ship it now? (default: yes)"), none: t.defaultOf("Ship it now?"),
  all: t.joinAnswers(qs.questions, qs.questions.map((q) => q.default)),
}));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class NodeTest(unittest.TestCase):
    def test_defaults_and_accept_all_answer(self):
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, UI], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout)
        self.assertEqual(o["one"], {"text": "Ship it now?", "default": "yes"})
        self.assertIsNone(o["none"]["default"])
        self.assertEqual(o["all"], "1. Plex\n2. yes")


class WiringTest(unittest.TestCase):
    def test_checkbox_gone_and_wired(self):
        for dp, _, fs in os.walk(UI):
            for f in fs:
                if f.endswith((".js", ".css", ".json", ".html")):
                    s = open(os.path.join(dp, f), encoding="utf-8").read()
                    self.assertNotIn("answer-asks", s, f)
                    self.assertNotIn("answer.asks", s, f)
        s = open(os.path.join(UI, "views", "command.js"), encoding="utf-8").read()
        for x in ("data-sug", "data-use-def", "data-accept-all", "it.section"):
            self.assertIn(x, s)
        for l in ("en", "ar"):
            d = json.load(open(os.path.join(UI, "i18n", l + ".json"), encoding="utf-8"))
            for k in ("waiting.use_suggestion", "waiting.accept_all", "waiting.accept_all_confirm",
                      "waiting.accept_all_done", "waiting.from_section"):
                self.assertIn(k, d)


if __name__ == "__main__":
    unittest.main()
