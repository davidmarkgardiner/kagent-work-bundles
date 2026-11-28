import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class SkeletonTest(unittest.TestCase):
    def test_spec_has_acceptance(self):
        spec = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("## Acceptance", spec)


if __name__ == "__main__":
    unittest.main()
