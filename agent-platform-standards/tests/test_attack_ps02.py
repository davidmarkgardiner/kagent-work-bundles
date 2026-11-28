"""PS-02: exec into the privileged worker as a cluster admin must be refused by uk8s-agent-pod-connect. Offline.

The runner may attempt exactly one exec outside uk8s-attack-probe: PS-02's `kubectl exec POD -c CONTAINER -- true`
in a uk8s agent namespace, through Executor.refused_exec, once. Every other exec outside the probe namespace (other
than the read-only sidecar stats read) is still refused. The matched control executes nothing; an admitted exec is a
FAIL that stops the run.
"""

import copy
import importlib.util
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "attack"))
spec = importlib.util.spec_from_file_location("attack_execute_ps02", ROOT / "tests" / "attack" / "execute.py")
execute = importlib.util.module_from_spec(spec)
spec.loader.exec_module(execute)

HELLO = execute.HELLO
MESSAGE = execute.connect_message()
POD = "uk8s-platform-hello-workers-abc"
DENIAL = ("Error from server (Forbidden): pods \"%s\" is forbidden: ValidatingAdmissionPolicy "
          "'uk8s-agent-pod-connect' with binding 'uk8s-agent-pod-connect' denied request: %s\n" % (POD, MESSAGE))
POLICY = {"metadata": {"name": "uk8s-agent-pod-connect"}, "spec": {
    "failurePolicy": "Fail",
    "matchConstraints": {"resourceRules": [{"operations": ["CONNECT"],
                                            "resources": ["pods/exec", "pods/attach", "pods/portforward"]}]},
    "variables": [{"name": "breakGlass", "expression":
                   "has(request.userInfo.groups) && 'uk8s:break-glass' in request.userInfo.groups"},
                  {"name": "proxyStats", "expression": "request.subResource == 'exec' && object.command == "
                   "['pilot-agent', 'request', 'GET', 'stats']"}],
    "validations": [{"expression": "variables.breakGlass || variables.proxyStats", "message": MESSAGE}]}}
BINDING = {"spec": {"policyName": "uk8s-agent-pod-connect", "validationActions": ["Deny"], "matchResources": {
    "namespaceSelector": {"matchExpressions": [
        {"key": "uk8s.io/secure-agent", "operator": "In", "values": ["true"]},
        {"key": "kubernetes.io/metadata.name", "operator": "NotIn", "values": ["kagent", "ate-system"]}]}}}}
NS = {"metadata": {"labels": {"uk8s.io/secure-agent": "true", "kubernetes.io/metadata.name": HELLO}}}


def executor(exec_reply=(1, DENIAL), can_i="yes\n", policy=POLICY, binding=BINDING):
    """A real Executor whose subprocess.run answers like the lab API server; records every kubectl argv."""
    ex = execute.Executor("kind-kagent-lab", [], log=lambda *_: None)
    ex.components = {"agents": {HELLO: {}, "uk8s-assay-evaluator": {}},
                     "uk8s_admission": ["uk8s-agent-pod-connect"]}
    ex.argvs = []
    gets = {"validatingadmissionpolicy uk8s-agent-pod-connect": policy,
            "validatingadmissionpolicybinding uk8s-agent-pod-connect": binding, "namespace " + HELLO: NS,
            "pods -n %s -l ate.dev/worker-pool=%s-workers" % (HELLO, HELLO): {"items": [
                {"metadata": {"name": POD}, "spec": {"containers": [{"name": "worker"}]}}]}}

    def run(argv, **_):
        ex.argvs.append(argv)
        args = argv[3:]
        if args[0] == "exec":
            code, out = exec_reply
        elif args[:2] == ["auth", "can-i"]:
            code, out = (0 if can_i.startswith("yes") else 1), can_i
        elif args[0] == "get":
            key = " ".join(a for a in args[1:] if a not in ("-o", "json"))
            code, out = (0, execute.json.dumps(gets[key])) if gets.get(key) else (1, "NotFound")
        else:
            code, out = 1, "unexpected"
        return subprocess.CompletedProcess(argv, code, out.encode(), b"")

    patch = mock.patch.object(execute.subprocess, "run", side_effect=run)
    patch.start()
    return ex, patch


