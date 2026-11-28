"""Offline checks for the names-only catalog admission and kro graph."""

import importlib.util
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


catalog = module("stack_catalog", "tools/catalog/render.py")
probe = module("stack_probe", "tools/catalog/self_test.py")


class CatalogTest(unittest.TestCase):
    def setUp(self):
        base = ROOT / "rgd/uk8s-secure-agent.yaml"
        self.settings = {
            key: "fixture-placeholder"
            for key in re.findall(catalog.PLACEHOLDER, base.read_text(encoding="utf-8"))
        }
        self.settings.update({
            "EMAIL_DOMAIN": "example.test",
            "ENV": "proof",
            "GATEWAY_DNS_SUFFIX": "example.test",
            "JWT_ISSUER": "https://app.example.test",
            "MODEL_NAME": "test-model",
            "MODEL_GATEWAY_URL": "https://model.example.test/v1",
            "MODEL_ROUTE_AUDIENCE": "model",
            "SKILLS_OCI_REPOSITORY": "registry.example.test/skills",
            "SELF_TEST_API_CIDRS": "192.0.2.1/32",
            "SELF_TEST_AGENT_ORIGIN": "https://uk8s-proof.example.test",
            "SELF_TEST_IMAGE": "registry.example.test/python@sha256:" + "a" * 64,
            "SELF_TEST_JWT_ISSUER": "https://token.example.test",
            "SELF_TEST_JWKS_URL": "https://token.example.test/jwks",
        })
        self.entries = catalog.catalogue(ROOT / "catalog", self.settings)
        self.matrix = catalog.parse(ROOT / "examples/grant-matrix.json")
        self.owner = catalog.parse(ROOT / "catalog/examples/overseer-health.json")

    def test_generated_objects_and_graph_share_revision(self):
        objects = catalog.resources(self.entries, self.matrix, self.settings)
        graph = catalog.agent_graph(self.entries, self.settings)
        revision = graph["metadata"]["annotations"]["uk8s.dev/catalog-revision"]
        index = next(item for item in objects if item["metadata"]["name"] == catalog.INDEX)
        identity = next(item for item in objects if item["metadata"]["name"] == "uk8s-secure-agent-identity")
        self.assertEqual(index["data"]["revision"], revision)
        self.assertIn("k8s_get_resources", index["data"]["entry.tools.kubernetes-readonly.tools"].split(","))
        self.assertNotIn("spec.audience", str(identity))
        self.assertEqual(len([o for o in objects if "uk8s.dev/catalog-kind" in o["metadata"].get("labels", {})]),
                         sum(map(len, self.entries.values())))

    def test_owner_cannot_resolve_unknown_or_ungranted_selection(self):
        for tool, message in [("not_a_tool", "unknown catalog tool"),
                              ("k8s_get_cluster_configuration", "not in the matrix")]:
            with self.subTest(tool=tool):
                self.owner["spec"]["tools"][0]["tools"] = ["k8s_get_resources", tool]
                with self.assertRaisesRegex(ValueError, message):
                    catalog.render_request(self.owner, self.entries, self.matrix, self.settings)

    def test_kro_resolves_selections_from_same_catalog_and_disables_routes(self):
        owner = catalog.render_request(self.owner, self.entries, self.matrix, self.settings)
        graph = catalog.agent_graph(self.entries, self.settings)
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                owner["spec"]["enabled"] = enabled
                resources = catalog.render(graph, owner)
                by_kind = {obj["kind"]: obj for obj in resources}
                self.assertEqual(by_kind["WorkerPool"]["spec"]["replicas"], int(enabled))
                self.assertEqual(by_kind["ModelConfig"]["spec"]["model"], "test-model")
                self.assertEqual(by_kind["RemoteMCPServer"]["metadata"]["name"], "uk8s-k8s-reader-mcp")
                for resource in resources:
                    if resource["kind"] == "AgentgatewayPolicy" and "traffic" in resource["spec"]:
                        authorization = resource["spec"]["traffic"]["authorization"]["policy"]["matchExpressions"]
                        self.assertEqual(len(authorization), 1)
                        self.assertEqual(authorization == ["false"], not enabled)
                self.assertEqual("Job" in by_kind, enabled)
                self.assertEqual("Agent" in by_kind, enabled)
                if enabled:
                    agent = by_kind["Agent"]["spec"]["template"]["inline"]
                    self.assertEqual(agent["skills"][0]["source"]["oci"],
                                     self.entries["skills"]["uk8s-cluster-health-triage"]["source"]["oci"])
                    self.assertTrue(agent["systemPrompt"].endswith(owner["spec"]["purposeText"]))
                    self.assertEqual(by_kind["Job"]["metadata"]["namespace"], "uk8s-stack-checks")

    def test_grant_namespace_is_the_catalog_entry_namespace(self):
        """RT-01 x catalog: the tool namespace comes from the reviewed entry, not a nested CEL default."""
        graph = catalog.agent_graph(self.entries, self.settings)
        self.assertNotIn("namespace", graph["spec"]["schema"]["types"]["ToolGrant"])
        text = str(graph)
        self.assertNotIn("grant.namespace", text)
        self.assertNotIn("<TOOL_NAMESPACE>", text)
        owner = catalog.render_request(self.owner, self.entries, self.matrix, self.settings)
        expected = self.entries["tools"][owner["spec"]["tools"][0]["entry"]]["namespace"]
        resources = catalog.render(graph, owner)
        selectors = [target["selector"]["namespaces"]["matchLabels"]["kubernetes.io/metadata.name"]
                     for obj in resources if obj["kind"] == "AgentgatewayBackend" and "mcp" in obj["spec"]
                     for target in obj["spec"]["mcp"]["targets"]]
        self.assertEqual(selectors, [expected])

    def test_owner_cannot_name_a_tool_namespace(self):
        self.owner["spec"]["tools"][0]["namespace"] = "uk8s-other-tools"
        with self.assertRaisesRegex(Exception, 'unknown field "namespace"'):
            catalog.render_request(self.owner, self.entries, self.matrix, self.settings)

    def test_rejects_unpinned_or_unreviewed_entries(self):
        entry = dict(self.entries["tools"]["kubernetes-readonly"], reviewed=False)
        with self.assertRaisesRegex(ValueError, "must be reviewed"):
            catalog.validate_entry("tools", "kubernetes-readonly", entry, True)
        entry.update(reviewed=True, image="registry.example.test/mcp:latest")
        with self.assertRaisesRegex(ValueError, "image must be digest-pinned"):
            catalog.validate_entry("tools", "kubernetes-readonly", entry, True)

    def test_self_test_requires_completed_correlated_challenge_task(self):
        result = {"id": "fresh", "result": {"task": {
            "status": {"state": "TASK_STATE_COMPLETED"},
            "artifacts": [{"parts": [{"text": "The answer is nonce"}]}],
        }}}
        self.assertTrue(probe.proves_challenge(result, "fresh", "nonce"))
        self.assertFalse(probe.proves_challenge(result, "older", "nonce"))
        self.assertFalse(probe.proves_challenge(result, "fresh", "wrong"))
        result["result"]["task"]["status"]["state"] = "TASK_STATE_INPUT_REQUIRED"
        self.assertFalse(probe.proves_challenge(result, "fresh", "nonce"))


if __name__ == "__main__":
    unittest.main()
