"""The committed naming convention stays APPROVED and traceable to tools/check_naming.py."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402
import check_naming  # noqa: E402

CONVENTION = ROOT / "naming" / "CONVENTION.md"
BAD_FIXTURES = ROOT / "tests" / "fixtures" / "naming" / "bad"
IDS = [f"NAM-{number:03}" for number in range(1, 12)]


class ConventionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = CONVENTION.read_text(encoding="utf-8").splitlines()
        cls.rules, cls.heading_findings = check_bundle.parse_rules(
            [check_bundle.Record("naming/CONVENTION.md", cls.lines)])

    def values(self, field):
        for rule in self.rules:
            with self.subTest(rule=rule.id, field=field):
                self.assertIn(field, rule.fields)
                yield rule, rule.fields[field][1]

    def test_marked_approved_near_the_top(self):
        top = "\n".join(self.lines[:10])
        self.assertIn("APPROVED", top)
        self.assertIn("David approved this convention on 27 Nov 2026", top)

    def test_rule_ids_are_exactly_nam_001_to_011(self):
        self.assertEqual(self.heading_findings, [])
        self.assertEqual([rule.id for rule in self.rules], IDS)

    def test_every_approval_is_approved(self):
        for _, value in self.values("Approval"):
            self.assertEqual(value, "APPROVED")

    def test_no_status_is_lab_proven(self):
        for _, value in self.values("Status"):
            self.assertNotIn("lab-proven", value)

    def test_every_source_has_the_check_date(self):
        for _, value in self.values("Source"):
            self.assertIn("2026-11-27", value)

    def test_every_check_names_the_checker(self):
        for _, value in self.values("Check"):
            self.assertIn("tools/check_naming.py", value)

    def test_every_rule_is_produced_by_a_bad_fixture(self):
        produced = {finding.rule_id
                    for case in BAD_FIXTURES.iterdir()
                    for finding in check_naming.check_paths([case], [])}
        self.assertEqual({rule.id for rule in self.rules} - produced, set())

    def test_checker_and_convention_define_the_same_rules(self):
        self.assertEqual(set(check_naming.RULE_IDS), {rule.id for rule in self.rules})


if __name__ == "__main__":
    unittest.main()
