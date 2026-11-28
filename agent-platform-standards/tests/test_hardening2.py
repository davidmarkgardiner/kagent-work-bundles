"""Offline tests for the hardening2 fixes found by the first live break-in run (evidence/hardening2.md):
MS-06 (an explicit OTLP sender list instead of the uk8s-* namespace wildcard) and DS-02 (a request body limit on the
agent and tool routes, configurable in the owner request within a hard cap). No cluster is contacted.
"""

import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "kro"))
import render  # noqa: E402

RGD = ROOT / "rgd" / "uk8s-secure-agent.yaml"
HELLO = ROOT / "examples" / "gitops" / "secure-agents" / "hello.yaml"
ASSAY = ROOT / "examples" / "gitops" / "secure-agents" / "assay.yaml"
OBS = ROOT / "scripts" / "observability"


def rendered(instance_path, **spec):
    rgd = render.load_documents(str(RGD))[0]
    instance = render.load_documents(str(instance_path))[0]
    instance["spec"].update(spec)
    return render.render(rgd, instance)


class BodyLimit(unittest.TestCase):
    def policies(self, docs):
        return {d["metadata"]["name"]: d for d in docs if d["kind"] == "AgentgatewayPolicy"}

    def test_agent_and_tool_routes_get_a_fail_closed_limit_of_one_mib_by_default(self):
        policies = self.policies(rendered(ASSAY))
        for name in ("uk8s-assay-evaluator-agent-auth", "uk8s-kubernetes-readonly-mcp-auth"):
            buffer = policies[name]["spec"]["traffic"]["buffer"]
            self.assertEqual(buffer, {"request": {"maxBytes": 1048576, "failureMode": "FailClosed"}}, name)

    def test_owner_sets_the_limit_within_the_hard_cap(self):
        policies = self.policies(rendered(HELLO, maxRequestBytes=262144))
        self.assertEqual(policies["uk8s-platform-hello-agent-auth"]["spec"]["traffic"]["buffer"]["request"]["maxBytes"], 262144)
        for value, word in ((8388608, "less than or equal to 4194304"), (512, "greater than or equal to 1024")):
            with self.assertRaises(render.Rejected) as caught:
                rendered(HELLO, maxRequestBytes=value)
            self.assertTrue(any(word in p for p in caught.exception.problems), caught.exception.problems)
        with self.assertRaises(render.Rejected):
            rendered(HELLO, maxRequestBytes="1Mi")

    def test_minimum_and_maximum_markers(self):
        field = render.Field("integer | minimum=2 maximum=5", {})
        for value, ok in ((1, False), (2, True), (5, True), (6, False)):
            problems = []
            field.check(value, "spec.n", problems)
            self.assertEqual(problems == [], ok, (value, problems))

    def test_lab_gateway_has_no_gateway_wide_buffer_policy(self):
        # Lab finding 2026-11-27: with a Gateway-attached buffer policy (4 MiB) agentgateway v1.7.0 applied it instead of
        # the route's 1 MiB (a 2 MiB body passed); the cap is enforced by the SecureAgent schema instead.
        text = (ROOT / "scripts" / "kro" / "lab" / "uk8s-lab-platform.yaml").read_text(encoding="utf-8")
        self.assertNotIn("buffer:", text)


class CollectorSenders(unittest.TestCase):
    def test_no_namespace_wildcard_and_the_gateways_are_listed(self):
        text = (OBS / "manifests" / "authorization.yaml").read_text(encoding="utf-8")
        policy = text[text.index("name: uk8s-otel-collector-allow"):]
        self.assertNotIn("namespaces:", policy)
        self.assertNotIn("*", policy.split("spec:", 1)[1])
        for principal in ("cluster.local/ns/uk8s-gateway/sa/uk8s-replica-gateway",
                          "cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway"):
            self.assertIn(principal, policy)

    def test_agent_principals_come_from_labelled_namespaces_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = pathlib.Path(tmp, "kubectl")
            stub.write_text(textwrap.dedent('''\
                #!/usr/bin/env bash
                # Answers only "get namespaces -l uk8s.io/secure-agent=true -o name"; anything else is a test failure.
                [ "$*" = "get namespaces -l uk8s.io/secure-agent=true -o name" ] || exit 97
                printf 'namespace/uk8s-platform-hello\nnamespace/kube-system\nnamespace/uk8s-warden-completion\n'
            '''))
            stub.chmod(0o755)
            script = 'source "%s/lib.sh"; K=("%s"); collector_policy' % (OBS, stub)
            out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
        policy = out[out.index("name: uk8s-otel-collector-allow"):]
        self.assertIn("- cluster.local/ns/uk8s-platform-hello/sa/uk8s-platform-hello-agent", policy)
        self.assertIn("- cluster.local/ns/uk8s-warden-completion/sa/uk8s-warden-completion-agent", policy)
        self.assertNotIn("kube-system", policy)
        self.assertNotIn("AGENT_PRINCIPALS", policy.split("spec:", 1)[1])


if __name__ == "__main__":
    unittest.main()
