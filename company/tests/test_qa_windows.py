"""qa acceptance tests: the kit runs on Windows without WSL (work folder 2026-11-22-company-windows, REQUEST.md
must-haves 1–6 as AC1–AC6; PLAN.md D1–D9; QA-PLAN.md).

They run in both jobs of `.github/workflows/tests.yml`: on `windows-latest` (real Windows, PowerShell, `.cmd` shims, the
Credential Manager) and on `macos-latest` / this Mac (must-have 5: nothing changes there). A test that only means
something on Windows is skipped elsewhere, with the reason. Every test has its own throwaway home, state dir and
product; the AI CLIs are fakes that never call a model; the registry is written only on a CI runner (AC1, new window).
Titles: `windows AC<n> — <criterion>` (each test's first docstring line). Prepared before the build: expected to fail
until the feature lands.
"""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
import uuid
from unittest import mock

import qa_windows_kit as k

WIN_ONLY = unittest.skipUnless(k.IS_WIN, "Windows only: what this checks does not exist on macOS / Linux")
POSIX_ONLY = unittest.skipIf(k.IS_WIN, "macOS / Linux only (must-have 5)")
ON_CI = os.environ.get("CI") == "1" and os.environ.get("GITHUB_ACTIONS") == "true"
ARABIC = "اكتب ملف الاختبار ثم شغّله — المهمة كلها هنا"


def shells():
    """The PowerShells on this machine: Windows PowerShell 5.1 (what a colleague has by default) and pwsh 7."""
    return [s for s in ("powershell", "pwsh") if shutil.which(s)]


def ps(shell, args, e, timeout=180):
    return subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                           os.path.join(k.KIT, "install.ps1")] + list(args), env=e, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def same_dir(a, b):
    n = lambda p: os.path.normcase(os.path.realpath(p)).rstrip("\\/")  # noqa: E731
    return n(a) == n(b)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = k.tmp()
        self.addCleanup(k.rm, self.root)
        self.home = os.path.join(self.root, "home")
        os.makedirs(os.path.join(self.home, ".claude"))  # Claude Code "installed": its folder exists
        self.fakebin = k.fake_tools(os.path.join(self.root, "fakebin"))
        self.rec = os.path.join(self.root, "records")
        self.e = k.env(self.home, path_first=[self.fakebin], extra={"QA_FAKE_RECORD": self.rec})


