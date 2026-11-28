"""Tests for tools/check_manifests.py, the `manifests` check and the rules that name it."""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "check_manifests.py"
BUNDLE = ROOT / "tools" / "check_bundle.py"
TEMPLATE = ROOT / "templates" / "agent"
BAD = ROOT / "tests" / "fixtures" / "manifests" / "bad"
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402

CASES = {
    "MAN-002": "missing-part-of-label missing-namespace",
    "MAN-003": "unresolved-harness-ref unresolved-tool-server unresolved-worker-pool second-namespace foreign-namespace",
    "SEC-001": "secret-object",
    "SEC-002": "tools-omitted tools-empty tools-wildcard",
    "SEC-004": "credential-env literal-auth-header",
    "SEC-006": "no-default-deny egress-to-anywhere egress-ipblock egress-policy-wildcard",
    "SEC-010": "not-restricted pss-label-missing",
    "SEC-011": "rbac-wildcard rbac-cluster-admin rbac-secrets-read",
    "SEC-003": "gateway-deny-tools",
    "SEC-005": "gateway-inline-key",
    "SEC-008": "gateway-jwt-permissive",
    "SEC-012": "token-passthrough",
    "SEC-013": "worker-image-tag",
    "MSH-001": "no-peer-authentication mtls-permissive",
    "MSH-002": "no-allow-nothing allow-negative-match",
    "MSH-003": "principal-wildcard namespace-only-source allow-without-from",
    "MSH-004": "ambient-label",
    "MSH-005": "istio-injection-label no-revision-label",
    "MSH-011": "no-mesh-label",
    "MSH-009": "request-authentication-alone",
    "MSH-010": "destination-rule-no-san",
    "SEC-018": "rbac-agent-config-write",
    "ENC-009": "tls-disable-verify",
}
RULES = ("SEC-001 SEC-002 SEC-003 SEC-004 SEC-005 SEC-006 SEC-008 SEC-010 SEC-011 SEC-012 SEC-013 SEC-018 "
         "MSH-001 MSH-002 MSH-003 MSH-004 MSH-005 MSH-009 MSH-010 MSH-011 ENC-009 MAN-002 MAN-003").split()
MARKER = "zzqmarker"


def manifest(api, kind, name, *body, namespace="uk8s-support-triage"):
    return "\n".join([f"apiVersion: {api}", f"kind: {kind}", "metadata:", f"  name: {name}",
                      *([f"  namespace: {namespace}"] if namespace else []), "  labels:",
                      f"    app.kubernetes.io/name: {MARKER}", "    app.kubernetes.io/part-of: uk8s-support-triage",
                      *body]) + "\n"


def kagent(kind, *body, name="probe"):
    return manifest("api.kagent.dev/v1alpha3", kind, name, *body)


def netpol(*body, name="probe"):
    return manifest("networking.k8s.io/v1", "NetworkPolicy", name, "spec:", "  podSelector: {}", *body)


def istio(kind, *body):
    return manifest("security.istio.io/v1", kind, "probe", *body)


def rbac(kind, *body):
    return manifest("rbac.authorization.k8s.io/v1", kind, "probe", *body)


