"""Tests for the dashboard's live feature progress (lib/dashboard.py `where`, the progress model's new fields)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime

_LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib"))
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import dashboard  # noqa: E402
import progress  # noqa: E402
import runs as runlog  # noqa: E402

PLAN = """# PLAN: thing

## Tasks
| Task | Summary | Tier | Seat | Depends on | Phase |
|---|---|---|---|---|---|
| T01 | first | mid | glm | – | 1 |
| T02 | second | mid | glm | T01 | 2 |

## Run log
- 2026-10-14 plan run: done · next: phase 1
- 2026-10-14 phase 1 run: done T01 · next: phase 2
"""


def item(**kw):
    base = {"slug": "2026-10-14-x", "name": "x", "stage": "build", "finished": False, "percent": 50,
            "counts": {"done": 1, "review": 0, "building": 0, "pending": 1, "blocked": 0, "total": 2},
            "next": "lead: start builders for T02", "log": "2026-10-14 phase 1 run: done T01",
            "updated": "2026-10-14 12:00", "qa": None, "bugs_open": 0, "released": False, "waiting": False,
            "tasks": [{"id": "T01", "title": "first", "state": "done", "note": "proof in", "phase": 1},
                      {"id": "T02", "title": "second", "state": "pending", "note": "", "phase": 2}],
            "running": []}
    base.update(kw)
    return base


class WhereTest(unittest.TestCase):
    def test_running_builder_lights_builder_with_task_and_phase(self):
        w = dashboard.where(item(running=[{"role": "builder", "task": "T02", "seat": "opencode · glm · glm-5.3",
                                           "since": "12:05", "minutes": 7}]))
        self.assertEqual((w["step"], w["roles"], w["gate"], w["label"]),
                         ("build", ["builder"], False, "builder · T02 · phase 2"))
        self.assertEqual(w["brief"]["what"], "builder runs T02: second")
        self.assertEqual((w["brief"]["seat"], w["brief"]["since"]), ("opencode · glm · glm-5.3", "12:05 (7 min)"))
        self.assertEqual(w["brief"]["last"], "2026-10-14 phase 1 run: done T01")

    def test_running_lead_takes_the_stage_step_and_lists_every_role(self):
        w = dashboard.where(item(running=[{"role": "lead", "task": None, "seat": "s", "since": "12:00", "minutes": 1},
                                          {"role": "db-architect", "task": None, "seat": "s", "since": "11:59",
                                           "minutes": 2}]))
        self.assertEqual((w["step"], w["roles"], w["label"]), ("build", ["lead", "db"], "lead"))
        self.assertEqual(w["brief"]["what"], "lead run in progress")

    def test_nested_reviewer_started_by_the_lead_lights_both(self):
        w = dashboard.where(item(running=[
            {"role": "reviewer", "task": None, "seat": "agy · gemini", "since": "16:46", "minutes": 3},
            {"role": "lead", "task": None, "seat": "claude · opus", "since": "16:02", "minutes": 47}]))
        self.assertEqual((w["step"], w["roles"], w["label"]), ("review", ["reviewer", "lead"], "reviewer · started by lead"))
        self.assertEqual(w["brief"]["what"], "reviewer run in progress, started by lead")

    def test_a_slug_with_the_sentence_full_stop_still_matches_its_folder(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "RUNS.md")
            with open(p, "w") as f:
                f.write("| 2026-10-15 16:46 | reviewer | agy · gemini · tier high | 2026-10-15-x. | `/w` | started | – |\n")
            with mock.patch.object(runlog, "processes", return_value=None):
                runs, _ = progress._runs([p], datetime(2026, 10, 15, 16, 50), d)
        self.assertEqual([(r["slug"], r["role"]) for r in runs], [("2026-10-15-x", "reviewer")])

    def test_idle_folders(self):
        cases = [
            (dict(stage="request", tasks=[]), ("request", ["orch"], False)),
            (dict(stage="spec", tasks=[]), ("spec", ["ceo"], True)),
            (dict(stage="plan", tasks=[]), ("plan", ["lead"], False)),
            (dict(), ("build", ["lead"], False)),
            (dict(stage="review"), ("review", ["reviewer"], False)),
            (dict(stage="finishing"), ("review", ["lead"], False)),
            (dict(stage="finishing", qa="open", bugs_open=2), ("qa", ["qa"], False)),
            (dict(stage="finishing", qa="pass"), ("release", ["devops", "ceo"], True)),
            (dict(stage="finishing", released=True), ("report", ["orch"], False)),
            (dict(waiting=True), ("build", ["lead", "ceo"], True)),
        ]
        for kw, want in cases:
            w = dashboard.where(item(**kw))
            self.assertEqual((w["step"], w["roles"], w["gate"]), want, kw)
            self.assertIn(w["step"], dashboard.STEPS)
        w = dashboard.where(item(stage="finishing", qa="open", bugs_open=2))
        self.assertEqual(w["brief"]["what"], "In qa · 2 bugs open")
        w = dashboard.where(item())
        self.assertEqual((w["label"], w["brief"]["since"]), ("lead · T02 · phase 2", "2026-10-14 12:00 (last change)"))

    def test_a_qa_prepare_run_stays_beside_the_build(self):
        qa = {"slug": "2026-10-14-x", "role": "qa", "task": None, "seat": "claude · claude-opus-5-5 · tier high",
              "since": "12:30", "minutes": 4, "prepare": True}
        b = {"slug": "2026-10-14-x", "role": "builder", "task": "T02", "seat": "glm · glm-5.3 · tier mid",
             "since": "12:20", "minutes": 14}
        w = dashboard.where(item(running=[qa]))
        self.assertEqual((w["step"], w["roles"], w["gate"]), ("build", ["lead", "qa"], False))
        self.assertEqual((w["brief"]["what"], w["brief"]["seat"]),
                         ("qa prepares the tests (QA-PLAN.md) while the feature is built", qa["seat"]))
        w = dashboard.where(item(running=[qa, b]))
        self.assertEqual((w["step"], w["roles"]), ("build", ["builder", "qa"]))
        self.assertEqual(w["brief"]["what"], "builder runs T02: second; qa prepares the tests")
        w = dashboard.where(item(stage="finishing", qa="open", running=[dict(qa, prepare=False)]))
        self.assertEqual((w["step"], w["roles"]), ("qa", ["qa"]))

    def test_blocked_names_the_task(self):
        tasks = [{"id": "T01", "title": "first", "state": "blocked", "note": "BLOCKED: no such file", "phase": 1}]
        w = dashboard.where(item(stage="blocked", tasks=tasks))
        self.assertEqual((w["step"], w["label"], w["brief"]["what"]),
                         ("build", "lead · T01 · phase 1", "Blocked: BLOCKED: no such file"))

    def test_blocked_task_without_a_note_names_its_id(self):
        tasks = [{"id": "T01", "title": "first", "state": "blocked", "note": None, "phase": 1}]
        w = dashboard.where(item(stage="blocked", tasks=tasks))
        self.assertEqual(w["brief"]["what"], "Blocked: T01")


class ModelFieldsTest(unittest.TestCase):
    def test_phase_log_qa_and_the_data_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            w = os.path.join(root, "company", "work", "2026-10-14-x")
            os.makedirs(os.path.join(w, "tasks"))
            with open(os.path.join(root, "company", "company.yml"), "w") as f:
                f.write("product: Acme\n")
            files = {"PLAN.md": PLAN, "tasks/T01.md": "# T01: first\n", "tasks/T01.status.md": "proof\n",
                     "tasks/T02.md": "# T02: second\n", "QA-BUG-01.md": "# bug\nStatus: queued\n",
                     "QA-BUG-02.md": "# bug\nStatus: verified\n"}
            for rel, body in files.items():
                with open(os.path.join(w, rel), "w") as f:
                    f.write(body)
            m = progress.collect(root, now=datetime(2026, 10, 14, 13, 0))
            it = m["items"][0]
            self.assertEqual([(t["id"], t["phase"]) for t in it["tasks"]], [("T01", 1), ("T02", 2)])
            self.assertEqual(it["log"], "2026-10-14 phase 1 run: done T01 · next: phase 2")
            self.assertEqual((it["qa"], it["bugs_open"], it["released"], it["active_now"]), ("open", 1, False, False))
            self.assertRegex(it["updated"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
            out, _ = dashboard.build(root, now=datetime(2026, 10, 14, 13, 0))
            with open(os.path.join(root, "company", "dashboard.json")) as f:
                d = json.load(f)
            live = d["items"][0]["live"]
            self.assertEqual((live["step"], live["roles"], live["label"]), ("build", ["lead"], "lead · T02 · phase 2"))
            self.assertEqual(d["live_url"], "http://127.0.0.1:8795/company/dashboard.html")
            self.assertNotIn(root, json.dumps(d))
            self.assertFalse(os.path.exists(out + ".tmp"))


class ScrubTest(unittest.TestCase):
    def test_local_paths_are_cut_to_their_last_part(self):
        d = {"log": "run /Users/x/kit-role-tokens/company/bin/company run scout, then `/Users/x/wt`.",
             "tasks": [{"note": "see /private/tmp/claude-1/scratch/out.md; done", "n": 3}],
             "url": "http://127.0.0.1:8795/company/dashboard.html"}
        self.assertEqual(dashboard._scrub(d), {
            "log": "run …/company run scout, then `…/wt`.",
            "tasks": [{"note": "see …/out.md; done", "n": 3}],
            "url": "http://127.0.0.1:8795/company/dashboard.html"})


class QaStateTest(unittest.TestCase):
    def collect(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            w = os.path.join(root, "company", "work", "2026-10-14-x")
            os.makedirs(os.path.join(w, "tasks"))
            with open(os.path.join(root, "company", "company.yml"), "w") as f:
                f.write("product: Acme\n")
            for rel, body in dict({"PLAN.md": PLAN}, **files).items():
                with open(os.path.join(w, rel), "w") as f:
                    f.write(body)
            it = progress.collect(root, now=datetime(2026, 10, 14, 13, 0))["items"][0]
            return it["qa"], it["bugs_open"]

    def test_closed_bugs_alone_are_not_qa_open(self):
        self.assertEqual(self.collect({"QA-BUG-02.md": "# bug\nStatus: verified\n"}), (None, 0))

    def test_an_open_bug_or_a_qa_report_is_qa_open(self):
        self.assertEqual(self.collect({"QA-BUG-01.md": "# bug\nStatus: reopened\n"}), ("open", 1))
        self.assertEqual(self.collect({"QA-feature.md": "# qa\nVerdict: CHANGES\n"}), ("open", 0))


if __name__ == "__main__":
    unittest.main()
