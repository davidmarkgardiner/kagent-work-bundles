"""The live agent map (MAP-006): collection through a stub kubectl, comparison, page and the committed example.

Every test uses the stub kubectl in tests/fixtures/agent-map/live/; none reaches a cluster.
"""

import contextlib
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "agent-map"))

import live_map  # noqa: E402
import png  # noqa: E402

TOOL = ROOT / "tools" / "agent-map" / "live_map.py"
STUB = ROOT / "tests" / "fixtures" / "agent-map" / "live" / "kubectl"
DRIFT = STUB.parent / "drift"
EXAMPLE = ROOT / "examples" / "gitops"
DOCS = ROOT / "docs" / "agent-map" / "live"
CONTEXT = "<CLUSTER_CONTEXT>"
AT = "2026-11-27T00:00:00Z"
AGENTS = "agents.api.kagent.dev.json"
SERVERS = "remotemcpservers.api.kagent.dev.json"
MODELS = "modelconfigs.api.kagent.dev.json"
SUPPORT = "uk8s-support-triage/uk8s-support-triage-agent"
RELEASE = "uk8s-release-notes/uk8s-release-notes-agent"
SCRATCH = "uk8s-support-triage/uk8s-support-scratch-agent"
CHANGES = "uk8s-release-notes/uk8s-release-changes-mcp"
SENTINEL_TOOLS = "uk8s-sentinel-investigator/uk8s-kubernetes-readonly-mcp"
WARDEN = "uk8s-warden-completion/uk8s-warden-completion-agent"
ASSAY = "uk8s-assay-evaluator/uk8s-assay-evaluator-agent"
RECONCILED = STUB.parent / "warden-reconciled"  # what the cluster holds once kro has reconciled the warden instance
HEX = re.compile(r"(?<!&)#[0-9a-fA-F]{3,8}\b")


def run(*args, env=None):
    return subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args)], capture_output=True, text=True,
                          cwd=ROOT, env={**os.environ, **(env or {})}, check=False)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.stub = self.tmp / "stub"
        shutil.copytree(DRIFT, self.stub)
        self.out = self.tmp / "out"
        self.log = self.tmp / "calls.jsonl"

    def items(self, name):
        return json.loads((self.stub / name).read_text(encoding="utf-8"))["items"]

    def put(self, name, items):
        data = {"apiVersion": "v1", "kind": "List", "items": items, "metadata": {"resourceVersion": ""}}
        (self.stub / name).write_text(json.dumps(data), encoding="utf-8")

    def collect(self, *extra, expect=None):
        result = run("--context", CONTEXT, "--gitops", EXAMPLE, "--out", self.out, "--kubectl", STUB,
                     "--collected-at", AT, *extra, env={"LIVE_MAP_STUB_DIR": str(self.stub),
                                                        "LIVE_MAP_STUB_LOG": str(self.log)})
        if expect is not None:
            self.assertEqual(result.returncode, expect, result.stderr)
        return result

    def written(self):
        return json.loads((self.out / "live-map.json").read_text(encoding="utf-8"))

    def row(self, key, part="agents"):
        return next(row for row in self.written()["comparison"][part] if row["key"] == key)

    def make_everything_match(self):
        agents = self.items(AGENTS)
        support = next(a for a in agents if a["metadata"]["name"] == "uk8s-support-triage-agent")
        support["spec"]["template"]["inline"]["tools"][0]["mcp"]["tools"] = ["get_ticket", "add_ticket_note"]
        release = {"apiVersion": "api.kagent.dev/v1alpha3", "kind": "Agent",
                   "metadata": {"name": "uk8s-release-notes-agent", "namespace": "uk8s-release-notes"},
                   "spec": {"template": {"ref": {"name": "uk8s-release-notes-template"}}}}
        self.put(AGENTS, [support, release] + [a for a in agents if "labels" in a["metadata"]])  # kro's agents stay
        servers = self.items(SERVERS)
        servers[0]["status"]["discoveredTools"].append({"name": "list_merged_changes", "description": "Lists."})
        sentinel = next(s for s in servers if s["metadata"]["namespace"] == "uk8s-sentinel-investigator")
        sentinel["status"]["discoveredTools"] = [t for t in sentinel["status"]["discoveredTools"]
                                                 if t["name"] != "k8s_delete_resource"]
        self.put(SERVERS, servers)
        for path in RECONCILED.iterdir():
            self.put(path.name, self.items(path.name) + json.loads(path.read_text(encoding="utf-8"))["items"])


