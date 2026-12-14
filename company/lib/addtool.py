"""Add a tool the kit does not know: read its help, ask the lead's seat to describe how to run it (JSON), and prove it
with one short test prompt. Every AI answer is checked strictly before anything is used; only a passing proof is saved,
as $COMPANY_STATE_DIR/providers/<bin>.yml (which `providers_all()` lays over the kit's)."""
import datetime
import json
import os
import re
import shlex
import shutil
import sys

import yaml

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import catalog  # noqa: E402
import detect  # noqa: E402
import oneshot  # noqa: E402
import probe  # noqa: E402

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
ASK_S = 300
PROOF_S = 120
HELP_LINES = 200
TEMPLATE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "templates", "ADD-TOOL.md")
HEADER = "# added from the company console; the AI wrote it from the tool's help and a test run proved it\n"
_PLACEHOLDERS = {"{model}", "{prompt_file}", "{workdir}", "{session}"}
_BAD_ARGV = re.compile(r"[;|&`$<>\n]")
_SAFE_CHAR = re.compile(r"[A-Za-z0-9_./:=@,+ '\"-]")  # anything else could expand in a shell


class AddError(Exception):
    def __init__(self, code, **params):
        super().__init__(code)
        self.code, self.params = code, params


def _parse_json(text):
    """The last ```json {…} ``` block, else the last `{`…`}` substring that parses; only a dict counts; else None."""
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL)
    for b in reversed(blocks):
        try:
            d = json.loads(b)
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    end = text.rfind("}")
    for m in re.finditer(r"\{", text):
        if m.start() > end:
            break
        try:
            d = json.loads(text[m.start():end + 1])
        except ValueError:
            continue
        return d if isinstance(d, dict) else None
    return None


def help_text(bin):
    rc, text = detect._run([bin, "--help"])
    if not text:
        rc, text = detect._run([bin, "help"])
    return "\n".join(text.splitlines()[:HELP_LINES])


def check_headless(bin, line):
    """None when the line is good, else a short English reason."""
    if not isinstance(line, str):
        return "not text"
    if "\n" in line or "\r" in line:
        return "more than one line"
    cd = "cd {workdir} && "
    if not (line.startswith(f"{bin} ") or line.startswith(f"{cd}{bin} ")):
        return f"does not start with {bin}"
    if "{model}" not in line:
        return "no {model}"
    if "{prompt_file}" not in line:
        return "no {prompt_file}"
    for ph in re.findall(r"\{[^{}]*\}", line):
        if ph not in _PLACEHOLDERS:
            return f"unknown placeholder {ph}"
    rest = line
    if rest.startswith(cd):
        rest = rest[len(cd):]
    rest = rest.replace('"$(cat {prompt_file})"', "")
    if rest.endswith(" < /dev/null"):
        rest = rest[:-len(" < /dev/null")]
    for ph in _PLACEHOLDERS:
        rest = rest.replace(ph, "")
    for ch in rest:
        if not _SAFE_CHAR.match(ch):
            return f"contains {ch!r}"
    try:
        shlex.split(rest)
    except ValueError:
        return "unbalanced quotes"
    return None


def _argv(bin, v, what):
    if (isinstance(v, list) and 1 <= len(v) <= 8 and all(isinstance(x, str) for x in v) and v[0] == bin
            and not any(_BAD_ARGV.search(x) for x in v)):
        return v
    raise AddError("bad_shape", what=what)


def build(bin, d):
    """The provider dict for the AI's description `d`, or AddError."""
    why = check_headless(bin, d.get("headless"))
    if why:
        raise AddError("bad_shape", what="headless", why=why)
    label = d.get("label")
    label = label.strip() if isinstance(label, str) else ""
    if len(label) > 40:
        raise AddError("bad_shape", what="label")
    prov = {"name": bin, "enabled": True, "families": [], "headless": d["headless"], "label": label or bin,
            "check": {"bin": bin, "version": _argv(bin, d.get("version", [bin, "--version"]), "version")}}
    if d.get("signin") and d.get("signed_in"):
        prov["check"]["signin"] = _argv(bin, d["signin"], "signin")
        try:
            re.compile(d["signed_in"])
        except (re.error, TypeError):
            raise AddError("bad_shape", what="signed_in")
        prov["check"]["signed_in"] = d["signed_in"]
    if d.get("models_list") and d.get("models_pattern"):
        lst = _argv(bin, d["models_list"], "models_list")
        try:
            p = re.compile(d["models_pattern"])
        except (re.error, TypeError):
            raise AddError("bad_shape", what="models_pattern")
        if "id" not in p.groupindex:
            raise AddError("bad_shape", what="models_pattern")
        prov["models"] = {"list": lst, "pattern": d["models_pattern"]}
    return prov


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _save(prov):
    path = os.path.join(catalog.prov_dir(), prov["name"] + ".yml")
    catalog._atomic(path, HEADER + yaml.safe_dump(prov, sort_keys=False, allow_unicode=True))
    return path


def add(cli, cfg, bin, model=None, ask=oneshot.ask):
    if not NAME_RE.match(bin or ""):
        raise AddError("bad_name")
    if model is not None and not catalog.SAFE_ID.match(model):
        raise AddError("bad_shape", what="model")
    if bin in cli.providers_all():
        raise AddError("exists", tool=bin)
    if shutil.which(bin) is None:
        raise AddError("not_found", tool=bin)
    help_ = help_text(bin)
    if not help_.strip():
        raise AddError("no_help", tool=bin)
    try:
        seat = cli.resolve(cfg, "lead")
    except SystemExit:
        raise AddError("no_lead")
    if not seat:
        raise AddError("no_lead")
    with open(TEMPLATE, encoding="utf-8") as f:
        prompt = f.read().replace("{bin}", bin).replace("{help}", help_)
    r = ask(cli, seat, prompt, ASK_S)
    d = _parse_json(r["out"])
    if r["rc"] != 0 or d is None:
        raise AddError("bad_answer", detail=detect._detail(r["out"]) or f"exit {r['rc']}")
    prov = build(bin, d)
    models, err = [], ""
    if prov.get("models"):
        models, err = catalog.list_models(prov)
        if err or not models:
            if not model:
                raise AddError("need_model", detail=err)
            models = []
    elif not model:
        raise AddError("need_model", detail="")
    proof_model = model or models[0]["cli"]
    fams = sorted({m["family"] for m in models}) or [catalog.family_of(model)]
    prov["families"] = fams
    # the proof runs on the provider in memory; nothing is saved (so no other process sees it) until it passes
    seat2 = {"family": fams[0], "model_id": proof_model, "tier": "high", "provider": bin, "ids": {},
             "provider_spec": prov}
    r2 = ask(cli, seat2, probe.TEST, PROOF_S)
    ok = r2["rc"] == 0 and not r2["outage"] and re.search(r"\bOK\b", r2["out"]) is not None
    if not ok:
        raise AddError("proof_failed", detail=detect._detail(r2["out"]) or f"exit {r2['rc']}")
    prov["added"] = _now()
    prov["proof"] = {"at": _now(), "model": proof_model, "seconds": r2["seconds"]}
    _save(prov)
    try:
        catalog.refresh(cli)
    except Exception:
        pass
    return {"ok": True, "provider": prov, "proof": prov["proof"]}
