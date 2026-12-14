"""`company run` on Windows (work/2026-11-22-company-windows PLAN.md D4): each provider's `windows:` block gives an
argv with the prompt on stdin or as a file to read. Pure functions: the same tests run on every OS."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
_spec = importlib.util.spec_from_loader("company_cli_win", importlib.machinery.SourceFileLoader(
    "company_cli_win", os.path.join(HERE, "..", "bin", "company")))
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)


class WindowsArgv(unittest.TestCase):
    def setUp(self):
        self.provs = C.providers_all()
        self.pf = os.path.join(tempfile.mkdtemp(), "prompt.md")
        with open(self.pf, "w", encoding="utf-8") as f:
            f.write("line one\nسطر \"two\"\n")

    def test_every_headless_provider_has_a_windows_block(self):
        for name, p in self.provs.items():
            if p.get("headless"):
                self.assertTrue((p.get("windows") or {}).get("argv"), name)
                self.assertIn((p["windows"]).get("prompt", "stdin"), ("stdin", "file"), name)

    def test_claude_stdin_and_session(self):
        a = C.headless_argv(self.provs["claude"], "claude-x", self.pf, "/w", " --session-id abc")
        self.assertEqual(a[1:], ["-p", "--model", "claude-x", "--permission-mode", "bypassPermissions",
                                 "--session-id", "abc"])
        self.assertEqual((a.stdin, a.cwd), (self.pf, "/w"))
        self.assertTrue(str(a).endswith(" < " + self.pf))
        b = C.headless_argv(self.provs["claude"], "claude-x", self.pf, "/w")
        self.assertEqual(b[-1], "bypassPermissions")

    def test_codex_reads_stdin(self):
        a = C.headless_argv(self.provs["codex"], "gpt-x", self.pf, "/w")
        self.assertEqual(a[-1], "-")
        self.assertIn("/w", a)
        self.assertEqual(a.stdin, self.pf)

    def test_opencode_reads_the_file(self):
        a = C.headless_argv(self.provs["opencode"], "glm-x", self.pf, "/w", " --title t1")
        self.assertIsNone(a.stdin)
        self.assertEqual(a[-3:-1], ["--title", "t1"])
        self.assertIn(self.pf, a[-1])
        self.assertNotIn("\n", a[-1])
        self.assertEqual(self.provs["opencode"]["windows"]["read_back"][:3], ["opencode", "session", "list"])

    def test_run_streaming_sends_the_prompt_on_stdin(self):
        a = C.Argv([sys.executable, "-c", "import sys; d = sys.stdin.buffer.read(); print(len(d), d.count(b'\\n'))"])
        a.stdin, a.cwd = self.pf, tempfile.gettempdir()
        rc, tail = C.run_streaming(a)
        self.assertEqual(rc, 0)
        self.assertEqual(tail.split(), [str(os.path.getsize(self.pf)), "2"])


if __name__ == "__main__":
    unittest.main()
