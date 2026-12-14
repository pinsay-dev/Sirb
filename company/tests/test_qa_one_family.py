"""qa acceptance tests: one AI family is enough (work folder 2026-11-22-company-windows, PLAN.md § One family, D10–D11;
CEO 2026-11-23: a second AI family is recommended, not required).

A throwaway home / state dir / product per test and fake AI CLIs that never call a model (qa_windows_kit). Two
products: one whose only enabled tool is Claude Code (one family) and one with Claude Code + OpenCode (two families).
`company` runs as a child process the way the installed shims run it, so the same file runs on macOS and on the
Windows VM. The console is a `company serve` of the throwaway product on a free port (never :8795).
Titles: `one-family OF<n> — <criterion>` (each test's first docstring line).
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request

import qa_windows_kit as k

NOTE = "second family is recommended"
LEAD_MODEL = "claude-opus-5-5"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def product(root, e, providers):
    """A git repo with `company start` done for `providers`; returns (path, start's CompletedProcess)."""
    p = os.path.join(root, "product")
    os.makedirs(p)
    k.git("init", "-q", "-b", "main", p, e=e)
    k.git("commit", "-q", "--allow-empty", "-m", "init", cwd=p, e=e)
    ans = os.path.join(root, "answers.yml")
    with open(ans, "w", encoding="utf-8") as f:
        f.write("{product: QaOneFam, providers: [%s], lead_family: claude, roles: {}}\n" % ", ".join(providers))
    r = k.co(["start", "--answers", ans, "--yes"], p, e)
    if r.returncode != 0:
        raise AssertionError("company start failed: " + r.stdout + r.stderr)
    return p, r


class Base(unittest.TestCase):
    PROVIDERS = ("claude",)

    def setUp(self):
        self.root = k.tmp("qa-onefam-")
        self.addCleanup(k.rm, self.root)
        self.home = os.path.join(self.root, "home")
        os.makedirs(os.path.join(self.home, ".claude"))
        self.fakebin = k.fake_tools(os.path.join(self.root, "fakebin"))
        self.rec = os.path.join(self.root, "records")
        self.e = k.env(self.home, path_first=[self.fakebin], extra={"QA_FAKE_RECORD": self.rec})
        self.p, self.start = product(self.root, self.e, self.PROVIDERS)

    def co(self, *args, **kw):
        return k.co(list(args), self.p, self.e, **kw)


class Console:
    """`company serve` of the test's product on a free port, with its token."""
    def __init__(self, p, e):
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        self.log = open(os.path.join(e["HOME"], "serve-%d.log" % self.port), "ab")
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if k.IS_WIN else {"start_new_session": True}
        self.proc = subprocess.Popen(k.python_cmd() + [k.COMPANY_BIN, "serve", "--port", str(self.port)], cwd=p,
                                     env=e, stdout=self.log, stderr=subprocess.STDOUT, **kw)
        deadline = time.time() + 60
        self.token = None
        while time.time() < deadline and self.proc.poll() is None:
            try:
                with urllib.request.urlopen(self.base + "/app/", timeout=3) as r:
                    m = re.search(rb'name="company-token" content="([^"]*)"', r.read())
                    if m:
                        self.token = m.group(1).decode()
                        break
            except Exception:
                time.sleep(0.3)
        if not self.token:
            self.close()
            raise AssertionError("the console did not start")

    def api(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + "/api/" + path, data=data, method=method,
                                     headers={"X-Company-Token": self.token, "Origin": self.base,
                                              "Accept": "application/json", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode("utf-8", "replace")

    def close(self):
        try:
            import compat
            compat.terminate(self.proc.pid)
        except Exception:
            pass
        try:
            self.proc.wait(15)
        except Exception:
            self.proc.kill()
        self.log.close()


# ==================================================================================== one family (claude only)
class OneFamily(Base):
    PROVIDERS = ("claude",)

    def test_of1_seat_runs_on_the_lead_family_and_warns_on_stderr(self):
        """one-family OF1 — with only claude reachable, company seat reviewer (and --cmd, --family claude) seats it on claude and warns on stderr only"""
        for args in (["seat", "reviewer"], ["seat", "reviewer", "--cmd"], ["seat", "reviewer", "--family", "claude"]):
            with self.subTest(args=args):
                r = self.co(*args)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.splitlines()[0].split(" · ")[1:3], ["claude", LEAD_MODEL], r.stdout)
                self.assertNotIn("warning", r.stdout, "the warning leaked into stdout (seat --cmd must stay parseable)")
                self.assertIn(NOTE, r.stderr)
                self.assertIn("reviewer runs on the lead's family", r.stderr)
        r = self.co("seat", "reviewer", "--cmd")
        self.assertIn(LEAD_MODEL, r.stdout.splitlines()[1], "seat --cmd's second line is not the claude command")

    def test_of1_other_roles_unchanged(self):
        """one-family OF1 — on one family the other roles are seated as before and never warn"""
        for args in (["seat", "lead"], ["seat", "pm"], ["seat", "qa"], ["seat", "builder", "--tier", "low"],
                     ["seat", "builder", "--tier", "mid"], ["seat", "devops"]):
            with self.subTest(args=args):
                r = self.co(*args)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.split(" · ")[1], "claude")
                self.assertNotIn(NOTE, r.stdout + r.stderr)

    def test_of2_run_reviewer_runs_on_claude_and_warns(self):
        """one-family OF2 — company run reviewer runs the claude CLI (no refusal) and warns"""
        task = os.path.join(self.root, "review.md")
        with open(task, "w", encoding="utf-8") as f:
            f.write("QA-ONEFAM review the diff. راجع التغيير.\n")
        r = self.co("run", "reviewer", "--task-file", task, "--workdir", self.p, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(NOTE, r.stderr)
        self.assertIn("[company run] reviewer: claude · " + LEAD_MODEL, r.stderr)
        recs = [x for x in k.records(self.rec) if x["tool"] in k.TOOLS]
        self.assertTrue(recs, "no fake AI CLI ran\n" + r.stdout + r.stderr)
        self.assertEqual({x["tool"] for x in recs}, {"claude"})
        got = recs[-1]["stdin"] + recs[-1].get("prompt_file_text", "") + " ".join(recs[-1]["argv"])
        self.assertIn("QA-ONEFAM", got)

    def test_of3_start_refresh_and_agents_md_say_so(self):
        """one-family OF3 — company start seats the reviewer and recommends a second family; refresh and AGENTS.md say so"""
        out = self.start.stdout
        self.assertNotIn("not seated yet", out)
        self.assertIn("so reviewer runs on the lead's family (%s)" % LEAD_MODEL, out)
        self.assertEqual(out.count(NOTE), 1, "the warning should name only the reviewer\n" + out)
        self.assertTrue(os.path.isfile(os.path.join(self.p, ".claude", "agents", "reviewer.md")))
        r = self.co("refresh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        line = [x for x in r.stdout.splitlines() if x.strip().startswith("reviewer")]
        self.assertEqual(len(line), 1, r.stdout)
        self.assertIn("claude", line[0])
        self.assertIn(NOTE, line[0])
        with open(os.path.join(self.p, "AGENTS.md"), encoding="utf-8") as f:
            agents = f.read()
        self.assertIn("`reviewer` claude · %s (no backup) (the lead's family: only one is reachable; a second family "
                      "is recommended)" % LEAD_MODEL, agents)
        self.assertNotIn("(unresolved)", agents)

    def test_of4_console_api_warns_and_suggests(self):
        """one-family OF4 — the console API: Seats warns seat.one_family for the reviewer (a warning, not a violation), its seat carries one_family, Suggest seats it on claude with rec.not_lead_one_family"""
        c = Console(self.p, self.e)
        try:
            st, seats = c.api("GET", "seats")
            self.assertEqual(st, 200, seats)
            self.assertEqual(seats["violations"], [])
            self.assertIn({"role": "reviewer", "key": "seat.one_family", "params": {"family": "claude"}},
                          seats["warnings"])
            self.assertEqual([w for w in seats["warnings"] if w["key"] == "seat.one_family" and w["role"] != "reviewer"],
                             [])
            rows = {r["role"]: r for r in seats["rows"]}
            rv = rows["reviewer"]["seats"]
            self.assertTrue(rv and all(s.get("one_family") == "claude" and s["family"] == "claude" and not s.get("error")
                                       for s in rv), rv)
            for role, row in rows.items():
                if role != "reviewer":
                    self.assertFalse(any(s.get("one_family") for s in row["seats"]), role)
            st, sug = c.api("POST", "seats/suggest", {})
            self.assertEqual(st, 200, sug)
            why = [w["key"] for w in sug["rationale"]["reviewer"]]
            self.assertIn("rec.not_lead_one_family", why)
            self.assertNotIn("rec.needs_second_family", [w["key"] for w in sug["warnings"]])
            self.assertIn("rec.single_family", [w["key"] for w in sug["warnings"]])
            p = [w for w in sug["rationale"]["reviewer"] if w["key"] == "rec.not_lead_one_family"][0]["params"]
            self.assertEqual(p, {"family": "claude", "model": LEAD_MODEL})
        finally:
            c.close()

    def test_of4_warnings_in_english_and_arabic(self):
        """one-family OF4 — every one-family string exists in en and ar with the same placeholders, the Arabic in Arabic"""
        cat = {}
        for lang in ("en", "ar"):
            with open(os.path.join(k.KIT, "ui", "i18n", lang + ".json"), encoding="utf-8") as f:
                cat[lang] = json.load(f)
        for key in ("seat.one_family", "seat.one_family_short", "rec.not_lead_one_family", "rec.single_family",
                    "start.seats.one_family"):
            with self.subTest(key=key):
                en, ar = cat["en"].get(key), cat["ar"].get(key)
                self.assertTrue(en and ar, "missing in en or ar")
                self.assertEqual(sorted(re.findall(r"\{\w+\}", en)), sorted(re.findall(r"\{\w+\}", ar)))
                self.assertRegex(ar, "[؀-ۿ]")
                self.assertNotEqual(en, ar)
        for view in ("seats.js", "start.js"):
            with open(os.path.join(k.KIT, "ui", "views", view), encoding="utf-8") as f:
                self.assertIn("one_family", f.read(), view)


# ==================================================================================== two families
class TwoFamilies(Base):
    PROVIDERS = ("claude", "opencode")

    def test_of5_two_families_nothing_changes(self):
        """one-family OF5 — with claude + opencode the reviewer is on glm, nothing warns, --family claude still dies"""
        self.assertNotIn(NOTE, self.start.stdout + self.start.stderr)
        r = self.co("seat", "reviewer", "--cmd")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.split(" · ")[1], "glm")
        self.assertEqual(r.stderr.strip(), "")
        r = self.co("seat", "reviewer", "--family", "claude")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("must not run on the lead's family", r.stderr)
        r = self.co("refresh")
        self.assertNotIn(NOTE, r.stdout + r.stderr)
        with open(os.path.join(self.p, "AGENTS.md"), encoding="utf-8") as f:
            self.assertNotIn(NOTE, f.read())
        c = Console(self.p, self.e)
        try:
            st, seats = c.api("GET", "seats")
            self.assertEqual(st, 200, seats)
            self.assertNotIn("seat.one_family", [w["key"] for w in seats["warnings"]])
            self.assertFalse(any(s.get("one_family") for row in seats["rows"] for s in row["seats"]))
            st, sug = c.api("POST", "seats/suggest", {})
            self.assertEqual(st, 200, sug)
            keys = [w["key"] for w in sug["warnings"]] + [w["key"] for w in sug["rationale"]["reviewer"]]
            self.assertNotIn("rec.not_lead_one_family", keys)
            self.assertNotIn("rec.single_family", keys)
        finally:
            c.close()

    def test_of6_lead_family_down_is_not_one_family(self):
        """one-family OF6 — the lead's family down while glm is reachable: the reviewer stays on glm, no warning"""
        r = self.co("down", "claude", "--reason", "qa one-family check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.co("seat", "reviewer")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.split(" · ")[1], "glm")
        self.assertNotIn(NOTE, r.stderr)


if __name__ == "__main__":
    unittest.main()
