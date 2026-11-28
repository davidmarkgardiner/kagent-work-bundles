"""Offline checks for the live connectivity matrix (tests/connectivity) and the function proof (tests/function).

They cover the pure verdict rules (PASS only with the specific decision after a matched control; a timeout is never a
PASS), the redaction of tokens, cluster addresses and private settings, that the committed plan and evidence agree,
and that the runner refuses to change protected namespaces.
"""

import base64
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/connectivity"))
import lab  # noqa: E402

spec = importlib.util.spec_from_file_location("conn_report", ROOT / "tests/connectivity/report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

REFUSE_403 = {"result": "refuse", "status": 403, "decision": "authorization-failed"}


class Verdicts(unittest.TestCase):
    def test_refusal_with_specific_decision_after_control_passes(self):
        obs = {"outcome": "http", "status": 403, "decision": "authorization-failed", "matched": True}
        self.assertEqual(lab.verdict(REFUSE_403, obs, True)[0], "PASS")

    def test_refusal_without_control_is_inconclusive(self):
        obs = {"outcome": "http", "status": 403, "decision": "authorization-failed", "matched": True}
        self.assertEqual(lab.verdict(REFUSE_403, obs, False)[0], "INCONCLUSIVE")

    def test_refusal_without_correlated_log_line_is_inconclusive(self):
        obs = {"outcome": "http", "status": 403, "decision": "authorization-failed", "matched": False}
        self.assertEqual(lab.verdict(REFUSE_403, obs, True)[0], "INCONCLUSIVE")

    def test_timeout_is_never_a_pass(self):
        for expect in (REFUSE_403, {"result": "refuse"}, {"result": "refuse", "status": 0, "decision": "istio-strict-reset"}):
            self.assertEqual(lab.verdict(expect, {"outcome": "timeout", "status": 0}, True)[0], "INCONCLUSIVE")

    def test_wrong_decision_is_inconclusive(self):
        obs = {"outcome": "http", "status": 403, "decision": "istio-rbac-denied"}
        self.assertEqual(lab.verdict(REFUSE_403, obs, True)[0], "INCONCLUSIVE")

    def test_forbidden_path_served_is_fail(self):
        obs = {"outcome": "http", "status": 200, "decision": "served", "state": "TASK_STATE_COMPLETED"}
        self.assertEqual(lab.verdict(REFUSE_403, obs, False)[0], "FAIL")

    def test_allowed_path_needs_the_task_state(self):
        expect = {"result": "allow", "state": ["TASK_STATE_COMPLETED"]}
        self.assertEqual(lab.verdict(expect, {"outcome": "http", "status": 200, "state": "TASK_STATE_COMPLETED"})[0], "PASS")
        self.assertEqual(lab.verdict(expect, {"outcome": "http", "status": 200, "state": "TASK_STATE_FAILED"})[0], "INCONCLUSIVE")

    def test_legitimate_path_refused_is_fail(self):
        obs = {"outcome": "http", "status": 403, "decision": "egress-denied"}
        self.assertEqual(lab.verdict({"result": "allow"}, obs)[0], "FAIL")

    def test_plaintext_hop_fails_an_encryption_cell(self):
        obs = {"outcome": "http", "status": 0, "decision": "plaintext-hop", "note": "http://"}
        self.assertEqual(lab.verdict({"result": "allow"}, obs)[0], "FAIL")

    def test_reset_counts_only_as_strict_decision(self):
        expect = {"result": "refuse", "status": 0, "decision": "istio-strict-reset"}
        self.assertEqual(lab.verdict(expect, {"outcome": "reset", "status": 0, "decision": "istio-strict-reset"})[0], "PASS")
        self.assertEqual(lab.verdict(expect, {"outcome": "agent-declined", "status": 0})[0], "INCONCLUSIVE")

    def test_tally_counts_per_property(self):
        cells = [{"verdict": "PASS", "properties": ["P1", "P4"]}, {"verdict": "FAIL", "properties": ["P4"]},
                 {"verdict": "SKIPPED", "properties": []}]
        total, per = lab.tally(cells)
        self.assertEqual(total, {"PASS": 1, "FAIL": 1, "INCONCLUSIVE": 0, "SKIPPED": 1})
        self.assertEqual(per["P4"]["FAIL"], 1)
        self.assertEqual(per["P1"]["PASS"], 1)


class Logs(unittest.TestCase):
    def test_parse_and_correlate(self):
        line = ('2026-11-28T03:46:23.195044Z\terror\trequest gateway=g/g route=a/b http.path=/agents/a/b/ '
                'http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth')
        fields = lab.parse_log_line(line)
        self.assertEqual(fields["reason"], "JwtAuth")
        self.assertEqual(fields["error"], "authentication failure: no bearer token found")
        t = fields["_t"]
        self.assertIs(lab.correlate([fields], t, t, http_path="/agents/a/b/", http_status=401), fields)
        self.assertIsNone(lab.correlate([fields], t + 60, t + 61, http_path="/agents/a/b/", http_status=401))
        self.assertIsNone(lab.correlate([fields], t, t, http_path="/agents/a/b/", http_status=403))


class Redaction(unittest.TestCase):
    def make(self):
        fake = lab.Lab.__new__(lab.Lab)
        fake.tokens = ["abc.def.ghi"]
        fake.host = "uk8s-lab.example.test"
        fake.secrets = ["https://issuer.example.test"]
        return fake

    def test_tokens_addresses_and_settings_are_removed(self):
        address = ".".join(("10", "96", "1", "2"))  # built at run time: no address literal in the repository
        part = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()  # built at run time, no token literal
        jwt = ".".join((part(b'{"alg":"RS256"}'), part(b'{"sub":"x"}'), part(b"sig")))
        text = ("Bearer %s abc.def.ghi %s:8443 uk8s-lab.example.test https://issuer.example.test "
                "kagent-controller.kagent.svc.cluster.local" % (jwt, address))
        out = self.make().redact(text)
        for secret in (jwt, "abc.def.ghi", address, "uk8s-lab.example.test", "issuer.example.test",
                       "kagent-controller.kagent"):
            self.assertNotIn(secret, out)
        self.assertIn("<GATEWAY_HOST>", out)


class Guards(unittest.TestCase):
    def test_protected_namespaces_refused(self):
        fake = lab.Lab.__new__(lab.Lab)
        for args in (["delete", "-n", "kagent", "pod", "x"], ["apply", "-n", "ate-system", "-f", "-"],
                     ["exec", "-n", "kagent", "x", "--", "true"], ["apply", "-n", "default", "-f", "-"],
                     ["get", "pods", "--context", "other"]):
            with self.assertRaises(lab.Refused):
                fake.kubectl(args)

    def test_probe_manifest_stays_in_its_namespace(self):
        text = (ROOT / "tests/connectivity/probes.yaml").read_text(encoding="utf-8")
        self.assertIn("name: uk8s-conn-probe", text)
        for line in text.splitlines():
            if line.strip().startswith("namespace:"):
                self.assertEqual(line.split(":", 1)[1].strip(), "uk8s-conn-probe")
        self.assertIn("automountServiceAccountToken: false", text)
        self.assertNotIn("privileged: true", text)


class Committed(unittest.TestCase):
    def load(self):
        path = ROOT / "evidence/connectivity-matrix.json"
        if not path.exists():
            self.skipTest("no committed live run")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_counts_agree_and_cover_every_property(self):
        doc = self.load()
        total, per = lab.tally(doc["cells"])
        self.assertEqual(total, doc["totals"])
        self.assertEqual(per, doc["per_property"])
        for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
            self.assertGreater(sum(per[p].values()), 0, p)

    def test_no_pass_without_specific_decision(self):
        for cell in self.load()["cells"]:
            if cell["verdict"] == "PASS" and cell["expected"]["result"] == "refuse":
                self.assertNotIn(cell["observed"]["outcome"], ("timeout", "no-egress-line", "agent-declined"), cell["id"])
                self.assertTrue(cell["observed"].get("decision"), cell["id"])

    def test_plan_matches_evidence(self):
        doc = self.load()
        plan = json.loads((ROOT / "tests/connectivity/matrix.json").read_text(encoding="utf-8"))
        self.assertEqual([c["id"] for c in plan["cells"]], [c["id"] for c in doc["cells"]])

    def test_evidence_has_no_credentials_or_addresses(self):
        for name in ("connectivity-matrix.json", "connectivity-matrix.md"):
            path = ROOT / "evidence" / name
            if path.exists():
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(lab.JWT.search(text), name)
                self.assertIsNone(lab.IPV4.search(text), name)

    def test_markdown_is_the_view_of_the_json(self):
        doc = self.load()
        md = (ROOT / "evidence/connectivity-matrix.md").read_text(encoding="utf-8")
        self.assertEqual(md, report.render(doc, report.load_notes(ROOT / "evidence/connectivity-matrix.json")))
        t = doc["totals"]
        self.assertIn("| All cells | %d | %d | %d | %d | %d |" % (t["PASS"], t["FAIL"], t["INCONCLUSIVE"], t["SKIPPED"],
                                                               len(doc["cells"])), md)


if __name__ == "__main__":
    unittest.main()
