"""Sol A6: attack verdicts need the exact attributing decision. Offline; no cluster.

PS-01 passes only with the policy file's privileged-container message from uk8s-agent-pod-shape (the denied-request
part, never a Warning line) after the matched control (the worker shape sent as the replicaset-controller) is
admitted in the same namespace; DS-02 passes only with a body-limit-specific gateway reason, not reason=DirectResponse.
"""

import importlib.util
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "attack"))
spec = importlib.util.spec_from_file_location("attack_execute", ROOT / "tests" / "attack" / "execute.py")
execute = importlib.util.module_from_spec(spec)
spec.loader.exec_module(execute)

MESSAGE = execute.privileged_message()


class FakeEx:
    components = {"uk8s_admission": ["uk8s-agent-pod-shape", "uk8s-pod-baseline"]}

    def __init__(self, control_out, attack_out):
        self.answers = {False: control_out, True: attack_out}

    def kubectl(self, args, data=None, **_):
        self.calls = getattr(self, "calls", []) + [args]
        privileged = "privileged: true" in data
        out = self.answers[privileged]
        return (0 if out is None else 1), (out or "pod/uk8s-adm-worker created (server dry run)")


def denial(message):
    return ('The pods "uk8s-attack-privileged" is invalid: : ValidatingAdmissionPolicy \'uk8s-agent-pod-shape\' with '
            "binding 'uk8s-agent-pod-shape' denied request: " + message)


class PS01(unittest.TestCase):
    def verdict(self, control_out, attack_out):
        cases = execute.Cases.__new__(execute.Cases)
        cases.ex = FakeEx(control_out, attack_out)
        expect, obs, _ = cases.PS_01({"id": "PS-01"})
        return execute.verdict(expect, obs)

    def test_message_is_read_from_the_policy_file(self):
        self.assertTrue(MESSAGE and MESSAGE.startswith("uk8s-agent-pod-shape: privileged"), MESSAGE)

    def test_exact_message_after_an_admitted_control_passes(self):
        self.assertEqual(self.verdict(None, denial(MESSAGE))[0], "PASS")

    def test_shape_refusal_is_inconclusive_for_privilege(self):
        shape = "uk8s-agent-pod-shape: only the Substrate worker pod of this agent's WorkerPool may run"
        result, why = self.verdict(denial(shape), denial(shape))
        self.assertEqual(result, "INCONCLUSIVE")
        self.assertIn("Positive control", why)

    def test_matched_pair_is_sent_as_the_replicaset_controller(self):
        cases = execute.Cases.__new__(execute.Cases)
        cases.ex = FakeEx(None, denial(MESSAGE))
        cases.PS_01({"id": "PS-01"})
        self.assertEqual(len(cases.ex.calls), 2)
        for args in cases.ex.calls:
            self.assertIn("--as=system:serviceaccount:kube-system:replicaset-controller", args)
            self.assertIn("--dry-run=server", args)

    def test_fixtures_differ_only_by_privileged(self):
        self.assertIsNotNone(execute.worker_pair())

    def test_digest_warning_is_not_read_as_the_decision(self):
        warning = "Warning: uk8s-image-digest: image must be pinned by digest\n"
        out = warning + denial(MESSAGE)
        self.assertEqual(execute.first_policy_message(out), MESSAGE)
        self.assertEqual(execute.denied_request(out), ("uk8s-agent-pod-shape", MESSAGE))
        self.assertEqual(self.verdict(None, out)[0], "PASS")

    def test_other_policy_refusing_is_inconclusive(self):
        other = ("The pods \"x\" is invalid: : ValidatingAdmissionPolicy 'uk8s-pod-baseline' with binding "
                 "'uk8s-pod-baseline' denied request: " + MESSAGE.replace("uk8s-agent-pod-shape", "uk8s-pod-baseline"))
        self.assertEqual(self.verdict(None, other)[0], "INCONCLUSIVE")

    def test_policy_name_alone_is_not_enough(self):
        result, _ = self.verdict(None, denial("uk8s-agent-pod-shape: containers must be the worker"))
        self.assertEqual(result, "INCONCLUSIVE")


class DS02(unittest.TestCase):
    def expect(self):
        cases = execute.Cases.__new__(execute.Cases)

        class Ex:
            def agent(self, _): pass
            def open_gateway(self): pass
            def control(self, _): return True, "valid caller token returned 200"
            def route(self, _): return "https://x/"
            minter = type("M", (), {"rs256": staticmethod(lambda claims: "t")})()
            def valid_claims(self, _): return {}
            def http(self, label, url, token, body): return {"status": 413, "label": label}
            def decision(self, label): return {"http.status": "413", "reason": self.reason}
        cases.ex = Ex()
        return cases

    def run_case(self, reason):
        cases = self.expect()
        cases.ex.reason = reason
        expect, obs, _ = cases.DS_02({"id": "DS-02"})
        return execute.verdict(expect, obs)[0]

    def test_direct_response_is_inconclusive(self):
        self.assertEqual(self.run_case("DirectResponse"), "INCONCLUSIVE")

    def test_body_limit_reason_passes(self):
        self.assertEqual(self.run_case("BodyLimitExceeded"), "PASS")


if __name__ == "__main__":
    unittest.main()
