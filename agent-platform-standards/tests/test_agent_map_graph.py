"""The agent connection graph (MAP-008): dangling references, structure, drift, page safety, and a browser render.

The render tests need Chromium on PATH or named by AGENT_MAP_CHROMIUM; without it they fail, they are never skipped.
"""

import base64
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import quote

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "agent-map"))

import graph  # noqa: E402
import png  # noqa: E402
import screenshot  # noqa: E402

TOOL = ROOT / "tools" / "agent-map" / "graph.py"
EXAMPLE = ROOT / "examples" / "gitops"
LIVE = ROOT / "docs" / "agent-map" / "live" / "live-map.json"
TRAFFIC = ROOT / "tests" / "fixtures" / "agent-map" / "live" / "traffic-sample.json"
DOCS = ROOT / "docs" / "agent-map" / "graph"
SUPPORT = "agent:uk8s-support-triage/uk8s-support-triage-agent"
SCRATCH = "agent:uk8s-support-triage/uk8s-support-scratch-agent"
TICKETS = "tool:uk8s-support-triage/uk8s-support-tickets-mcp/"
HEX = re.compile(r"(?<!&)#[0-9a-fA-F]{3,8}\b")


def run(*args):
    return subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args)], capture_output=True, text=True,
                          cwd=ROOT, check=False)


def chromium():
    found = shutil.which(os.environ.get("AGENT_MAP_CHROMIUM") or "chromium")
    if found is None:
        raise AssertionError("chromium not found (set AGENT_MAP_CHROMIUM)")
    return found


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = self.tmp / "out"

    def build(self, *extra):
        result = run(EXAMPLE, "--out", self.out, *extra)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return json.loads((self.out / "graph.json").read_text(encoding="utf-8"))


class CommittedTest(Case):
    def test_committed_graph_is_current_and_screenshots_belong_to_it(self):
        self.build("--live", LIVE, "--traffic", TRAFFIC)
        for name in ("graph.json", "graph.html"):
            self.assertEqual((self.out / name).read_bytes(), (DOCS / name).read_bytes(), name)
        record = json.loads((DOCS / "screenshots.json").read_text(encoding="utf-8"))
        self.assertEqual(record["page_sha256"], hashlib.sha256((DOCS / "graph.html").read_bytes()).hexdigest())


