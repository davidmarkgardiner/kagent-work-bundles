"""Offline regression tests for the assurance matrix."""

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from check_assurance import HEADER, REPORT, check_assurance  # noqa: E402


class AssuranceMatrix(unittest.TestCase):
    def test_committed_matrix(self):
        self.assertEqual(check_assurance(ROOT), [])

    def test_coverage_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "rules").mkdir()
            (root / "rules" / "example.md").write_text(
                "## DEMO-001: Example\n- **Status:** work-unverified\n", encoding="utf-8"
            )
            report = root / REPORT
            report.parent.mkdir()
            header = f"{HEADER}\n| --- | --- | --- | --- | --- | --- |\n"
            row = "| DEMO-001 | Example | work-unverified | no | no lab test | review |\n"
            for body, expected in (
                (row, None),
                ("Mentioned in prose: DEMO-001\n", "missing rule DEMO-001"),
                (f"```markdown\n{row}```\n", "missing rule DEMO-001"),
                (row.replace("work-unverified", "lab-proven, work-unverified"), "status must match"),
                (row.replace("| no |", "| yes |"), "permission must match"),
            ):
                with self.subTest(body=body):
                    report.write_text(header + body, encoding="utf-8")
                    findings = check_assurance(root)
                    if expected is None:
                        self.assertEqual(findings, [])
                    else:
                        self.assertTrue(any(expected in finding for finding in findings), findings)