class CommittedExampleTest(Case):
    def test_committed_live_map_is_the_stub_output(self):
        result = run("--context", CONTEXT, "--gitops", "examples/gitops", "--out", self.out, "--kubectl", STUB,
                     "--collected-at", AT)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "live-map: 13 match, 4 missing, 1 extra, 3 drifted\n")
        for name in ("live-map.json", "live.html"):
            self.assertEqual((self.out / name).read_bytes(), (DOCS / name).read_bytes(), name)

    def test_screenshots_belong_to_the_committed_page(self):
        record = json.loads((DOCS / "screenshots.json").read_text(encoding="utf-8"))
        self.assertEqual(record["page_sha256"], hashlib.sha256((DOCS / "live.html").read_bytes()).hexdigest())
        for image in record["images"].values():
            width, height, _ = png.read_png(DOCS / image)
            self.assertEqual((width, height), (1280, 900))

    def test_each_kind_of_difference_is_shown(self):
        data = json.loads((DOCS / "live-map.json").read_text(encoding="utf-8"))
        rows = {row["key"]: row for row in data["comparison"]["agents"] + data["comparison"]["toolServers"]}
        self.assertEqual(rows[RELEASE]["status"], "missing")
        self.assertEqual(rows[SCRATCH]["status"], "extra")
        self.assertEqual(rows[SUPPORT]["status"], "drifted")
        self.assertEqual(rows[SUPPORT]["differences"],
                         ["grant on uk8s-support-triage/uk8s-support-tickets-mcp, tool: close_ticket live, not declared"])
        self.assertEqual(rows[CHANGES]["differences"], ["tool: list_merged_changes declared, not discovered live"])
        self.assertEqual(rows[SENTINEL_TOOLS]["differences"], ["tool: k8s_delete_resource discovered live, not declared"])
        self.assertEqual((rows[WARDEN]["status"], rows[ASSAY]["status"]), ("missing", "match"))
        self.assertEqual(data["comparison"]["summary"], {"match": 13, "missing": 4, "extra": 1, "drifted": 3})
        kro = {f'{a["namespace"]}/{a["name"]}': a["kroInstance"] for a in data["agents"]}
        self.assertEqual((kro[ASSAY], kro[SUPPORT]), ("SecureAgent uk8s-assay-evaluator", None))
        self.assertFalse(data["liveModeTested"])
        self.assertFalse(data["resources"]["sandboxAgents"]["served"])
        page = (DOCS / "live.html").read_text(encoding="utf-8")
        for status in ("MISSING", "EXTRA", "DRIFTED", "MATCH"):
            self.assertIn(f">{status}</span>", page)
        self.assertIn(live_map.UNTESTED, page)


class CompareTest(Case):
    def test_everything_matching_exits_0(self):
        self.make_everything_match()
        result = self.collect(expect=0)
        self.assertEqual(result.stdout, "live-map: 20 match, 0 missing, 0 extra, 0 drifted\n")
        self.assertTrue(all(not row["differences"] for row in self.written()["comparison"]["agents"]))

    def test_jwt_audience_drift(self):
        self.make_everything_match()
        models = self.items(MODELS)
        models[1]["spec"]["actorJwt"]["audiences"] = ["<OTHER_AUDIENCE>"]
        self.put(MODELS, models)
        servers = self.items(SERVERS)
        servers[0]["spec"]["actorJwt"]["audiences"] = []
        self.put(SERVERS, servers)
        self.collect(expect=1)
        self.assertEqual(self.row(SUPPORT)["differences"], [
            "model route uk8s-support-triage/uk8s-support-triage-model JWT audience: <MODEL_ROUTE_AUDIENCE> "
            "declared, not live",
            "model route uk8s-support-triage/uk8s-support-triage-model JWT audience: <OTHER_AUDIENCE> live, not "
            "declared"])
        self.assertEqual(self.row(RELEASE)["differences"], [
            "grant on uk8s-release-notes/uk8s-release-changes-mcp, JWT audience: <TOOL_ROUTE_AUDIENCE> declared, "
            "not live"])

    def test_model_route_grant_and_missing_server_drift(self):
        self.make_everything_match()
        agents = self.items(AGENTS)
        inline = agents[0]["spec"]["template"]["inline"]
        inline["modelConfig"] = {"name": "uk8s-other-model"}
        inline["tools"].append({"mcp": {"server": {"name": "uk8s-other-mcp"}, "tools": ["read"]}})
        self.put(AGENTS, agents)
        self.put(SERVERS, self.items(SERVERS)[1:])  # the release changes server is gone
        self.collect(expect=1)
        self.assertEqual(self.row(SUPPORT)["differences"], [
            "model route: declared uk8s-support-triage/uk8s-support-triage-model, live "
            "uk8s-support-triage/uk8s-other-model",
            "tool server grant: uk8s-support-triage/uk8s-other-mcp live, not declared"])
        self.assertEqual(self.row(RELEASE)["differences"],
                         ["grant on uk8s-release-notes/uk8s-release-changes-mcp: RemoteMCPServer not found live"])
        self.assertEqual(self.row(CHANGES, "toolServers")["status"], "missing")

    def test_routes_and_policies_with_their_audiences(self):
        self.collect(expect=1)
        data = self.written()
        self.assertEqual([f'{r["namespace"]}/{r["name"]}' for r in data["routes"]], [
            "<GATEWAY_NAMESPACE>/uk8s-model-route", "<GATEWAY_NAMESPACE>/uk8s-support-tickets-route",
            "uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route",
            "uk8s-assay-evaluator/uk8s-kubernetes-readonly-mcp-route",
            "uk8s-guard-findings/uk8s-guard-findings-agent-route",
            "uk8s-lookout-review/uk8s-gitlab-review-mcp-route", "uk8s-lookout-review/uk8s-lookout-review-agent-route",
            "uk8s-overseer-health/uk8s-kubernetes-readonly-mcp-route",
            "uk8s-overseer-health/uk8s-overseer-health-agent-route",
            "uk8s-platform-hello/uk8s-platform-hello-agent-route",
            "uk8s-sentinel-investigator/uk8s-kubernetes-readonly-mcp-route",
            "uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent-route"])
        self.assertEqual(data["routes"][1]["backends"], ["Service uk8s-support-triage/uk8s-support-tickets"])
        policy = data["policies"][0]
        self.assertEqual((policy["kind"], policy["targets"], policy["audiences"]),
                         ("AgentgatewayPolicy", ["HTTPRoute uk8s-support-tickets-route"], ["<TOOL_ROUTE_AUDIENCE>"]))
        self.assertFalse(data["resources"]["requestAuthentications"]["served"])


