"""CI diagnostic (work 2026-11-22-company-windows): start `company serve` the ways the tests do and say what the port
answers and when; a child that has not answered within 20 s prints every thread's stack (faulthandler). Not a test."""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import compat  # noqa: E402
import progress_serve  # noqa: E402
from test_progress_serve import free_port, make_repo  # noqa: E402

COMPANY = os.path.realpath(os.path.join(HERE, "..", "bin", "company"))
CHILD = ("import faulthandler, runpy, sys; faulthandler.dump_traceback_later(20, exit=True); "
         "sys.argv = ['company', 'serve', '--port', sys.argv[1]]; runpy.run_path(%r, run_name='__main__')" % COMPANY)


def kind(found):
    return "nothing listens" if found is None else ("company" if found else "no answer / not ours")


def show(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            print(f.read()[-6000:])
    except OSError as e:
        print("(no log: %s)" % e)


# 1. a free port, as probe() sees it
port = free_port()
t0 = time.time()
print("probe of a free port: %s in %.2f s" % (kind(progress_serve.probe(port)), time.time() - t0))

# 2. ensure(), as `company open --no-browser` does
root = make_repo(tempfile.mkdtemp(), "diag")
port = free_port()
t0 = time.time()
url = progress_serve.ensure(root, "never", company_bin=COMPANY, port=port)
print("ensure() -> %s in %.1f s; probe now: %s" % (url, time.time() - t0, kind(progress_serve.probe(port, 2))))
show(os.path.join(root, "company", ".dispatch", "serve.log"))
found = progress_serve.probe(port, 2)
if found and found.get("pid"):
    compat.terminate(found["pid"])

# 3. a child started like the tests' consoles (own session, output to a file, unbuffered), stacks after 20 s
root = make_repo(tempfile.mkdtemp(), "diag2")
port = free_port()
log = os.path.join(root, "serve-child.log")
spawn = {} if compat.IS_WIN else {"start_new_session": True}
with open(log, "ab") as out:
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", CHILD, str(port)], cwd=root, stdin=subprocess.DEVNULL,
                         stdout=out, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUNBUFFERED="1",
                                                                         COMPANY_PROGRESS_OPEN="0"), **spawn)
t0 = time.time()
seen = []
while time.time() - t0 < 30 and p.poll() is None:
    k = kind(progress_serve.probe(port, 1))
    if not seen or seen[-1][1] != k:
        seen.append((round(time.time() - t0, 1), k))
    if k == "company":
        break
    time.sleep(0.2)
print("child: %s (exit %r)" % (seen, p.poll()))
if p.poll() is None:
    p.kill()
p.wait()
show(log)