# rule ID -> small documents added to a copy of the template; each must be reported under that rule.
PROBES = {
    "block scalar kind": ("SEC-001", manifest("v1", "|-\n  Secret\n", "probe")),
    "duplicate default-deny": ("MAN-003", netpol(name="uk8s-default-deny")),
    "empty ingress rule": ("SEC-006", netpol("  ingress:", "    - {}")),
    "empty namespace selector": ("SEC-006", netpol("  ingress:", "    - from:", "        - namespaceSelector: {}")),
    "egress is not a list": ("SEC-006", netpol("  egress: all")),
    "second namespace-wide policy": ("MSH-001", istio("PeerAuthentication", "spec: {}")),
    "port DISABLE": ("MSH-001", istio("PeerAuthentication", "spec:", "  selector:", "    matchLabels:",
                                      "      app: probe", "  portLevelMtls:", "    8080:", "      mode: DISABLE")),
    "empty allow rule": ("MSH-003", istio("AuthorizationPolicy", "spec:", "  rules:", "    - {}")),
    "concrete origin": ("SEC-006", kagent("EgressPolicy", "spec:", "  destinations:",
                                          "    - origin: https://example.com")),
    "server in another namespace": ("MAN-003", kagent(
        "AgentTemplate", "spec:", "  tools:", "    - mcp:", "        server:", "          name: uk8s-support-tickets-mcp",
        "          namespace: other", "        tools:", "          - get_ticket")),
    "server of another kind": ("MAN-003", kagent("Agent", "spec:", "  template:", "    inline:", "      tools:",
                                                 "        - mcp:", "            server:",
                                                 "              kind: Service",
                                                 "              name: uk8s-support-tickets-mcp",
                                                 "            tools:", "              - get_ticket")),
    "reference without a name": ("MAN-003", kagent("Agent", "spec:", "  harnessRef: {}")),
    "rules of the wrong type": ("SEC-011", rbac("ClusterRole", "rules: all")),
    "escalating verb": ("SEC-011", rbac("Role", "rules:", "  - verbs:", "      - impersonate")),
    "token minting": ("SEC-011", rbac("ClusterRole", "rules:", "  - resources:", "      - serviceaccounts/token",
                                      "    verbs:", "      - create")),
    "model token passthrough": ("SEC-012", kagent("ModelConfig", "spec:", "  tokenPassthrough: true")),
    "worker image by tag": ("SEC-013", manifest("ate.dev/v1", "WorkerPool", "probe", "spec:",
                                                "  workerImage: registry.example.com/worker:latest")),
    "skip verify": ("MSH-010", manifest("networking.istio.io/v1", "DestinationRule", "probe", "spec:",
                                        "  trafficPolicy:", "    portLevelSettings:", "      - tls:",
                                        "          mode: SIMPLE", "          insecureSkipVerify: true")),
    "no CA": ("MSH-010", manifest("networking.istio.io/v1", "DestinationRule", "probe", "spec:", "  subsets:",
                                  "    - trafficPolicy:", "        tls:", "          mode: MUTUAL",
                                  "          subjectAltNames:", "            - tickets.example.com")),
    "waypoint label": ("MSH-004", manifest("v1", "ConfigMap", "probe").replace(
        "  labels:", "  labels:\n    istio.io/use-waypoint: probe")),
}


class ManifestCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = pathlib.Path(holder.name)

    def run_script(self, *args):
        env = {**os.environ, "HOME": str(self.tmp)}
        env.pop("APS_DENYLIST", None)
        return subprocess.run([sys.executable, "-B", *map(str, args)], capture_output=True, text=True, env=env,
                              timeout=60)

    def copy(self, to="set", case=None):
        target = self.tmp / to
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(TEMPLATE, target)
        if case:
            for source in (BAD / case).iterdir():
                if source.name == "DELETE":
                    for name in source.read_text(encoding="utf-8").split():
                        self.assertEqual(name, os.path.basename(name))
                        (target / name).unlink()
                elif source.name != "EXPECT":
                    shutil.copy(source, target / source.name)
        return target

    def findings(self, target, rule_id):
        """The text after the rule ID of each line, all of which must carry that ID."""
        result = self.run_script(CHECKER, target)
        self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout)
        lines = result.stdout.splitlines()
        for line in lines:
            self.assertTrue(line.startswith("manifests: "), line)
            self.assertIn(f": {rule_id}: ", line)
        return [line.split(f": {rule_id}: ", 1)[1] for line in lines]

    def test_template_is_clean(self):
        result = self.run_script(CHECKER, TEMPLATE)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_bad_cases(self):
        table = {case: rule_id for rule_id, names in CASES.items() for case in names.split()}
        self.assertEqual(sorted(table), sorted(path.name for path in BAD.iterdir()))
        self.assertEqual(len(table), 42)
        for case, rule_id in table.items():
            with self.subTest(case):
                expected, text = (BAD / case / "EXPECT").read_text(encoding="utf-8").splitlines()
                self.assertEqual(expected, rule_id)
                found = self.findings(self.copy(case=case), rule_id)
                self.assertTrue(any(text in line for line in found), found)

    def test_probes(self):
        for label, (rule_id, text) in PROBES.items():
            with self.subTest(label):
                target = self.copy()
                (target / "zz-probe.yml").write_text(text, encoding="utf-8")
                self.findings(target, rule_id)

    def test_zero_namespaces_still_reports_modes(self):
        target = self.copy()
        (target / "namespace.yaml").unlink()
        (target / "istio.yaml").write_text((TEMPLATE / "istio.yaml").read_text(encoding="utf-8")
                                           .replace("mode: STRICT", "mode: PERMISSIVE"), encoding="utf-8")
        result = self.run_script(CHECKER, target)
        self.assertEqual(result.returncode, 1)
        self.assertIn("exactly one Namespace", result.stdout)
        self.assertIn("MSH-001: PeerAuthentication uk8s-default: mtls mode PERMISSIVE", result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), 2, result.stdout)

    def test_format_and_safe_echo(self):
        target = self.copy()
        (target / "zz.yaml").write_text(
            kagent("Harness", "spec:", "  env:", "    - name: API_TOKEN", f"      value: {MARKER}-env",
                   name='"two\\nlines"') + "---\n"
            + kagent("RemoteMCPServer", "spec:", "  headersFrom:", "    - name: Cookie",
                     f"      value: {MARKER}-header"), encoding="utf-8")
        found = self.findings(target, "SEC-004")
        self.assertEqual(found, ["Harness two?lines: credential-like env name API_TOKEN",
                                 "RemoteMCPServer probe: literal credential header Cookie"])
        empty = self.tmp / "empty"
        empty.mkdir()
        result = self.run_script(CHECKER, empty)
        self.assertEqual(result.stdout.splitlines(), [
            f"manifests: {empty}:1: MAN-003: Namespace -: expected exactly one Namespace, found 0",
            f"manifests: {empty}:1: SEC-006: NetworkPolicy -: no default-deny NetworkPolicy",
            f"manifests: {empty}:1: MSH-002: AuthorizationPolicy -: no allow-nothing AuthorizationPolicy"])

    def test_errors_exit_2(self):
        outside = self.tmp / "outside.yaml"
        outside.write_text("a: b\n", encoding="utf-8")
        cases = {
            "no argument": ([], None, "usage:"),
            "unknown option": ([f"--{MARKER}"], None, "usage:"),
            "no such directory": ([self.tmp / "absent"], None, "unreadable file"),
            "unsupported": (None, f"a: &{MARKER} b\n", "x.yaml:1: unsupported YAML: anchor"),
            "list": (None, "apiVersion: v1\nkind: SecretList\n", "unsupported YAML: list document"),
            "not UTF-8": (None, b"\xff", "unreadable file"),
            "link leaving the directory": (None, outside, "x.yaml: unreadable file"),
        }
        for label, (args, content, phrase) in cases.items():
            with self.subTest(label):
                target = self.copy()
                if isinstance(content, pathlib.Path):
                    (target / "x.yaml").symlink_to(content)
                elif content is not None:
                    (target / "x.yaml").write_bytes(content if isinstance(content, bytes) else content.encode())
                result = self.run_script(CHECKER, *([target] if args is None else args))
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertTrue(result.stderr.startswith("manifests: "), result.stderr)
                self.assertIn(phrase, result.stderr)
                self.assertNotIn(MARKER, result.stderr)

    def gate(self):
        return self.run_script(BUNDLE, "--root", self.tmp / "root", "--only", "manifests")

    def test_bundle_check(self):
        templates = self.tmp / "root" / "templates"
        templates.mkdir(parents=True)
        self.assertEqual(self.gate().returncode, 0)
        self.copy("root/templates/agent", case="secret-object")
        result = self.gate()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("manifests: templates/agent/secret.yaml:1: SEC-001: Secret uk8s-support-triage-agent-token: ",
                      result.stdout)
        # A set with unsupported YAML is reported, and the next set is still checked.
        broken = self.copy("root/templates/a-broken")
        (broken / "x.yaml").write_text("a: &b c\n", encoding="utf-8")
        (templates / "linked").symlink_to(TEMPLATE)
        (templates / "agent" / "gone.yaml").symlink_to(self.tmp / "absent")
        output = self.gate().stdout
        for line in ("manifests: templates/a-broken/x.yaml:1: unsupported YAML: anchor",
                     "manifests: templates/linked:1: MAN-003: not checked: the directory is a symbolic link",
                     "manifests: templates/agent/gone.yaml:1: MAN-003: not checked: the link is broken",
                     "SEC-001"):
            self.assertIn(line, output)

    def test_rules_name_the_check(self):
        records = check_bundle.walk(str(ROOT))[1]
        for record in records:
            if record.path.startswith("rules/"):
                text = "\n".join(record.lines)
                self.assertNotIn("M2 adds a manifest check", text, record.path)
                self.assertNotIn("task t3 replaces", text, record.path)
        checks = {rule.id: rule.fields["Check"][1] for rule in check_bundle.parse_rules(records)[0]}
        for rule_id in RULES:
            self.assertIn("`tools/check_manifests.py`", checks[rule_id], rule_id)


if __name__ == "__main__":
    unittest.main()
