"""T12: add a tool the kit does not know (lib/addtool.py, POST tools/add). Tool scripts are stubs on PATH, the model's
answer is a fake `ask`; no real model runs and the real machine state is never touched (hermetic COMPANY_STATE_DIR)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import addtool  # noqa: E402
import api  # noqa: E402
import catalog  # noqa: E402
import oneshot  # noqa: E402

BIN = os.path.join(HERE, "..", "bin", "company")
_loader = importlib.machinery.SourceFileLoader("company_cli_addtool", BIN)
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli_addtool", _loader))
_loader.exec_module(company)

CFG_YML = "product: Demo\nlead_family: claude\nproviders: [claude]\nroles:\n  lead: {tier: high}\n"
CFG = {"product": "Demo", "lead_family": "claude", "providers": ["claude"], "roles": {"lead": {"tier": "high"}}}
LINE = 'newt run -m {model} "$(cat {prompt_file})" < /dev/null'
NEWT = ('case "$1" in\n --help) echo "newt: run a prompt"; echo "  newt run -m MODEL PROMPT"; exit 0;;\n'
        ' models) printf "m1\\tModel one\\n"; exit 0;;\n --version) echo "newt 1.2.3"; exit 0;;\nesac\n%s\n')


def stub(d, name, body):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


def answer(**over):
    d = {"headless": LINE, "version": ["newt", "--version"], "models_list": ["newt", "models"],
         "models_pattern": r"^(?P<id>\S+)\t(?P<label>.*)$", "label": "Newt"}
    d.update(over)
    return {"rc": 0, "out": "Here you go.\n```json\n" + json.dumps(d) + "\n```", "outage": False, "seconds": 1.0}


def fake_ask(desc):
    """The help prompt gets `desc`; the proof prompt runs for real through oneshot.ask (the saved line, the stub)."""
    calls = []

    def ask(cli, seat, prompt, timeout=120):
        calls.append(seat)
        if seat["provider"] == "newt":
            return oneshot.ask(cli, seat, prompt, timeout)
        return desc
    ask.calls = calls
    return ask


class CheckHeadlessTest(unittest.TestCase):
    def test_good(self):
        self.assertIsNone(addtool.check_headless("newt", LINE))
        self.assertIsNone(addtool.check_headless("newt", "cd {workdir} && newt -m {model} {prompt_file}"))

    def test_bad(self):
        for line in ("rm -rf / ; newt {model} {prompt_file}", "newt {model} {prompt_file} | sh",
                     "newt {model} $(curl x) {prompt_file}", "other {model} {prompt_file}", "newt {model}",
                     "newt {model} {prompt_file} {evil}"):
            self.assertTrue(addtool.check_headless("newt", line), line)

    def test_no_shell_expansion(self):  # T17 (review 2): only plain words, quotes and the allowed forms pass
        for line in ("newt -m {model} $HOME {prompt_file}", "newt -m {model} * {prompt_file}",
                     "newt -m {model} ~/x {prompt_file}", "newt -m {model} a? {prompt_file}",
                     "newt -m {model} 'open {prompt_file}", "newt -m {model} {prompt_file} #x",
                     "newt -m {model} !! {prompt_file}", "newt -m {model} [a] {prompt_file}"):
            self.assertTrue(addtool.check_headless("newt", line), line)
        self.assertIsNone(addtool.check_headless("newt", "newt run --x='a b' -m {model} {prompt_file}"))


class AddTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-addtool-")
        self.bin = tempfile.mkdtemp(prefix="company-addtool-bin-")
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, "company", ".dispatch"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            f.write(CFG_YML)
        stub(self.bin, "claude", "exit 0\n")  # the lead's tool must look installed
        stub(self.bin, "newt", NEWT % 'echo OK')
        env = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.bin, ignore_errors=True)
        self.addCleanup(shutil.rmtree, catalog.prov_dir(), ignore_errors=True)
        for p in (catalog.catalog_file(), catalog.seats_file()):
            self.addCleanup(lambda p=p: os.path.exists(p) and os.remove(p))
        self.file = os.path.join(catalog.prov_dir(), "newt.yml")

    def test_added(self):
        out = addtool.add(company, CFG, "newt", ask=fake_ask(answer()))
        self.assertTrue(out["ok"])
        with open(self.file) as f:
            saved = yaml.safe_load(f)
        self.assertEqual(saved["proof"]["model"], "m1")
        self.assertEqual(saved["families"], ["m"])
        self.assertEqual(saved["headless"], LINE)
        self.assertIn("newt", company.providers_all())

    def test_unsafe_line(self):
        with self.assertRaises(addtool.AddError) as cm:
            addtool.add(company, CFG, "newt", ask=fake_ask(answer(headless="newt -m {model} {prompt_file}; rm x")))
        self.assertEqual(cm.exception.code, "bad_shape")
        self.assertFalse(os.path.exists(self.file))

    def test_proof_fails(self):
        stub(self.bin, "newt", NEWT % 'echo "error: not signed in"; exit 1')
        with self.assertRaises(addtool.AddError) as cm:
            addtool.add(company, CFG, "newt", ask=fake_ask(answer()))
        self.assertEqual(cm.exception.code, "proof_failed")
        self.assertFalse(os.path.exists(self.file))
        self.assertNotIn("newt", company.providers_all())

    def test_refusals(self):
        ask = fake_ask(answer())
        for name, code in (("claude", "exists"), ("nosuchtool", "not_found"), ("Bad Name", "bad_name")):
            with self.assertRaises(addtool.AddError) as cm:
                addtool.add(company, CFG, name, ask=ask)
            self.assertEqual(cm.exception.code, code)
        self.assertEqual(ask.calls, [])
        d = answer()
        body = json.loads(d["out"].split("```json\n")[1].split("\n```")[0])
        body.pop("models_list"), body.pop("models_pattern")
        d["out"] = "```json\n" + json.dumps(body) + "\n```"
        with self.assertRaises(addtool.AddError) as cm:
            addtool.add(company, CFG, "newt", ask=fake_ask(d))
        self.assertEqual(cm.exception.code, "need_model")
        out = addtool.add(company, CFG, "newt", model="m9", ask=fake_ask(d))
        self.assertEqual(out["proof"]["model"], "m9")

    def test_nothing_saved_before_the_proof(self):  # T17 (review 8)
        seen = []
        real = fake_ask(answer())

        def ask(cli, seat, prompt, timeout=120):
            if seat["provider"] == "newt":
                seen.append((os.path.exists(self.file), "newt" in company.providers_all()))
            return real(cli, seat, prompt, timeout)
        addtool.add(company, CFG, "newt", ask=ask)
        self.assertEqual(seen, [(False, False)])
        self.assertTrue(os.path.exists(self.file))

    def test_proven_model_kept_for_a_tool_that_cannot_list(self):  # T17 (review 9)
        d = answer()
        body = json.loads(d["out"].split("```json\n")[1].split("\n```")[0])
        body.pop("models_list"), body.pop("models_pattern")
        d["out"] = "```json\n" + json.dumps(body) + "\n```"
        addtool.add(company, CFG, "newt", model="newfamily-1", ask=fake_ask(d))
        ms = catalog.models_of("newt")
        self.assertEqual([(m["id"], m["family"]) for m in ms], [("newfamily-1", "newfamily")])

    def test_api_not_found(self):
        raw = json.dumps({"bin": "nosuchtool"}).encode()
        status, body = api.handle(self.root, "Demo", 8795, "POST", "/api/tools/add", {}, raw)
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main()


class SafeIdTest(unittest.TestCase):
    def test_unsafe_model_ids_are_never_listed_or_taken(self):
        import catalog
        self.assertTrue(catalog.SAFE_ID.match("grp/model-1.5:latest"))
        for bad in ("a;rm -rf ~", "a b", "$(x)", "a`b`", "a|b", "a'b"):
            self.assertIsNone(catalog.SAFE_ID.match(bad))
        with self.assertRaises(addtool.AddError) as e:
            addtool.add(None, {}, "newt", model="m1; rm -rf ~")
        self.assertEqual(e.exception.code, "bad_shape")
