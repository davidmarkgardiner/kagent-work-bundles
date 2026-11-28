"""The committed Istio rules, skill and pin keep their stated verification limits."""

import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402

IDS = [f"MSH-{number:03}" for number in range(1, 12)]


class IstioRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = (ROOT / "rules" / "istio.md").read_text(encoding="utf-8").splitlines()
        cls.rules, cls.heading_findings = check_bundle.parse_rules(
            [check_bundle.Record("rules/istio.md", lines)])

    def values(self, field):
        self.assertEqual([rule.id for rule in self.rules], IDS)
        for rule in self.rules:
            self.assertIn(field, rule.fields, rule.id)
        return {rule.id: rule.fields[field][1] for rule in self.rules}

    def test_rule_ids_are_exactly_msh_001_to_011(self):
        self.assertEqual(self.heading_findings, [])
        self.assertEqual([rule.id for rule in self.rules], IDS)

    def test_every_status_is_work_unverified(self):
        for rule_id, value in self.values("Status").items():
            self.assertIn("work-unverified", value, rule_id)

    def test_only_msh_001_and_004_are_lab_proven(self):
        # MSH-002, MSH-003 and MSH-011 were shown on the lab on 2026-11-27 (evidence/mesh-tls.md); they become
        # lab-proven when that evidence is published at an https URL, as check_bundle requires for "proven:".
        proven = {rule_id for rule_id, value in self.values("Status").items() if "lab-proven" in value}
        self.assertEqual(proven, {"MSH-001", "MSH-004"})

    def test_every_source_has_the_check_date(self):
        for rule_id, value in self.values("Source").items():
            self.assertIn("2026-11-27", value, rule_id)

    def test_applies_to(self):
        expected = {rule_id: "both" for rule_id in IDS}
        expected["MSH-005"] = "AKS Istio add-on"
        self.assertEqual(self.values("Applies to"), expected)

    def test_skill_covers_every_rule(self):
        text = (ROOT / "skills" / "istio-mesh" / "SKILL.md").read_text(encoding="utf-8")
        for word in IDS + ["istio.io/rev", "ambient"]:
            self.assertIn(word, text)
        self.assertLess(len(text.splitlines()), 120)

    def test_istio_pin(self):
        lock = json.loads((ROOT / "versions.lock.json").read_text(encoding="utf-8"))
        istio = lock["components"]["istio"]
        self.assertEqual(istio["version"], "1.31.4")
        self.assertTrue(istio["reason"].strip())
        self.assertIn("asm-1-31", istio["reason"])


if __name__ == "__main__":
    unittest.main()
