"""Tests for lib/compat.py (work/2026-11-22-company-windows PLAN.md D1): the same tests on macOS, Linux and Windows."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)
import compat  # noqa: E402

HOLDER = ("import sys; sys.path.insert(0, sys.argv[1]); import compat; f = open(sys.argv[2], 'a'); compat.lock(f); "
          "print('locked', flush=True); sys.stdin.read()")


class Locks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "events.jsonl")
        with open(self.path, "w") as f:
            f.write("hello\n")

    def hold(self):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, LIB, self.path], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline().strip(), "locked")
        return p

    def test_other_process_holds_it(self):
        p = self.hold()
        try:
            with open(self.path, "a") as f:
                self.assertFalse(compat.lock(f, blocking=False))
            with open(self.path) as f:  # the locked file stays readable (Windows: the lock is past its end)
                self.assertEqual(f.read(), "hello\n")
            with open(self.path, "a") as f:  # and writable
                f.write("more\n")
        finally:
            p.stdin.close()
            p.wait(timeout=30)
        deadline = time.time() + 5
        while True:
            with open(self.path, "a") as f:
                if compat.lock(f, blocking=False):
                    compat.unlock(f)
                    break
            self.assertLess(time.time(), deadline, "the lock was not released when its holder ended")
            time.sleep(0.1)

    def test_lock_unlock_descriptor_keeps_position(self):
        fd = os.open(self.path, os.O_RDWR | compat.O_BINARY)
        try:
            os.lseek(fd, 3, os.SEEK_SET)
            self.assertTrue(compat.lock(fd))
            self.assertEqual(os.lseek(fd, 0, os.SEEK_CUR), 3)
            compat.unlock(fd)
            self.assertEqual(os.lseek(fd, 0, os.SEEK_CUR), 3)
            self.assertTrue(compat.lock(fd, blocking=False))
            compat.unlock(fd)
        finally:
            os.close(fd)

    def test_blocking_lock_waits_for_release(self):
        p = self.hold()
        t0 = time.time()
        try:
            with open(self.path, "a") as f:
                threading.Timer(0.5, p.stdin.close).start()
                self.assertTrue(compat.lock(f))
                compat.unlock(f)
        finally:
            p.wait(timeout=30)
        self.assertGreaterEqual(time.time() - t0, 0.4)


class Processes(unittest.TestCase):
    def test_alive_and_gone(self):
        self.assertTrue(compat.pid_alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait(timeout=30)
        self.assertFalse(compat.pid_alive(p.pid))

    def test_pid_alive_never_kills(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertTrue(compat.pid_alive(p.pid))
            time.sleep(0.2)
            self.assertIsNone(p.poll(), "pid_alive stopped the process")
        finally:
            p.kill()
            p.wait(timeout=30)

    def test_terminate_and_started_at(self):
        p = compat.popen_detached([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if compat.IS_WIN:
            t = compat.started_at(p.pid)
            self.assertIsInstance(t, int)
            self.assertEqual(compat.started_at(p.pid), t)
        else:
            self.assertIsNone(compat.started_at(p.pid))
        compat.terminate(p.pid)
        p.wait(timeout=30)
        self.assertFalse(compat.pid_alive(p.pid))
        with self.assertRaises(ProcessLookupError):  # gone: the same error on both platforms
            compat.terminate(p.pid)

    def test_resolve(self):
        self.assertEqual(compat.resolve([]), [])
        argv = compat.resolve(["python" if compat.IS_WIN else "sh", "-c", "x"])
        self.assertEqual(argv[1:], ["-c", "x"])
        if compat.IS_WIN:
            self.assertTrue(os.path.isabs(argv[0]), argv[0])
        else:
            self.assertEqual(argv[0], "sh")
        self.assertEqual(compat.python_cmd()[0], sys.executable)


class Links(unittest.TestCase):
    def test_folder_link(self):
        tmp = tempfile.mkdtemp()
        target, link = os.path.join(tmp, "data", "work"), os.path.join(tmp, "repo", "work")
        os.makedirs(target)
        os.makedirs(os.path.dirname(link))
        with open(os.path.join(target, "a.md"), "w") as f:
            f.write("x")
        self.assertFalse(compat.is_dir_link(target))
        compat.make_dir_link(target, link)
        self.assertTrue(compat.is_dir_link(link))
        self.assertEqual(os.path.normcase(compat.read_dir_link(link)), os.path.normcase(target))
        self.assertTrue(os.path.isfile(os.path.join(link, "a.md")))
        compat.remove_dir_link(link)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.isfile(os.path.join(target, "a.md")), "removing the link removed its files")


class Misc(unittest.TestCase):
    def test_tmp_dir(self):
        self.assertEqual(compat.tmp_dir(), tempfile.gettempdir() if compat.IS_WIN else "/tmp")
        self.assertTrue(os.path.isdir(compat.tmp_dir()))

    def test_o_binary(self):
        self.assertEqual(compat.O_BINARY, getattr(os, "O_BINARY", 0))


if __name__ == "__main__":
    unittest.main()
