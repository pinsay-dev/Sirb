"""Work folder 2026-11-30-company-waiting-answered: the CEO answered three lead decisions and the console still said
"Waiting for you 1" over three "Answered" cards, and cut card text mid-phrase.
- The list as data (ui/lib/waiting.js waitingModel, run in node): an answered item leaves the waiting list and every
  count at once, even while a re-read still returns it, and shows in the Answered strip.
- The card text (ui/lib/text.js cutAtWord): cut at a word with "…", never mid-word, inside `code` or after "/" ";".
- The server, v1 (board lines) and v2 (decisions): each answer takes the item off /api/waiting at once, so the count
  the console shows matches what is left."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
UI = os.path.realpath(os.path.join(HERE, "..", "..", "ui"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import state  # noqa: E402
import state_cmds  # noqa: E402

SCRIPT = r"""
const ui = process.argv[1];
const { waitingModel } = await import(`file://${ui}/lib/waiting.js`);
const text = await import(`file://${ui}/lib/text.js`);
const W = [
  { id: "a", kind: "other" }, { id: "b", kind: "other" }, { id: "c", kind: "other" },
  { id: "s", kind: "spec" }, { id: "k", kind: "blocked" }, { id: "x", kind: "odd" },
];
const ids = (l) => l.map((w) => w.id);
const out = {};
const m0 = waitingModel(W, new Map());
out.none = { counts: m0.counts, open: ids(m0.open), done: m0.done.length };
const ans = new Map();
ans.set("a", { state: "answered", it: W[0] });
const m1 = waitingModel(W, ans);
out.one = { counts: m1.counts, open: ids(m1.open), done: m1.done.map((d) => d.it.id) };
ans.set("b", { state: "answered", it: W[1] });
ans.set("s", { state: "approved", it: W[3] });
// a re-read that no longer returns a and s (they left the board) but still returns b (answered, not yet re-read)
const m2 = waitingModel(W.filter((w) => w.id !== "a" && w.id !== "s"), ans, "other");
out.two = { counts: m2.counts, open: ids(m2.open), list: ids(m2.list), done: m2.done.map((d) => [d.it.id, d.state]) };
// the screenshot: three lead decisions, all answered, the last one still returned by the server
const L = [{ id: "d1", kind: "other" }, { id: "d2", kind: "other" }, { id: "d3", kind: "other" }];
const all = new Map(L.map((w) => [w.id, { state: "answered", it: w }]));
const m3 = waitingModel([L[2]], all);
out.shot = { counts: m3.counts, open: ids(m3.open), done: m3.done.length };
out.empty = waitingModel(undefined, undefined).counts;
const LONG1 = "Pick the font licence for the Arabic glyphs: Thmanyah (custom, paid) or Noto Sans Arabic under the " +
  "SIL OFL / ML Kit / on-device text recognition for the camera flow, and say whether the plan can move it to phase 8; " +
  "the lead holds phase 7 until you answer.";
const LONG2 = "Use `company/lib/very_long_module_name_for_testing.py` and " + "word ".repeat(40) + "`a b c d e f g h`";
out.cut = [LONG1, LONG2, "short line", "x".repeat(400)].map((s) => [s, text.cutAtWord(s, 120)]);
out.cut220 = text.cutAtWord(LONG1, 220);
out.plain = text.plainMd("a **b** `c` d");
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WaitingModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, UI], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.out = json.loads(r.stdout)

    def test_counts_without_answers(self):
        o = self.out["none"]
        self.assertEqual(o["counts"], {"all": 6, "spec": 1, "blocked": 1, "other": 4})  # an unknown kind is "other"
        self.assertEqual(o["done"], 0)

    def test_an_answered_item_leaves_the_list_and_every_count_at_once(self):
        o = self.out["one"]
        self.assertEqual(o["counts"], {"all": 5, "spec": 1, "blocked": 1, "other": 3})
        self.assertNotIn("a", o["open"])
        self.assertEqual(o["done"], ["a"])

    def test_answered_strip_newest_first_and_filter(self):
        o = self.out["two"]
        self.assertEqual(o["counts"], {"all": 3, "spec": 0, "blocked": 1, "other": 2})
        self.assertEqual(o["open"], ["c", "k", "x"])
        self.assertEqual(o["list"], ["c", "x"])
        self.assertEqual(o["done"], [["s", "approved"], ["b", "answered"], ["a", "answered"]])

    def test_the_screenshot_three_answered_count_zero(self):
        o = self.out["shot"]
        self.assertEqual(o["counts"]["all"], 0)
        self.assertEqual(o["open"], [])
        self.assertEqual(o["done"], 3)
        self.assertEqual(self.out["empty"], {"all": 0, "spec": 0, "blocked": 0, "other": 0})

    def test_cut_at_a_word_with_an_ellipsis(self):
        for src, c in self.out["cut"]:
            with self.subTest(src=src[:30]):
                if len(src) <= 120:
                    self.assertEqual(c, {"text": src, "cut": False})
                    continue
                self.assertTrue(c["cut"])
                t = c["text"]
                self.assertTrue(t.endswith("…"), t)
                head = t[:-1]
                self.assertLessEqual(len(head), 120)
                self.assertTrue(src.startswith(head), t)
                self.assertNotRegex(head, r"[\s/;,:·(\-]$")         # never "… ML Kit /", "… phase 8;"
                self.assertEqual(head.count("`") % 2, 0, t)        # never inside a code span
                if " " in src[:120]:
                    self.assertIn(src[len(head)], " /;,:·(-", t)   # the cut is at a word break, not mid-word

    def test_cut_of_the_reported_card(self):
        c = self.out["cut220"]
        self.assertTrue(c["cut"])
        self.assertFalse(c["text"][:-1].endswith(("/", ";")), c["text"])
        self.assertEqual(self.out["plain"], "a b c d")


