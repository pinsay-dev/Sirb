"""The seat recommender (lib/recommend.py)."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import re
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import recommend  # noqa: E402

KIT = os.path.join(HERE, "..", "..")
M = yaml.safe_load(open(os.path.join(KIT, "rules", "models.yml")))
IDX = yaml.safe_load(open(os.path.join(KIT, "company", "roles", "index.yml")))["roles"]
CFG = {"lead_family": "claude", "providers": ["claude", "codex", "agy", "opencode"],
       "roles": {"pm": {"tier": "high", "family": "not-lead"}, "lead": {"tier": "high"},
                 "builder": {"tier": ["low", "mid"]}, "reviewer": {"tier": "high", "family": "not-lead"},
                 "qa": {"tier": "high"}, "devops": {"tier": "mid"}}}


def reach(*fams):
    return {f: {"planning": f in fams, "mid": f in fams, "low": f in fams} for f in M["families"]}


class SuggestTest(unittest.TestCase):
    def test_all_families(self):
        r = recommend.suggest(M, CFG, IDX, reach("claude", "gpt", "gemini", "glm"))
        p = r["proposal"]
        self.assertEqual(p["lead_family"], "claude")
        self.assertEqual(p["roles"]["reviewer"], {"seat_family": "gpt", "backup": ["gemini"]})
        self.assertEqual(p["roles"]["pm"]["seat_family"], "gpt")
        self.assertEqual(p["roles"]["qa"], {"seat_family": None, "backup": ["gpt"]})
        self.assertEqual(p["roles"]["builder"], {"seat_family": "glm", "backup": ["claude"]})
        self.assertEqual(p["roles"]["devops"]["seat_family"], "glm")
        self.assertEqual(r["warnings"], [])
        keys = [i["key"] for i in r["rationale"]["reviewer"]]
        self.assertEqual(keys, ["rec.not_lead", "rec.backup"])
        self.assertEqual(r["rationale"]["builder"][0]["params"]["models"],
                         [M["families"]["glm"]["low"]["id"], M["families"]["glm"]["mid"]["id"]])

    def test_reviewer_is_never_on_the_lead_family(self):
        for fams in [("claude", "glm"), ("claude", "gemini"), ("gpt", "claude"), ("gemini", "glm")]:
            with self.subTest(fams):
                p = recommend.suggest(M, CFG, IDX, reach(*fams))["proposal"]
                self.assertNotEqual(p["roles"]["reviewer"]["seat_family"], p["lead_family"])
                self.assertNotIn(p["lead_family"], p["roles"]["reviewer"]["backup"])

    def test_single_family_warns(self):
        r = recommend.suggest(M, CFG, IDX, reach("claude"))
        self.assertIsNone(r["proposal"]["roles"]["reviewer"]["seat_family"])
        keys = {w["key"] for w in r["warnings"]}
        self.assertIn("rec.single_family", keys)
        self.assertNotIn("rec.needs_second_family", keys)  # one family works: recommended, not required
        self.assertIn("rec.no_backup", keys)
        why = r["rationale"]["reviewer"][0]
        self.assertEqual(why, {"key": "rec.not_lead_one_family",
                               "params": {"family": "claude", "model": M["families"]["claude"]["planning"]["id"]}})

    def test_single_family_names_another_model_when_models_yml_has_one(self):
        cfg = dict(CFG, lead_family="gemini")
        r = recommend.suggest(M, cfg, IDX, reach("gemini"))
        self.assertEqual(r["proposal"]["lead_family"], "gemini")
        var = M["one_family_variant"]["gemini"]
        self.assertEqual(r["rationale"]["reviewer"][0]["params"]["model"],
                         M["families"]["gemini"]["planning"]["variants"][var]["id"])

    def test_single_family_never_names_the_lead_own_variant(self):
        var = M["one_family_variant"]["gemini"]
        cfg = dict(CFG, lead_family="gemini", roles=dict(CFG["roles"], lead={"tier": "high", "variant": var}))
        r = recommend.suggest(M, cfg, IDX, reach("gemini"))
        self.assertEqual(r["rationale"]["reviewer"][0]["params"]["model"], M["families"]["gemini"]["planning"]["id"])

    def test_two_families_no_one_family_items(self):
        for fams in [("claude", "glm"), ("claude", "gemini", "gpt")]:
            with self.subTest(fams):
                r = recommend.suggest(M, CFG, IDX, reach(*fams))
                keys = {w["key"] for w in r["warnings"]} | {i["key"] for v in r["rationale"].values() for i in v}
                self.assertNotIn("rec.single_family", keys)
                self.assertNotIn("rec.not_lead_one_family", keys)
                v = recommend.validate(M, CFG, IDX, reach(*fams))
                self.assertNotIn("seat.one_family", {x["key"] for x in v["warnings"]})

    def test_lead_follows_planning_order(self):
        first = next(f for f in M["recommend"]["planning_order"] if f in ("glm", "gemini"))
        self.assertEqual(recommend.suggest(M, CFG, IDX, reach("glm", "gemini"))["proposal"]["lead_family"], first)

    def test_nothing_reachable(self):
        r = recommend.suggest(M, CFG, IDX, reach())
        self.assertIsNone(r["proposal"]["lead_family"])
        self.assertEqual(r["warnings"][0]["key"], "rec.no_family")


class ValidateTest(unittest.TestCase):
    def cfg(self, **roles):
        c = yaml.safe_load(yaml.safe_dump(CFG))
        for r, extra in roles.items():
            c["roles"][r].update(extra)
        return c

    def test_clean(self):
        self.assertEqual(recommend.validate(M, self.cfg(), IDX, reach("claude", "gpt"))["violations"], [])

    def test_one_family_is_a_warning_not_a_violation(self):
        v = recommend.validate(M, CFG, IDX, reach("claude"))
        self.assertEqual(v["violations"], [])
        self.assertEqual(sorted(x["role"] for x in v["warnings"] if x["key"] == "seat.one_family"), ["pm", "reviewer"])

    def test_reviewer_on_lead_family_is_a_violation(self):
        v = recommend.validate(M, self.cfg(reviewer={"seat_family": "claude"}), IDX, reach("claude", "gpt"))
        self.assertEqual([x["key"] for x in v["violations"]], ["seat.violation_lead_family"])

    def test_backup_rules(self):
        v = recommend.validate(M, self.cfg(qa={"backup": ["claude"]}, reviewer={"backup": ["claude"]}),
                               IDX, reach("claude", "gpt"))
        self.assertEqual(sorted(x["key"] for x in v["violations"]), ["seat.backup_lead", "seat.backup_same"])

    def test_unknown_and_unreachable(self):
        v = recommend.validate(M, self.cfg(builder={"seat_family": "nope"}, qa={"seat_family": "gemini"}),
                               IDX, reach("claude"))
        self.assertEqual([x["key"] for x in v["violations"]], ["seat.unknown_family"])
        self.assertEqual([x["key"] for x in v["warnings"] if x["key"] != "seat.one_family"], ["seat.unreachable"])


class ChangesAndPurityTest(unittest.TestCase):
    def test_changes(self):
        prop = {"lead_family": "gpt", "roles": {"qa": {"seat_family": None, "backup": []},
                                                "builder": {"seat_family": "glm", "backup": ["claude"]}}}
        ch = recommend.changes(CFG, prop)
        self.assertEqual([c["role"] for c in ch], ["lead", "builder"])

    def test_no_model_or_family_names_in_code(self):
        src = open(recommend.__file__).read()
        for fam, seats in M["families"].items():
            self.assertNotRegex(src, r"[\"']%s[\"']" % re.escape(fam))
            for seat in seats.values():
                self.assertNotIn(seat["id"], src)


if __name__ == "__main__":
    unittest.main()
