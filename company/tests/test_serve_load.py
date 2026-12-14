"""The console server takes a page load's burst of parallel requests without resetting any (listen backlog)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import concurrent.futures
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import progress_serve  # noqa: E402

UI = progress_serve.UI_DIR


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class ServeLoadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="company-load-")
        subprocess.run(["git", "init", "-q", cls.root], check=True)
        os.makedirs(os.path.join(cls.root, "company"))
        with open(os.path.join(cls.root, "company", "company.yml"), "w") as f:
            f.write("product: Demo\nlead_family: claude\nproviders: [claude]\nroles: {}\n")
        cls.port = free_port()
        cls.srv = progress_serve._Server(cls.root, "Demo", cls.port)
        cls.t = threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.root, ignore_errors=True)

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.port})
            r = c.getresponse()
            r.read()
            return r.status
        finally:
            c.close()

    def test_backlog_is_raised(self):
        self.assertGreaterEqual(progress_serve._Server.request_queue_size, 128)

    def test_eighty_parallel_requests_all_answer(self):
        files = []
        for base, _, names in os.walk(UI):
            for n in names:
                if n.endswith((".js", ".css", ".json")):
                    files.append("/app/" + os.path.relpath(os.path.join(base, n), UI).replace(os.sep, "/"))
        paths = (files * 4)[:80]
        self.assertGreaterEqual(len(paths), 40)
        with concurrent.futures.ThreadPoolExecutor(max_workers=80) as ex:
            got = list(ex.map(lambda p: (p, self.get(p)), paths))
        self.assertEqual([g for g in got if g[1] != 200], [])


if __name__ == "__main__":
    unittest.main()
