"""One short prompt to one model outside `company run` (the console's test runs, the seat research, adding a tool).
Runs in a fresh empty temp folder so no repo or product data is visible to the model."""
import os, re, shutil, subprocess, tempfile, time

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def ask(cli, seat, prompt, timeout=120):
    """seat: {"family", "model_id", "tier", "provider", "ids"} (the shape `resolve` returns). Returns
    {"rc", "out", "outage", "seconds"}; rc 124 on timeout, 127 when the tool is missing."""
    tmp = tempfile.mkdtemp(prefix="company-oneshot-")
    pf = os.path.join(tmp, "prompt.md")
    with open(pf, "w", encoding="utf-8") as f:
        f.write(prompt)
    cmd = cli.headless_cmd(seat, pf, tmp)
    t0 = time.time()
    env = dict(os.environ, NO_COLOR="1", TERM="dumb")
    try:
        if isinstance(cmd, list):  # Windows Argv
            stdin = open(cmd.stdin, "rb") if getattr(cmd, "stdin", None) else subprocess.DEVNULL
            p = subprocess.run(list(cmd), cwd=tmp, stdin=stdin, capture_output=True, timeout=timeout, env=env)
        else:
            p = subprocess.run(cmd, shell=True, cwd=tmp, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=timeout, env=env)
        rc, out = p.returncode, (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        rc, out = 124, "timed out"
    except FileNotFoundError:
        rc, out = 127, ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = ANSI.sub("", out).strip()
    tail = "\n".join(out.splitlines()[-cli.OUTAGE_TAIL:])
    return {"rc": rc, "out": out, "outage": rc != 0 and bool(cli.OUTAGE_RE.search(tail)),
            "seconds": round(time.time() - t0, 1)}
