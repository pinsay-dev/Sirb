"""T13: the drawing is the home screen; the waiting dock and the sub-tasks live inside it (file checks, no browser)."""
import json
import re
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[2] / "ui"


def read(rel):
    return (UI / rel).read_text(encoding="utf-8")


class DrawingHome(unittest.TestCase):
    def test_home_opens_the_full_drawing(self):
        body = re.search(r"function home\(\) \{.*?\n\}", read("app.js"), re.S).group(0)
        self.assertIn('=== "done" ? "command?full" : "start"', body)

    def test_floor_has_strip_dock_sub_and_marks(self):
        s = read("views/floor.js")
        for needle in ("data-floor-dock", "data-floor-strip", "data-floor-sub", "is-needs", "dockBody", "setLive"):
            self.assertIn(needle, s)
        self.assertRegex(s, r'import \{ subtasksHtml \} from "\.\./lib/subtasks\.js"')

    def test_command_feeds_the_dock(self):
        s = read("views/command.js")
        self.assertIn("render(floor.dockBody, waitingSection())", s)
        self.assertIn("floor.setLive(", s)

    def test_i18n_keys_in_both_languages(self):
        for lang in ("en", "ar"):
            d = json.loads(read(f"i18n/{lang}.json"))
            for k in ("floor.strip", "floor.dock.title", "floor.dock.toggle", "floor.needs_you"):
                self.assertIn(k, d, f"{lang}: {k}")

    def test_reduced_motion_covers_needs_mark(self):
        css = read("styles/floor.css")
        block = css[css.index("@media (prefers-reduced-motion: reduce)"):]
        self.assertIn("is-needs", block)


if __name__ == "__main__":
    unittest.main()


class DrawingTellsOneStory(unittest.TestCase):
    def test_caption_counts_like_the_strip_in_full_view(self):
        s = read("views/floor.js")
        self.assertIn("const nWaiting = full ? st.waiting.length : ceoWaiting()", s)
        self.assertIn("waiting: fmtNumber(nWaiting)", s)

    def test_projector_needs_you_for_a_roles_own_ask(self):
        s = read("views/floor.js")
        self.assertIn("st.waiting.some((w) => w.role === id)", s)
        self.assertIn("function showDock(role)", s)
        self.assertIn("showDock(b.dataset.agent)", s)

    def test_v1_strip_uses_overview_running(self):
        s = read("views/floor.js")
        self.assertIn("(st.overview?.running || []).length", s)
        self.assertIn("v2() ? rows.filter((r) => r.waiting > 0).length : 0", s)

    def test_suggestion_chip_uses_tokens(self):
        css = read("styles/views.css")
        line = [x for x in css.splitlines() if x.startswith(".wait-sug:hover") or x.startswith(".wait-sug {")]
        self.assertTrue(line)
        for x in line:
            self.assertNotIn("rgba", x)
            self.assertNotIn("--border", x)
