"""The Windows Credential Manager backend of lib/keystore.py (work/2026-11-22-company-windows PLAN.md D6, must-have
3). Runs on Windows only (the Actions windows job), under a throwaway service name, and removes what it wrote."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import sys
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import keystore  # noqa: E402


@unittest.skipUnless(sys.platform == "win32", "Windows Credential Manager")
class WinCred(unittest.TestCase):
    def setUp(self):
        self.svc = mock.patch.object(keystore, "SERVICE", "dev.sirb.test-" + uuid.uuid4().hex[:8])
        self.svc.start()
        self.addCleanup(self.svc.stop)

    def test_default_backend(self):
        with mock.patch.dict(os.environ, {"COMPANY_KEYSTORE": ""}):
            self.assertEqual(keystore.backend(), "wincred")

    def test_put_get_delete(self):
        secret = "test-not-a-key-" + uuid.uuid4().hex
        keystore._put("wincred", "anthropic", secret)
        self.addCleanup(keystore._del, "wincred", "anthropic")
        self.assertEqual(keystore._get("wincred", "anthropic"), secret)
        keystore._put("wincred", "anthropic", secret + "x")  # replaces
        self.assertEqual(keystore._get("wincred", "anthropic"), secret + "x")
        keystore._del("wincred", "anthropic")
        self.assertIsNone(keystore._get("wincred", "anthropic"))
        self.assertFalse(os.path.exists(keystore._file("anthropic")), "a plain-text file was written")

    def test_missing_is_none(self):
        self.assertIsNone(keystore._get("wincred", "nothing-" + uuid.uuid4().hex[:6]))


if __name__ == "__main__":
    unittest.main()
