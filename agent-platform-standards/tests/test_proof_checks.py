"""Sol A4: proof checks must not certify unrelated failures. Offline, with stubs; no cluster is contacted.

- scripts/kro/proof-checks.sh refuse(): PASS only after a matched positive control and with the expected field text.
- scripts/kro/lab/probe.py: a refusal is the gateway's own decision; timeouts, 5xx and tool errors are not refusals.
- scripts/replica/tls-checks.sh plaintext_answer(): only a TLS alert from the listener is a refusal; a broken forward
  or a timeout is reported as itself, and tls_checks needs a healthy listener before and after.
"""

import importlib.util
import os
import pathlib
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKS = ROOT / "scripts" / "kro" / "proof-checks.sh"
TLS = ROOT / "scripts" / "replica" / "tls-checks.sh"


def bash(script, env=None):
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30, cwd=ROOT,
                          env={**os.environ, **(env or {})})


class RefuseTests(unittest.TestCase):
    def run_refuse(self, control, command):
        script = f'source "{CHECKS}"; ok() {{ return 0; }}; bad() {{ echo "$1"; return 1; }}\n{control}\n{command}\necho "failures=$failures"'
        return bash(script).stdout

    def test_refusal_with_the_expected_text_after_a_control_passes(self):
        out = self.run_refuse('positive_control "valid" ok', 'refuse "no tools" "spec.tools: Required value" bad "spec.tools: Required value"')
        self.assertIn("PASS refused: no tools (spec.tools: Required value)", out)
        self.assertIn("failures=0", out)

    def test_any_other_error_is_a_failure(self):
        out = self.run_refuse('positive_control "valid" ok', 'refuse "no tools" "spec.tools: Required value" bad "connection refused"')
        self.assertIn("FAIL refused for another reason: no tools", out)
        self.assertIn("failures=1", out)

    def test_refusal_without_a_passing_control_is_not_attributable(self):
        out = self.run_refuse('positive_control "valid" bad "the server is unreachable"',
                              'refuse "no tools" "spec.tools: Required value" bad "spec.tools: Required value"')
        self.assertIn("FAIL control not accepted: valid", out)
        self.assertIn("FAIL refusal not attributable, the positive control failed: no tools", out)
        self.assertIn("failures=2", out)

    def test_accepted_request_is_not_refused(self):
        out = self.run_refuse('positive_control "valid" ok', 'refuse "no tools" "x" ok')
        self.assertIn("FAIL not refused: no tools", out)

    ID = "uk8s-secure-agent-identity: metadata.name must be uk8s-<team>-<purpose>"
    GM = "uk8s-grant-matrix: uk8s-platform-hello-two is not in the reviewed grant matrix"

    def run_any(self, output, wants=None, control="ok"):
        wants = wants or [self.ID, self.GM]
        quoted = " ".join("'" + w + "'" for w in wants)
        script = (f'source "{CHECKS}"; ok() {{ return 0; }}; bad() {{ printf "%s\\n" "$1"; return 1; }}\n'
                  f'positive_control "valid" {control}\nrefuse_any "dup" {len(wants)} {quoted} bad "$OUT"\n'
                  'echo "failures=$failures"')
        return bash(script, env={"OUT": output}).stdout

    def test_refuse_any_accepts_either_policy_with_its_attribution(self):
        for policy, text in (("uk8s-secure-agent-identity", self.ID), ("uk8s-grant-matrix", self.GM)):
            out = self.run_any(f"denied: ValidatingAdmissionPolicy '{policy}' with binding '{policy}' denied request: {text}")
            self.assertIn(f"PASS refused: dup ({text})", out)
            self.assertIn("failures=0", out)

    def test_refuse_any_needs_the_text_and_the_attribution_of_the_same_policy(self):
        # The grant matrix's text attributed to the identity policy (or the reverse) is not a match.
        out = self.run_any(f"ValidatingAdmissionPolicy 'uk8s-secure-agent-identity' denied request: {self.GM}")
        self.assertIn("FAIL refused for another reason: dup", out)
        # A third policy, an unrelated error and an acceptance are all failures.
        out = self.run_any("ValidatingAdmissionPolicy 'uk8s-pod-baseline' denied request: uk8s-pod-baseline: no")
        self.assertIn("FAIL refused for another reason: dup", out)
        out = self.run_any("connection refused")
        self.assertIn("FAIL refused for another reason: dup", out)
        out = bash(f'source "{CHECKS}"; ok() {{ return 0; }}; positive_control v ok; refuse_any dup 1 \'{self.ID}\' ok; '
                   'echo "failures=$failures"').stdout
        self.assertIn("FAIL not refused: dup", out)

    def test_refuse_any_rejects_texts_that_do_not_name_a_policy(self):
        out = self.run_any(f"ValidatingAdmissionPolicy 'uk8s-grant-matrix' denied request: {self.GM}",
                           wants=["is not in the reviewed grant matrix", self.GM])
        self.assertIn("FAIL refuse_any: expected text does not name its policy", out)

    def test_refuse_any_without_a_control_is_not_attributable(self):
        out = self.run_any(f"ValidatingAdmissionPolicy 'uk8s-grant-matrix' denied request: {self.GM}", control="bad down")
        self.assertIn("FAIL refusal not attributable", out)

    def test_prove_duplicate_check_names_both_policies(self):
        text = (ROOT / "scripts" / "kro" / "prove.sh").read_text(encoding="utf-8")
        self.assertIn('refuse_any "second agent with the same team and purpose (same derived audience)" 2', text)
        self.assertIn(self.ID, text)
        self.assertIn(self.GM, text)

    def test_refused_after_needs_its_control(self):
        out = bash(f'source "{CHECKS}"; refused_after "other audience" "000 timeout" "200 TASK_STATE_COMPLETED" '
                   f'"403 authorization-failed" "403 authorization-failed"; refused_after "b" "200 ok" "200 ok" '
                   f'"400 refused" "400 refused"; echo "failures=$failures"').stdout
        self.assertIn("FAIL other audience: not attributable, the control returned 000 timeout", out)
        self.assertIn("PASS b: 400 refused", out)
        self.assertIn("failures=1", out)

    def test_prove_uses_specific_decisions(self):
        text = (ROOT / "scripts" / "kro" / "prove.sh").read_text(encoding="utf-8")
        self.assertIn("source scripts/kro/proof-checks.sh", text)
        self.assertIn("positive_control", text)
        self.assertIn('"403 authorization-failed"', text)
        self.assertNotIn("$(probe a2a \"$url\" none | cut", text)
        self.assertIn('refused() { case "$1" in reset) echo refused', text)
        self.assertIn("MATRIX", text)


