"""Tests for builder session resume in `company run` (bin/company): the cache window, once only, same seat."""
import hermetic  # noqa: F401  (first: isolates machine state)
import datetime
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)

NOW = datetime.datetime(2026, 10, 14, 12, 0, 0)
SEAT = {"provider": "claude", "model_id": "claude-haiku-5-5"}
PROV = {"resume": {"new": " --session-id {id}", "again": " --resume {id}", "window_min": 50}}


def rec(**kw):
    r = {"provider": "claude", "model_id": "claude-haiku-5-5", "session": "abc", "workdir": "/w",
         "ended": (NOW - datetime.timedelta(minutes=10)).isoformat(timespec="seconds"), "exit": 0, "resumed": False}
    r.update(kw)
    return r


class ResumeCheckTest(unittest.TestCase):
    def test_a_fresh_record_in_the_window_may_resume(self):
        self.assertIsNone(company.resume_check(rec(), SEAT, PROV, "/w", NOW))

    def test_refusals_say_why(self):
        late = (NOW - datetime.timedelta(minutes=51)).isoformat(timespec="seconds")
        cases = {
            "no session resume": (rec(), {}),
            "no recorded": (None, PROV),
            "already resumed": (rec(resumed=True), PROV),
            "exit 1": (rec(exit=1), PROV),
            "not this seat": (rec(model_id="claude-sonnet-5-5"), PROV),
            "another workdir": (rec(workdir="/other"), PROV),
            "50 min cache window": (rec(ended=late), PROV),
        }
        for want, (r, prov) in cases.items():
            with self.subTest(want):
                why = company.resume_check(r, SEAT, prov, "/w", NOW)
                self.assertIsNotNone(why)
                self.assertIn(want, why)


class SessionsStoreTest(unittest.TestCase):
    def test_save_drops_day_old_records_and_load_survives_a_bad_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "company", ".dispatch", "sessions.json")
            stale = (NOW - datetime.timedelta(hours=25)).isoformat(timespec="seconds")
            company.sessions_save(p, {"/t/T01.md": rec(), "/t/T02.md": rec(ended=stale)}, NOW)
            self.assertEqual(list(company.sessions_load(p)), ["/t/T01.md"])
            with open(p, "w") as f:
                f.write("{not json")
            self.assertEqual(company.sessions_load(p), {})

    def test_put_replaces_the_record_and_none_removes_it(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sessions.json")
            company.sessions_put(p, "/t/T01.md", rec(), NOW)
            company.sessions_put(p, "/t/T02.md", rec(session="def"), NOW)
            company.sessions_put(p, "/t/T01.md", rec(session="new"), NOW)
            self.assertEqual(company.sessions_load(p)["/t/T01.md"]["session"], "new")
            company.sessions_put(p, "/t/T01.md", None, NOW)
            company.sessions_put(p, "/t/T09.md", None, NOW)
            self.assertEqual(list(company.sessions_load(p)), ["/t/T02.md"])


def provider(name):
    with open(os.path.join(HERE, "..", "..", "providers", name + ".yml")) as f:
        return yaml.safe_load(f)


class ProviderConfigTest(unittest.TestCase):
    def test_claude_and_opencode_take_session_args_and_resume_agy_does_not(self):
        for name in ("claude", "opencode", "agy"):
            p = provider(name)
            cmd = p["headless"].format(model="m", prompt_file="pf", workdir="wd", session=" --resume X")
            with self.subTest(name):
                self.assertEqual(" --resume X" in cmd, name != "agy")
                self.assertEqual("resume" in p, name != "agy")
        r = provider("claude")["resume"]
        self.assertEqual(r["new"].format(id="u"), " --session-id u")
        self.assertEqual(r["again"].format(id="u"), " --resume u")
        self.assertEqual(r["window_min"], 50)
        self.assertNotIn("read_back", r)
        r = provider("opencode")["resume"]
        self.assertEqual(r["new"].format(id="u"), " --title u")
        self.assertEqual(r["again"].format(id="ses_1"), " -s ses_1")
        self.assertEqual(r["read_back"].format(workdir="'/w'"), "cd '/w' && opencode session list --format json -n 20")
        self.assertEqual(r["window_min"], 5)


class ReadBackTest(unittest.TestCase):
    def test_the_tag_itself_or_the_id_of_the_session_titled_with_it(self):
        self.assertEqual(company.session_read_back(PROV, "/w", "tag"), "tag")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "list.json"), "w") as f:
                f.write('[{"id": "ses_other", "title": "x"}, {"id": "ses_1", "title": "tag"}]')
            prov = {"resume": dict(PROV["resume"], read_back="cat {workdir}/list.json"),
                    "windows": {"read_back": [sys.executable, "-c",
                                              "print(open('list.json').read())"]}}  # Windows: an argv (D4)
            self.assertEqual(company.session_read_back(prov, d, "tag"), "ses_1")
            self.assertIsNone(company.session_read_back(prov, d, "missing"))
            with open(os.path.join(d, "list.json"), "w") as f:
                f.write("not json")
            self.assertIsNone(company.session_read_back(prov, d, "tag"))


if __name__ == "__main__":
    unittest.main()
