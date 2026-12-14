"""Detection (lib/detect.py): tools via fake programs on PATH, repo scan, onboarding pre-fill."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import detect  # noqa: E402
import winstub  # noqa: E402

PROV = {"check": {"bin": "faketool", "version": ["faketool", "--version"], "signin": ["faketool", "status"],
                  "signed_in": "Logged in"}}

# the Windows twins of the sh stubs below (same output, same streams, same exit codes)
SIGNED_IN_PY = ("import sys\n"
                "a = sys.argv[1] if len(sys.argv) > 1 else ''\n"
                "if a == '--version':\n"
                "    print('faketool 1.19.5 (build x)')\n"
                "elif a == 'status':\n"
                "    print('\\033[32mLogged in\\033[0m using ChatGPT')\n")
SIGNED_OUT_PY = ("import sys\n"
                 "a = sys.argv[1] if len(sys.argv) > 1 else ''\n"
                 "if a == '--version':\n"
                 "    print('v2.0')\n"
                 "elif a == 'status':\n"
                 "    print('checking')\n"
                 "    print('Not logged in', file=sys.stderr)\n"
                 "    raise SystemExit(1)\n")
JSON_PY = ("import sys\n"
           "if sys.argv[1:] == ['status']:\n"
           "    print('{\\n  \"loggedIn\": false,\\n  \"authMethod\": \"none\"\\n}')\n"
           "    raise SystemExit(1)\n")
PUNCT_PY = ("import sys\n"
            "if sys.argv[1:] == ['status']:\n"
            "    print('Session expired, run faketool login')\n"
            "    print('}')\n"
            "    raise SystemExit(1)\n")
DASH_PY = ("import sys\n"
           "if sys.argv[1:] == ['status']:\n"
           "    print('---')\n"
           "    raise SystemExit(1)\n")


def fake(bindir, sh, py):
    winstub.exe(os.path.join(bindir, "faketool"), "#!/bin/sh\n" + sh, py)


class ToolTest(unittest.TestCase):
    def setUp(self):
        self.bin = tempfile.mkdtemp(prefix="detect-bin-")
        self.env = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + "/usr/bin:/bin"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.bin, ignore_errors=True)

    def test_not_installed(self):
        self.assertEqual(detect.verify(PROV), {"installed": False, "path": None, "version": None,
                                               "signed_in": None, "detail": ""})

    def test_installed_and_signed_in(self):
        fake(self.bin, 'case "$1" in --version) echo "faketool 1.19.5 (build x)";; status) printf "\033[32mLogged in\033[0m using ChatGPT\n";; esac\n', SIGNED_IN_PY)
        v = detect.verify(PROV)
        self.assertTrue(v["installed"])
        self.assertEqual(v["version"], "1.19.5")
        self.assertIs(v["signed_in"], True)
        self.assertEqual(v["detail"], "")

    def test_signed_out_shows_the_last_line(self):
        fake(self.bin, 'case "$1" in --version) echo "v2.0";; status) echo "checking"; echo "Not logged in" >&2; exit 1;; esac\n', SIGNED_OUT_PY)
        v = detect.verify(PROV)
        self.assertIs(v["signed_in"], False)
        self.assertEqual(v["detail"], "Not logged in")


    def test_signed_out_json_or_punctuation_shows_no_detail(self):
        fake(self.bin, 'case "$1" in status) printf \'{\\n  "loggedIn": false,\\n  "authMethod": "none"\\n}\\n\'; exit 1;; esac\n', JSON_PY)
        v = detect.verify(PROV)
        self.assertIs(v["signed_in"], False)
        self.assertEqual(v["detail"], "")
        fake(self.bin, 'case "$1" in status) echo "Session expired, run faketool login"; echo "}"; exit 1;; esac\n',
             PUNCT_PY)
        self.assertEqual(detect.verify(PROV)["detail"], "Session expired, run faketool login")
        fake(self.bin, 'case "$1" in status) echo "---"; exit 1;; esac\n', DASH_PY)
        self.assertEqual(detect.verify(PROV)["detail"], "")

class RepoTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="detect-repo-")
        os.makedirs(os.path.join(self.root, "web"))
        os.makedirs(os.path.join(self.root, "tests"))
        os.makedirs(os.path.join(self.root, ".github", "workflows"))
        os.makedirs(os.path.join(self.root, "node_modules", "x"))
        with open(os.path.join(self.root, "web", "package.json"), "w") as f:
            json.dump({"scripts": {"test": "vitest", "build": "vite build", "dev": "vite"}}, f)
        with open(os.path.join(self.root, "node_modules", "x", "package.json"), "w") as f:
            json.dump({"scripts": {"build": "x"}}, f)
        with open(os.path.join(self.root, "pyproject.toml"), "w") as f:
            f.write("[tool.pytest.ini_options]\n")
        with open(os.path.join(self.root, "Makefile"), "w") as f:
            f.write("test:\n\tpytest\nother:\n\ttrue\n")
        with open(os.path.join(self.root, ".github", "workflows", "ci.yml"), "w") as f:
            f.write("on: push\n")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_scan(self):
        s = detect.repo_scan(self.root)
        self.assertEqual(s["stack"], ["Python (pyproject.toml)", "Node.js (web/package.json)"])
        self.assertEqual(s["commands"], ["python3 -m pytest", "make test", "cd web && npm run build",
                                         "cd web && npm run test"])
        self.assertEqual(s["ci"], ["GitHub Actions: ci.yml"])

    def test_prefill(self):
        qs = ["Stack and conventions to keep (languages, frameworks, style, folder layout)? (offer what you detect)",
              "How are things built and tested (commands per project)? (offer what you detect)",
              "Areas that are always `lead-only` (e.g. auth, billing, migrations)?"]
        s = {"stack": ["A", "B"], "commands": ["c1"], "ci": []}
        self.assertEqual(detect.prefill(qs, s), ["A; B", "c1", ""])


if __name__ == "__main__":
    unittest.main()
