"""Tests for `company dashboard` (lib/dashboard.py) and the progress page's "Tokens by role" section."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime

_LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib"))
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import dashboard  # noqa: E402
import ledger  # noqa: E402
import progress_html  # noqa: E402

ENTRY = {"start": "2026-10-14 12:00", "end": "2026-10-14 12:10", "role": "lead",
         "seat": "claude · claude-opus-5-5 · tier high", "work": "w1", "workdir": "/w", "via": "company run",
         "session": "s", "source": "session", "input": 1000, "cache_write": 0, "cache_read": 0, "output": 0,
         "usd": 2.5, "models": ["claude-opus-5-5"]}


def slot_json(html):
    m = re.search(r'<script type="application/json" id="company-data">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


class DashboardTest(unittest.TestCase):
    def test_a_broken_down_file_gives_no_seats_and_the_page_is_still_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            os.makedirs(os.path.join(root, "company", "work"))
            with open(os.path.join(root, "company", "company.yml"), "w") as f:
                f.write("product: Acme\nlead_family: claude\nproviders: [claude, opencode]\n"
                        "roles:\n  lead: {tier: high}\n")
            cli = dashboard._cli()
            old, real = cli.DOWN_FILE, cli.load_yaml
            cli.DOWN_FILE = os.path.join(root, "down.yml")
            with open(cli.DOWN_FILE, "w") as f:
                f.write("down: [\n")
            try:
                self.assertEqual(dashboard.seats(root), {})
                self.assertIs(cli.load_yaml, real)
                out, _ = dashboard.build(root, now=datetime(2026, 10, 14, 13, 0))
                self.assertEqual(slot_json(open(out).read())["seats"], {})
            finally:
                cli.DOWN_FILE = old

    def test_the_page_redraws_seats_on_refresh(self):
        html = open(dashboard.TEMPLATE).read()
        self.assertEqual(html.count("renderSeats();"), 2)  # at load and in the live refresh
        self.assertIn("n.seat0 = n.seat; n.bk0 = n.bk;", html)

    def test_render_puts_the_data_in_the_slot_safely(self):
        d = {"schema": 1, "product": "Acme", "items": [{"name": "x</script><b>y"}]}
        html = dashboard.render(d)
        self.assertEqual(slot_json(html), d)
        self.assertNotIn("x</script>", html)

    def test_data_and_build_from_a_product_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            os.makedirs(os.path.join(root, "company", "work"))
            with open(os.path.join(root, "company", "company.yml"), "w") as f:
                f.write("product: Acme\n")
            ledger.append(ledger.path(root), ENTRY)
            out, size = dashboard.build(root, now=datetime(2026, 10, 14, 13, 0))
            self.assertEqual(out, os.path.join(root, "company", "dashboard.html"))
            d = slot_json(open(out).read())
            self.assertEqual((d["schema"], d["product"], d["tokens"]["runs"], d["tokens_30d"]["runs"]), (1, "Acme", 1, 1))
            self.assertEqual(d["tokens"]["roles"][0]["role"], "lead")
            self.assertGreater(size, 1000)

    def test_seats_are_resolved_like_company_seat_and_skip_down_families(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            os.makedirs(os.path.join(root, "company", "work"))
            with open(os.path.join(root, "company", "company.yml"), "w") as f:
                f.write("product: Acme\nlead_family: claude\nproviders: [claude, opencode]\n"
                        "roles:\n  lead: {tier: high}\n  builder: {tier: [low, mid]}\n  pm: {tier: high}\n")
            cli = dashboard._cli()
            old = cli.DOWN_FILE
            cli.DOWN_FILE = os.path.join(root, "down.yml")
            try:
                s = dashboard.seats(root)
                self.assertEqual(s["down"], [])
                self.assertEqual(s["roles"]["lead"], {"seat": [["claude", "claude-opus-5-5", "high"]],
                                                      "backup": ["glm-5.4"]})
                self.assertEqual(s["roles"]["builder"]["seat"],
                                 [["glm", "glm-5.3-flash", "low"], ["glm", "glm-5.4", "mid"]])
                self.assertEqual(s["roles"]["builder"]["backup"], ["claude-haiku-5-5", "claude-sonnet-5-5"])
                self.assertNotIn("reviewer", s["roles"])  # not hired here
                with open(cli.DOWN_FILE, "w") as f:
                    f.write("down:\n  glm: {since: '2026-11-15 10:00', reason: test}\n")
                s = dashboard.seats(root)
                self.assertEqual(s["down"], ["glm"])
                self.assertEqual(s["roles"]["builder"]["seat"],
                                 [["claude", "claude-haiku-5-5", "low"], ["claude", "claude-sonnet-5-5", "mid"]])
                self.assertEqual(s["roles"]["lead"]["backup"], [])
                d = dashboard.data(root, now=datetime(2026, 10, 14, 13, 0))
                self.assertEqual(d["seats"]["roles"]["lead"]["seat"][0][1], "claude-opus-5-5")
            finally:
                cli.DOWN_FILE = old

    def test_seats_without_a_company_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(dashboard.seats(os.path.realpath(tmp)), {})

    def test_seats_parse_each_file_once_and_restore_the_loader(self):
        cli = dashboard._cli()
        real, calls = cli.load_yaml, []
        cli.load_yaml = lambda p: calls.append(p) or real(p)
        try:
            dashboard.seats(os.path.join(os.path.dirname(__file__), "fixtures", "none"))  # no company: {}
            with tempfile.TemporaryDirectory() as tmp:
                root = os.path.realpath(tmp)
                os.makedirs(os.path.join(root, "company"))
                with open(os.path.join(root, "company", "company.yml"), "w") as f:
                    f.write("product: Acme\nlead_family: claude\nproviders: [claude, opencode]\n"
                            "roles:\n  lead: {tier: high}\n  builder: {tier: [low, mid]}\n")
                calls.clear()
                self.assertIn("lead", dashboard.seats(root)["roles"])
            self.assertEqual(len(calls), len(set(calls)))
            self.assertEqual(cli.load_yaml.__name__, "<lambda>")  # our wrapper is back, not the cache
        finally:
            cli.load_yaml = real


class ProgressTokensSectionTest(unittest.TestCase):
    def test_section_shows_with_ledger_data(self):
        model = {"product": "Acme", "generated": "now", "waiting": [], "running": [], "items": [],
                 "tokens": ledger.by_role([ENTRY])}
        html = progress_html.render(model)
        self.assertIn("<h2>Tokens by role</h2>", html)
        self.assertIn("<tr><td>lead</td><td>1</td><td>1.0k</td><td>$2.50</td><td>$2.50</td><td>100%</td></tr>", html)

    def test_no_section_without_data(self):
        model = {"product": "Acme", "generated": "now", "waiting": [], "running": [], "items": [], "tokens": None}
        self.assertNotIn("Tokens by role", progress_html.render(model))


if __name__ == "__main__":
    unittest.main()