# =============================================================================================== AC1
class AC1Install(Base):
    def test_ac1_install_ps1_shape(self):
        """windows AC1 — install.ps1 is in the kit, plain ASCII, with install.sh's options and -NoPathChange"""
        p = os.path.join(k.KIT, "install.ps1")
        self.assertTrue(os.path.isfile(p), "no install.ps1 at the kit's root")
        with open(p, "rb") as f:
            raw = f.read()
        bad = sorted({b for b in raw if b > 0x7F})
        self.assertEqual(bad, [], "install.ps1 must be ASCII only (PowerShell 5.1 reads a BOM-less file as ANSI)")
        text = raw.decode("ascii")
        for opt in ("DryRun", "Uninstall", "Force", "Deps", "NoPathChange", "BinDir"):
            self.assertRegex(text, r"\$%s\b" % opt, f"install.ps1 has no -{opt}")
        self.assertIn("installed by company install.sh", text, "the adapters' shared mark (D5)")

    def _install(self, shell, *extra):
        self.bindir = os.path.join(self.root, "bin")
        return ps(shell, ["-BinDir", self.bindir] + list(extra), self.e)

    @WIN_ONLY
    def test_ac1_install_writes_shims_and_skill(self):
        """windows AC1 — install.ps1 (PowerShell 5.1 and 7) writes company/agency for cmd, PowerShell and Git Bash and the Claude Code skill; company where answers through the shim"""
        self.assertTrue(shells(), "no PowerShell found")
        for sh in shells():
            with self.subTest(shell=sh):
                k.rm(os.path.join(self.root, "bin"))
                k.rm(os.path.join(self.home, ".claude", "skills"))
                r = self._install(sh, "-NoPathChange")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                for f in ("company.cmd", "agency.cmd", "company", "agency"):
                    self.assertTrue(os.path.isfile(os.path.join(self.bindir, f)), f"no {f} in -BinDir\n{r.stdout}")
                skill = os.path.join(self.home, ".claude", "skills", "company", "SKILL.md")
                self.assertTrue(os.path.isfile(skill), r.stdout)
                with open(skill, encoding="utf-8") as fh:
                    self.assertIn(k.KIT.replace("\\", "/"), fh.read(), "the skill names the kit with forward slashes")
                w = subprocess.run(["cmd", "/c", os.path.join(self.bindir, "company.cmd"), "where"], env=self.e,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                self.assertEqual(w.returncode, 0, w.stdout + w.stderr)
                self.assertTrue(same_dir(w.stdout.strip().splitlines()[-1], k.KIT), w.stdout)

    @WIN_ONLY
    def test_ac1_second_run_changes_nothing(self):
        """windows AC1 — a second install.ps1 run changes nothing"""
        sh = shells()[0]
        self.assertEqual(self._install(sh, "-NoPathChange").returncode, 0)
        snap = {os.path.join(dp, n): os.path.getmtime(os.path.join(dp, n))
                for top in (self.bindir, self.home) for dp, _d, fn in os.walk(top) for n in fn}
        time.sleep(1.1)
        r = self._install(sh, "-NoPathChange")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotRegex(r.stdout, r"\b(wrote|updated)\b", "the second run reports a write")
        after = {os.path.join(dp, n): os.path.getmtime(os.path.join(dp, n))
                 for top in (self.bindir, self.home) for dp, _d, fn in os.walk(top) for n in fn}
        self.assertEqual(after, snap, "the second run touched files")

    @WIN_ONLY
    def test_ac1_dry_run_writes_nothing(self):
        """windows AC1 — install.ps1 -DryRun writes nothing"""
        before = sorted(os.path.join(dp, n) for dp, _d, fn in os.walk(self.home) for n in fn)
        r = self._install(shells()[0], "-DryRun", "-NoPathChange")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.bindir), "-DryRun made the bin folder")
        after = sorted(os.path.join(dp, n) for dp, _d, fn in os.walk(self.home) for n in fn)
        self.assertEqual(after, before)

    @WIN_ONLY
    @unittest.skipUnless(ON_CI, "writes the user PATH in the registry: only on a throwaway CI runner")
    def test_ac1_new_window_and_uninstall(self):
        """windows AC1 — company is found from a new window's PATH (the registry); -Uninstall takes back its shims, the skill and only its own PATH entry"""
        import winreg
        sh = shells()[0]
        foreign = os.path.join(self.root, "bin", "notes.txt")
        os.makedirs(os.path.dirname(foreign))
        with open(foreign, "w") as f:
            f.write("not ours")
        r = self._install(sh)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        def user_path():
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                v, typ = winreg.QueryValueEx(key, "Path")
            return v, typ
        up, typ = user_path()
        self.assertEqual(typ, winreg.REG_EXPAND_SZ, "the user PATH stays REG_EXPAND_SZ")
        self.assertTrue(any(same_dir(os.path.expandvars(x), self.bindir) for x in up.split(";") if x))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as key:
            mp = winreg.QueryValueEx(key, "Path")[0]
        fresh = dict(self.e, PATH=os.path.expandvars(mp + ";" + up))  # what a new window starts with
        w = subprocess.run(["cmd", "/c", "company", "where"], env=fresh, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(w.returncode, 0, w.stdout + w.stderr)
        self.assertTrue(same_dir(w.stdout.strip().splitlines()[-1], k.KIT), w.stdout)

        u = ps(sh, ["-Uninstall", "-BinDir", self.bindir], self.e)
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        for f in ("company.cmd", "agency.cmd", "company", "agency"):
            self.assertFalse(os.path.exists(os.path.join(self.bindir, f)), f"{f} still there")
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "skills", "company", "SKILL.md")))
        self.assertTrue(os.path.isfile(foreign), "-Uninstall removed a file it did not install")
        up2, _ = user_path()
        self.assertFalse(any(same_dir(os.path.expandvars(x), self.bindir) for x in up2.split(";") if x))
        self.assertEqual([x for x in up2.split(";") if x],
                         [x for x in up.split(";") if x and not same_dir(os.path.expandvars(x), self.bindir)],
                         "-Uninstall changed PATH entries it did not add")


