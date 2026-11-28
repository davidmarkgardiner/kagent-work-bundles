"""Second review (GLM 1, 2, 6, 8; Kimi 4, 6; Sol B2): the headlines say what the committed evidence supports.

Offline: reads the committed attack results and documents only.
"""
import json
import re
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def text(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


class HeadlineTests(unittest.TestCase):
    def totals(self):
        results = json.loads(text("evidence/attack-results.json"))["results"]
        return Counter(r["result"] for r in results), len(results)

    def test_headlines_lead_with_passed_and_not_verified_from_the_evidence(self):
        counts, total = self.totals()
        unverified = counts["INCONCLUSIVE"] + counts["SKIPPED"]
        expected = "%d of %d passed, %d not verified" % (counts["PASS"], total, unverified)
        for doc in ("docs/SUMMARY-FOR-DAVID.md", "docs/ASSURANCE.md"):
            body = text(doc)
            self.assertIn(expected, body, doc)
            self.assertNotRegex(body, r"\*\*PASS \d+ of \d+\*\*, FAIL 0", doc)
            self.assertNotIn("PASS 19 of 30, FAIL 0", body, doc)
        self.assertEqual(counts["FAIL"], 0)  # FAIL stays in the table, not in the headline

    def test_network_isolation_admission_and_key_delivery_caveats(self):
        summary = text("docs/SUMMARY-FOR-DAVID.md")
        self.assertIn("Network isolation is **unproven**", summary)
        self.assertIn("lab-Deny only", summary)
        defects = summary.split("## Open security defects", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Admission at work", defects)
        self.assertEqual(re.findall(r"(?m)^(\d+)\. ", defects), ["1", "2", "3", "4"])
        self.assertIn("runner's own (self-graded", summary)
        for doc in ("docs/SUMMARY-FOR-DAVID.md", "docs/ASSURANCE.md"):
            body = text(doc)
            for match in re.finditer(r"42 of 42", body):
                window = body[match.start():match.start() + 400]
                if "cross-agent" in window or "refused" in window:
                    self.assertIn("plain", window + body[max(0, match.start() - 50):match.start()], doc)
        self.assertNotIn("Warn or Audit unless set", text("docs/ASSURANCE.md"))
        self.assertNotIn("Warn or Audit unless set", summary)

    def test_shipped_admission_default_is_deny(self):
        policy = text("policies/admission/uk8s-admission.yaml")
        actions = re.findall(r"validationActions: \[([^\]]*)\]", policy)
        self.assertTrue(actions)
        self.assertEqual(sum(a == "Deny" for a in actions), len(actions) - 1)  # the digest binding is Warn, Audit
        self.assertRegex(text("scripts/admission/up.sh"), r"(?m)^mode=deny\b")

    def test_rebuild_wording_is_dated_and_qualified(self):
        receipt = text("evidence/cluster-rebuild-proof.md")
        self.assertNotRegex(receipt, r"\. No attack succeeded\.")
        self.assertIn("does not show that no attack would succeed", receipt)
        cluster = text("docs/CLUSTER.md")
        self.assertNotIn("Open: the proof script uses fixed local ports", cluster)
        self.assertNotIn("The observability stack was absent, so", cluster)
        self.assertIn("observability", text("cluster/rebuild.sh"))


if __name__ == "__main__":
    unittest.main()
