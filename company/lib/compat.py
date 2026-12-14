"""What differs between macOS/Linux and Windows, in one place (work/2026-11-22-company-windows PLAN.md D1).

Standard library only. On macOS and Linux every function here does exactly what the kit did before this module
existed (fcntl.flock, os.kill, start_new_session, os.symlink, /tmp); Windows gets its own code path:
- locks: msvcrt.locking on one byte far past the file's end (LOCK_AT), so a locked file stays readable and writable
  by everyone (Windows byte locks are mandatory: locking byte 0 would block readers of the event log);
- processes: OpenProcess / GetExitCodeProcess / GetProcessTimes through ctypes; `taskkill /T /F` to stop a tree;
  detached children through creation flags (own process group, no console window, out of the caller's job);
- folder links: directory junctions (no administrator or developer mode needed), never symlinks;
- the browser: os.startfile; temp files: tempfile.gettempdir(); programs: PATHEXT lookup (claude.cmd, codex.cmd).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

IS_WIN = os.name == "nt"
O_BINARY = getattr(os, "O_BINARY", 0)   # Windows: os.open descriptors are text mode (\n -> \r\n) without it
LOCK_AT = 0x7FFFFFF0                    # Windows: the byte that is locked (past the end of any file the kit locks)
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

if IS_WIN:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.GetExitCodeProcess.restype = wintypes.BOOL
    _k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _k32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.K32EnumProcesses.restype = wintypes.BOOL
    _k32.K32EnumProcesses.argtypes = (ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    ERROR_ACCESS_DENIED = 5
else:
    import fcntl


def _fd(f):
    return f if isinstance(f, int) else f.fileno()


# ---------------------------------------------------------------- locks

def lock(f, blocking=True):
    """Take the exclusive lock of the open file `f` (a file object or a descriptor). Returns True; with
    blocking=False, False when another process (or another open of the file) holds it. Released by unlock(f) or by
    closing the file."""
    fd = _fd(f)
    if not IS_WIN:
        if blocking:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return True
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
    pos = os.lseek(fd, 0, os.SEEK_CUR)
    try:
        while True:
            os.lseek(fd, LOCK_AT, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                if not blocking:
                    return False
                time.sleep(0.05)
    finally:
        os.lseek(fd, pos, os.SEEK_SET)


def unlock(f):
    """Drop the lock lock(f) took (nothing happens when it is not held)."""
    fd = _fd(f)
    if not IS_WIN:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return
    pos = os.lseek(fd, 0, os.SEEK_CUR)
    try:
        os.lseek(fd, LOCK_AT, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    finally:
        os.lseek(fd, pos, os.SEEK_SET)


# ---------------------------------------------------------------- processes

def pid_alive(pid):
    """True while process `pid` exists (POSIX: os.kill(pid, 0); a process we may not signal counts as alive)."""
    if not IS_WIN:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    # never os.kill(pid, 0) on Windows: it terminates the process
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED
    try:
        code = wintypes.DWORD()
        if not _k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return True
        return code.value == STILL_ACTIVE
    finally:
        _k32.CloseHandle(h)


def started_at(pid):
    """Windows: the creation time of process `pid` (100 ns units since 1601), to tell a reused pid from the process
    that was recorded; None when it is gone. POSIX: None (jobs.py reads `ps -o lstart`)."""
    if not IS_WIN:
        return None
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not _k32.GetProcessTimes(h, *(ctypes.byref(x) for x in t)):
            return None
        return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
    finally:
        _k32.CloseHandle(h)


def pids():
    """Windows: every process id on this machine (K32EnumProcesses); None when the call fails. POSIX: None (runs.py
    reads `ps`)."""
    if not IS_WIN:
        return None
    n = 4096
    while True:
        buf = (wintypes.DWORD * n)()
        got = wintypes.DWORD()
        if not _k32.K32EnumProcesses(buf, ctypes.sizeof(buf), ctypes.byref(got)):
            return None
        if got.value < ctypes.sizeof(buf):
            return [buf[i] for i in range(got.value // ctypes.sizeof(wintypes.DWORD)) if buf[i]]
        n *= 2


def terminate(pid):
    """Stop process `pid` alone, as SIGTERM does on POSIX (OSError when it is gone). Windows: never its tree
    (no /T): the runs a console's dispatcher started are its children and must outlive it."""
    if not IS_WIN:
        os.kill(pid, 15)
        return
    r = subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r.returncode != 0:
        if pid_alive(pid):
            raise OSError("taskkill could not stop process %d" % pid)
        raise ProcessLookupError("no process %d" % pid)  # as os.kill does on POSIX


def popen_detached(argv, **kw):
    """subprocess.Popen(argv, **kw) that outlives the caller and its terminal: POSIX, a new session; Windows, a new
    process group with no console window, out of the caller's job when the job allows it."""
    if not IS_WIN:
        return subprocess.Popen(argv, start_new_session=True, **kw)
    flags = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    try:
        return subprocess.Popen(argv, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # the job forbids breaking away (access denied): stay in it
        return subprocess.Popen(argv, creationflags=flags, **kw)


def resolve(argv):
    """argv with its program found on PATH the way a shell would (Windows: PATHEXT, so `claude` finds claude.cmd or
    claude.exe; CreateProcess alone only tries .exe). POSIX: argv unchanged."""
    if not IS_WIN or not argv:
        return list(argv)
    found = shutil.which(argv[0])
    return [found or argv[0]] + list(argv[1:])


def python_cmd():
    """The command that runs a kit script with this Python: Windows adds -X utf8 (files and pipes in UTF-8)."""
    return [sys.executable, "-X", "utf8"] if IS_WIN else [sys.executable]


# ---------------------------------------------------------------- the browser, temp files

def open_url(url):
    """Open `url` in the default browser. False when this machine has no way to (no display on Linux)."""
    if IS_WIN:
        try:
            os.startfile(url)
            return True
        except OSError:
            return False
    if sys.platform == "darwin":
        cmd = ["open", url]
    elif sys.platform.startswith("linux") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        cmd = ["xdg-open", url]
    else:
        return False
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


def tmp_dir():
    """The machine's folder for throwaway files: /tmp on POSIX (as before), %TEMP% on Windows."""
    return tempfile.gettempdir() if IS_WIN else "/tmp"


# ---------------------------------------------------------------- folder links

def is_dir_link(path):
    """True when `path` is a link to a folder: a symlink, or on Windows also a directory junction."""
    if os.path.islink(path):
        return True
    if not IS_WIN:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & 0x400) and getattr(st, "st_reparse_tag", 0) == 0xA0000003


def read_dir_link(path):
    """Where the folder link `path` points (Windows: without the \\\\?\\ prefix a junction reads back with)."""
    t = os.readlink(path)
    if IS_WIN:
        for pre in ("\\\\?\\", "\\??\\"):
            if t.startswith(pre):
                t = t[len(pre):]
    return t


def make_dir_link(target, link):
    """Make `link` point at the folder `target`: a symlink on POSIX, a directory junction on Windows."""
    if not IS_WIN:
        os.symlink(target, link)
        return
    import _winapi
    _winapi.CreateJunction(os.path.abspath(target), os.path.abspath(link))


def remove_dir_link(path):
    """Remove the folder link `path`, never the files it points at."""
    if IS_WIN and not os.path.islink(path):
        os.rmdir(path)  # a junction: rmdir removes the link only
    else:
        os.remove(path)