# =============================================================================================== AC2
class AC2Commands(Base):
    def test_ac2_no_posix_only_calls_outside_compat(self):
        """windows AC2 — no kit module imports fcntl outside lib/compat.py (it does not exist on Windows)"""
        srcs = [os.path.join(k.KIT, "company", "bin", "company"), os.path.join(k.KIT, "agency", "bin", "agency")]
        for top in ("company", "agency", "scripts"):
            for dp, _d, fn in os.walk(os.path.join(k.KIT, top)):
                if os.sep + "tests" in dp:
                    continue
                srcs += [os.path.join(dp, n) for n in fn if n.endswith(".py")]
        compat = os.path.join(k.KIT, "company", "lib", "compat.py")
        self.assertTrue(os.path.isfile(compat), "no company/lib/compat.py")
        bad = []
        for p in srcs:
            if os.path.realpath(p) == os.path.realpath(compat):
                continue
            with open(p, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if re.match(r"\s*(import fcntl|from fcntl )", line):
                        bad.append(f"{os.path.relpath(p, k.KIT)}:{i}: {line.strip()}")
        self.assertEqual(bad, [], "fcntl imported outside compat (ImportError on Windows)")

    def test_ac2_start_status_seat_where(self):
        """windows AC2 — company start, status, seat and where work in a throwaway product"""
        p = k.product(self.root, self.e)
        self.assertTrue(os.path.isfile(os.path.join(p, "company", "company.yml")))
        for args in (["status"], ["seat", "lead", "--cmd"], ["seat", "builder", "--tier", "low"], ["where"]):
            with self.subTest(args=args):
                r = k.co(args, p, self.e)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertTrue(r.stdout.strip(), "no output")
                self.assertNotIn("Traceback", r.stderr)
        self.assertTrue(same_dir(k.co(["where"], p, self.e).stdout.strip().splitlines()[-1], k.KIT))

    def test_ac2_run_gives_the_whole_task(self):
        """windows AC2 — company run builder gives the AI CLI the whole task (Arabic, over 8191 characters) and runs it in the workdir"""
        p = k.product(self.root, self.e)
        marker = "QA-MARK-" + uuid.uuid4().hex
        task = os.path.join(self.root, "task.md")
        body = "\n".join([marker, ARABIC, "a line with \"quotes\" & <angle> | pipe % percent ^ caret"]
                         + ["filler line %04d so the prompt passes cmd.exe's 8191-character limit" % i
                            for i in range(160)] + ["END-" + marker])
        self.assertGreater(len(body), 8191)
        with open(task, "w", encoding="utf-8") as f:
            f.write(body)
        r = k.co(["run", "builder", "--tier", "low", "--task-file", task, "--workdir", p], p, self.e, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        recs = [x for x in k.records(self.rec) if x["tool"] in k.TOOLS]
        self.assertTrue(recs, "no fake AI CLI ran\n" + r.stdout + r.stderr)
        x = recs[-1]
        got = x["stdin"] + "\n" + x.get("prompt_file_text", "") + "\n" + "\n".join(x["argv"])
        for needle in (marker, ARABIC, "END-" + marker, "& <angle> | pipe % percent ^ caret"):
            self.assertIn(needle, got, f"{x['tool']} did not get the whole task (missing {needle[:30]!r})")
        self.assertTrue(same_dir(x["cwd"], p) or any(same_dir(a, p) for a in x["argv"] if os.path.isdir(a)),
                        f"{x['tool']} ran in {x['cwd']}, not the workdir")

    def test_ac2_bg_and_wait(self):
        """windows AC2 — company bg / wait: exit 0 with the output in the log, exit 3 passed on, a one-string shell line"""
        logs = os.path.join(self.root, "logs")
        os.makedirs(logs)
        cases = [("ok", ["--", sys.executable, "-c", "print('qa bg ok ' + 'مرحبا')"], 0,
                  "qa bg ok"),
                 ("three", ["--", sys.executable, "-c", "import sys; sys.exit(3)"], 3, None),
                 ("shell", ["--", "echo qa shell line ok"], 0, "qa shell line ok")]
        for name, argv, code, text in cases:
            with self.subTest(name):
                log = os.path.join(logs, name + ".log")
                r = k.co(["bg", "--log", log, "--cwd", self.root] + argv, self.root, self.e)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                w = k.co(["wait", log], self.root, self.e, timeout=600)
                self.assertEqual(w.returncode, code, w.stdout + w.stderr)
                self.assertRegex(w.stdout, r"(?m)^exit %d\b" % code)
                if text:
                    with open(log, encoding="utf-8", errors="replace") as f:
                        self.assertIn(text, f.read())

    def test_ac2_event_log_two_writers_and_a_reader(self):
        """windows AC2 — two processes append to one event log: every line whole, LF only; the log stays readable while its lock is held"""
        data = os.path.join(self.root, "data")
        mid = "0123456789ab"
        n = 120
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import events\n"
                "for i in range(int(sys.argv[3])):\n"
                "    events.append(sys.argv[2], events.make('idea.added', 'i-qa', {'n': i, 'w': sys.argv[4],"
                " 't': 'فكرة'}, actor='qa', machine_id=sys.argv[5], ts='2026-11-22T10:00:00.000Z'))\n")
        ps_ = [subprocess.Popen(k.python_cmd() + ["-c", code, k.LIB, data, str(n), w, mid], env=self.e)
               for w in ("a", "b")]
        for p in ps_:
            self.assertEqual(p.wait(timeout=120), 0)
        f = os.path.join(data, "events", mid, "2026-11.jsonl")
        with open(f, "rb") as fh:
            raw = fh.read()
        self.assertNotIn(b"\r\n", raw, "event lines must be LF (O_BINARY) in the shared data repo")
        lines = raw.split(b"\n")
        self.assertEqual(lines[-1], b"")
        evs = [json.loads(x) for x in lines[:-1]]
        self.assertEqual(len(evs), 2 * n)
        self.assertEqual(sorted((e["data"]["w"], e["data"]["n"]) for e in evs),
                         sorted((w, i) for w in ("a", "b") for i in range(n)))

        hold = ("import sys, time; sys.path.insert(0, sys.argv[1]); import events\n"
                "with events.locked(sys.argv[2]):\n    print('held', flush=True); time.sleep(4)\n")
        h = subprocess.Popen(k.python_cmd() + ["-c", hold, k.LIB, f], env=self.e, stdout=subprocess.PIPE, text=True)
        self.addCleanup(h.kill)
        self.assertEqual(h.stdout.readline().strip(), "held")
        with open(f, "rb") as fh:  # Windows byte locks are mandatory: a lock on the data would fail this read
            self.assertEqual(fh.read(), raw)
        import compat
        with open(f, "rb") as fh:
            self.assertFalse(compat.lock(fh, blocking=False), "a second process got the lock while it was held")
        self.assertEqual(h.wait(timeout=30), 0)
        with open(f, "rb") as fh:
            self.assertTrue(compat.lock(fh, blocking=False), "the lock is not free after the holder let go")
            compat.unlock(fh)

    @WIN_ONLY
    def test_ac2_alive_check_never_kills(self):
        """windows AC2 — asking whether a run or a bg job is alive never stops it (os.kill(pid, 0) terminates on Windows)"""
        import compat
        import jobs
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(p.kill)
        for _ in range(3):
            self.assertTrue(compat.pid_alive(p.pid))
        time.sleep(0.5)
        self.assertIsNone(p.poll(), "the process died after pid_alive (os.kill(pid, 0) terminates on Windows)")
        import watcher  # the console's run heartbeat check goes through it
        if hasattr(watcher, "_alive"):
            watcher._alive(p.pid)
            time.sleep(0.5)
            self.assertIsNone(p.poll(), "watcher._alive stopped the process")
        self.assertTrue(jobs.running({"pid": p.pid, "ctime": compat.started_at(p.pid)}))
        time.sleep(0.5)
        self.assertIsNone(p.poll(), "jobs.running stopped the process")
        self.assertFalse(jobs.running({"pid": p.pid, "ctime": 1}), "a reused pid (other creation time) is not the job")
        p.kill()
        p.wait()
        self.assertFalse(compat.pid_alive(p.pid))

    def test_ac2_state_v2_links_idea_handoff_sync(self):
        """windows AC2 — state v2: company/work and company/handoffs link to the data repo (junctions on Windows), idea and hand-off land there, doctor OK, sync pushes"""
        import compat
        p = k.product(self.root, self.e, name="QaWinTwo")
        remote = os.path.join(self.root, "data-remote.git")
        k.git("init", "-q", "--bare", remote, e=self.e)
        with open(os.path.join(p, "company", "company.yml"), "a", encoding="utf-8") as f:
            f.write("state: v2\ndata_repo: %s\n" % remote.replace("\\", "/"))
        data = os.path.join(self.root, "data-v2")
        for args in (["state", "init", "--data", data], ["refresh"]):
            r = k.co(args, p, self.e)
            self.assertEqual(r.returncode, 0, f"company {' '.join(args)}: " + r.stdout + r.stderr)
        for d in ("work", "handoffs"):
            link = os.path.join(p, "company", d)
            self.assertTrue(compat.is_dir_link(link), f"company/{d} is not a folder link")
            self.assertTrue(same_dir(compat.read_dir_link(link), os.path.join(data, d)))
        self.assertRegex(k.co(["state", "show"], p, self.e).stdout, r"(?m)^state: v2")
        self.assertRegex(k.co(["idea", "add", "qa idea فكرة"], p, self.e).stdout, r"(?m)^i-")
        self.assertRegex(k.co(["handoff", "qa", "qa hand-off", "--as", "lead"], p, self.e).stdout, r"(?m)^h-")
        r = k.co(["state", "doctor"], p, self.e)
        self.assertRegex(r.stdout, r"^doctor: OK", r.stdout + r.stderr)
        r = k.co(["sync"], p, self.e)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = k.git("--git-dir=" + remote, "log", "--format=%s", "main", e=self.e).stdout
        self.assertRegex(log, r"(?m)^sync ", "nothing pushed to the data remote")
        evs = b"".join(open(os.path.join(dp, n), "rb").read() for dp, _d, fn in os.walk(os.path.join(data, "events"))
                       for n in fn if n.endswith(".jsonl"))
        self.assertNotIn(b"\r\n", evs)
        self.assertIn("فكرة".encode("utf-8"), evs, "the Arabic idea text is not UTF-8 in the event log")


# =============================================================================================== AC3
class AC3Keys(Base):
    @WIN_ONLY
    def test_ac3_key_goes_to_credential_manager_not_a_file(self):
        """windows AC3 — a key saved in the console goes to the Windows Credential Manager and into no file"""
        import api
        import keystore
        p = k.product(self.root, self.e)
        state = os.path.join(self.root, "state-ks")
        os.makedirs(state)
        svc = "dev.sirb.qa-" + uuid.uuid4().hex[:8]
        target = svc + "/anthropic"
        secret = "sk-ant-qa-" + uuid.uuid4().hex
        with mock.patch.dict(os.environ, {"COMPANY_STATE_DIR": state, "COMPANY_KEYSTORE": ""}), \
                mock.patch.object(keystore, "SERVICE", svc):
            self.addCleanup(subprocess.run, ["cmdkey", "/delete:" + target], capture_output=True)
            self.assertEqual(keystore.backend(), "wincred")
            st, body = api.handle(p, "QA", 8795, "PUT", "/api/keys/anthropic", {},
                                  json.dumps({"secret": secret}).encode())
            self.assertEqual(st, 200, body)
            self.assertNotIn(secret, json.dumps(body), "the API echoed the secret")
            listed = subprocess.run(["cmdkey", "/list:" + target], capture_output=True, text=True, errors="replace")
            self.assertIn(target, listed.stdout, "the Credential Manager does not hold the key (cmdkey /list)")
            self.assertEqual(keystore.get("anthropic"), secret)
            self.assertEqual(k.files_holding([state, p, self.home, hermetic.STATE_DIR], secret), [],
                             "the secret is written in a file")
            st = api.handle(p, "QA", 8795, "DELETE", "/api/keys/anthropic", {}, b"")[0]
            self.assertEqual(st, 200)
            listed = subprocess.run(["cmdkey", "/list:" + target], capture_output=True, text=True, errors="replace")
            # cmdkey names the target in its header ("Currently stored credentials for <target>: * NONE *")
            held = [l for l in listed.stdout.splitlines() if l.strip().startswith("Target:") and target in l]
            self.assertEqual(held, [], "the key stays in the Credential Manager after delete")

    def test_ac3_console_names_credential_manager(self):
        """windows AC3 — the console names the Windows Credential Manager in English and Arabic, as a safe store"""
        ui = os.path.join(k.KIT, "ui")
        for lang in ("en", "ar"):
            with open(os.path.join(ui, "i18n", lang + ".json"), encoding="utf-8") as f:
                s = json.load(f)
            for key in ("store.wincred", "store.note.wincred"):
                with self.subTest(lang=lang, key=key):
                    self.assertTrue(s.get(key, "").strip(), f"{lang}.json has no {key}")
                    self.assertIn("Windows", s[key])
                    if lang == "ar":
                        self.assertRegex(s[key], "[؀-ۿ]", "the Arabic string is not in Arabic")
        with open(os.path.join(ui, "views", "providers.js"), encoding="utf-8") as f:
            self.assertIsNotNone(re.search(r'wincred\s*:\s*"ok"', f.read()),
                                 "providers.js does not show the Credential Manager as a safe store (STORE_KIND)")


# =============================================================================================== AC4
class AC4Console(Base):
    def test_ac4_open_serves_console_en_ar(self):
        """windows AC4 — company open --no-browser serves the console; the English and Arabic files reach the browser byte for byte"""
        p = k.product(self.root, self.e)
        port = free_port()
        e = dict(self.e, COMPANY_PORT=str(port))
        e.pop("COMPANY_PROGRESS", None)
        r = k.co(["open", "--no-browser"], p, e, timeout=120)
        base = "http://127.0.0.1:%d" % port
        try:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(r.stdout.strip().splitlines()[-1], base + "/app/")
            st, page = get(base + "/app/")
            self.assertEqual(st, 200)
            m = re.search(rb'name="company-token" content="([^"]*)"', page)
            self.assertTrue(m, "no token in /app/")
            self.assertEqual(get(base + "/api/meta")[0], 403, "/api/meta without the token")
            st, meta = get(base + "/api/meta", {"X-Company-Token": m.group(1).decode(), "Origin": base})
            self.assertEqual(st, 200, meta)
            self.assertEqual(json.loads(meta.decode("utf-8"))["product"], "QaWin")
            for lang in ("en", "ar"):
                with open(os.path.join(k.KIT, "ui", "i18n", lang + ".json"), "rb") as f:
                    want = f.read()
                st, got = get(base + "/app/i18n/%s.json" % lang)
                self.assertEqual(st, 200)
                self.assertEqual(got, want, f"{lang}.json changed on the way to the browser")
        finally:
            try:
                pid = json.loads(get(base + "/__company")[1])["pid"]
                import compat
                compat.terminate(pid)
            except Exception:
                pass

    @WIN_ONLY
    def test_ac4_open_uses_default_browser(self):
        """windows AC4 — company open hands the console URL to the default browser (os.startfile)"""
        import progress_serve
        url = "http://127.0.0.1:8795/app/"
        with mock.patch("os.startfile") as sf, mock.patch("subprocess.Popen") as po:
            self.assertTrue(progress_serve.open_url(url))
        sf.assert_called_once_with(url)
        po.assert_not_called()

    def test_ac4_refusals_reach_the_client(self):
        """windows AC4 — the console API's refusals (403 cross-origin, 415 not JSON, 413 too large) reach the client as that status, never a reset connection (QA-BUG-01)"""
        import http.client
        import threading
        import api
        import progress_serve
        p = k.product(self.root, self.e)
        port = free_port()
        srv = progress_serve._Server(p, "QaWin", port)
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        own = "http://127.0.0.1:%d" % port
        body = json.dumps({"pad": "x" * 16000}).encode()  # a write a browser could send; the server refuses it unread
        cases = [("403 cross-origin", 403, "http://evil.example", "application/json", body),
                 ("415 not JSON", 415, own, "text/plain", body),
                 ("413 too large", 413, own, "application/json", b"x" * (api.MAX_BODY + 1))]
        bad = []
        for name, want, origin, ctype, data in cases:
            for i in range(25):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    c.request("POST", "/api/team/hire", body=data,
                              headers={"Host": "127.0.0.1:%d" % port, "X-Company-Token": srv.token,
                                       "Origin": origin, "Content-Type": ctype})
                    r = c.getresponse()
                    r.read()
                    if r.status != want:
                        bad.append("%s #%d: got %d" % (name, i, r.status))
                except OSError as ex:
                    bad.append("%s #%d: %s" % (name, i, type(ex).__name__ + ": " + str(ex)[:80]))
                finally:
                    c.close()
        self.assertEqual(bad, [], "%d of 75 refusals did not reach the client" % len(bad))


# =============================================================================================== AC5
class AC5MacLinux(Base):
    def _have_base(self):
        r = k.git("cat-file", "-e", k.BASE + "^{commit}", cwd=k.KIT)
        if r.returncode != 0:
            self.skipTest(f"{k.BASE} is not in this clone (shallow CI checkout); runs on the full repo")

    def test_ac5_posix_files_unchanged(self):
        """windows AC5 — install.sh, scripts/smoke.sh and every provider's POSIX commands are as before the feature"""
        self._have_base()
        # the windows feature's own range (its merge with qa's tests, 98678ca): later features may change these
        # files on purpose (e.g. smoke.sh step 15, work folder 2026-11-30-company-waiting-answered); this AC is
        # about what the windows feature changed (qa test fix, 2026-11-30)
        end = "98678ca"
        if k.git("cat-file", "-e", end + "^{commit}", cwd=k.KIT).returncode != 0:
            self.skipTest(f"{end} is not in this clone (shallow CI checkout); runs on the full repo")
        r = k.git("diff", "--stat", k.BASE, end, "--", "install.sh", "scripts/smoke.sh", cwd=k.KIT)
        self.assertEqual(r.stdout.strip(), "", "install.sh / smoke.sh changed")
        import yaml
        for name in sorted(os.listdir(os.path.join(k.KIT, "providers"))):
            if not name.endswith(".yml"):
                continue
            with self.subTest(name):
                old = k.git("show", f"{k.BASE}:providers/{name}", cwd=k.KIT)
                if old.returncode != 0:
                    continue
                with open(os.path.join(k.KIT, "providers", name), encoding="utf-8") as f:
                    new = yaml.safe_load(f) or {}
                new.pop("windows", None)
                new.pop("models", None)   # console-clarity T01: the catalog's `models:` listing hint (not a command)
                self.assertEqual(new, yaml.safe_load(old.stdout) or {}, "only a `windows:` block may be added")

    @POSIX_ONLY
    def test_ac5_compat_is_the_old_behaviour(self):
        """windows AC5 — on macOS and Linux compat does what the kit did: flock, /tmp, symlinks, this Python, own session"""
        import fcntl
        import compat
        self.assertFalse(compat.IS_WIN)
        self.assertEqual(compat.tmp_dir(), "/tmp")
        self.assertEqual(compat.python_cmd(), [sys.executable])
        self.assertEqual(compat.resolve(["claude", "-p"]), ["claude", "-p"])
        tgt, link = os.path.join(self.root, "t"), os.path.join(self.root, "l")
        os.makedirs(tgt)
        compat.make_dir_link(tgt, link)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.readlink(link), tgt)
        compat.remove_dir_link(link)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.isdir(tgt))
        f = os.path.join(self.root, "lockme")
        open(f, "w").close()
        with open(f) as a, open(f) as b:
            self.assertTrue(compat.lock(a))
            self.assertFalse(compat.lock(b, blocking=False))
            with self.assertRaises(BlockingIOError):  # it is a real flock: plain fcntl sees it
                fcntl.flock(b.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            compat.unlock(a)
            self.assertTrue(compat.lock(b, blocking=False))
        ch = compat.popen_detached([sys.executable, "-c", "import time; time.sleep(5)"])
        self.addCleanup(ch.kill)
        self.assertEqual(os.getsid(ch.pid), ch.pid, "a detached child leads its own session")
        self.assertTrue(compat.pid_alive(ch.pid))


# =============================================================================================== AC6
class AC6RealWindows(unittest.TestCase):
    @WIN_ONLY
    def test_ac6_real_windows(self):
        """windows AC6 — this run is on real Windows (not WSL, not Cygwin), Python 3.9+, with git and PowerShell"""
        self.assertEqual(sys.platform, "win32")
        self.assertNotIn("WSL_DISTRO_NAME", os.environ)
        self.assertGreaterEqual(sys.version_info[:2], (3, 9))
        self.assertTrue(shutil.which("git"), "git not on PATH")
        self.assertTrue(shells(), "no PowerShell")
        if ON_CI:
            self.assertIn("powershell", shells(), "Windows PowerShell 5.1 (the colleague's default) is not here")


if __name__ == "__main__":
    unittest.main()
