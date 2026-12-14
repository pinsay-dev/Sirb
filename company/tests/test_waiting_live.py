"""Work folder 2026-11-30-company-waiting-answered, the bug+change run:
- QA-BUG-02: after the console wizard's Create, the same `company serve` starts the watcher, the live stream and the
  dispatcher (no restart): GET /api/stream is 200 and the dispatcher ticks when turned on. The Review step's refused
  folder comes with a code the page says in its own language.
- Item 4: screens follow the company with no page reload (ctx.autoRefresh; the v1 command center re-reads in 5 s).
- Item 5: an answer can be a question: it closes the decision, the asker is told to reply (`company reply`), the
  reply opens a new decision in the same thread and /api/waiting carries the earlier turns.
- Item 6: a decision with several questions is split on the card (ui/lib/text.js splitQuestions), each with its
  default and its own answer box; the kit tells roles to ask with the full questions, never "explained in chat".
Throwaway HOME, COMPANY_STATE_DIR, COMPANY_DATA_HOME and folders only; consoles on free ports.
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
UI = os.path.join(KIT, "ui")
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import datarepo  # noqa: E402
import dispatch  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402


def read(rel):
    with open(os.path.join(KIT, rel), encoding="utf-8") as f:
        return f.read()


def call(root, name, method, path, body=None):
    return api.handle(root, name, 8795, method, path, {}, json.dumps(body).encode() if body is not None else b"")


class LiveAfterCreate(unittest.TestCase):
    """QA-BUG-02 on a real `company serve` (subprocess, free port): Create, then live with no restart."""

    def setUp(self):
        import qa_windows_kit as k
        from test_qa_one_family import Console
        from test_qa_start_ui import SYS_PATH
        self.k, self.Console = k, Console
        self.box = os.path.realpath(k.tmp("wlive-"))
        self.addCleanup(k.rm, self.box)
        home = os.path.join(self.box, "home")
        os.makedirs(os.path.join(home, ".claude"))
        fakebin = k.fake_tools(os.path.join(self.box, "fakebin"))
        self.e = k.env(home, extra={"PATH": fakebin + os.pathsep + SYS_PATH, "COMPANY_DISPATCH_TICK_S": "1",
                                    "COMPANY_DATA_HOME": os.path.join(self.box, "data")})
        self.p = os.path.join(self.box, "nova")
        os.makedirs(self.p)
        k.git("init", "-q", "-b", "main", self.p, e=self.e)
        k.git("commit", "-q", "--allow-empty", "-m", "init", cwd=self.p, e=self.e)

    def test_create_makes_the_same_server_live(self):
        from test_qa_start_v2_default import stream_status
        c = self.Console(self.p, self.e)
        self.addCleanup(c.close)
        self.assertEqual(stream_status(c), 204)                    # no company yet: nothing live
        st, setup = c.api("GET", "setup")
        self.assertEqual(st, 200, setup)
        st, bad = c.api("GET", "setup/data?product=Nova&data=" + self.p)
        self.assertEqual((bad["problem_code"], bad["problem_args"]["path"]), ("project", os.path.realpath(self.p)))
        self.assertIn("is the project or holds it", bad["problem"])  # the English text stays for the CLI
        st, out = c.api("POST", "setup/create", {"product": "Nova", "providers": ["claude"], "lead_family": "claude",
                                                 "product_md": None, "roles": {}})
        self.assertEqual((st, out.get("state")), (200, "v2"), out)
        self.assertEqual(stream_status(c), 200)                    # the same server, no restart
        st, d = c.api("PUT", "dispatch", {"mode": "on"})
        self.assertEqual(st, 200, d)
        t0 = time.time()
        while time.time() - t0 < 15 and not d.get("alive"):
            time.sleep(0.5)
            st, d = c.api("GET", "dispatch")
        self.assertTrue(d.get("alive"), d)
        c.api("PUT", "dispatch", {"mode": "off"})


class RefusedFolderCodes(unittest.TestCase):
    def test_every_code_has_text_in_both_languages(self):
        en, ar = (json.loads(read("ui/i18n/%s.json" % l)) for l in ("en", "ar"))
        for code in datarepo.PROBLEMS:
            self.assertIn("setup.data.problem." + code, en)
            self.assertIn("setup.data.problem." + code, ar)
            self.assertRegex(ar["setup.data.problem." + code], "[\u0600-\u06FF]")
            self.assertEqual(set(__import__("re").findall(r"\{(\w+)\}", ar["setup.data.problem." + code])),
                             set(__import__("re").findall(r"\{(\w+)\}", en["setup.data.problem." + code])))

    def test_codes_and_english_text_agree(self):
        root = tempfile.mkdtemp(prefix="wlive-root-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        f = os.path.join(root, "..", os.path.basename(root) + "-file")
        open(f, "w").close()
        self.addCleanup(os.remove, f)
        for path, code in ((root, "project"), (f, "file"), ("", "empty"), (os.path.join(root + "-new"), None)):
            got = datarepo.check_new_code("Nova", path, root)
            self.assertEqual(got and got[0], code)
            self.assertEqual(datarepo.check_new("Nova", path, root),
                             None if got is None else datarepo.PROBLEMS[got[0]].format(**got[1]))

    def test_review_step_says_it_in_the_page_language(self):
        s = read("ui/views/setup.js")
        self.assertIn("setup.data.problem.${w.problem_code}", s)


class Wiring(unittest.TestCase):
    def test_server_goes_live_after_create(self):
        s = read("company/lib/progress_serve.py")
        self.assertIn("def go_live(self, cfg)", s)
        self.assertIn('method == "POST" and status == 200 and p.endswith("setup/create")', s)  # home only (one console)
        self.assertIn("srv.go_live(dispatch.load_cfg(srv.root))", s)
        self.assertIn("srv.go_live(cfg or {})", s)

    def test_page_goes_live_after_create(self):
        s = read("ui/app.js")
        self.assertIn("function goLive()", s)
        self.assertRegex(s, r"async function refreshMeta\(\) \{[\s\S]{0,200}goLive\(\);[\s\S]{0,40}paintNav\(\)")

    def test_screens_refresh_by_themselves(self):
        self.assertIn("autoRefresh", read("ui/app.js"))
        for v in ("runs", "team", "usage", "start"):
            self.assertIn("ctx.autoRefresh(", read("ui/views/%s.js" % v), v)
        self.assertIn("const EVERY_MS = 5000;", read("ui/views/command.js"))
        for v in ("work", "command"):
            self.assertIn("ctx.onChange(", read("ui/views/%s.js" % v), v)

    def test_kit_says_full_questions_and_reply(self):
        for rel in ("company/COMPANY.md", "company/roles/lead.md", "company/roles/pm.md", "company/templates/DISPATCH.md"):
            s = read(rel)
            self.assertIn("explained in chat", s, rel)
            self.assertIn("company reply <d-id>", s, rel)


class _V2(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="wlive-v2-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="wlive-v2-data-"))
        self.name = "Wlive " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        self.cfg = {"product": self.name, "lead_family": "claude", "providers": ["claude"],
                    "roles": {"lead": {}, "pm": {}}, "state": "v2"}
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            json.dump(self.cfg, f)
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        self.p = state.Product(self.name, self.cfg)

    def tearDown(self):
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)


class AnswerIsAQuestion(_V2):
    def test_thread_round_trip(self):
        d1 = state_cmds.ask(self.p, "ceo", "Font: Noto or IBM Plex?", "lead")
        st, body = call(self.root, self.name, "POST", "/api/waiting/%s/answer" % d1["id"],
                        {"text": "Which one reads better in Arabic?"})
        self.assertEqual(st, 200, body)
        st, w = call(self.root, self.name, "GET", "/api/waiting")
        self.assertEqual(w, [])                                    # it leaves Waiting for you at once
        self.assertTrue(state_cmds._asked(self.p, d1["id"]))      # ends in "?": a question back
        # the dispatcher starts the lead with the answer and tells it to reply in the thread
        trig = [t for t in dispatch.rules(self.p, self.root, self.cfg) if t["rule"] == "answer"]
        self.assertEqual(len(trig), 1)
        self.assertIn("company reply", trig[0]["what"])
        self.assertIn(d1["id"], trig[0]["what"])
        # the lead replies; the item comes back with the thread
        d2 = state_cmds.reply(self.p, d1["id"], "Noto: wider Arabic coverage. Keep Noto?", "lead")
        self.assertEqual((d2["to_role"], d2["from_role"]), ("ceo", "lead"))
        st, w = call(self.root, self.name, "GET", "/api/waiting")
        self.assertEqual([x["id"] for x in w], [d2["id"]])
        it = w[0]
        self.assertTrue(it["reply"])
        self.assertEqual([(x["who"], x["turn"], x["text"]) for x in it["thread"]],
                         [("lead", "question", "Font: Noto or IBM Plex?"),
                          ("ceo", "answer", "Which one reads better in Arabic?")])
        # the CEO settles it: no reply asked for
        st, body = call(self.root, self.name, "POST", "/api/waiting/%s/answer" % d2["id"], {"text": "Yes, Noto."})
        self.assertEqual(st, 200, body)
        self.assertFalse(state_cmds._asked(self.p, d2["id"]))

    def test_explicit_flags(self):
        d = state_cmds.ask(self.p, "ceo", "Ship it?", "lead")
        st, body = call(self.root, self.name, "POST", "/api/waiting/%s/answer" % d["id"],
                        {"text": "Tell me the risks first", "asks": True})
        self.assertEqual(st, 200, body)
        self.assertTrue(state_cmds._asked(self.p, d["id"]))
        d = state_cmds.ask(self.p, "ceo", "Name?", "lead")
        state_cmds.answer(self.p, d["id"], "Why not Nova?", "ceo", asks=False)
        self.assertFalse(state_cmds._asked(self.p, d["id"]))
        d = state_cmds.ask(self.p, "ceo", "Arabic?", "lead")
        state_cmds.answer(self.p, d["id"], "لماذا؟", "ceo")
        self.assertTrue(state_cmds._asked(self.p, d["id"]))
        st, body = call(self.root, self.name, "POST", "/api/waiting/%s/answer" % state_cmds.ask(
            self.p, "ceo", "x?", "lead")["id"], {"text": "y", "asks": "yes"})
        self.assertEqual(st, 400)

    def test_reply_needs_an_answered_decision(self):
        d = state_cmds.ask(self.p, "ceo", "Open one?", "lead")
        with self.assertRaises(state.StateError):
            state_cmds.reply(self.p, d["id"], "more", "lead")

    def test_cli_answer_question_and_reply(self):
        import argparse
        ap = argparse.ArgumentParser()
        sub = ap.add_subparsers(dest="cmd")
        state_cmds.add_parsers(sub)
        d = state_cmds.ask(self.p, "ceo", "Deploy Friday?", "lead")
        a = ap.parse_args(["answer", d["id"], "What breaks if we wait", "--question", "--as", "ceo"])
        self.assertEqual(state_cmds.cli(a, self.root, self.cfg), 0)
        self.assertTrue(state_cmds._asked(self.p, d["id"]))
        a = ap.parse_args(["reply", d["id"], "Nothing breaks. Wait?", "--as", "lead"])
        self.assertEqual(state_cmds.cli(a, self.root, self.cfg), 0)
        w = call(self.root, self.name, "GET", "/api/waiting")[1]
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["thread"][-1]["text"], "What breaks if we wait")


class V1QuestionBack(unittest.TestCase):
    def test_v1_handoff_says_reply(self):
        root = tempfile.mkdtemp(prefix="wlive-v1-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", root], check=True)
        c = os.path.join(root, "company")
        os.makedirs(c)
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {}\n")
        with open(os.path.join(c, "STATUS.md"), "w") as f:
            f.write("# Status\n\n## Waiting for CEO\n- 2026-11-30 lead · Font: Thmanyah or Noto?\n\n## Roles\n")
        w = call(root, "Demo", "GET", "/api/waiting")[1]
        st, body = call(root, "Demo", "POST", "/api/waiting/%s/answer" % w[0]["id"], {"text": "Which is cheaper?"})
        self.assertEqual(st, 200, body)
        with open(os.path.join(root, "company", body["handoff"])) as f:
            self.assertIn("question back", f.read())


SCRIPT = r"""
const ui = process.argv[1];
const t = await import(`file://${ui}/lib/text.js`);
const out = {};
out.lines = t.splitQuestions("MVP plan: 6 open questions\n1. Font: Noto or IBM Plex? (default: Noto)\n2) ML Kit on device? Default: yes\n3. Phase 8 now or later");
out.inline = t.splitQuestions("Two things: 1. Use Postgres? (default Postgres) 2. Deploy on Fly? (الافتراضي: نعم)");
out.one = t.splitQuestions("Use v2 for the app 1.5 in 2026?");
out.single = t.splitQuestions("Only 1. one");
out.skip = t.splitQuestions("1. a\n3. b");
out.join = t.joinAnswers(out.lines.questions, ["IBM Plex", "", ""]);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SplitQuestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, UI], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.out = json.loads(r.stdout)

    def test_numbered_lines_with_defaults(self):
        o = self.out["lines"]
        self.assertEqual(o["intro"], "MVP plan: 6 open questions")
        self.assertEqual([(q["n"], q["text"], q["default"]) for q in o["questions"]],
                         [(1, "Font: Noto or IBM Plex?", "Noto"), (2, "ML Kit on device?", "yes"),
                          (3, "Phase 8 now or later", None)])

    def test_inline_list_and_arabic_default(self):
        o = self.out["inline"]
        self.assertEqual([(q["text"], q["default"]) for q in o["questions"]],
                         [("Use Postgres?", "Postgres"), ("Deploy on Fly?", "نعم")])

    def test_one_question_is_not_split(self):
        self.assertIsNone(self.out["one"])
        self.assertIsNone(self.out["single"])
        self.assertIsNone(self.out["skip"])

    def test_answers_join_with_the_default_kept(self):
        self.assertEqual(self.out["join"], "1. IBM Plex\n2. default: yes\n3. -")

    def test_card_wiring(self):
        s = read("ui/views/command.js")
        for x in ("splitQuestions(line.rest)", "data-send-qs", "threadHtml(it)", "waiting.replied"):
            self.assertIn(x, s)
        en, ar = (json.loads(read("ui/i18n/%s.json" % l)) for l in ("en", "ar"))
        for k in ("waiting.replied", "waiting.thread", "waiting.you", "waiting.keep_default",
                  "waiting.your_answer", "waiting.send_answers"):
            self.assertIn(k, en)
            self.assertIn(k, ar)


if __name__ == "__main__":
    unittest.main()
