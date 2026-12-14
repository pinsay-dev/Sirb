import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import progress  # noqa: E402
import runs  # noqa: E402

NOW = datetime(2026, 10, 8, 16, 0)
RUNS_HEAD = "# Company runs\n\n| when | role | seat | work | workdir | result |\n|---|---|---|---|---|---|\n"


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t"] + list(args),
                          capture_output=True, text=True, check=True).stdout


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return p


def run_row(when, role, slug, workdir, result):
    return "| %s | %s | claude · claude-sonnet-5-5 · tier mid | %s | `%s` | %s |\n" % (when, role, slug, workdir, result)


class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)
        git(self.root, "init", "-q", "-b", "main")
        self.slug = "2026-10-08-feat"
        p = mock.patch.object(runs, "processes", return_value=None)  # no ps: rows count by age, as before
        p.start()
        self.addCleanup(p.stop)

    def w(self, rel, text="x\n"):
        return write(self.root, "company/work/%s/%s" % (self.slug, rel), text)

    def commit(self):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "c", "--allow-empty")

    def collect(self):
        return progress.collect(self.root, product="X", now=NOW)

    def item(self, slug=None):
        return [i for i in self.collect()["items"] if i["slug"] == (slug or self.slug)][0]

    def test_qa_plan_is_not_a_qa_result_and_a_qa_run_before_it_prepares(self):
        self.w("PLAN.md", "# Plan\n")
        self.w("tasks/T01.md", "# T01: thing\n")
        self.w("QA-PLAN.md", "# QA plan: feat\n\nVerdict: PASS\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "qa", self.slug, "/x/repo-feat-qa", "started"))
        self.commit()
        it = self.item()
        self.assertEqual((it["qa"], it["stage"]), (None, "build"))
        self.assertEqual([(r["role"], r["prepare"]) for r in it["running"]], [("qa", True)])
        self.w("QA.md", "# QA\n")
        self.commit()
        it = self.item()
        self.assertEqual((it["qa"], [r["prepare"] for r in it["running"]]), ("open", [False]))

    def test_request_only(self):
        self.w("REQUEST.md", "# Request\n")
        self.commit()
        it = self.item()
        self.assertEqual(it["stage"], "request")
        self.assertEqual(it["percent"], 0)
        self.assertEqual(it["counts"]["total"], 0)
        self.assertEqual(it["next"], "route it: pm (SPEC) or lead (PLAN)")

    def test_spec_draft_and_approved(self):
        self.w("REQUEST.md")
        spec = self.w("SPEC.md", "# Spec\nStatus: draft\n")
        self.commit()
        self.assertEqual(self.item()["stage"], "spec")
        with open(spec, "w") as f:
            f.write("# Spec\nStatus: approved (CEO, 2026-10-08)\n")
        self.assertEqual(self.item()["stage"], "plan")

    def test_states_and_percent(self):
        self.w("REQUEST.md")
        for t in ("T01", "T02", "T03", "T04"):
            self.w("tasks/%s.md" % t, "# %s: thing\n" % t)
        self.w("tasks/T01.status.md", "done\n")
        self.w("REVIEW-T01.md", "## Verdict: APPROVE\n")
        self.w("tasks/T02.status.md", "done\n")
        self.w("tasks/T03.status.md", "BLOCKED: x — y?\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "builder", self.slug, "/x/repo-t04", "started"))
        self.commit()
        it = self.item()
        states = {t["id"]: (t["state"], t["note"]) for t in it["tasks"]}
        self.assertEqual(states["T01"][0], "done")
        self.assertEqual(states["T02"], ("done", "proof in"))
        self.assertEqual(states["T03"][0], "blocked")
        self.assertEqual(states["T04"][0], "building")
        self.assertEqual(it["stage"], "blocked")
        self.assertEqual(it["percent"], 50)
        self.assertTrue(it["next"].startswith("lead: answer BLOCKED in T03"))
        self.assertEqual(it["tasks"][0]["title"], "thing")
        self.assertEqual(self.collect()["running"][0]["task"], "T04")

    def test_lead_word_beats_blocked(self):
        self.w("REQUEST.md")
        for t in ("T01", "T02", "T03", "T04", "T05", "T06"):
            self.w("tasks/%s.md" % t, "# %s: thing\n" % t)
        self.w("tasks/T01.status.md", "BLOCKED: budget over — raise it?\n\n# T01 status\nproof\n\n"
               "## Lead acceptance (2026-10-17)\nAccepted. Re-ran the checks.\n")
        self.w("tasks/T02.status.md", "ACCEPTED 2026-10-17: re-ran the checks (was BLOCKED: budget over)\n\nproof\n")
        self.w("tasks/T03.status.md", "BLOCKED: x — y?\n\n## Lead answer (2026-10-17)\nTask amended: step 2.\n")
        self.w("tasks/T04.status.md", "ANSWERED 2026-10-17: step 2 amended (was BLOCKED: x — y?)\n")
        self.w("tasks/T05.status.md", "BLOCKED: z — w?\n\nThe lead accepted an earlier idea.\n")
        self.w("tasks/T06.status.md", "BLOCKED: again — v?\n\n## Lead answer (2026-10-16)\nold\n\n"
               "## Lead acceptance (2026-10-17)\nAccepted.\n")
        self.commit()
        it = self.item()
        states = {t["id"]: (t["state"], t["note"]) for t in it["tasks"]}
        self.assertEqual(states["T01"], ("done", "lead accepted"))
        self.assertEqual(states["T02"], ("done", "lead accepted"))
        self.assertEqual(states["T03"], ("pending", "BLOCKED answered, re-run next"))
        self.assertEqual(states["T04"], ("pending", "BLOCKED answered, re-run next"))
        self.assertEqual(states["T05"], ("blocked", "BLOCKED: z — w?"))
        self.assertEqual(states["T06"], ("done", "lead accepted"))
        self.assertEqual(it["stage"], "blocked")
        self.assertTrue(it["next"].startswith("lead: answer BLOCKED in T05"))

    def test_answered_task_keeps_folder_open(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: thing\n")
        self.w("tasks/T01.status.md", "BLOCKED: x — y?\n\n## Lead answer (2026-10-17)\nTask amended.\n")
        self.commit()
        it = self.item()
        self.assertNotEqual(it["stage"], "done")
        self.assertEqual(it["tasks"][0]["state"], "pending")
        with open(self.w("tasks/T01.status.md", "BLOCKED: x — y?\n"), "a") as f:
            f.write("\n## Lead acceptance (2026-10-17)\nAccepted.\n")
        self.assertEqual(self.item()["tasks"][0]["state"], "done")

    def test_review_task_mapping(self):
        self.w("REQUEST.md")
        self.w("tasks/T02.md", "# T02: a\n")
        self.w("tasks/T02.status.md", "done\n")
        self.w("tasks/R01.md", "review T02\n")
        self.w("tasks/R02.md", "review T02\n")
        rev1 = self.w("REVIEW-R01.md", "**Verdict:** **APPROVE**\n")
        self.commit()
        self.assertEqual(self.item()["tasks"][0]["state"], "done")
        rev2 = self.w("REVIEW-R02.md", "Verdict: CHANGES\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))
        os.utime(rev1, (1000, 1000))
        os.utime(rev2, (2000, 2000))
        t = self.item()["tasks"][0]
        self.assertEqual((t["state"], t["note"]), ("review", "changes asked"))

    def test_verdict_choice_is_no_verdict(self):
        v = progress._verdict
        self.assertIsNone(v("End with a line `Verdict: APPROVE` or `Verdict: CHANGES`.\n\n"))
        self.assertIsNone(v("Write REVIEW-fix2-gemini.md ending `Verdict: APPROVE|CHANGES`; commit only it.\n\n"))
        self.assertIsNone(v("ending with one line `Verdict: APPROVE` or\n`Verdict: CHANGES`. Do not edit.\n\n"))
        self.assertIsNone(v("Verdict: APPROVE / CHANGES\n\n"))
        self.assertEqual(v("**Verdict:** **APPROVE**\n\n"), "approve")
        self.assertEqual(v("Verdict: READY-WITH-EDITS\n\n"), "approve")
        self.assertEqual(v("| 3 | Build green | PASS | 4 files. |\nVerdict: **ready to ship**. Nits later.\n"), "approve")
        self.assertEqual(v("| Reviewer | Verdict: APPROVE | Notes |\n"), "approve")
        self.assertEqual(v("Verdict: CHANGES / see 2 below\n"), "changes")
        self.assertIsNone(v("ending with `Verdict: APPROVE` or `Verdict: CHANGES` (one line)\n\n"))
        self.assertEqual(v("The brief said `Verdict: APPROVE` or `Verdict: CHANGES`.\n\n1. x\n\nVerdict: CHANGES\n\n"),
                         "changes")

    def test_brief_files_are_not_reviews(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: a\n\n")
        self.w("tasks/T01.status.md", "done\n\n")
        self.w("REVIEW-brief.md", "Review T01. End with `Verdict: CHANGES`.\n\n")
        self.w("REVIEW-request-batch1.md", "Review T01; Verdict: CHANGES if anything is off.\n\n")
        self.w("REVIEW-T01-TASK.md", "Verdict: CHANGES\n\n")
        self.w("reviews/REVIEW-TASK-T01.md", "Verdict: CHANGES\n\n")
        self.w("feature-review-task.md", "Verdict: CHANGES\n\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))
        self.commit()
        it = self.item()
        self.assertEqual((it["tasks"][0]["state"], it["tasks"][0]["note"]), ("done", "proof in"))
        self.assertEqual(it["next"], "reviewer: review %s (finish run)" % self.slug)
        self.w("REVIEW-T01.md", "1. fix x\n\nVerdict: CHANGES\n\n")
        it = self.item()
        self.assertEqual((it["tasks"][0]["state"], it["tasks"][0]["note"]), ("review", "changes asked"))
        self.assertEqual(it["next"], "builder: fix T01 (review asked for changes)")

    def test_feature_review_with_task_in_name_counts(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: a\n\n")
        self.w("tasks/T01.status.md", "done\n\n")
        self.w("REVIEW-feature-task-runner.md", "1. fix x\n\nVerdict: CHANGES\n\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))
        self.commit()
        self.assertEqual(self.item()["next"], "lead: turn REVIEW-feature-task-runner.md into fix tasks (finish run)")

    def test_finished_folder(self):
        self.w("REQUEST.md")
        for t in ("T01", "T02"):
            self.w("tasks/%s.md" % t)
            self.w("tasks/%s.status.md" % t)
        write(self.root, "company/work/2026-10-09-active/REQUEST.md", "r\n")
        self.commit()
        items = self.collect()["items"]
        it = [i for i in items if i["slug"] == self.slug][0]
        self.assertTrue(it["finished"])
        self.assertEqual((it["stage"], it["percent"], it["next"]), ("done", 100, ""))
        self.assertEqual([i["slug"] for i in items], ["2026-10-09-active", self.slug])

    def test_status_done_marker(self):
        self.w("REQUEST.md", "# Request\n\nStatus: done\n")
        self.commit()
        self.assertTrue(self.item()["finished"])

    def test_devops_report(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md")
        self.w("tasks/T01.status.md")
        self.w("tasks/T02-devops.md")
        self.w("DEPLOY.md", "deployed\n")
        self.commit()
        it = self.item()
        self.assertTrue(it["finished"])
        self.assertEqual(len(it["tasks"]), 2)

    def test_stale_run_ignored(self):
        self.w("REQUEST.md")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 09:00", "builder", self.slug, "/x/repo-t01", "started"))
        self.commit()
        self.assertEqual(self.collect()["running"], [])

    def _record(self, row, pid, lstart="L"):
        p = runs.sidecar_path(self.root)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps({"row": row, "pid": pid, "host": socket.gethostname(), "lstart": lstart}) + "\n")

    def _started_row(self):
        return run_row("2026-10-08 15:50", "builder", self.slug, "/x/repo-t04", "started").rstrip("\n")

    def _write_log_with_request(self, *rows):
        self.w("REQUEST.md")
        write(self.root, "company/.dispatch/RUNS.md", RUNS_HEAD + "".join(rows))
        self.commit()

    def test_dead_run_is_stopped(self):
        row = self._started_row()
        self._write_log_with_request(row + "\n")
        self._record(row, 4242)
        with mock.patch.object(runs, "processes", return_value={}):
            self.assertEqual(self.collect()["running"], [])
            model = self.collect()
            self.assertEqual(len(model["stopped"]), 1)
            self.assertEqual(model["stopped"][0]["role"], "builder")
            self.assertEqual(model["stopped"][0]["task"], "T04")
            self.assertIn("Stopped, no exit recorded (1)", progress.table(model))

    def test_live_run_is_running(self):
        row = self._started_row()
        self._write_log_with_request(row + "\n")
        self._record(row, 4242)
        with mock.patch.object(runs, "processes", return_value={4242: ("L", "python3 x")}):
            model = self.collect()
            self.assertEqual(len(model["running"]), 1)
            self.assertEqual(model["stopped"], [])

    def test_reused_pid_is_stopped(self):
        row = self._started_row()
        self._write_log_with_request(row + "\n")
        self._record(row, 4242)
        with mock.patch.object(runs, "processes", return_value={4242: ("M", "python3 x")}):
            model = self.collect()
            self.assertEqual(model["running"], [])
            self.assertEqual(len(model["stopped"]), 1)

    def test_legacy_row_with_live_company_run(self):
        self._write_log_with_request(self._started_row() + "\n")
        live = {7: ("L", "/usr/bin/python3 /h/.local/bin/company run builder --task-file t --workdir /x/repo-t04")}
        with mock.patch.object(runs, "processes", return_value=live):
            model = self.collect()
            self.assertEqual(len(model["running"]), 1)
            self.assertEqual(model["stopped"], [])
        with mock.patch.object(runs, "processes", return_value={}):
            model = self.collect()
            self.assertEqual(model["running"], [])
            self.assertEqual(len(model["stopped"]), 1)

    def test_stopped_row_closes(self):
        self._write_log_with_request(
            self._started_row() + "\n",
            run_row("2026-10-08 15:55", "builder", self.slug, "/x/repo-t04",
                    "stopped (no exit recorded; started 2026-10-08 15:50)"))
        model = self.collect()
        self.assertEqual(model["running"], [])
        self.assertEqual(model["stopped"], [])

    def test_worktree_copy(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: a\n")
        self.commit()
        wt = os.path.join(self.tmp, "repo-t01")
        git(self.root, "worktree", "add", "-q", wt, "-b", "task/x-t01")
        git(self.root, "worktree", "add", "-q", os.path.join(self.tmp, "repo-idle"), "-b", "task/idle")
        write(wt, "company/work/%s/tasks/T01.status.md" % self.slug, "done\n")
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "-m", "t01")
        it = self.item()
        self.assertEqual(it["tasks"][0]["state"], "done")
        self.assertFalse(it["finished"])
        self.assertFalse(it["active_now"])  # an unmerged worktree with no open run is not "running now"
        self.assertEqual(len(it["copies"]), 2)
        self.assertEqual(it["copies"][0], "main")

    def merged_repo(self, merge):
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: a\n")
        self.commit()
        git(self.root, "checkout", "-q", "-b", "task/x-t01")
        self.w("tasks/T01.status.md", "done\n")
        self.w("REVIEW-T01.md", "Verdict: CHANGES\n")
        self.commit()
        git(self.root, "checkout", "-q", "main")
        if merge:
            git(self.root, "merge", "-q", "--no-ff", "task/x-t01", "-m", "Merge T01")
        else:
            git(self.root, "worktree", "add", "-q", os.path.join(self.tmp, "repo-t01"), "task/x-t01")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))

    def test_merged_task(self):
        self.merged_repo(True)
        it = self.item()
        t = it["tasks"][0]
        self.assertEqual((t["state"], t["note"]), ("done", "merged; review asked for changes"))
        self.assertFalse(it["finished"])

    def test_unmerged_branch_not_done(self):
        self.merged_repo(False)
        wt = os.path.join(self.tmp, "repo-t01")
        self.assertFalse(os.path.exists(os.path.join(self.root, "company/work", self.slug, "tasks/T01.status.md")))
        self.assertTrue(os.path.exists(os.path.join(wt, "company/work", self.slug, "tasks/T01.status.md")))
        self.assertEqual(self.item()["tasks"][0]["state"], "review")

    def test_other_feature_branch_not_merged(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.root, "checkout", "-q", "-b", "task/old-t01")
        write(self.root, "company/work/2026-01-01-old/tasks/T01.md", "# T01: old\n")
        write(self.root, "company/work/2026-01-01-old/tasks/T01.status.md", "done\n")
        self.commit()
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "task/old-t01", "-m", "Merge old T01")
        self.slug = "2026-01-02-new"
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: a\n")
        self.w("tasks/T01.status.md", "x\n")
        self.commit()
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))
        t = self.item()["tasks"][0]
        self.assertEqual((t["state"], t["note"]), ("done", "proof in"))
        self.assertNotIn("merged", t["note"])

    def test_finished_by_end_file(self):
        self.w("REQUEST.md")
        for t in ("T01", "T02"):
            self.w("tasks/%s.md" % t)
        self.w("tasks/T01.status.md")
        self.w("MEDIA-HANDOFF.md", "x\n")
        self.commit()
        self.assertTrue(self.item()["finished"])

    def test_changes_do_not_keep_open(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md")
        self.w("tasks/T01.status.md")
        self.w("REVIEW-T01.md", "Verdict: CHANGES\n")
        self.commit()
        self.assertTrue(self.item()["finished"])

    def test_feature_review_gate(self):
        self.w("REQUEST.md")
        for t in ("T01", "T02"):
            os.utime(self.w("tasks/%s.md" % t, "# %s: a\n" % t), (1000, 1000))
            self.w("tasks/%s.status.md" % t, "done\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))
        self.commit()
        it = self.item()
        self.assertEqual([(t["state"], t["note"]) for t in it["tasks"]], [("done", "proof in")] * 2)
        self.assertEqual((it["stage"], it["percent"]), ("review", 100))
        self.assertEqual(it["next"], "reviewer: review %s (finish run)" % self.slug)
        os.utime(self.w("REVIEW-feature-glm.md", "1. fix T01 wording\n\nVerdict: CHANGES\n"), (2000, 2000))
        it = self.item()
        self.assertEqual([(t["state"], t["note"]) for t in it["tasks"]], [("done", "proof in")] * 2)
        self.assertEqual(it["stage"], "finishing")
        self.assertEqual(it["next"], "lead: turn REVIEW-feature-glm.md into fix tasks (finish run)")
        os.utime(self.w("tasks/T03.md", "# T03: fix\n"), (3000, 3000))
        self.assertEqual(self.item()["next"], "lead: start builders for T03")
        self.w("tasks/T03.status.md", "done\n")
        self.assertEqual(self.item()["next"], "lead: merge, then qa")

    def test_feature_review_ready(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md", "# T01: a\n")
        self.w("tasks/T01.status.md", "done\n")
        self.w("REVIEW-feature.md", "Verdict: READY-WITH-EDITS\n")
        write(self.root, "company/.dispatch/RUNS.md",
              RUNS_HEAD + run_row("2026-10-08 15:50", "lead", self.slug, "/x/repo", "started"))
        self.commit()
        it = self.item()
        self.assertEqual((it["stage"], it["next"]), ("finishing", "lead: merge, then qa"))

    def test_waiting_lines(self):
        self.w("REQUEST.md")
        write(self.root, "company/STATUS.md",
              "# Board\n\n## Waiting for CEO\n- pick <!-- hidden --> a [REQUEST](work/%s/REQUEST.md) now\n\n## Roles\n- nope\n" % self.slug)
        self.commit()
        m = self.collect()
        self.assertEqual(len(m["waiting"]), 1)
        w = m["waiting"][0]
        self.assertEqual(w["href"], "work/%s/REQUEST.md" % self.slug)
        self.assertEqual(w["slug"], self.slug)
        self.assertNotIn("hidden", w["text"])
        self.assertNotIn("](", w["text"])
        self.assertTrue(self.item()["waiting"])

    def test_model_keys(self):
        self.w("REQUEST.md")
        self.w("tasks/T01.md")
        self.commit()
        m = self.collect()
        self.assertEqual(set(m), {"product", "root", "generated", "url", "waiting", "running", "stopped", "items", "tokens"})
        self.assertEqual(set(m["items"][0]), {"slug", "name", "date", "stage", "finished", "percent", "counts", "tasks",
                                              "running", "next", "waiting", "copies", "links", "log", "updated", "qa",
                                              "bugs_open", "released", "active_now"})
        self.assertEqual(set(m["items"][0]["counts"]), {"done", "review", "building", "pending", "blocked", "total"})

    def test_table(self):
        self.w("REQUEST.md", "# Request\n\nStatus: done\n")
        write(self.root, "company/work/2026-10-09-active/REQUEST.md", "r\n")
        self.commit()
        m = self.collect()
        out = progress.table(m)
        header = f"{'Work':30} {'Stage':9} {'%':>4} {'Done':>4} {'Rev':>4} {'Bld':>4} {'Pend':>4} {'Blk':>4}  Next"
        self.assertIn(header, out)
        self.assertIn("1 finished folders", out)
        self.assertNotIn("feat", out)
        self.assertTrue(out.endswith("\n"))
        self.assertIn("feat", progress.table(m, show_all=True))

    def test_never_raises_without_git(self):
        plain = os.path.join(self.tmp, "plain")
        write(plain, "company/work/2026-01-01-a/REQUEST.md", "r\n")
        m = progress.collect(plain, product="X", now=NOW)
        self.assertEqual(len(m["items"]), 1)


if __name__ == "__main__":
    unittest.main()