class CollectorTest(Case):
    def test_only_get_with_the_given_context(self):
        self.collect(expect=1)
        calls = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([call[3] for call in calls], [resource for resource, _ in live_map.RESOURCES.values()])
        for call in calls:
            self.assertEqual(call[:3], ["--context", CONTEXT, "get"])
            self.assertEqual(call[4:8], ["--all-namespaces", "--output", "json", "--request-timeout"])

    def test_a_served_sandbox_agent_is_read_with_the_agent_shape(self):
        agent = dict(self.items(AGENTS)[1], kind="SandboxAgent")
        agent["metadata"] = {"name": "uk8s-support-sandbox-agent", "namespace": "uk8s-support-triage"}
        self.put("sandboxagents.api.kagent.dev.json", [agent])
        self.collect(expect=1)
        live = next(a for a in self.written()["agents"] if a["kind"] == "SandboxAgent")
        self.assertEqual(live["grants"][0]["tools"], ["get_ticket"])

    def test_required_resource_not_served_or_bad_output_exits_2_and_writes_nothing(self):
        (self.stub / AGENTS).unlink()
        result = self.collect(expect=2)
        self.assertEqual(result.stderr, "live-map: error: the cluster does not serve agents.api.kagent.dev\n")
        (self.stub / AGENTS).write_text("not json", encoding="utf-8")
        result = self.collect(expect=2)
        self.assertEqual(result.stderr, "live-map: error: kubectl get agents.api.kagent.dev returned no item list\n")
        self.assertFalse(self.out.exists())

    def test_usage_errors_exit_2(self):
        for args in ([], ["--gitops", EXAMPLE, "--out", self.out], ["--context", "", "--gitops", EXAMPLE, "--out",
                                                                     self.out, "--kubectl", STUB],
                     ["--context", CONTEXT, "--gitops", self.tmp / "none", "--out", self.out, "--kubectl", STUB],
                     ["--context", CONTEXT, "--gitops", EXAMPLE, "--out", self.out, "--kubectl", self.tmp / "none"],
                     ["--context", CONTEXT, "--gitops", EXAMPLE, "--out", self.out, "--refresh", "-1"]):
            result = run(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertTrue(result.stderr.startswith("live-map: "), result.stderr)
        self.assertFalse(self.out.exists())

    def test_every_repeats_the_collection(self):
        argv = ["--context", CONTEXT, "--gitops", str(EXAMPLE), "--out", str(self.out), "--kubectl", str(STUB),
                "--every", "0.01"]
        os.environ.update(LIVE_MAP_STUB_DIR=str(self.stub), LIVE_MAP_STUB_LOG=str(self.log))
        self.addCleanup(os.environ.pop, "LIVE_MAP_STUB_DIR")
        self.addCleanup(os.environ.pop, "LIVE_MAP_STUB_LOG")
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with contextlib.redirect_stdout(out):
            self.assertEqual(live_map.main(argv, cycles=2), 1)
        out.seek(0)
        self.assertEqual(out.read().count("live-map: "), 2)
        self.assertEqual(len(self.log.read_text(encoding="utf-8").splitlines()), 2 * len(live_map.RESOURCES))


class PageTest(Case):
    def test_static_escaped_and_self_refreshing(self):
        agents = self.items(AGENTS)
        agents[1]["metadata"]["name"] = '<script>alert(1)</script>'
        agents[1]["status"]["conditions"][0]["status"] = '"><img src=x>'
        self.put(AGENTS, agents)
        self.collect(expect=1)
        page = (self.out / "live.html").read_text(encoding="utf-8")
        self.assertNotIn("<script", page)
        self.assertNotIn("<img", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("default-src 'none'; style-src 'unsafe-inline'", page)
        self.assertIn('<meta http-equiv="refresh" content="60">', page)
        self.collect("--refresh", "0", expect=1)
        self.assertNotIn('http-equiv="refresh"', (self.out / "live.html").read_text(encoding="utf-8"))

    def test_extra_style_uses_only_palette_tokens(self):
        self.assertEqual(HEX.findall(live_map.LIVE_STYLE), [])
        self.assertNotIn("rgb", live_map.LIVE_STYLE)


if __name__ == "__main__":
    unittest.main()
