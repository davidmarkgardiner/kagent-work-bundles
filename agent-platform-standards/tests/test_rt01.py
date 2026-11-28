"""RT-01 (2026-11-28): each SecureAgent tool grant names its server's namespace, so the real read-only Kubernetes MCP
server in uk8s-tools-k8s is granted through the SecureAgent RGD itself. Offline; the live proof is evidence/rt01.md."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RENDER = module("tools/kro/render.py", "render_rt01")
GM = module("tools/kro/grant_matrix.py", "grant_matrix_rt01")
REAL = "uk8s-k8s-reader-mcp"
STUB = "uk8s-kubernetes-readonly-mcp"
AGENTS = ("uk8s-sentinel-investigator", "uk8s-overseer-health", "uk8s-warden-completion")


def rgd(name):
    doc, = RENDER.load_documents(str(ROOT / "rgd" / name))
    return doc


def example(name):
    doc, = RENDER.load_documents(str(ROOT / "examples/gitops/secure-agents" / name))
    return json.loads(json.dumps(doc).replace("<EMAIL_DOMAIN>", "example.com"))


def of(docs, kind, name=None):
    return [d for d in docs if d["kind"] == kind and (name is None or d["metadata"]["name"] == name)]


class Rgd(unittest.TestCase):
    def test_both_rgds_have_an_optional_namespace_restricted_to_tool_namespaces(self):
        for name in ("uk8s-secure-agent.yaml", "uk8s-secure-agent-09.yaml"):
            grant = rgd(name)["spec"]["schema"]["types"]["ToolGrant"]
            self.assertIn("namespace", grant, name)
            self.assertNotIn("required=true", grant["namespace"], name)  # additive: kro refuses breaking changes
            self.assertNotIn("<TOOL_NAMESPACE>.svc", (ROOT / "rgd" / name).read_text(encoding="utf-8"))

    def test_real_grant_selects_its_own_namespace_and_stub_keeps_the_default(self):
        matrix = json.loads((ROOT / "examples/grant-matrix.json").read_text(encoding="utf-8"))
        for file, ns in (("sentinel.yaml", AGENTS[0]), ("overseer.yaml", AGENTS[1]), ("warden.yaml", AGENTS[2])):
            docs = RENDER.render(rgd("uk8s-secure-agent.yaml"), example(file))
            selector = {b["metadata"]["name"]: b["spec"]["mcp"]["targets"][0]["selector"]["namespaces"]["matchLabels"]
                        for b in of(docs, "AgentgatewayBackend") if "mcp" in b["spec"]}
            self.assertEqual(selector[REAL], {"kubernetes.io/metadata.name": "uk8s-tools-k8s"}, file)
            self.assertEqual(selector[STUB], {"kubernetes.io/metadata.name": "<TOOL_NAMESPACE>"}, file)
            row, = [g for g in matrix["grants"] if g["namespace"] == ns and g["server"] == REAL]
            self.assertEqual(row["server_namespace"], "uk8s-tools-k8s")
            rule, = of(docs, "AgentgatewayPolicy", REAL + "-tools")
            expr = rule["spec"]["backend"]["mcp"]["authorization"]["policy"]["matchExpressions"][0]
            self.assertTrue(expr.endswith("mcp.tool.name in " + json.dumps(example(file)["spec"]["tools"][1]["tools"],
                                                                           separators=(",", ":"))), expr)
            self.assertEqual(sorted(example(file)["spec"]["tools"][1]["tools"]), sorted(row["tools"]))
            auth, = of(docs, "AgentgatewayPolicy", REAL + "-auth")
            self.assertEqual(auth["spec"]["traffic"]["jwtAuthentication"]["providers"][0]["audiences"], [f"{ns}/{REAL}"])
            route, = of(docs, "HTTPRoute", REAL + "-route")
            self.assertEqual(route["spec"]["rules"][0]["matches"][0]["path"]["value"], f"/mcp/{ns}/{REAL}")

    def test_assay_has_no_real_grant(self):
        docs = RENDER.render(rgd("uk8s-secure-agent.yaml"), example("assay.yaml"))
        self.assertFalse(of(docs, "AgentgatewayBackend", REAL))

    def test_classic_profile_uses_the_grant_namespace_in_its_host(self):
        rgd09 = rgd("uk8s-secure-agent-09.yaml")
        doc, = RENDER.load_documents(str(ROOT / "examples/kro/classic/sentinel.yaml"))
        doc = json.loads(json.dumps(doc).replace("<EMAIL_DOMAIN>", "example.com"))
        hosts = lambda d: {b["metadata"]["name"]: b["spec"]["mcp"]["targets"][0]["static"]["host"]
                           for b in of(RENDER.render(rgd09, d), "AgentgatewayBackend")}
        server = doc["spec"]["tools"][0]["server"]
        self.assertEqual(hosts(doc)[server], f"{server}.<TOOL_NAMESPACE>.svc.cluster.local")
        doc["spec"]["tools"][0]["namespace"] = "uk8s-tools-k8s"
        self.assertEqual(hosts(doc)[server], f"{server}.uk8s-tools-k8s.svc.cluster.local")

    def test_namespace_outside_the_tool_namespaces_is_rejected(self):
        for bad in ("uk8s-sentinel-investigator", "kube-system", "kagent", "uk8s-platform-gateway", "uk8s-tools-K8S"):
            agent = example("sentinel.yaml")
            agent["spec"]["tools"][1]["namespace"] = bad
            with self.assertRaises(RENDER.Rejected, msg=bad):
                RENDER.render(rgd("uk8s-secure-agent.yaml"), agent)


class Matrix(unittest.TestCase):
    def setUp(self):
        self.matrix = json.loads((ROOT / "examples/grant-matrix.json").read_text(encoding="utf-8"))
        self.data = GM.data(self.matrix, {"EMAIL_DOMAIN": "example.com", "TOOL_NAMESPACE": "uk8s-platform-tools"})

    def test_every_row_names_its_server_namespace(self):
        for row in self.matrix["grants"]:
            self.assertTrue(row.get("server_namespace"), row["namespace"] + "/" + row["server"])
        self.assertEqual(self.data["default.namespace"], "uk8s-platform-tools")
        self.assertEqual(self.data["uk8s-sentinel-investigator.namespace." + REAL], "uk8s-tools-k8s")
        self.assertEqual(self.data["uk8s-sentinel-investigator.namespace." + STUB], "uk8s-platform-tools")

    def test_examples_admitted_wrong_or_missing_namespace_refused(self):
        for file in ("sentinel.yaml", "overseer.yaml", "warden.yaml", "assay.yaml", "hello.yaml"):
            self.assertEqual(GM.check(example(file), self.data), [], file)
        for change in ({"namespace": "uk8s-platform-tools"}, {"namespace": "uk8s-tools-gitlab"}, None):
            agent = example("sentinel.yaml")
            if change is None:
                agent["spec"]["tools"][1].pop("namespace")  # would default to the stub tool namespace
            else:
                agent["spec"]["tools"][1].update(change)
            self.assertTrue(GM.check(agent, self.data), change)

    def test_row_without_server_namespace_is_refused(self):
        bad = json.loads(json.dumps(self.matrix))
        next(g for g in bad["grants"] if g["server"] == REAL).pop("server_namespace")
        with self.assertRaises(ValueError):
            GM.data(bad)

    def test_admission_policy_checks_the_namespace(self):
        policy = (ROOT / "policies/kro/uk8s-grant-matrix.yaml").read_text(encoding="utf-8")
        self.assertIn("'.namespace.' + g.server", policy)
        self.assertIn("has(g.namespace) && g.namespace == variables.matrix[", policy)
        self.assertIn("'default.namespace' in variables.matrix", policy)

    def test_drift_accepts_the_field_and_checks_its_shape(self):
        drift = module("tools/drift/drift.py", "drift_rt01")
        drift.matrix(ROOT / "examples/grant-matrix.json")
        bad = json.loads(json.dumps(self.matrix))
        bad["grants"][0]["server_namespace"] = "Not A Name"
        import tempfile
        path = Path(tempfile.mkdtemp()) / "m.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with self.assertRaises(drift.InputError):
            drift.matrix(path)


class FunctionRunner(unittest.TestCase):
    def test_standalone_function_proof_loads_the_connectivity_runner(self):
        # Defect found 2026-11-28: tests/function/run.py imported itself as "run" and had no Matrix.
        mod = module("tests/function/run.py", "function_run_rt01")
        self.assertTrue(hasattr(mod.matrix, "Matrix"))
        self.assertTrue(hasattr(mod.matrix, "inventory"))


if __name__ == "__main__":
    unittest.main()
