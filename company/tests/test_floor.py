"""The live floor (work folder 2026-11-18-company-live-floor, PLAN decisions 6–13): ui/views/floor.js reads
/api/desks and the stream only on a v2 product, queues at most 5 arcs, never rebuilds the svg on a poll, keeps one
frame loop, and the full view is `#/command?full` with nothing scrolling. The browser check (phase 2 run) covers the
drawing itself; these pin the contract in the source."""
import os
import re
import unittest

UI = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "ui"))


def read(*p):
    with open(os.path.join(UI, *p), encoding="utf-8") as f:
        return f.read()


class FloorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = read("views", "floor.js")
        cls.css = read("styles", "floor.css")

    def test_constants(self):
        for name, value in (("ARC_MAX", "5"), ("WALL_MS", "5000"), ("TRAIL_MIN_MS", "2000"), ("DESKS_MS", "15000")):
            self.assertRegex(self.src, r"const %s = %s;" % (name, value))

    def test_v2_only(self):
        self.assertIn("const offChange = ctx.v2 ? ctx.onChange(", self.src)
        self.assertIn('const v2 = () => Boolean(ctx.v2 && st.desks && st.desks.mode === "v2");', self.src)
        self.assertEqual(self.src.count('ctx.get("desks")'), 1)
        self.assertEqual(self.src.count("ctx.get(`trail/"), 1)
        self.assertIn("if (!c.from || !c.to || !fig) return;", self.src)
        self.assertIn("st.queue.splice(0, st.queue.length - ARC_MAX)", self.src)

    def test_one_frame_loop_no_rebuild_on_poll(self):
        self.assertEqual(self.src.count("ticker("), 1)
        self.assertNotIn("setInterval(", self.src)
        self.assertNotIn("requestAnimationFrame(", self.src)
        # the svg is written in build() only, and build() runs only when the signature changes
        self.assertEqual(self.src.count("el.svg.innerHTML ="), 1)
        self.assertRegex(self.src, re.compile(r"if \(sig !== st\.sig\) \{\s*st\.sig = sig;\s*build\(\);", re.S))
        self.assertRegex(self.src, re.compile(r"if \(sig !== st\.linkSig\) \{", re.S))

    def test_reduced_motion(self):
        # nothing travels under reduced motion, but the talk's two ends still glow (work folder 2026-11-23-company-floor-talk)
        self.assertIn("if (!reduced && a && b && a !== b) {", self.src)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.css)

    def test_full_view(self):
        cmd = read("views", "command.js")
        self.assertIn("const full = /[?&]full\\b/.test(location.hash);", cmd)
        self.assertIn("mountFloor($('[data-slot=\"floor\"]', root), ctx, { full: true })", cmd)
        self.assertIn("html.is-floor-full, html.is-floor-full body { overflow: hidden; }", self.css)
        self.assertIn('document.documentElement.classList.remove("is-floor-full")', self.src)
        self.assertIn('href="#/command?full"', self.src)
        self.assertNotIn("star.css", read("index.html"))
        self.assertIn('href="styles/floor.css"', read("index.html"))

    def test_star_is_gone(self):
        self.assertFalse(os.path.exists(os.path.join(UI, "views", "star.js")))
        self.assertFalse(os.path.exists(os.path.join(UI, "styles", "star.css")))

    def test_qa_prepare(self):
        # a qa prepare run (work folder 2026-11-19-company-qa-early, PLAN D8): text only, on the card, the trail,
        # the Command table's badge and "How it works" step 7; the overview keeps the field
        self.assertEqual(self.src.count("prepare: Boolean(r.prepare)"), 2)
        self.assertEqual(self.src.count('t("floor.card.prepare")'), 3)
        self.assertIn('else if (s.kind === "prepare") w = t("floor.step.prepare");', self.src)
        self.assertIn('tr.now.kind === "prepare"', self.src)
        self.assertIn('r.prepare ? `${t("floor.card.prepare")} · ${r.since}`', read("views", "command.js"))
        self.assertIn('["lead", "builder", "tasks/T01.md", false],\n    ["lead", "qa", "QA-PLAN.md", false],',
                      read("lib", "flows.js"))
        import json
        for lang in ("en", "ar"):
            keys = json.loads(read("i18n", lang + ".json"))
            for k in ("floor.card.prepare", "floor.step.prepare", "flows.feature.7.title", "flows.feature.14.text"):
                self.assertIn(k, keys)
            self.assertNotIn("flows.feature.15.title", keys)
        with open(os.path.join(UI, "..", "company", "lib", "dashboard.py"), encoding="utf-8") as f:
            self.assertIn('"minutes", "prepare", "dispatch")', f.read())


if __name__ == "__main__":
    unittest.main()
