"""Defects found by the live stack proof on a fresh cluster (VM 202, 2026-11-28, evidence/stack-proof.md)."""

import importlib.util
from pathlib import Path
import re
import subprocess
import sys
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


grant_matrix = module("stack_live_grant_matrix", "tools/kro/grant_matrix.py")


class ProvePositiveControl(unittest.TestCase):
    """prove.sh's admission positive control must itself pass the grant-matrix admission policy."""

    def control(self):
        text = (ROOT / "scripts/kro/prove.sh").read_text(encoding="utf-8")
        start = text.index('positive_control "valid owner request')
        block = text[start:text.index("\n", text.index("<<<", start))]
        expressions = re.findall(r"-e '([^']+)'", block)
        self.assertGreaterEqual(len(expressions), 3, block)
        args = ["sed"] + [part for e in expressions for part in ("-e", e)]
        hello = (ROOT / "examples/gitops/secure-agents/hello.yaml").read_text(encoding="utf-8")
        return yaml.safe_load(subprocess.run(args, input=hello, capture_output=True, text=True, check=True).stdout)

    def test_control_is_a_matrix_agent_and_passes_the_matrix(self):
        instance = self.control()
        name = instance["metadata"]["name"]
        self.assertNotEqual(name, "uk8s-platform-hello")
        matrix = grant_matrix.parse(grant_matrix.MATRIX) if hasattr(grant_matrix, "parse") else None
        if matrix is None:
            import json
            matrix = json.loads(Path(grant_matrix.MATRIX).read_text(encoding="utf-8"))
        self.assertIn(name, matrix["agents"])
        self.assertEqual(grant_matrix.check(instance, grant_matrix.data(matrix)), [])

    def test_the_old_control_name_is_refused_by_the_matrix(self):
        import json
        matrix = json.loads(Path(grant_matrix.MATRIX).read_text(encoding="utf-8"))
        instance = self.control()
        instance["metadata"]["name"] = "uk8s-platform-hellodry"
        instance["spec"]["purpose"] = "hellodry"
        self.assertTrue(grant_matrix.check(instance, grant_matrix.data(matrix)))


class ProveGrantedToolCall(unittest.TestCase):
    """A real tool server's argument error still proves the gateway admitted the granted call (VM 202 proof)."""

    def test_reached_server_mapping(self):
        text = (ROOT / "scripts/kro/prove.sh").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if l.strip().startswith('case "$answer" in "200 ok"'))
        for answer, expected in (("200 ok", "200 reached-server"), ("200 tool-error", "200 reached-server"),
                                 ("400 refused", "400 refused"), ("401 authentication-failed", "401 authentication-failed"),
                                 ("503 -", "503 -")):
            out = subprocess.run(["bash", "-c", f'answer="{answer}"\n{line}\nprintf "%s" "$granted_call"'],
                                 capture_output=True, text=True)
            self.assertEqual(out.stdout, expected, answer)
        self.assertEqual(text.count('"$granted_call" "200 reached-server"'), 2)
        self.assertNotIn('"$granted_call" "200 ok"', text)


class ProveJwksEveryReplica(unittest.TestCase):
    def test_jwks_fetch_counter_reads_every_replica(self):
        # Two JWKS replicas since the scan fixes; one exec on the Deployment read the replica that was not asked.
        text = (ROOT / "scripts/kro/prove.sh").read_text(encoding="utf-8")
        start = text.index("jwks_plain=$(")
        block = text[start:text.index("\n", text.index("END {print s + 0}", start))]
        self.assertIn("get pods -l app.kubernetes.io/name=uk8s-platform-jwks", block)
        self.assertNotIn("exec deploy/uk8s-platform-jwks", block)
        platform = (ROOT / "scripts/kro/lab/uk8s-lab-platform.yaml").read_text(encoding="utf-8")
        self.assertIn("app.kubernetes.io/name: uk8s-platform-jwks", platform)


class ConnectivityContext(unittest.TestCase):
    """The matrix can target a named proof cluster (VM 202), still kind only, default unchanged."""

    def context(self, value):
        import os
        env = dict(os.environ)
        env.pop("CONNECTIVITY_CONTEXT", None)
        if value is not None:
            env["CONNECTIVITY_CONTEXT"] = value
        code = ("import importlib.util,sys; s=importlib.util.spec_from_file_location('lab', sys.argv[1]); "
                "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); print(m.CONTEXT)")
        return subprocess.run([sys.executable, "-c", code, str(ROOT / "tests/connectivity/lab.py")],
                              env=env, capture_output=True, text=True)

    def test_default_named_and_refused(self):
        self.assertEqual(self.context(None).stdout.strip(), "kind-kagent-lab")
        self.assertEqual(self.context("kind-uk8s-stack-proof").stdout.strip(), "kind-uk8s-stack-proof")
        refused = self.context("aks-prod")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("must be a kind context", refused.stderr)


class GatewayMetricsScrape(unittest.TestCase):
    def test_platform_gateway_admits_prometheus_on_the_metrics_port(self):
        graph = yaml.safe_load((ROOT / "scripts/kro/lab/uk8s-lab-platform.yaml").read_text(encoding="utf-8"))
        flows = next(r["template"] for r in graph["spec"]["resources"] if r["id"] == "gatewayNetworkAllow")
        scrape = [rule for rule in flows["spec"]["ingress"]
                  if any(p.get("port") == 15020 for p in rule.get("ports", []))]
        self.assertEqual(len(scrape), 1)
        peer, = scrape[0]["from"]
        self.assertEqual(peer["namespaceSelector"]["matchLabels"], {"kubernetes.io/metadata.name": "uk8s-observability"})
        self.assertEqual(peer["podSelector"]["matchLabels"], {"app.kubernetes.io/name": "uk8s-prometheus"})
        self.assertEqual([p["port"] for p in scrape[0]["ports"]], [15020])


if __name__ == "__main__":
    unittest.main()