def load_probe():
    spec = importlib.util.spec_from_file_location("probe", ROOT / "scripts" / "kro" / "lab" / "probe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.probe = load_probe()

    def stub(self, *answers):
        queue = list(answers)
        self.probe.post = lambda url, token, body, extra=None: queue.pop(0)

    def call(self, answer):
        self.stub((200, {"Mcp-Session-Id": "s"}, "{}"), (202, {}, ""), answer)
        return self.probe.mcp_call("https://x/mcp", "none", "t")

    def test_only_the_gateway_mcp_authorization_answer_is_a_refusal(self):
        self.assertEqual(self.call((400, {}, '{"jsonrpc":"2.0","id":2,"error":{"code":-32602,"message":"unknown resource"}}')),
                         "400 refused")
        self.assertEqual(self.call((500, {}, "upstream connect error")), "500 error")
        self.assertEqual(self.call((400, {}, '{"error":{"code":-32602,"message":"bad params"}}')), "400 error")
        self.assertEqual(self.call((200, {}, '{"jsonrpc":"2.0","id":2,"error":{"code":-32601,"message":"unknown method or tool"}}')),
                         "200 tool-error")
        self.assertEqual(self.call((0, {}, "timeout")), "000 timeout")
        self.assertEqual(self.call((200, {}, '{"result":{"content":[]}}')), "200 ok")

    def test_a2a_names_the_gateway_decision(self):
        for answer, expected in [((403, {}, "authorization failed"), "403 authorization-failed"),
                                 ((401, {}, "authentication failed"), "401 authentication-failed"),
                                 ((403, {}, "RBAC: access denied"), "403 -"),
                                 ((0, {}, "error-ConnectionRefusedError"), "000 error-ConnectionRefusedError")]:
            self.stub(answer)
            self.assertEqual(self.probe.a2a("https://x/a", "none"), expected)

    def test_session_refusal_carries_the_decision(self):
        self.stub((401, {}, "authentication failed"))
        self.assertEqual(self.probe.mcp_call("https://x/mcp", "none", "t"), "401 authentication-failed")


CURL = textwrap.dedent('''\
    #!/usr/bin/env bash
    # stub curl: STUB_MODE alert | refused | timeout | http, for plain http:// requests; https requests answer 401.
    for a in "$@"; do case "$a" in https://*) [ -n "${STUB_HTTPS_DOWN:-}" ] && exit 7; echo -n 401; exit 0;; esac; done
    case "$STUB_MODE" in
      alert) printf '\\x15\\x03\\x03\\x00\\x02\\x02\\x32'; exit 0;;
      refused) exit 7;;
      timeout) exit 28;;
      http) printf 'HTTP/1.1 200 OK\\r\\n\\r\\n'; exit 0;;
    esac
''')


class PlaintextAnswerTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.bin = pathlib.Path(holder.name)
        (self.bin / "curl").write_text(CURL, encoding="utf-8")
        (self.bin / "curl").chmod(0o755)

    def answer(self, mode, extra=""):
        return bash(f'source "{TLS}"; {extra} plaintext_answer 18190 /', env={
            "STUB_MODE": mode, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}).stdout.strip()

    def test_modes(self):
        self.assertEqual(self.answer("alert"), "tls-alert-2-50")
        self.assertEqual(self.answer("refused"), "forward-failure")
        self.assertEqual(self.answer("timeout"), "timeout")
        self.assertEqual(self.answer("http"), "http-answer")

    def test_tls_checks_reads_a_dead_forward_as_a_failure(self):
        script = (f'source "{CHECKS}"; source "{TLS}"; work=$(mktemp -d); curl_tls() {{ echo "${{HEALTH:-401}}"; }}; '
                  'h=$(curl_tls); a=$(plaintext_answer 1 /); '
                  'check "plain" "401 tls-alert-2-50 401" "$h $a $(curl_tls)"; echo "failures=$failures"')
        env = {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        self.assertIn("failures=0", bash(script, {**env, "STUB_MODE": "alert"}).stdout)
        self.assertIn("failures=1", bash(script, {**env, "STUB_MODE": "refused"}).stdout)
        self.assertIn("failures=1", bash(script, {**env, "STUB_MODE": "alert", "HEALTH": "curl-7"}).stdout)
        text = TLS.read_text(encoding="utf-8")
        self.assertIn('"401 tls-alert-2-50 401" "$healthy_before $answer $healthy_after"', text)


if __name__ == "__main__":
    unittest.main()
