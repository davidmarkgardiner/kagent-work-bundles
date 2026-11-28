"""The committed encryption rules, skill and report template keep their stated verification limits."""

import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402

IDS = [f"ENC-{number:03}" for number in range(1, 11)]
HOPS = [f"H{number}" for number in range(1, 11)]
STATUSES = ("OBSERVED", "CONFIGURED / EXPECTED", "PLAINTEXT CONFIRMED", "UNKNOWN", "NOT APPLICABLE")
SKILL = ROOT / "skills" / "encryption-review"


class EncryptionRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = (ROOT / "rules" / "encryption.md").read_text(encoding="utf-8").splitlines()
        cls.rules, cls.heading_findings = check_bundle.parse_rules(
            [check_bundle.Record("rules/encryption.md", lines)])

    def values(self, field):
        self.assertEqual([rule.id for rule in self.rules], IDS)
        for rule in self.rules:
            self.assertIn(field, rule.fields, rule.id)
        return {rule.id: rule.fields[field][1] for rule in self.rules}

    def test_rule_ids_are_exactly_enc_001_to_010(self):
        self.assertEqual(self.heading_findings, [])
        self.assertEqual([rule.id for rule in self.rules], IDS)

    def test_every_status_is_work_unverified(self):
        for rule_id, value in self.values("Status").items():
            self.assertIn("work-unverified", value, rule_id)

    def test_lab_proven_set(self):
        proven = [rule_id for rule_id, value in self.values("Status").items() if "lab-proven" in value]
        self.assertEqual(proven, ["ENC-007", "ENC-008"])

    def test_every_source_has_the_check_date(self):
        for rule_id, value in self.values("Source").items():
            self.assertIn("2026-11-27", value, rule_id)

    def test_skill_covers_rules_statuses_and_hops(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for needle in (*IDS, "MSH-001", *STATUSES, "read-only"):
            self.assertIn(needle, text)
        for hop in HOPS:
            self.assertRegex(text, rf"\b{hop}\b")
        self.assertLess(len(text.splitlines()), 120)

    def test_report_template_columns_and_hop_rows(self):
        lines = (SKILL / "REPORT-TEMPLATE.md").read_text(encoding="utf-8").splitlines()
        rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines if line.startswith("|")]
        for heading in ("Effective configuration evidence", "Runtime observation and time"):
            self.assertIn(heading, rows[0])
        self.assertEqual([row[0] for row in rows if re.fullmatch(r"H\d+", row[0])], HOPS)


if __name__ == "__main__":
    unittest.main()
