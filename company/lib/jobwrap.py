"""`company bg` on Windows (lib/jobs.py; POSIX uses a /bin/sh wrapper instead): run the job's command with this
process's stdout (the job's log), then write `<job id> <exit code>` to the job's exit file through a .tmp file and
os.replace (as the POSIX wrapper's `mv`), so `company wait` knows how it ended.

Usage: python jobwrap.py EXIT_FILE JOB_ID --shell LINE
       python jobwrap.py EXIT_FILE JOB_ID -- PROGRAM ARG…"""
import os
import subprocess
import sys


def main(argv):
    exit_file, jid, mode, rest = argv[1], argv[2], argv[3], argv[4:]
    try:
        if mode == "--shell":
            code = subprocess.call(rest[0], shell=True, stdin=subprocess.DEVNULL)
        else:
            code = subprocess.call(rest, stdin=subprocess.DEVNULL)
    except OSError as e:
        print("company bg: cannot start %s: %s" % (rest[0] if rest else "?", e), flush=True)
        code = 127
    tmp = exit_file + ".tmp"
    with open(tmp, "w") as f:
        f.write("%s %d\n" % (jid, code))
    os.replace(tmp, exit_file)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
