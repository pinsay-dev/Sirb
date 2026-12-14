"""Fake CLIs for the tests, on POSIX and on Windows (work/2026-11-22-company-windows, T07). Standard library only.

`exe(path, text, py=None)`: POSIX writes `text` to `path` and adds the x bits (what each test did by itself).
Windows writes `path + ".py"` (`py`, or `text` when it starts with `#!/usr/bin/env python3`) and `path + ".cmd"`
that runs it with this Python; a stub written in sh passes its Python twin as `py` and is also written at `path`
for the sh scripts a test runs (shutil.which on Windows only finds PATHEXT names, so it still finds the .cmd).
`which_is(name, path)`: True when `shutil.which(name)` is the stub at `path` (`path.cmd` on Windows).
"""
import os
import shutil
import stat
import sys

IS_WIN = os.name == "nt"


def exe(path, text, py=None):
    if not IS_WIN:
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return
    body = text if text.startswith("#!/usr/bin/env python3") else py
    if body is None:
        raise ValueError("winstub.exe(%r): a stub that is not Python needs py=" % path)
    with open(path + ".py", "w", encoding="utf-8", newline="") as f:
        f.write(body)
    with open(path + ".cmd", "w", newline="") as f:
        f.write('@"%s" -X utf8 "%s.py" %%*\r\n' % (sys.executable, path))
    if text.startswith("#!/bin/sh"):  # the sh scripts a test runs (Git's sh) find the bare name; which() never does
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


def which_is(name, path):
    want = path + ".cmd" if IS_WIN else path
    return os.path.normcase(shutil.which(name) or "") == os.path.normcase(want)
