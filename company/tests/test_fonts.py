"""The console's Arabic font (lib/fonts.py, /app/fonts*, `company fonts`): off by default, served only from the
owner's folder and only under the five exact names, never a file in the kit."""
import hermetic  # noqa: F401  (first: isolates machine state)
import http.client
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.realpath(os.path.join(HERE, "..", ".."))
BIN = os.path.join(KIT, "company", "bin", "company")
sys.path.insert(0, os.path.join(KIT, "company", "lib"))
import compat  # noqa: E402
import fonts  # noqa: E402
import progress_serve  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def font_dir(names=fonts.NAMES, body=b"wOF2fake-font-bytes"):
    d = tempfile.mkdtemp(prefix="company-fonts-")
    for n in names:
        with open(os.path.join(d, n), "wb") as f:
            f.write(body + n.encode())
    return d


class FontsLibTest(unittest.TestCase):
    def setUp(self):
        fonts.off()
        self.dirs = []

    def tearDown(self):
        fonts.off()
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def mk(self, *a, **k):
        d = font_dir(*a, **k)
        self.dirs.append(d)
        return d

    def test_off_by_default(self):
        self.assertEqual(fonts.status(), {"on": False, "found": False, "missing": [], "link": fonts.LINK})
        self.assertIsNone(fonts.file_for(fonts.NAMES[1]))
        self.assertNotIn("@font-face", fonts.css())

    def test_set_needs_all_five_woff2_files(self):
        with self.assertRaises(fonts.FontError):
            fonts.set_arabic(self.mk(fonts.NAMES[:4]))
        with self.assertRaises(fonts.FontError):
            fonts.set_arabic(self.mk(body=b"OTTO"))  # not woff2
        with self.assertRaises(fonts.FontError):
            fonts.set_arabic(os.path.join(self.mk(), "nope"))
        self.assertFalse(fonts.status()["on"])

    def test_on_serves_exact_names_only_and_writes_owner_only_state(self):
        d = self.mk()
        st = fonts.set_arabic(d)
        self.assertEqual((st["on"], st["found"], st["missing"]), (True, True, []))
        if not compat.IS_WIN:  # POSIX file modes: Windows has no 0600 bits
            self.assertEqual(stat.S_IMODE(os.stat(fonts.path()).st_mode), 0o600)
        self.assertEqual(fonts.file_for("thmanyahsans-Bold.woff2"), os.path.join(os.path.realpath(d),
                                                                                "thmanyahsans-Bold.woff2"))
        for bad in ("../fonts.yml", "thmanyahsans-bold.woff2", "x.woff2", "", "thmanyahsans-Bold.woff2/"):
            self.assertIsNone(fonts.file_for(bad), bad)
        css = fonts.css()
        self.assertEqual(css.count("@font-face"), 3)
        for w, n in fonts.USED:
            self.assertIn(f"url(/app/fonts/thmanyahsans-{w}.woff2)", css)
            self.assertIn(f"font-weight: {n};", css)
        os.remove(os.path.join(d, "thmanyahsans-Medium.woff2"))
        self.assertEqual(fonts.status()["missing"], ["thmanyahsans-Medium.woff2"])
        self.assertNotIn("@font-face", fonts.css())
        self.assertTrue(fonts.off())
        self.assertFalse(fonts.off())


class FontsRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="company-fonts-root-")
        subprocess.run(["git", "init", "-q", cls.root], check=True)
        os.makedirs(os.path.join(cls.root, "company"))
        with open(os.path.join(cls.root, "company", "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {}\n")
        cls.dir = font_dir()
        cls.port = free_port()
        cls.srv = progress_serve._Server(cls.root, "Demo", cls.port)
        threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        fonts.off()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.root, ignore_errors=True)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def get(self, path, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={"Host": host or f"127.0.0.1:{self.port}"})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body, r

    def test_off_404_and_empty_css(self):
        fonts.off()
        self.assertEqual(self.get("/app/fonts/thmanyahsans-Regular.woff2")[0], 404)
        st, body, r = self.get("/app/fonts.css")
        self.assertEqual((st, r.getheader("Content-Type")), (200, "text/css; charset=utf-8"))
        self.assertNotIn(b"@font-face", body)

    def test_on_serves_the_five_names_only(self):
        fonts.set_arabic(self.dir)
        try:
            for n in fonts.NAMES:
                st, body, r = self.get(f"/app/fonts/{n}")
                self.assertEqual((st, r.getheader("Content-Type"), r.getheader("Cache-Control")),
                                 (200, "font/woff2", "private, max-age=86400"), n)
                self.assertEqual(body, b"wOF2fake-font-bytes" + n.encode())
            for bad in ("/app/fonts/../fonts.css", "/app/fonts/%2e%2e/index.html", "/app/fonts/x.woff2",
                        "/app/fonts/thmanyahsans-regular.woff2", "/app/fonts/", "/app/fonts/thmanyahsans-Bold.otf",
                        "/app/fonts/sub/thmanyahsans-Bold.woff2"):
                self.assertEqual(self.get(bad)[0], 404, bad)
            self.assertEqual(self.get(f"/app/fonts/{fonts.NAMES[0]}", host=f"evil.example:{self.port}")[0], 403)
            st, body, _ = self.get("/app/fonts.css")
            self.assertEqual((st, body.count(b"@font-face")), (200, 3))
            st, body, _ = self.get("/app/index.html")
            self.assertIn(b'href="fonts.css"', body)
        finally:
            fonts.off()


class FontsCliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, BIN, "fonts", *args], capture_output=True, text=True,
                              env=dict(os.environ, COMPANY_PROGRESS="0"))

    def test_cli_on_status_off(self):
        d = font_dir()
        try:
            r = self.run_cli()
            self.assertEqual(r.returncode, 0)
            self.assertIn("Arabic font: off", r.stdout)
            r = self.run_cli("arabic", os.path.join(d, "missing"))
            self.assertEqual(r.returncode, 2)
            self.assertIn("is not a folder", r.stderr)
            r = self.run_cli("arabic", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Arabic font: Thmanyah Sans from", r.stdout)
            self.assertIn("Arabic font off", self.run_cli("arabic", "--off").stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)
            fonts.off()


class NoFontFilesInKitTest(unittest.TestCase):
    # The only font files the kit may track: its own Noto Sans Arabic (SIL OFL 1.1, OFL.txt beside them). Never
    # Thmanyah (its license forbids redistribution) or any other font.
    NOTO = {f"ui/assets/noto-sans-arabic/noto-sans-arabic-{w}.woff2" for w in (400, 500, 700)}

    def test_no_font_file_tracked(self):
        out = subprocess.run(["git", "-C", KIT, "ls-files"], capture_output=True, text=True).stdout.lower()
        fonts = {f for f in out.splitlines() if f.endswith((".woff", ".woff2", ".otf", ".ttf"))}
        self.assertEqual(fonts - self.NOTO, set())
        self.assertNotIn("thmanyah", out)  # no Thmanyah file, under any name

    def test_noto_ships_with_its_license(self):
        with open(os.path.join(KIT, "ui", "assets", "noto-sans-arabic", "OFL.txt")) as f:
            self.assertIn("SIL Open Font License, Version 1.1", f.read())


if __name__ == "__main__":
    unittest.main()
