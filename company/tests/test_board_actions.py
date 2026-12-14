"""Waiting for CEO items and the CEO's actions on them (lib/board.py, the /api/waiting endpoints; T10)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import board  # noqa: E402

BOARD = """# Status

## Waiting for CEO
- 2026-11-18 pm · **SPEC ready** for approval ([SPEC](work/2026-11-18-alpha/SPEC.md))
- 2026-11-18 lead · **T02 blocked** ([status](work/2026-11-18-beta/tasks/T02.status.md))
- 2026-11-18 devops · deploy tonight? ([report](work/2026-11-18-beta/DEPLOY.md))
- outside link [x](../../etc/passwd) <!-- role:media -->

## Roles
| role | doing | blocked | done |
|---|---|---|---|
| lead | | | |
"""


def call(root, method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b""
    return api.handle(root, "Demo", 8795, method, path, {}, raw)


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-board-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        c = os.path.join(self.root, "company")
        for d in ("work/2026-11-18-alpha", "work/2026-11-18-beta/tasks"):
            os.makedirs(os.path.join(c, d))
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {}\n")
        with open(os.path.join(c, "STATUS.md"), "w") as f:
            f.write(BOARD)
        with open(os.path.join(c, "work/2026-11-18-alpha/SPEC.md"), "w") as f:
            f.write("# SPEC: alpha\n\nStatus: draft (waiting for CEO approval)\nOwner: pm\n")
        with open(os.path.join(c, "work/2026-11-18-beta/tasks/T02.status.md"), "w") as f:
            f.write("BLOCKED: the table has no id column — which key?\n\n# T02 status\n\nNotes.\n")
        with open(os.path.join(c, "work/2026-11-18-beta/DEPLOY.md"), "w") as f:
            f.write("# Deploy\n")

    def read(self, rel):
        with open(os.path.join(self.root, "company", rel)) as f:
            return f.read()

    def waiting(self):
        st, body = call(self.root, "GET", "/api/waiting")
        self.assertEqual(st, 200, body)
        return body

    def test_kinds_roles_and_ids(self):
        w = self.waiting()
        self.assertEqual([i["kind"] for i in w], ["spec", "blocked", "other", "other"])
        self.assertEqual([i["role"] for i in w], ["pm", "lead", "devops", "media"])
        self.assertEqual(w[0]["slug"], "2026-11-18-alpha")
        self.assertEqual(w[1]["task"], {"folder": "2026-11-18-beta", "id": "T02",
                                        "question": "BLOCKED: the table has no id column — which key?"})
        self.assertEqual(w[0]["text"], "2026-11-18 pm · **SPEC ready** for approval (SPEC)")
        self.assertNotIn("raw", w[0])
        self.assertEqual(len({i["id"] for i in w}), 4)
        self.assertTrue(all(len(i["id"]) == 12 for i in w))

    def test_approve_a_spec(self):
        w = self.waiting()
        st, body = call(self.root, "POST", f"/api/waiting/{w[1]['id']}/approve", {})
        self.assertEqual((st, body["error"]["code"]), (409, "not_a_spec"))
        st, body = call(self.root, "POST", f"/api/waiting/{w[0]['id']}/approve", {})
        self.assertEqual(st, 200, body)
        self.assertRegex(self.read("work/2026-11-18-alpha/SPEC.md"), r"\nStatus: approved by the CEO \(\d{4}-\d{2}-\d{2}\)\nOwner: pm")
        self.assertNotIn("SPEC ready", self.read("STATUS.md"))
        h = self.read(body["handoff"])
        self.assertIn("Status: queued", h)
        self.assertIn("To: lead", h)
        self.assertEqual(len(self.waiting()), 3)
        self.assertEqual(call(self.root, "POST", f"/api/waiting/{w[0]['id']}/approve", {})[0], 404)

    def test_answer_a_blocked_task(self):
        w = self.waiting()
        st, body = call(self.root, "POST", f"/api/waiting/{w[1]['id']}/answer", {"text": "use the\nslug column"})
        self.assertEqual(st, 200, body)
        s = self.read("work/2026-11-18-beta/tasks/T02.status.md")
        first = s.splitlines()[0]
        self.assertRegex(first, r"^ANSWERED \d{4}-\d{2}-\d{2}: CEO: use the slug column \(was BLOCKED: the table has no id column — which key\?\)$")
        self.assertEqual(s.count("BLOCKED"), 1)
        self.assertIn("# T02 status", s)
        h = self.read(body["handoff"])
        self.assertIn("To: lead", h)
        self.assertIn("amend tasks/T02.md", h)

    def test_crlf_board_and_quoted_blocked_line(self):
        with open(os.path.join(self.root, "company", "STATUS.md"), "w", newline="") as f:
            f.write(BOARD.replace("\n", "\r\n"))
        with open(os.path.join(self.root, "company", "work/2026-11-18-beta/tasks/T02.status.md"), "w") as f:
            f.write("> BLOCKED: which key?\n\n# T02 status\n")
        w = self.waiting()
        st, body = call(self.root, "POST", f"/api/waiting/{w[1]['id']}/answer", {"text": "slug"})
        self.assertEqual(st, 200, body)
        s = self.read("work/2026-11-18-beta/tasks/T02.status.md")
        self.assertEqual(s.count("BLOCKED"), 1)
        self.assertTrue(s.startswith("ANSWERED "))
        self.assertNotIn("T02 blocked", self.read("STATUS.md"))

    def test_answer_other_goes_to_its_role(self):
        w = self.waiting()
        st, body = call(self.root, "POST", f"/api/waiting/{w[2]['id']}/answer", {"text": "yes, tonight"})
        self.assertEqual(st, 200, body)
        self.assertIn("To: devops", self.read(body["handoff"]))
        st, body = call(self.root, "POST", f"/api/waiting/{w[0]['id']}/answer", {"text": "shorter please"})
        self.assertIn("To: pm", self.read(body["handoff"]))
        self.assertIn("draft", self.read("work/2026-11-18-alpha/SPEC.md"))
        self.assertEqual(call(self.root, "POST", f"/api/waiting/{w[3]['id']}/answer", {"text": ""})[0], 400)
        self.assertEqual(call(self.root, "POST", f"/api/waiting/{w[3]['id']}/answer", {"text": 5})[0], 400)

    def test_links_outside_work_are_never_followed(self):
        self.assertIsNone(board._inside(self.root, "../../etc/passwd"))
        self.assertIsNone(board._inside(self.root, "/etc/passwd"))
        self.assertIsNone(board._inside(self.root, "https://example.com/work/x/SPEC.md"))
        self.assertIsNone(board._inside(self.root, "STATUS.md"))
        self.assertTrue(board._inside(self.root, "work/2026-11-18-alpha/SPEC.md#top"))

    def test_handoff_names_do_not_collide(self):
        a = board.write_handoff(self.root, "lead", "same", ["x"], "2026-11-18")
        b = board.write_handoff(self.root, "lead", "same", ["x"], "2026-11-18")
        self.assertEqual((a, b), ("handoffs/2026-11-18-ceo-same.md", "handoffs/2026-11-18-ceo-same-2.md"))


if __name__ == "__main__":
    unittest.main()
