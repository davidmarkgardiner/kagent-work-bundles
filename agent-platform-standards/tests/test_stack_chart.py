"""Offline checks for the stack readiness hooks and staged Helm chart."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts/uk8s-agent-stack"
sys.path[:0] = [str(CHART / "files"), str(ROOT / "tools/catalog")]
import readiness


class Probes(unittest.TestCase):
    def test_rollout_requires_current_ready_replicas(self):
        deploy = {
            "metadata": {"generation": 4},
            "spec": {"replicas": 1},
            "status": {
                "observedGeneration": 4, "replicas": 1, "updatedReplicas": 1,
                "readyReplicas": 1, "availableReplicas": 1,
            },
        }
        self.assertTrue(readiness.workload_ready(deploy))
        deploy["status"]["observedGeneration"] -= 1
        self.assertFalse(readiness.workload_ready(deploy))
        deploy["spec"]["replicas"] = 0
        self.assertFalse(readiness.workload_ready(deploy))

    def test_mcp_walks_pages_with_negotiated_session(self):
        with patch.object(readiness, "request") as request:
            request.side_effect = [
                ({"Mcp-Session-Id": "session"}, {"id": 1, "result": {"capabilities": {"tools": {}}}}),
                ({}, {}),
                ({}, {"id": 2, "result": {"tools": [{"name": "a"}], "nextCursor": "page"}}),
                ({}, {"id": 3, "result": {"tools": [{"name": "b"}]}}),
            ]
            self.assertEqual({"a", "b"}, readiness.listed_tools("https://gateway.example.invalid"))
            self.assertEqual("session", request.call_args.args[-1]["Mcp-Session-Id"])
            self.assertEqual({"cursor": "page"}, request.call_args.args[-2]["params"])

    def test_model_rejects_error_and_empty_completion(self):
        with patch.object(readiness, "request") as request:
            for content in (None, "   "):
                request.return_value = ({}, {"choices": [{"message": {"content": content}}]})
                with self.assertRaises(ValueError):
                    readiness.check_model("https://gateway.example.invalid", "fixture-model")
            request.return_value = ({}, {"choices": [{"message": {"content": "ready"}}]})
            readiness.check_model("https://gateway.example.invalid", "fixture-model")


class Chart(unittest.TestCase):
    def test_dependency_pins(self):
        versions = json.loads((ROOT / "versions.lock.json").read_text())["components"]
        chart = yaml.safe_load((CHART / "Chart.yaml").read_text())
        for dependency in chart["dependencies"]:
            component = dependency["name"].split("-", 1)[0]
            self.assertEqual(versions[component]["version"].lstrip("v"), dependency["version"].lstrip("v"))

    @unittest.skipUnless(os.environ.get("STACK_HELM_ARCHIVES"), "set STACK_HELM_ARCHIVES for pinned Helm artifacts")
    def test_pinned_render(self):
        with tempfile.TemporaryDirectory() as temporary:
            stage = Path(temporary) / "uk8s-agent-stack"
            subprocess.run([sys.executable, str(CHART / "prepare.py"), "--archives",
                            os.environ["STACK_HELM_ARCHIVES"], str(stage)], check=True)
            catalog = Path(temporary) / "catalog.json"
            catalog.write_bytes(subprocess.check_output([sys.executable, str(ROOT / "tools/catalog/render.py"), "helm-values"]))
            values = Path(temporary) / "fixture.yaml"
            values.write_text(yaml.safe_dump({
                "model": {"name": "fixture-model", "upstreamHost": "model.example.invalid", "existingSecret": "model"},
                "gateway": {
                    "existingTlsSecret": "tls", "istioCaAddress": "https://istio.example.invalid:15012",
                    "actorJwksUrl": "https://actor.example.invalid/jwks.json",
                    "modelActorNamespaces": ["uk8s-other-agent"],
                    "probeIssuer": "https://probe.example.invalid", "probeJwksUrl": "https://probe.example.invalid/jwks.json",
                    "probeSubject": "fixture-subject",
                },
                "readiness": {"image": f"registry.example.invalid/python@sha256:{'a' * 64}", "existingCredentialsSecret": "probe"},
                "substrate": {"atenetEgress": {"upstreamCaSecret": "test-root"}},
            }))
            rendered = subprocess.check_output(["helm", "template", "substrate", str(stage), "-n", "ate-system",
                                                "-f", str(values), "-f", str(catalog), "--include-crds"], text=True)
        docs = [doc for doc in yaml.safe_load_all(rendered) if doc]
        objects = {(doc["kind"], doc["metadata"].get("namespace"), doc["metadata"]["name"]): doc for doc in docs}
        self.assertEqual(len(docs), len(objects))
        self.assertIn(("Agent", "kagent", "uk8s-stack-test-agent"), objects)
        self.assertIn(("ConfigMap", "uk8s-stack-proof", "uk8s-stack-challenge"), objects)
        self.assertIn(("CustomResourceDefinition", None, "agents.api.kagent.dev"), objects)
        for test in ("agent", "model", "tools"):
            self.assertEqual("test", objects[("Job", "kagent", f"uk8s-stack-test-{test}")]["metadata"]["annotations"]["helm.sh/hook"])
        self.assertIn('jwt.sub.startsWith(\\"actor/uk8s-other-agent/\\")', rendered)
        self.assertIn('jwt.sub.startsWith(\\"actor/kagent/\\")', rendered)
        self.assertIn("root: /run/upstream-ca/ca.crt", rendered)
        self.assertNotIn("rustfsadmin", rendered)
        self.assertNotIn(("Secret", "ate-system", "model"), objects)


if __name__ == "__main__":
    unittest.main()