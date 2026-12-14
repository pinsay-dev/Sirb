"""QA-BUG-01: the console's pluralized counts agree with the number in Arabic, through
ui/lib/i18n.js tn() and the setup.review.guesses.<plural category> keys; and notices keep their icon beside the
text. Runs the real i18n.js in node (skipped when node is not installed)."""
import json
import os
import shutil
import subprocess
import unittest

UI = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "ui"))

SCRIPT = r"""
import fs from "node:fs";
const ui = process.argv[1];
globalThis.document = { documentElement: {} };
globalThis.fetch = async (u) => ({ ok: true, json: async () => JSON.parse(fs.readFileSync(`${ui}/${u}`, "utf8")) });
const i18n = await import(`file://${ui}/lib/i18n.js`);
const out = {};
for (const l of ["en", "ar"]) {
  await i18n.loadLocale(l);
  out[l] = Object.fromEntries([1, 2, 3, 5, 10, 11, 20, 30, 99, 100, 101].map((n) => [n, i18n.tn("setup.review.guesses", n)]));
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class DayCountTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, UI], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.out = json.loads(r.stdout)

    def test_arabic_agrees_with_the_number(self):
        self.assertEqual(self.out["ar"], {
            "1": "أُبقي اقتراح واحد كما هو", "2": "أُبقي اقتراحان كما هما",
            "3": "أُبقي 3 اقتراحات كما هي", "5": "أُبقي 5 اقتراحات كما هي", "10": "أُبقي 10 اقتراحات كما هي",
            "11": "أُبقي 11 اقتراحًا كما هي", "20": "أُبقي 20 اقتراحًا كما هي", "30": "أُبقي 30 اقتراحًا كما هي", "99": "أُبقي 99 اقتراحًا كما هي",
            "100": "أُبقي 100 اقتراحات كما هي", "101": "أُبقي 101 اقتراحات كما هي",
        })

    def test_english(self):
        self.assertEqual(self.out["en"]["1"], "one suggestion kept as it is")
        for n in ("2", "3", "5", "11", "20", "100"):
            self.assertEqual(self.out["en"][n], f"{n} suggestions kept as they are")

    def test_the_callers_use_tn(self):
        with open(os.path.join(UI, "views/setup.js"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('tn("setup.review.guesses", ', src)
        self.assertNotIn('t("setup.review.guesses"', src)


class NoticeIconTest(unittest.TestCase):
    def test_the_notice_text_shrinks_beside_its_icon(self):
        with open(os.path.join(UI, "styles", "views.css"), encoding="utf-8") as f:
            css = f.read()
        self.assertIn(".notice .icon { inline-size: 18px; block-size: 18px; flex: none; }", css)
        self.assertIn(".notice > .icon + span { flex: 1 1 12rem; }", css)


if __name__ == "__main__":
    unittest.main()
