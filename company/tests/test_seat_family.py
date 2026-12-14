"""`seat_family` (company.yml) in `company seat`, and do_hire/do_fire/open_work (bin/company)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
_loader = importlib.machinery.SourceFileLoader("company_cli", os.path.join(HERE, "..", "bin", "company"))
company = importlib.util.module_from_spec(importlib.util.spec_from_loader("company_cli", _loader))
_loader.exec_module(company)

BASE = {"product": "T", "lead_family": "claude", "providers": ["claude", "agy", "opencode"],
        "roles": {"reviewer": {"tier": "high", "family": "not-lead"},
                  "qa": {"tier": "high", "backup": ["gemini"]},
                  "builder": {"tier": ["low", "mid"]}}}


def cfg_with(**roles):
    c = yaml.safe_load(yaml.safe_dump(BASE))
    for r, extra in roles.items():
        c["roles"].setdefault(r, {}).update(extra)
    return c


class SeatFamilyTest(unittest.TestCase):
    def setUp(self):
        self._saved = company.down_families, company.down_providers, company.down_models
        self.down = {}
        company.down_families = lambda: self.down
        company.down_providers = lambda: {}
        company.down_models = lambda: {}

    def tearDown(self):
        company.down_families, company.down_providers, company.down_models = self._saved

    def test_without_seat_family_nothing_changes(self):
        c = cfg_with()
        self.assertEqual(company.resolve(c, "qa")["family"], "claude")
        self.assertEqual(company.resolve(c, "reviewer")["family"], "gemini")
        self.assertEqual(company.resolve(c, "builder", "mid")["family"], "glm")

    def test_a_high_role_runs_on_its_seat_family(self):
        s = company.resolve(cfg_with(qa={"seat_family": "gemini"}), "qa")
        self.assertEqual((s["family"], s["model_id"], s["provider"]), ("gemini", "gemini-4-neon-high", "agy"))

    def test_a_builder_runs_on_its_seat_family(self):
        c = cfg_with(builder={"seat_family": "claude"})
        self.assertEqual(company.resolve(c, "builder", "low")["model_id"], "claude-haiku-5-5")
        self.assertEqual(company.resolve(c, "builder", "mid")["model_id"], "claude-sonnet-5-5")

    def test_a_not_lead_role_never_takes_the_lead_family(self):
        s = company.resolve(cfg_with(reviewer={"seat_family": "claude"}), "reviewer")
        self.assertEqual(s["family"], "gemini")

    def test_a_down_seat_family_falls_back_to_the_rules(self):
        self.down = {"gemini": {"reason": "test"}}
        self.assertEqual(company.resolve(cfg_with(qa={"seat_family": "gemini"}), "qa")["family"], "claude")

    def test_an_unreachable_seat_family_falls_back(self):
        self.assertEqual(company.resolve(cfg_with(qa={"seat_family": "gpt"}), "qa")["family"], "claude")

    def test_avoid_and_explicit_family_win_over_seat_family(self):
        c = cfg_with(builder={"seat_family": "claude"})
        self.assertEqual(company.resolve(c, "builder", "mid", avoid=("claude",))["family"], "glm")
        self.assertEqual(company.resolve(c, "builder", "mid", family="gemini")["family"], "gemini")

    def test_backup_of_a_pinned_role_is_another_family(self):
        c = cfg_with(qa={"seat_family": "gemini", "backup": ["glm"]})
        self.assertEqual(company.resolve(c, "qa", backup=True)["family"], "glm")


class OneFamilyTest(unittest.TestCase):
    """CEO 2026-11-23: a second AI family is recommended, not required. With only the lead's family reachable a
    not-lead role runs on it (another model of it when models.yml names one) and says so; with two or more reachable
    families nothing changes."""
    def setUp(self):
        self._saved = company.down_families, company.down_providers, company.down_models
        company.down_families = company.down_providers = company.down_models = lambda: {}

    def tearDown(self):
        company.down_families, company.down_providers, company.down_models = self._saved

    def one(self, providers=("claude",), lead_family="claude", **roles):
        c = cfg_with(**roles)
        c["providers"], c["lead_family"] = list(providers), lead_family
        return c

    def test_one_family_reviewer_takes_the_lead_family(self):
        s = company.resolve(self.one(), "reviewer")
        self.assertEqual((s["family"], s["model_id"], s["provider"]), ("claude", "claude-opus-5-5", "claude"))
        self.assertEqual(s["one_family"], "claude")
        self.assertIsNone(s["variant"])
        self.assertIsNone(company.try_backup(self.one(), "reviewer"))
        self.assertIn("second family is recommended", company.one_family_note("reviewer", s))

    def test_one_family_takes_another_model_when_models_yml_names_one(self):
        c = self.one(providers=("agy",), lead_family="gemini")
        s = company.resolve(c, "reviewer")
        var = company.models()["one_family_variant"]["gemini"]
        want = company.models()["families"]["gemini"]["planning"]["variants"][var]["id"]
        self.assertEqual((s["family"], s["model_id"], s["variant"], s["one_family"]), ("gemini", want, var, "gemini"))
        self.assertNotEqual(s["model_id"], company.resolve(c, "lead")["model_id"])
        b = company.try_backup(c, "reviewer")  # the variant's backup: the seat's own model
        self.assertEqual(b["model_id"], company.models()["families"]["gemini"]["planning"]["id"])

    def test_one_family_never_takes_the_lead_own_variant(self):
        var = company.models()["one_family_variant"]["gemini"]
        c = self.one(providers=("agy",), lead_family="gemini", lead={"tier": "high", "variant": var})
        s = company.resolve(c, "reviewer")
        self.assertEqual(s["model_id"], company.models()["families"]["gemini"]["planning"]["id"])
        self.assertEqual(s["one_family"], "gemini")

    def test_one_family_explicit_lead_family_and_avoid(self):
        self.assertEqual(company.resolve(self.one(), "reviewer", family="claude")["family"], "claude")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            company.resolve(self.one(), "reviewer", avoid=("claude",))

    def test_other_roles_are_unchanged_on_one_family(self):
        c = self.one()
        for role, tier in (("qa", None), ("builder", "low"), ("builder", "mid")):
            self.assertNotIn("one_family", company.resolve(c, role, tier))

    def test_two_families_nothing_changes(self):
        c = cfg_with()  # claude, agy, opencode
        s = company.resolve(c, "reviewer")
        self.assertEqual(s["family"], "gemini")
        self.assertNotIn("one_family", s)
        self.assertEqual(company.one_family_note("reviewer", s), "")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            company.resolve(c, "reviewer", family="claude")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            company.resolve(c, "reviewer", avoid=("gemini", "glm"))  # a second family avoided still fails loudly
        c2 = cfg_with()
        c2["providers"] = ["claude", "opencode"]
        self.assertEqual(company.resolve(c2, "reviewer")["family"], "glm")

    def test_lead_family_down_is_not_one_family(self):
        c = self.one(providers=("claude", "opencode"))
        company.down_families = lambda: {"claude": {"reason": "test"}}
        s = company.resolve(c, "reviewer")
        self.assertEqual(s["family"], "glm")
        self.assertNotIn("one_family", s)

    def test_seat_command_warns_on_stderr_only(self):
        root = tempfile.mkdtemp(prefix="company-onefam-")
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "company"))
        saved = company.repo_root
        company.repo_root = lambda: root
        self.addCleanup(setattr, company, "repo_root", saved)
        for providers, warned in ((("claude",), True), (("claude", "agy", "opencode"), False)):
            with open(os.path.join(root, "company", "company.yml"), "w") as f:
                yaml.safe_dump(self.one(providers=providers), f)
            for show_cmd in (False, True):
                a = type("A", (), dict(role="reviewer", tier=None, family=None, backup=False, avoid=None,
                                       provider=None, show_cmd=show_cmd, prompt_file=None, workdir=None))()
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    company.cmd_seat(a)
                with self.subTest(providers=providers, show_cmd=show_cmd):
                    self.assertNotIn("warning", out.getvalue())
                    self.assertEqual("second family is recommended" in err.getvalue(), warned)
                    self.assertEqual(out.getvalue().split(" · ")[1], "claude" if warned else "gemini")


class HireFireTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-hire-")
        os.makedirs(os.path.join(self.root, "company", "work", "2026-01-01-x"))
        with open(os.path.join(self.root, "company", "company.yml"), "w") as f:
            yaml.safe_dump(cfg_with(), f)
        with open(os.path.join(self.root, "company", "STATUS.md"), "w") as f:
            f.write("# Status\n\n## Waiting for CEO\n\n## Team\n| role | doing | blocked | done |\n|---|---|---|---|\n")
        with open(os.path.join(self.root, "company", "work", "2026-01-01-x", "H.md"), "w") as f:
            f.write("To: security\nStatus: queued\n")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def quiet(self, fn, *a, **k):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return fn(*a, **k)

    def test_hire_then_fire_an_optional_role(self):
        seat, waiting = self.quiet(company.do_hire, self.root, "security", {})
        self.assertEqual(seat["family"], "claude")  # index.yml: security follows the lead family
        cfg = company.load_company(self.root)
        self.assertIn("security", cfg["roles"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "company", "roles", "security.md")))
        self.assertEqual(company.open_work(self.root, "security"), ["work/2026-01-01-x/H.md"])
        r = self.quiet(company.do_fire, self.root, "security")
        self.assertEqual(r["open_work"], ["work/2026-01-01-x/H.md"])
        self.assertIn("roles/security.md", r["moved"])
        self.assertTrue(os.path.exists(os.path.join(self.root, r["archive"], "FIRE.md")))
        self.assertNotIn("security", company.load_company(self.root)["roles"])

    def test_hire_twice_and_fire_core_die(self):
        self.quiet(company.do_hire, self.root, "security", {})
        with self.assertRaises(SystemExit):
            self.quiet(company.do_hire, self.root, "security", {})
        with self.assertRaises(SystemExit):
            self.quiet(company.do_fire, self.root, "qa")



class StartOneToolTest(unittest.TestCase):
    """F1: `company start` with only one tool finishes (exit 0) and names the role it could not seat."""
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="company-start-")
        self.ans = os.path.join(self.root, "answers.yml")
        with open(self.ans, "w") as f:
            yaml.safe_dump({"product": "Demo", "providers": ["claude"], "lead_family": "claude"}, f)
        self._root, self._prog = company.repo_root, os.environ.get("COMPANY_PROGRESS")
        company.repo_root = lambda: self.root
        os.environ["COMPANY_PROGRESS"] = "0"
        self.saved = company.down_families, company.down_providers, company.down_models
        company.down_families = company.down_providers = company.down_models = lambda: {}

    def tearDown(self):
        company.repo_root = self._root
        company.down_families, company.down_providers, company.down_models = self.saved
        if self._prog is None:
            os.environ.pop("COMPANY_PROGRESS", None)
        else:
            os.environ["COMPANY_PROGRESS"] = self._prog
        shutil.rmtree(self.root, ignore_errors=True)

    def test_start_with_one_tool_seats_everyone_and_recommends_a_second_family(self):
        a = type("A", (), dict(answers=self.ans, product=None, providers=None, lead_family=None, yes=True))()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            company.cmd_start(a)  # must not raise SystemExit
        self.assertIn("reviewer", company.load_company(self.root)["roles"])
        self.assertNotIn("not seated yet", out.getvalue())
        self.assertIn("so reviewer runs on the lead's family (claude-opus-5-5)", out.getvalue())
        self.assertIn("second family is recommended", out.getvalue())
        self.assertNotIn("company: ", err.getvalue())
        self.assertTrue(os.path.exists(os.path.join(self.root, ".claude", "agents", "reviewer.md")))
        self.assertTrue(os.path.exists(os.path.join(self.root, ".claude", "agents", "lead.md")))
        with open(os.path.join(self.root, "AGENTS.md")) as f:
            text = f.read()
        self.assertIn("`reviewer` claude · claude-opus-5-5 (no backup) (the lead's family: only one is reachable; "
                      "a second family is recommended)", text)
        self.assertNotIn("(unresolved)", text)

    def test_refresh_without_problems_list_still_dies(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            company.cmd_start(type("A", (), dict(answers=self.ans, product=None, providers=None, lead_family=None,
                                                 yes=True))())
            company.down_families = lambda: {"claude": {"reason": "test"}}  # nothing reachable: no seat at all
            with self.assertRaises(SystemExit):
                company.cmd_refresh(self.root, quiet=True)

    def test_start_with_nothing_reachable_names_the_unseated_roles(self):
        company.down_families = lambda: {"claude": {"reason": "test"}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            company.cmd_start(type("A", (), dict(answers=self.ans, product=None, providers=None, lead_family=None,
                                                 yes=True))())  # must not raise SystemExit
        self.assertIn("not seated yet", out.getvalue())
        self.assertIn("company open", out.getvalue())

if __name__ == "__main__":
    unittest.main()
