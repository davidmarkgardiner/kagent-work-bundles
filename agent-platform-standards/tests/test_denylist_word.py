import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cb_word", ROOT / "tools/check_bundle.py")
cb = importlib.util.module_from_spec(spec)
import sys
sys.path.insert(0, str(ROOT / "tools"))
spec.loader.exec_module(cb)


class WordTerms(unittest.TestCase):
    def test_word_term_matches_whole_word_only(self):
        terms = ["word:acme"]
        self.assertEqual(cb.denylist_terms_in("works at ACME today", terms), [1])
        self.assertEqual(cb.denylist_terms_in("acme.example", terms), [1])
        self.assertEqual(cb.denylist_terms_in("acmeland and subacme", terms), [])

    def test_plain_term_still_substring(self):
        self.assertEqual(cb.denylist_terms_in("my-host-01", ["host-0"]), [1])

    def test_scrub_redacts_word_term(self):
        out = cb.scrub("hello Acme world", ["word:acme"])
        self.assertNotIn("Acme", out)


if __name__ == "__main__":
    unittest.main()
