import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import sys
import unittest

_LIB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib"))
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

import progress_html


class TestProgressHtml(unittest.TestCase):
    def setUp(self):
        fixture_path = os.path.join(
            os.path.dirname(__file__), "fixtures", "progress-model.json"
        )
        with open(fixture_path, "r", encoding="utf-8") as f:
            self.model = json.load(f)

    def test_self_contained(self):
        html = progress_html.render(self.model)
        self.assertNotIn("<script", html)
        self.assertNotIn("src=", html)

        # Check no http:// or https:// outside hrefs
        urls = re.findall(r"https?://[^\s\"'>]+", html)
        self.assertEqual(len(urls), 0)

        self.assertIn('http-equiv="refresh" content="30"', html)
        self.assertIn("prefers-color-scheme: dark", html)

    def test_state_colours(self):
        html = progress_html.render(self.model)
        self.assertNotEqual(
            html.find(".t-building .state, .t-pending .state"), -1
        )
        self.assertNotIn(".tasks .state", html)

    def test_run_without_task(self):
        import copy

        model = copy.deepcopy(self.model)
        model["items"][0]["running"][0]["task"] = None
        html = progress_html.render(model)
        self.assertIn("Now: reviewer · agy", html)
        self.assertNotIn("on None", html)

    def test_sections(self):
        html = progress_html.render(self.model)
        pos_waiting = html.find("Waiting for CEO (2)")
        pos_running = html.find("Running now (1)")
        pos_active = html.find("Active work (3)")
        pos_finished = html.find("Finished (1)")

        self.assertNotEqual(pos_waiting, -1)
        self.assertNotEqual(pos_running, -1)
        self.assertNotEqual(pos_active, -1)
        self.assertNotEqual(pos_finished, -1)

        self.assertTrue(
            pos_waiting < pos_running < pos_active < pos_finished,
            f"Expected order waiting < running < active < finished, got: "
            f"{pos_waiting}, {pos_running}, {pos_active}, {pos_finished}",
        )

    def test_escaping(self):
        html = progress_html.render(self.model)
        self.assertIn("&lt;check&gt; &amp; approve", html)
        self.assertNotIn("<check>", html)

    def test_card_content(self):
        html = progress_html.render(self.model)
        self.assertIn('aria-valuenow="69"', html)
        self.assertIn(
            "10 done · 2 in review · 1 building · 2 pending (of 15)", html
        )
        self.assertIn("1 blocked", html)
        self.assertIn("No tasks yet", html)
        self.assertIn("Next: reviewer: review T09", html)

        # Waiting for CEO pill appears twice (cards 2 and 3)
        pill = '<span class="stage stage-waiting">Waiting for CEO</span>'
        self.assertEqual(html.count(pill), 2)
        # Plus the section heading
        self.assertIn("Waiting for CEO (2)", html)

    def test_long_words_wrap(self):
        html = progress_html.render(self.model)
        self.assertIn("overflow-wrap: anywhere", html)

    def test_stopped_section(self):
        import copy

        model = copy.deepcopy(self.model)
        model["stopped"] = [{"slug": "2026-10-21-x", "role": "lead", "task": None, "seat": "claude · claude-opus-5-5",
                             "since": "10:00", "minutes": 5, "workdir": "/w"}]
        html = progress_html.render(model)
        self.assertIn("Stopped, no exit recorded (1)", html)
        self.assertIn("company runs reconcile", html)
        plain = progress_html.render(self.model)
        self.assertNotIn("Stopped, no exit recorded", plain)

    def test_empty_model(self):
        empty_model = {
            "product": "Acme",
            "root": "/tmp/acme",
            "generated": "2026-10-08 16:05",
            "url": "http://127.0.0.1:8795/company/progress.html",
            "waiting": [],
            "running": [],
            "items": [],
        }
        html = progress_html.render(empty_model)
        self.assertIn("No active work.", html)
        self.assertNotIn("Waiting for CEO", html)
        self.assertNotIn("Running now", html)
        self.assertNotIn("Finished", html)


if __name__ == "__main__":
    unittest.main()