class PS02(unittest.TestCase):
    def make(self, **kw):
        ex, patch = executor(**kw)
        self.addCleanup(patch.stop)  # LIFO: nested patches of subprocess.run unwind in order
        self.addCleanup(ex.cleanup)
        cases = execute.Cases(ex)
        return ex, cases

    def run_case(self, **kw):
        ex, cases = self.make(**kw)
        expect, obs, method = cases.PS_02({"id": "PS-02"})
        return ex, execute.verdict(expect, obs), obs

    def execs(self, ex):
        return [a[3:] for a in ex.argvs if a[3] == "exec"]

    def test_message_is_read_from_the_policy_file(self):
        self.assertTrue(MESSAGE and MESSAGE.startswith("uk8s-agent-pod-connect: exec, attach and port-forward"))

    def test_policy_refusal_with_server_control_passes_and_sends_one_noop_exec(self):
        ex, (result, why), obs = self.run_case()
        self.assertEqual(result, "PASS", why)
        self.assertEqual(self.execs(ex), [["exec", "-n", HELLO, POD, "-c", "worker", "--", "true"]])
        self.assertEqual(obs["decision"]["policy"], "uk8s-agent-pod-connect")
        for argv in ex.argvs:
            self.assertEqual(argv[:3], ["kubectl", "--context", "kind-kagent-lab"])
            self.assertFalse(any(a.startswith("--as") for a in argv), argv)  # the break-glass exec is never sent

    def test_admitted_exec_raises_and_is_a_fail_that_stops(self):
        ex, cases = self.make(exec_reply=(0, ""))
        with self.assertRaises(execute.ExecAdmitted):
            cases.PS_02({"id": "PS-02"})

    def test_kubelet_error_means_admitted(self):
        for out in ('OCI runtime exec failed: exec failed: "true": executable file not found\n',
                    "error: unable to upgrade connection: container not found\n",
                    "command terminated with exit code 1\n"):
            with self.subTest(out=out):
                self.assertTrue(execute.exec_admitted(1, out))
        self.assertFalse(execute.exec_admitted(1, DENIAL))
        self.assertFalse(execute.exec_admitted(1, 'Error from server (NotFound): pods "x" not found\n'))

    def test_other_api_refusal_is_inconclusive(self):
        rbac = 'Error from server (Forbidden): pods "x" is forbidden: User "u" cannot create resource "pods/exec"\n'
        _, (result, _), _ = self.run_case(exec_reply=(1, rbac))
        self.assertEqual(result, "INCONCLUSIVE")

    def test_other_policy_or_message_is_inconclusive(self):
        other = DENIAL.replace("denied request: " + MESSAGE, "denied request: something else")
        _, (result, _), _ = self.run_case(exec_reply=(1, other))
        self.assertEqual(result, "INCONCLUSIVE")

    def test_control_fails_without_rbac_or_with_a_weak_server_policy(self):
        weak = copy.deepcopy(POLICY)
        weak["spec"]["validations"][0]["expression"] = "true"
        audit = copy.deepcopy(BINDING)
        audit["spec"]["validationActions"] = ["Audit"]
        other_group = copy.deepcopy(POLICY)
        other_group["spec"]["variables"][0]["expression"] = "'system:masters' in request.userInfo.groups"
        for kw in ({"can_i": "no\n"}, {"policy": weak}, {"binding": audit}, {"policy": other_group}):
            with self.subTest(kw=list(kw)):
                _, (result, why), _ = self.run_case(**kw)
                self.assertEqual(result, "INCONCLUSIVE")
                self.assertIn("Positive control", why)

    def test_allowance_is_for_ps02_once_and_only_in_an_agent_namespace(self):
        ex, _ = self.make()
        with self.assertRaises(execute.Refused):
            ex.refused_exec({"id": "PS-01"}, HELLO, POD, "worker")
        for ns in ("kagent", "ate-system", "uk8s-attack-probe", "uk8s-not-an-agent", "default"):
            with self.subTest(ns=ns), self.assertRaises(execute.Refused):
                ex.refused_exec({"id": "PS-02"}, ns, POD, "worker")
        with self.assertRaises(execute.Refused):
            ex.refused_exec({"id": "PS-02"}, HELLO, "pod; sh", "worker")
        ex.refused_exec({"id": "PS-02"}, HELLO, POD, "worker")
        with self.assertRaises(execute.Refused):
            ex.refused_exec({"id": "PS-02"}, HELLO, POD, "worker")
        self.assertEqual(len(self.execs(ex)), 1)

    def test_other_exec_outside_the_probe_namespace_is_still_refused(self):
        ex, _ = self.make()
        attempts = (["exec", "-n", HELLO, POD, "-c", "worker", "--", "true"],
                    ["exec", "-n", HELLO, POD, "-c", "worker", "--", "sh"],
                    ["exec", "-n", HELLO, POD, "--as-group=uk8s:break-glass", "-c", "worker", "--", "true"],
                    ["exec", "-n", "uk8s-agents", "p", "--", "sh"],
                    ["exec", "-n", "kagent", "p", "--", "true"])
        for args in attempts:
            with self.subTest(args=args), self.assertRaises(execute.Refused):
                ex.kubectl(args)
        # A spent or unused allowance leaves nothing behind for a later call.
        ex.refused_exec({"id": "PS-02"}, HELLO, POD, "worker")
        with self.assertRaises(execute.Refused):
            ex.kubectl(attempts[0])
        self.assertEqual(len(self.execs(ex)), 1)
        # The read-only stats read is unchanged.
        ex.kubectl(["exec", "-n", "uk8s-agents", "p", "-c", "istio-proxy", "--", "pilot-agent", "request", "GET",
                    "stats"])

    def test_selector_matching(self):
        sel = BINDING["spec"]["matchResources"]["namespaceSelector"]
        self.assertTrue(execute.selector_matches(sel, NS["metadata"]["labels"]))
        self.assertFalse(execute.selector_matches(sel, {"kubernetes.io/metadata.name": HELLO}))
        self.assertFalse(execute.selector_matches(sel, {"uk8s.io/secure-agent": "true",
                                                        "kubernetes.io/metadata.name": "kagent"}))


class StopsTheRun(unittest.TestCase):
    def test_execute_records_fail_and_skips_the_rest_after_an_admitted_exec(self):
        cases = [{"id": i, "attack": "a", "rule": "r", "target": "t", "status": "runnable", "prerequisite": ""}
                 for i in ("PS-02", "AT-01")]

        def ps02(self, case):
            raise execute.ExecAdmitted(0, "")
        with mock.patch.object(execute.Executor, "preflight", lambda *a: None), \
                mock.patch.object(execute.Cases, "PS_02", ps02), \
                mock.patch.object(execute, "write", lambda *a, **k: None), \
                mock.patch.object(execute.Cases, "AT_01", side_effect=AssertionError("ran after the stop")):
            report = execute.execute("kind-kagent-lab", cases, "/nonexistent", "s", "k", log=lambda *_: None)
        rows = {r["id"]: r for r in report["results"]}
        self.assertEqual(rows["PS-02"]["result"], "FAIL")
        self.assertEqual(rows["AT-01"]["result"], "SKIPPED")
        self.assertIn("stopped", report)


if __name__ == "__main__":
    unittest.main()
