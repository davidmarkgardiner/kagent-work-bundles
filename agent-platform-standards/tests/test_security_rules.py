"""The committed security rules and the securing skill keep their stated verification limits."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402

IDS = [f"SEC-{number:03}" for number in range(1, 19)]
PROVEN = [f"SEC-{number:03}" for number in (2, 3, 4, 5, 6, 8, 9)]


class SecurityRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = (ROOT / "rules" / "security.md").read_text(encoding="utf-8").splitlines()
        cls.rules, cls.heading_findings = check_bundle.parse_rules(
            [check_bundle.Record("rules/security.md", lines)])

    def values(self, field):
        self.assertEqual([rule.id for rule in self.rules], IDS)
        for rule in self.rules:
            self.assertIn(field, rule.fields, rule.id)
        return {rule.id: rule.fields[field][1] for rule in self.rules}

    def test_rule_ids_are_exactly_sec_001_to_018(self):
        self.assertEqual(self.heading_findings, [])
        self.assertEqual([rule.id for rule in self.rules], IDS)

    def test_every_status_is_work_unverified(self):
        for rule_id, value in self.values("Status").items():
            self.assertIn("work-unverified", value, rule_id)

    def test_lab_proven_set(self):
        proven = [rule_id for rule_id, value in self.values("Status").items() if "lab-proven" in value]
        self.assertEqual(proven, PROVEN)

    def test_lab_evidence_names_the_versions_run(self):
        evidence = self.values("Lab evidence")
        for rule_id in PROVEN:
            for word in ("kagent", "Kubernetes"):
                self.assertIn(word, evidence[rule_id], rule_id)

    def test_new_sources_have_the_check_date(self):
        # SEC-001 keeps the date of the earlier sprint's read.
        for rule_id, value in self.values("Source").items():
            if rule_id != "SEC-001":
                self.assertIn("2026-11-27", value, rule_id)

    def test_skill_covers_every_rule(self):
        text = (ROOT / "skills" / "securing-an-agent" / "SKILL.md").read_text(encoding="utf-8")
        for word in IDS + ["MSH-003"]:
            self.assertIn(word, text)
        self.assertLess(len(text.splitlines()), 120)


if __name__ == "__main__":
    unittest.main()
