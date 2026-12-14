"""T03: POST models/find (new, gone, affected seats with their roles) and POST seats/model, through api.handle() on a
throwaway product. `agy` and `opencode` are stubs on PATH; the machine state is the hermetic temp folder."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import api  # noqa: E402
import catalog  # noqa: E402

BIN = os.path.join(HERE, "..", "bin", "company")
CFG = """product: Demo
lead_family: claude
providers: [claude, agy, opencode]
roles:
  lead: {tier: high}
  builder: {tier: [low, mid]}
  reviewer: {tier: high, family: not-lead}
"""
AGY = 'printf "gemini-4-hydrogen-high\\tHydrogen\\n"\n'
AGY_FLASH = 'printf "gemini-4-hydrogen-high\\tHydrogen\\ngemini-4-neon-high\\tNeon\\ngemini-4-neon-medium\\tNeon\\n"\n'
OPENCODE = ('if [ "$1" = auth ]; then printf "Credentials\\n  Z.AI Coding Plan oauth\\n"; exit 0; fi\n'
            'printf "zai-coding-plan/glm-5.3\\nzai-coding-plan/glm-5.3-flash\\n%s"\n')


def stub(d, name, body):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


def call(root, method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b""
    return api.handle(root, "Demo", 8795, method, path, {}, raw)


class FindModelsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-find-")
        self.bin = tempfile.mkdtemp(prefix="company-find-bin-")
        subprocess.run(["git", "init", "-q", self.root], check=True)
        c = os.path.join(self.root, "company")
        os.makedirs(os.path.join(c, ".dispatch"))
        with open(os.path.join(c, "company.yml"), "w") as f:
            f.write(CFG)
        env = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        for p in (catalog.catalog_file(), catalog.seats_file()):
            self.addCleanup(lambda p=p: os.path.exists(p) and os.remove(p))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.bin, ignore_errors=True)

    def find(self):
        st, body = call(self.root, "POST", "/api/models/find")
        self.assertEqual(st, 200, body)
        return body

    def test_find_new_gone_and_affected(self):
        stub(self.bin, "agy", AGY_FLASH)
        stub(self.bin, "opencode", OPENCODE % "")
        self.find()
        stub(self.bin, "agy", AGY)
        stub(self.bin, "opencode", OPENCODE % "zai-coding-plan/glm-5.4\\n")
        r = self.find()
        self.assertIn("glm-5.4", r["tools"]["opencode"]["new"])
        self.assertIn("gemini-4-neon-high", r["tools"]["agy"]["gone"])
        self.assertIn("gemini-4-neon-medium", r["tools"]["agy"]["gone"])
        gem = [a for a in r["affected"] if a["tool"] == "agy"]
        self.assertTrue(gem)
        high = next(a for a in gem if a["model"] == "gemini-4-neon-high")
        self.assertIn({"role": "reviewer", "as": "primary"}, high["roles"])
        self.assertEqual(high["choices"], ["gemini-4-hydrogen-high"])
        st, got = call(self.root, "GET", "/api/models")
        self.assertEqual(st, 200)
        self.assertTrue(got["catalog"]["tools"]["agy"]["listed"])

    def test_use_this_writes_seats_and_company_seat_prints_it(self):
        stub(self.bin, "agy", AGY)
        stub(self.bin, "opencode", OPENCODE % "zai-coding-plan/glm-5.4\\n")
        self.find()
        st, body = call(self.root, "POST", "/api/seats/model", {"family": "glm", "seat": "mid", "model": "glm-5.4"})
        self.assertEqual((st, body), (200, {"ok": True}))
        with open(catalog.seats_file()) as f:
            text = f.read()
        self.assertIn("glm-5.4", text)
        self.assertIn("opencode_cli: zai-coding-plan/glm-5.4", text)
        out = subprocess.run([sys.executable, BIN, "seat", "devops", "--tier", "mid"], cwd=self.root,
                             capture_output=True, text=True, env=dict(os.environ))
        self.assertIn("glm-5.4", out.stdout, out.stdout + out.stderr)

    def test_unlisted_model_is_400(self):
        stub(self.bin, "agy", AGY)
        stub(self.bin, "opencode", OPENCODE % "")
        self.find()
        st, body = call(self.root, "POST", "/api/seats/model", {"family": "glm", "seat": "mid", "model": "glm-9.9"})
        self.assertEqual((st, body["error"]["code"]), (400, "unknown_model"))
        self.assertFalse(os.path.exists(catalog.seats_file()))
        st, _ = call(self.root, "POST", "/api/seats/model", {"family": "glm", "seat": "big", "model": "glm-5.3"})
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
