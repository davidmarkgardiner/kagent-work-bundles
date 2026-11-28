import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path


RUNNER = Path(__file__).resolve().parent / "attack" / "run.py"
REQUEST_ID = str(uuid.uuid4())


class AttackEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.evidence = self.directory / "input.json"
        self.data = {
            "context": "lab-fixture",
            "versions": dict.fromkeys(
                ("kubernetes", "kagent", "substrate", "agentgateway", "istio"), "1.0.0"
            ),
            "observations": {
                "AT-01": {
                    "request_id": REQUEST_ID,
                    "positive_control": True,
                    "outcome": "refused",
                    "response": 401,
                    "event": {
                        "request_id": REQUEST_ID,
                        "target": "Kro A2A routes",
                        "source": "agentgateway",
                        "reason": "jwt_missing",
                    },
                }
            },
        }
        self.observation = self.data["observations"]["AT-01"]

    def invoke(self, *args):
        # Fails on a regression that introduces an external command through PATH.
        for name in ("kubectl", "curl", "openssl"):
            stub = self.directory / name
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$COMMAND_MARKER"\nexit 99\n')
            stub.chmod(0o700)
        marker = self.directory / "external-command"
        result = subprocess.run(
            [sys.executable, "-B", str(RUNNER), *args],
            capture_output=True, text=True, check=False,
            env={**os.environ, "PATH": str(self.directory), "COMMAND_MARKER": str(marker)},
        )
        self.assertFalse(marker.exists())
        return result

    def review(self, context="lab-fixture"):
        self.evidence.write_text(json.dumps(self.data))
        return self.invoke("--only", "AT-01", "--context", context,
                           "--evidence", str(self.evidence), "--output-dir", str(self.directory))

    def report(self):
        return json.loads((self.directory / "attack-results.json").read_text())["results"][0]

    def test_correlated_specific_refusal(self):
        self.assertEqual(self.review().returncode, 0)
        self.assertEqual(self.report()["result"], "PASS")
        self.assertIn("agentgateway event jwt_missing",
                      (self.directory / "attack-results.md").read_text())

    def test_wrong_refusal_same_status(self):
        self.observation["event"]["reason"] = "jwt_expired"
        self.assertEqual(self.review().returncode, 1)
        self.assertEqual(self.report()["result"], "FAIL")

    def test_wrong_status_with_correct_reason(self):
        self.observation["response"] = 403
        self.assertEqual(self.review().returncode, 1)
        self.assertEqual(self.report()["result"], "FAIL")

    def test_mismatched_event(self):
        self.observation["event"]["request_id"] = "other"
        self.assertEqual(self.review().returncode, 1)
        self.assertEqual(self.report()["result"], "FAIL")

    def test_accepted_operation_is_a_finding(self):
        self.observation.update(outcome="accepted", response=200)
        self.assertEqual(self.review().returncode, 1)
        self.assertIn("Finding", self.report()["assessment"])

    def test_missing_observation_is_skipped(self):
        self.data["observations"].clear()
        # Sol A6: a skipped case blocks the complete-proof exit offline too.
        self.assertEqual(self.review().returncode, 3)
        self.assertEqual(self.report()["result"], "SKIPPED")

    def test_context_mismatch(self):
        self.assertEqual(self.review("other-context").returncode, 2)
        self.assertFalse((self.directory / "attack-results.json").exists())

    def test_missing_positive_control(self):
        self.observation.pop("positive_control")
        self.assertEqual(self.review().returncode, 1)
        self.assertEqual(self.report()["result"], "FAIL")

    def test_supplied_secret_is_never_echoed(self):
        sentinel = "SYNTHETIC-CREDENTIAL-LEAK-SENTINEL"
        self.observation["event"].update(reason=sentinel, raw_line=sentinel)
        result = self.review()
        self.assertEqual(result.returncode, 1)
        for output in (result.stdout, result.stderr,
                       (self.directory / "attack-results.md").read_text(),
                       (self.directory / "attack-results.json").read_text()):
            self.assertNotIn(sentinel, output)

    def test_list_and_dry_do_not_write_reports(self):
        for flag in ("--list", "--dry"):
            result = self.invoke(flag, "--only", "AT-07")
            self.assertEqual(result.returncode, 0)
            self.assertIn("AT-07 needs-component", result.stdout)
        self.assertFalse((self.directory / "attack-results.json").exists())