class WiringTest(unittest.TestCase):
    def read(self, rel):
        with open(os.path.join(UI, rel), encoding="utf-8") as f:
            return f.read()

    def test_command_center_counts_through_the_model(self):
        src = self.read("views/command.js")
        self.assertIn("waitingModel(st.waiting, st.answered, st.filter)", src)
        self.assertIn("fmtNumber(m.counts.all)", src)                   # the title count
        self.assertNotIn("fmtNumber(st.waiting.length)", src)
        self.assertEqual(src.count("floor.update(st.overview, waitingModel(st.waiting, st.answered).open)"), 2)
        self.assertIn("answeredStrip(m.done)", src)
        self.assertIn("cutAtWord(text, CUT)", src)
        self.assertIn("data-expand", src)

    def test_card_text_is_not_clamped_mid_phrase(self):
        css = self.read("styles/views.css")
        rule = re.search(r"\.wait-card__text \{[^}]*\}", css).group(0)
        self.assertNotIn("line-clamp", rule)
        for k in ("waiting.more", "waiting.less", "waiting.answered_title"):
            for lang in ("en", "ar"):
                self.assertIn(k, json.loads(self.read(f"i18n/{lang}.json")))


def call(root, name, method, path, body=None):
    return api.handle(root, name, 8795, method, path, {}, json.dumps(body).encode() if body is not None else b"")


class V1ServerTest(unittest.TestCase):
    """A v1 company (state in files, as the start wizard makes it): three lead decisions on the board."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-wans-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        c = os.path.join(self.root, "company")
        os.makedirs(c)
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {}\n")
        with open(os.path.join(c, "STATUS.md"), "w") as f:
            f.write("# Status\n\n## Waiting for CEO\n"
                    "- 2026-11-30 lead · Font: Thmanyah or Noto?\n"
                    "- 2026-11-30 lead · OCR: ML Kit or Tesseract?\n"
                    "- 2026-11-30 lead · Phase 8 now or later?\n\n## Roles\n")

    def test_each_answer_leaves_waiting_at_once(self):
        st, w = call(self.root, "Demo", "GET", "/api/waiting")
        self.assertEqual((st, len(w)), (200, 3))
        for n, it in enumerate(w, 1):
            st, body = call(self.root, "Demo", "POST", "/api/waiting/%s/answer" % it["id"], {"text": "first"})
            self.assertEqual(st, 200, body)
            st, left = call(self.root, "Demo", "GET", "/api/waiting")
            self.assertEqual([x["id"] for x in left], [x["id"] for x in w[n:]])
        self.assertEqual(len(os.listdir(os.path.join(self.root, "company", "handoffs"))), 3)


class V2ServerTest(unittest.TestCase):
    """A v2 company: three open CEO decisions from the lead."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="company-wans2-"))
        self.data = os.path.realpath(tempfile.mkdtemp(prefix="company-wans2-data-"))
        self.name = "Wans " + os.path.basename(self.root)[-8:]
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write("product: %s\nlead_family: claude\nproviders: [claude]\nroles: {lead: {}}\nstate: v2\n" % self.name)
        state.set_data_dir(self.name, self.data)
        os.makedirs(os.path.join(self.data, "events"))
        self.p = state.Product(self.name, {"product": self.name, "roles": {"lead": {}}, "state": "v2"})

    def tearDown(self):
        self.p.close()
        try:
            os.remove(state.db_path(self.name))
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def test_each_answer_leaves_waiting_at_once(self):
        ds = [state_cmds.ask(self.p, "ceo", q, "lead") for q in ("Font?", "OCR?", "Phase 8?")]
        st, w = call(self.root, self.name, "GET", "/api/waiting")
        self.assertEqual([x["id"] for x in w], [d["id"] for d in ds])
        for n, d in enumerate(ds, 1):
            st, body = call(self.root, self.name, "POST", "/api/waiting/%s/answer" % d["id"], {"text": "first"})
            self.assertEqual((st, body.get("state")), (200, "answered"), body)
            st, left = call(self.root, self.name, "GET", "/api/waiting")
            self.assertEqual([x["id"] for x in left], [x["id"] for x in ds[n:]])
        st, again = call(self.root, self.name, "POST", "/api/waiting/%s/answer" % ds[0]["id"], {"text": "x"})
        self.assertEqual(st, 409)                                        # an answered item is not open any more


if __name__ == "__main__":
    unittest.main()