class DanglingTest(Case):
    def copy(self):
        gitops = self.tmp / "gitops"
        shutil.copytree(EXAMPLE, gitops)
        return gitops

    def test_policy_on_a_missing_route_fails_and_writes_nothing(self):
        gitops = self.copy()
        path = gitops / "agents" / "support-triage" / "gateway.yaml"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("      name: uk8s-support-triage-route\n  traffic",
                                     "      name: uk8s-gone-route\n  traffic"), encoding="utf-8")
        result = run(gitops, "--out", self.out)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "graph: agents/support-triage/gateway.yaml:30: MAP-008: AgentgatewayPolicy "
                         "uk8s-support-triage/uk8s-support-triage-auth: HTTPRoute uk8s-support-triage/uk8s-gone-route "
                         "not found\n")
        self.assertFalse(self.out.exists())

    def test_a_dangling_agent_reference_fails(self):
        gitops = self.copy()
        (gitops / "agents" / "support-triage" / "remotemcpserver.yaml").unlink()
        result = run(gitops, "--out", self.out)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MAP-001: Agent uk8s-support-triage/uk8s-support-triage-agent: RemoteMCPServer", result.stderr)
        self.assertFalse(self.out.exists())

    def test_bad_inputs_exit_2(self):
        bad = self.tmp / "traffic.json"
        bad.write_text('{"mode": "guess", "window": "1m"}', encoding="utf-8")
        for args in ([EXAMPLE], [EXAMPLE, "--out", self.out, "--traffic", bad],
                     [EXAMPLE, "--out", self.out, "--live", self.tmp / "none.json"],
                     [self.tmp / "none", "--out", self.out]):
            result = run(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertTrue(result.stderr.startswith("graph: "))
        self.assertFalse(self.out.exists())


class StructureTest(Case):
    def test_declared_graph(self):
        data = self.build()
        nodes = {n["id"]: n for n in data["nodes"]}
        edges = {e["id"]: e for e in data["edges"]}
        self.assertEqual(len(nodes), len(data["nodes"]))
        for edge in data["edges"]:
            self.assertIn(edge["from"], nodes)
            self.assertIn(edge["to"], nodes)
        self.assertIsNone(data["live"])
        self.assertEqual(sorted({n["layer"] for n in data["nodes"]}), list(range(len(graph.LAYERS))))
        granted = edges[f"{SUPPORT}->{TICKETS}get_ticket"]
        denied = edges[f"{SUPPORT}->{TICKETS}close_ticket"]
        self.assertEqual((granted["kind"], denied["kind"]), ("granted", "denied"))
        self.assertTrue(granted["tls"])
        self.assertFalse(denied["tls"])
        route = nodes["route:uk8s-support-triage/uk8s-support-triage-route"]
        self.assertIn({"id": "SEC-008", "outcome": "satisfies"}, route["rules"])
        self.assertIn(["JWT audiences", "<AGENT_ROUTE_AUDIENCE>"], route["details"])
        self.assertEqual(edges["issuer:<JWT_ISSUER>->route:uk8s-support-triage/uk8s-support-triage-route"]["kind"],
                         "unverified")
        self.assertEqual(data["strictNamespaces"], ["uk8s-assay-evaluator", "uk8s-guard-findings", "uk8s-lookout-review",
                                                    "uk8s-overseer-health", "uk8s-platform-hello",
                                                    "uk8s-release-notes", "uk8s-sentinel-investigator",
                                                    "uk8s-support-triage", "uk8s-warden-completion"])
        # A kro owner request's generated routes count: the agent route fronts the agent, the tool route does not.
        assay = "agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent"
        self.assertEqual(edges[f"route:uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route->{assay}"]["kind"], "granted")
        self.assertNotIn(f"route:uk8s-assay-evaluator/uk8s-kubernetes-readonly-mcp-route->{assay}", edges)
        self.assertEqual(nodes[assay]["source"], {"path": "secure-agents/assay.yaml", "line": 3})
        self.assertIn(["KRO instance", "SecureAgent uk8s-assay-evaluator"], nodes[assay]["details"])
        self.assertEqual(nodes[SUPPORT]["source"], {"path": "agents/support-triage/agent.yaml", "line": 1})
        self.assertTrue(all(n["drift"] is None and not n["inLive"] for n in data["nodes"]))

    def test_live_drift_lineage_and_traffic(self):
        data = self.build("--live", LIVE, "--traffic", TRAFFIC)
        nodes = {n["id"]: n for n in data["nodes"]}
        edges = {e["id"]: e for e in data["edges"]}
        self.assertEqual(nodes["agent:uk8s-release-notes/uk8s-release-notes-agent"]["drift"], "missing")
        self.assertEqual((nodes[SCRATCH]["drift"], nodes[SCRATCH]["inDeclared"]), ("extra", False))
        self.assertEqual(nodes[SUPPORT]["drift"], "changed")
        self.assertEqual(nodes["tool:uk8s-release-notes/uk8s-release-changes-mcp/list_merged_changes"]["drift"],
                         "missing")
        close = edges[f"{SUPPORT}->{TICKETS}close_ticket"]
        self.assertEqual((close["kind"], close["drift"]), ("granted", "extra"))
        lineage = edges["kro:SecureAgent uk8s-assay-evaluator->agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent"]
        self.assertEqual(lineage["kind"], "lineage")
        self.assertEqual(nodes[SUPPORT]["traffic"], {"requests": 120, "denied401": 3, "denied403": 1})
        self.assertTrue(edges[f"{SUPPORT}->{TICKETS}get_ticket"]["flow"])
        self.assertFalse(edges["issuer:<JWT_ISSUER>->route:uk8s-support-triage/uk8s-support-triage-route"]["flow"])
        self.assertEqual(data["traffic"]["mode"], "sample")
        self.assertEqual(data["live"]["status"], "live, untested collector")


class PageTest(Case):
    def page(self, *extra):
        self.build(*extra)
        return (self.out / "graph.html").read_text(encoding="utf-8")

    def test_self_contained_with_a_hashed_script(self):
        page = self.page("--live", LIVE)
        digest = base64.b64encode(hashlib.sha256(graph.SCRIPT.encode("utf-8")).digest()).decode("ascii")
        self.assertIn(f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'", page)
        self.assertIn(f"<script>{graph.SCRIPT}</script>", page)
        self.assertEqual(re.findall(r"<script\b", page), ['<script', '<script'])
        self.assertNotRegex(page, r"\b(src|href)=")
        # No URI scheme except, at most, the api:// JWT audience of kro owner requests, a name and never fetched.
        self.assertLessEqual(set(re.findall(r"[a-z][a-z0-9+.-]*://", page)), {"api://"})
        self.assertEqual(HEX.findall(graph.STYLE), [])

    def test_values_are_escaped(self):
        gitops = self.tmp / "gitops"
        shutil.copytree(EXAMPLE, gitops)
        path = gitops / "agents" / "support-triage" / "agent.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "Reads a support ticket and adds a triage note.", "</script><img src=x onerror=alert(1)>"), encoding="utf-8")
        result = run(gitops, "--out", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        page = (self.out / "graph.html").read_text(encoding="utf-8")
        self.assertNotIn("<img", page)
        self.assertEqual(page.count("</script>"), 2)

    def test_not_colour_alone_and_keyboard_operable(self):
        page = self.page("--live", LIVE)
        for node in re.findall(r'<g class="node[^>]*>', page):
            self.assertIn('tabindex="0" role="button" aria-label="', node)
        for edge in re.findall(r'<g id="e-\d+" class="edge[^>]*>', page):
            self.assertRegex(edge, r'tabindex="0" role="button" aria-label="[^"]*: (granted|denied|unverified|'
                                   r'declares|lineage), ')
        for kind in ("denied", "unverified", "lineage"):
            self.assertRegex(graph.STYLE, rf"\.edge\.kind-{kind} \.line \{{[^}}]*stroke-dasharray")
        for word in ("MISSING", "EXTRA", "CHANGED"):
            self.assertIn(f">{word}</text>", page)
        self.assertIn("prefers-reduced-motion", graph.STYLE)

    def test_declared_only_page_disables_the_live_view(self):
        page = self.page()
        self.assertIn('value="live" disabled', page)
        self.assertIn('<body data-view="declared">', page)


class RenderTest(Case):
    def dom(self, page, fragment):
        profile = self.tmp / f"profile-{len(list(self.tmp.iterdir()))}"
        url = page.resolve().as_uri() + "#" + fragment
        done = subprocess.run([chromium(), "--headless=new", "--no-sandbox", "--disable-gpu",
                               f"--user-data-dir={profile}", "--virtual-time-budget=3000", "--dump-dom", url],
                              capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        return done.stdout

    def test_light_and_dark_screenshots(self):
        self.build("--live", LIVE, "--traffic", TRAFFIC)
        screenshot.capture(chromium(), str(self.out / "graph.html"), str(self.out))
        light = png.read_png(self.out / "agent-map-light.png")
        dark = png.read_png(self.out / "agent-map-dark.png")
        self.assertEqual(light[:2], (1280, 900))
        self.assertNotEqual(light[2](5, 400), dark[2](5, 400))

    def test_the_script_runs_toggles_and_opens_the_panel(self):
        self.build("--live", LIVE)
        page = self.out / "graph.html"
        declared = self.dom(page, "view=declared&select=" + quote(SUPPORT))
        self.assertIn('<body data-view="declared">', declared)
        self.assertRegex(declared, rf'class="node kind-agent drift-extra hidden" data-id="{re.escape(SCRATCH)}"')
        panel = declared[declared.index('<aside id="panel"'):declared.index("</aside>")]
        self.assertIn("<dd>agents/support-triage/agent.yaml:1</dd>", panel)
        self.assertIn("declared, work-unverified", panel)
        self.assertNotIn("MAP-006", panel)
        live = self.dom(page, "select=" + quote(SUPPORT))
        self.assertRegex(live, rf'class="node kind-agent drift-extra" data-id="{re.escape(SCRATCH)}"')
        panel = live[live.index('<aside id="panel"'):live.index("</aside>")]
        self.assertIn("MAP-006 breaks", panel)
        self.assertIn(">CHANGED</span>", panel)


if __name__ == "__main__":
    unittest.main()
