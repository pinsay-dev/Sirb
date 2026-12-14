"""lib/catalog.py: what this machine has (tools, the models they list), and the overlay of machine files over the
kit's rules/models.yml and providers/*.yml (a no-op without them)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)
import catalog  # noqa: E402

KIT_MODELS = os.path.join(HERE, "..", "..", "rules", "models.yml")


def stub(d, name, body):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="cat-state-")
        self.bin = tempfile.mkdtemp(prefix="cat-bin-")
        self._env = {k: os.environ.get(k) for k in ("COMPANY_STATE_DIR", "PATH")}
        os.environ["COMPANY_STATE_DIR"] = self.state
        os.environ["PATH"] = self.bin + os.pathsep + "/usr/bin:/bin"

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.state, ignore_errors=True)
        shutil.rmtree(self.bin, ignore_errors=True)

    def test_no_machine_files_is_the_kit(self):
        with open(KIT_MODELS) as f:
            self.assertEqual(company.models(), yaml.safe_load(f))
        kit = {}
        for fn in sorted(os.listdir(company.PROV_DIR)):
            if fn.endswith(".yml") and fn != "keys.yml":
                with open(os.path.join(company.PROV_DIR, fn)) as f:
                    p = yaml.safe_load(f)
                kit[p["name"]] = p
        self.assertEqual(company.providers_all(), kit)

    def test_seats_overlay_one_key(self):
        catalog.write_seat("glm", "mid", "glm-5.4", {"opencode_cli": "zai-coding-plan/glm-5.4"})
        M = company.models()
        self.assertEqual(M["families"]["glm"]["mid"]["id"], "glm-5.4")
        self.assertEqual(M["families"]["glm"]["mid"]["tier"], "mid")
        with open(KIT_MODELS) as f:
            kit = yaml.safe_load(f)
        self.assertEqual(M["families"]["glm"]["low"], kit["families"]["glm"]["low"])
        self.assertEqual(M["families"]["claude"], kit["families"]["claude"])
        with open(catalog.seats_file()) as f:
            self.assertTrue(f.read().startswith("# written by the company console"))

    def test_seats_orders_replace(self):
        with open(catalog.seats_file(), "w") as f:
            yaml.safe_dump({"implementation_order": ["x"], "recommend": {"planning_order": ["x"]}}, f)
        M = company.models()
        self.assertEqual(M["implementation_order"], ["x"])
        self.assertEqual(M["recommend"], {"planning_order": ["x"]})

    def test_machine_provider_added_and_wins(self):
        os.makedirs(catalog.prov_dir())
        with open(os.path.join(catalog.prov_dir(), "newtool.yml"), "w") as f:
            yaml.safe_dump({"name": "newtool", "families": ["deepseek"], "headless": "newtool {model} {prompt_file}"}, f)
        with open(os.path.join(catalog.prov_dir(), "agy.yml"), "w") as f:
            yaml.safe_dump({"name": "agy", "families": ["other"]}, f)
        P = company.providers_all()
        self.assertEqual(P["newtool"]["families"], ["deepseek"])
        self.assertEqual(P["agy"]["families"], ["other"])
        self.assertIn("claude", P)

    def _listed(self, tool, models):
        d = catalog.load()
        d["tools"][tool] = {"listed": True, "at": "x", "error": "", "models": models}
        catalog.save(d)

    def test_routes_family_listed_only_here(self):
        # a family the kit does not know, listed by opencode on this machine, seated by the owner with its cli id
        cfg = {"providers": ["opencode"]}
        self.assertEqual(company.routes(cfg, "deepseek", "planning"), [])
        self._listed("opencode", [{"id": "deepseek-v4", "cli": "grp/deepseek-v4", "family": "deepseek", "group": "grp",
                                   "label": ""}])
        catalog.write_seat("deepseek", "planning", "deepseek-v4", {"opencode_cli": "grp/deepseek-v4"})
        self.assertEqual(company.routes(cfg, "deepseek", "planning"), ["opencode"])
        # a seat without this tool's cli id is not routed through the catalog
        catalog.write_seat("deepseek", "mid", "deepseek-v4")
        self.assertEqual(company.routes(cfg, "deepseek", "mid"), [])

    def test_routes_catalog_never_opens_a_headless_family(self):
        provs = company.providers_all()
        for tool, prov in provs.items():
            for fam in prov.get("headless_families") or []:
                self._listed(tool, [{"id": f"{fam}-x-1", "cli": f"{fam}-x-1", "family": fam, "group": "", "label": ""}])
                M = company.models()
                for key, seat in (M["families"].get(fam) or {}).items():
                    if isinstance(seat, dict) and f"{tool}_cli" not in (seat.get("ids") or {}):
                        self.assertNotIn(tool, company.routes({"providers": [tool]}, fam, key))

    def test_family_of(self):
        self.assertEqual(catalog.family_of("glm-5.4"), "glm")
        self.assertEqual(catalog.family_of("gpt-6.1-sol"), "gpt")
        self.assertEqual(catalog.family_of("zai-coding-plan/glm-5.4"), "glm")
        self.assertEqual(catalog.family_of("deepseek-v4"), "deepseek")
        self.assertEqual(catalog.family_of("x/7b", {"models": {"family": r"^(?P<family>\w+)/"}}), "x")

    def test_list_models_tab_lines(self):
        stub(self.bin, "agy", 'printf "gemini-4-neon-high\\tGemini 4 Neon (High)\\nnoise line\\nclaude-opus-5-5\\tClaude Opus\\n"\n')
        prov = company.providers_all()["agy"]
        models, err = catalog.list_models(prov)
        self.assertEqual(err, "")
        self.assertEqual([m["id"] for m in models], ["gemini-4-neon-high", "claude-opus-5-5"])
        self.assertEqual(models[0]["label"], "Gemini 4 Neon (High)")
        self.assertEqual(models[0]["family"], "gemini")

    def test_list_models_groups_from(self):
        stub(self.bin, "opencode", 'if [ "$1" = auth ]; then printf "\\342\\224\\214  Credentials\\n\\342\\224\\202\\n'
             '\\342\\227\\217  Z.AI Coding Plan oauth\\n\\342\\224\\224  1 credentials\\n"; '
             'else printf "zai-coding-plan/glm-5.3\\nzai-coding-plan/glm-5.4\\nopenai/gpt-5\\n"; fi\n')
        prov = company.providers_all()["opencode"]
        models, err = catalog.list_models(prov)
        self.assertEqual(err, "")
        self.assertEqual([m["cli"] for m in models], ["zai-coding-plan/glm-5.3", "zai-coding-plan/glm-5.4"])
        self.assertEqual(models[1]["id"], "glm-5.4")
        self.assertEqual(models[1]["family"], "glm")

    def test_list_models_error(self):
        stub(self.bin, "agy", 'echo "not signed in" >&2; exit 3\n')
        models, err = catalog.list_models(company.providers_all()["agy"])
        self.assertEqual(models, [])
        self.assertIn("not signed in", err)

    def test_refresh_new_gone_affected(self):
        stub(self.bin, "agy", 'printf "gemini-4-neon-high\\tN\\ngemini-4-hydrogen-high\\tH\\n"\n')
        r1 = catalog.refresh(company)
        self.assertTrue(r1["tools"]["agy"]["listed"])
        stub(self.bin, "agy", 'printf "gemini-4-hydrogen-high\\tH\\ngemini-5-new\\tNew\\n"\n')
        r2 = catalog.refresh(company)
        t = r2["tools"]["agy"]
        self.assertEqual(t["new"], ["gemini-5-new"])
        self.assertEqual(t["gone"], ["gemini-4-neon-high"])
        aff = {(a["family"], a["seat"], a["variant"], a["model"]) for a in r2["affected"]}
        self.assertIn(("gemini", "planning", None, "gemini-4-neon-high"), aff)
        self.assertIn(("gemini", "low", None, "gemini-4-neon-low"), aff)
        self.assertNotIn(("gemini", "planning", "hydrogen", "gemini-4-hydrogen-high"), aff)
        self.assertFalse(any(a["family"] == "claude" for a in r2["affected"]))  # agy's claude route is off
        self.assertIn("gemini-5-new", company.model_ids())
        with open(catalog.catalog_file()) as f:
            self.assertEqual(json.load(f)["previous"]["agy"], ["gemini-4-neon-high", "gemini-4-hydrogen-high"])
        with open(KIT_MODELS) as f:
            self.assertEqual(company.models(), yaml.safe_load(f))  # a refresh changes no seat

    def test_tool_without_list_shows_hints(self):
        stub(self.bin, "claude", "echo\n")
        r = catalog.refresh(company)
        self.assertFalse(r["tools"]["claude"]["listed"])
        self.assertTrue(r["tools"]["claude"]["hint"])
        P = company.providers_all()
        hs = catalog.models_of("claude", company.models(), P["claude"])
        self.assertTrue(hs and all(h["hint"] for h in hs))
        self.assertEqual({h["family"] for h in hs}, set(P["claude"]["families"]))


if __name__ == "__main__":
    unittest.main()
