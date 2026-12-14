import hermetic  # noqa: F401  (must be first: points machine state at a temp folder)
import os
import shutil
import subprocess
import tempfile
import sys
import unittest

KIT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(KIT, "company", "lib"))
import compat  # noqa: E402

INSTALL = os.path.join(KIT, "install.sh")
OLD = "ai" + "-kit"


def run_install(tmp, *args):
    env = {"HOME": tmp, "PATH": "/usr/bin:/bin", "COMPANY_STATE_DIR": tmp + "/state"}
    r = subprocess.run(["bash", INSTALL, *args], env=env, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


@unittest.skipIf(compat.IS_WIN, "install.sh is POSIX; Windows uses install.ps1 (scripts/smoke.ps1)")
class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="company-install-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for d in (".claude", ".config/opencode", ".gemini/config"):
            os.makedirs(os.path.join(self.tmp, d))

    def p(self, *parts):
        return os.path.join(self.tmp, *parts)

    def installed_files(self):
        out = []
        for d in (".claude", ".config/opencode", ".gemini/config"):
            for root, _, files in os.walk(self.p(d)):
                out += [os.path.join(root, f) for f in files]
        return out

    def test_fresh_install(self):
        code, out = run_install(self.tmp)
        self.assertEqual(code, 0, out)
        for f in (".claude/skills/company/SKILL.md",
                  ".claude/skills/sirb/SKILL.md",
                  ".config/opencode/skills/agency/SKILL.md",
                  ".config/opencode/skills/sirb/SKILL.md",
                  ".gemini/config/skills/company/SKILL.md",
                  ".gemini/config/skills/sirb/SKILL.md"):
            text = read(self.p(f))
            self.assertIn(KIT, text)
            self.assertIn("installed by company install.sh", text)
            self.assertNotIn("{{KIT}}", text)
        self.assertIn("skip codex", out)
        self.assertFalse(os.path.exists(self.p(".codex")))
        for bin_name, target_rel in (("sirb", "company/bin/company"),
                                     ("company", "company/bin/company"),
                                     ("agency", "agency/bin/agency")):
            link = self.p(".local/bin/" + bin_name)
            self.assertTrue(os.path.islink(link))
            self.assertEqual(os.path.realpath(link), os.path.join(KIT, target_rel))

    def test_no_old_kit_name_in_installed_files(self):
        run_install(self.tmp)
        files = self.installed_files()
        self.assertTrue(files)
        for f in files:
            self.assertNotIn(OLD, read(f), f)

    def test_second_run_changes_nothing(self):
        run_install(self.tmp)
        code, out = run_install(self.tmp)
        self.assertEqual(code, 0)
        for word in ("wrote", "updated", "backup"):
            self.assertNotIn(word, out)

    def test_foreign_file_skipped_then_forced(self):
        run_install(self.tmp)
        dest = self.p(".claude/skills/agency/SKILL.md")
        foreign = self.p("foreign.md")
        with open(foreign, "w") as f:
            f.write("not ours\n")
        os.remove(dest)
        os.symlink(foreign, dest)
        code, out = run_install(self.tmp)
        self.assertIn("skip    skills/agency/SKILL.md (exists, not ours", out)
        self.assertTrue(os.path.islink(dest))
        self.assertEqual(os.readlink(dest), foreign)
        code, out = run_install(self.tmp, "--force")
        self.assertEqual(code, 0, out)
        backups = []
        for root, _, files in os.walk(self.p("state/backups")):
            backups += [os.path.join(root, f) for f in files]
        self.assertEqual(len(backups), 1)
        self.assertTrue(os.path.islink(backups[0]))
        self.assertEqual(read(foreign), "not ours\n")
        self.assertFalse(os.path.islink(dest))
        self.assertIn("installed by company install.sh", read(dest))

    def test_foreign_command_skipped(self):
        os.makedirs(self.p(".local/bin"))
        target = self.p(".local/bin/company")
        with open(target, "w") as f:
            f.write("mine\n")
        code, out = run_install(self.tmp)
        self.assertIn("skip    company", out)
        self.assertEqual(read(target), "mine\n")
        self.assertFalse(os.path.islink(target))

    def test_force_backup_failure_never_writes_through_link(self):
        run_install(self.tmp)
        shutil.rmtree(self.p("state"))
        with open(self.p("state"), "w") as f:
            f.write("")
        keep = self.p("keep.md")
        with open(keep, "w") as f:
            f.write("KEEP")
        dest = self.p(".claude/skills/agency/SKILL.md")
        os.remove(dest)
        os.symlink(keep, dest)
        code, out = run_install(self.tmp, "--force")
        self.assertIn("error", out)
        self.assertTrue(os.path.islink(dest))
        self.assertEqual(read(keep), "KEEP")

    def test_bin_dir_literal_tilde_expands(self):
        code, out = run_install(self.tmp, "--bin-dir", "~/bin2")
        self.assertEqual(code, 0, out)
        link = self.p("bin2/company")
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.path.realpath(link), os.path.join(KIT, "company/bin/company"))
        self.assertFalse(os.path.exists(os.path.join(KIT, "~")))
        self.assertFalse(os.path.exists(os.path.join(os.getcwd(), "~")))

    def test_dry_run_creates_nothing(self):
        code, out = run_install(self.tmp, "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("[dry-run]", out)
        self.assertFalse(os.path.exists(self.p(".claude/skills")))
        self.assertFalse(os.path.exists(self.p(".local")))
        self.assertFalse(os.path.exists(self.p("state")))

    def test_uninstall_keeps_foreign(self):
        run_install(self.tmp)
        dest = self.p(".claude/skills/agency/SKILL.md")
        foreign = self.p("foreign.md")
        with open(foreign, "w") as f:
            f.write("not ours\n")
        os.remove(dest)
        os.symlink(foreign, dest)
        code, out = run_install(self.tmp, "--uninstall")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.p(".claude/skills/company/SKILL.md")))
        self.assertFalse(os.path.exists(self.p(".claude/skills/sirb/SKILL.md")))
        self.assertFalse(os.path.exists(self.p(".config/opencode/skills/sirb/SKILL.md")))
        self.assertFalse(os.path.exists(self.p(".gemini/config/skills/sirb/SKILL.md")))
        self.assertFalse(os.path.lexists(self.p(".local/bin/company")))
        self.assertFalse(os.path.lexists(self.p(".local/bin/sirb")))
        self.assertFalse(os.path.lexists(self.p(".local/bin/agency")))
        self.assertTrue(os.path.islink(dest))
        self.assertEqual(read(foreign), "not ours\n")
        # Foreign agency binary not pointing to our kit is preserved on --uninstall
        foreign_bin = self.p(".local/bin/agency")
        os.makedirs(os.path.dirname(foreign_bin), exist_ok=True)
        with open(foreign_bin, "w") as f:
            f.write("#!/bin/sh\n")
        code, out = run_install(self.tmp, "--uninstall")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(foreign_bin))

    def test_unknown_option_fails(self):
        code, _ = run_install(self.tmp, "--nope")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
