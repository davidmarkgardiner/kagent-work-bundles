#!/usr/bin/env python3
"""Agent connection graph: one self-contained HTML page and graph.json (rule MAP-008).

Usage: graph.py GITOPS_DIR --out OUT_DIR [--live LIVE_MAP_JSON] [--traffic TRAFFIC_JSON]
Python 3.11 or later, standard library only. Offline: it reads the committed GitOps files, and optionally the
live-map.json that live_map.py wrote and a traffic file. Exit codes: 0 written, 1 a dangling reference (MAP-001 to
MAP-003 or MAP-008; nothing is written), 2 usage error, unreadable input or unwritable output. See README.md here.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
for path in (os.path.dirname(HERE), HERE):
    if path not in sys.path:
        sys.path.insert(0, path)

import agent_map  # noqa: E402
import check_bundle  # noqa: E402
from check_manifests import load_file  # noqa: E402
from check_naming import get  # noqa: E402
from check_manifests import value  # noqa: E402

SCHEMA = "agent-graph/v1"
USAGE = "graph.py GITOPS_DIR --out OUT_DIR [--live LIVE_MAP_JSON] [--traffic TRAFFIC_JSON]"
LAYERS = ("Callers, issuer", "agentgateway", "Routes, JWT", "Agents by team", "Skills", "MCP tool servers",
          "Tools", "Model routes", "External models")
COLUMN, NODE_W, NODE_H, TOOL_H, GAP, TOP = 136, 122, 54, 32, 14, 64
ROUTE = ("gateway.networking.k8s.io", "HTTPRoute")
POLICY = ("agentgateway.dev", "AgentgatewayPolicy")
PEER = ("security.istio.io", "PeerAuthentication")
BACKEND = ("agentgateway.dev", "AgentgatewayBackend")


class Failed(Exception):
    pass


def _rule(rule_id, outcome):
    return {"id": rule_id, "outcome": outcome}


# ----------------------------------------------------------------------- declared


def _documents(gitops_dir):
    """(group, kind, namespace, name, root, source) of every GitOps document, and of what each owner request renders to.

    A rendered document cites the owner request's file and line. A request that does not render is skipped here; the
    map reports it (KRO-007).
    """
    root = os.path.realpath(gitops_dir)
    manifests, _ = agent_map._files(root)
    rgds = None
    for relative, full in manifests:
        real = agent_map._regular_inside(full, root)
        if real is None:
            raise agent_map.Unreadable(relative, OSError("not a regular file inside the directory"))
        for found in load_file(real, relative):
            source = {"path": relative, "line": found.root.entries["apiVersion"][0]}
            yield found.group, found.kind, found.namespace, found.name, found.root, source
            if found.group != agent_map.kro.GROUP:
                continue
            rgds = agent_map._rgds() if rgds is None else rgds
            rgd = agent_map.kro.rgd_for(rgds, agent_map.kro.plain(found.root))
            try:
                nodes = agent_map.rendered_nodes(found, rgd) if rgd is not None else []
            except (agent_map.kro.Rejected, *agent_map.kro.ERRORS):
                continue
            for node in nodes:
                item = agent_map._identity(node)
                if item:
                    yield *item, node, {"path": relative, "line": found.root.line}


def _extras(gitops_dir):
    """HTTPRoutes, AgentgatewayPolicies and STRICT namespaces from the GitOps files and owner requests, with sources."""
    routes, policies, strict, tool_backends = {}, [], {}, set()
    for group, kind, namespace, name, root, source in _documents(gitops_dir):
        spec = get(root, "spec")
        if (group, kind) == BACKEND and any(agent_map._present(get(spec, key)) for key in ("mcp", "ai")):
            tool_backends.add((namespace, name))
        elif (group, kind) == ROUTE:
            routes[(namespace, name)] = {
                "parents": [f'{value(get(p, "namespace")) or namespace}/{value(get(p, "name"))}'
                            for p in agent_map._entries(get(spec, "parentRefs"))],
                "backends": [(value(get(b, "kind")), value(get(b, "namespace")) or namespace, value(get(b, "name")))
                             for r in agent_map._entries(get(spec, "rules"))
                             for b in agent_map._entries(get(r, "backendRefs"))],
                "source": source}
        elif (group, kind) == POLICY:
            jwt = get(spec, "traffic", "jwtAuthentication")
            providers = agent_map._entries(get(jwt, "providers"))
            policies.append({
                "name": name, "namespace": namespace, "source": source,
                "targets": [(value(get(t, "kind")), value(get(t, "name")), get(t, "name"))
                            for t in agent_map._entries(get(spec, "targetRefs"))],
                "mode": value(get(jwt, "mode")) if agent_map._present(jwt) else "",
                "issuers": sorted({value(get(p, "issuer")) for p in providers} - {""}),
                "audiences": sorted({value(a) for p in providers
                                     for a in agent_map._entries(get(p, "audiences"))} - {""})})
        elif (group, kind) == PEER and value(get(spec, "mtls", "mode")) == "STRICT":
            strict[namespace] = source
    for route in routes.values():
        # A route whose every backend is an MCP or AI AgentgatewayBackend in the files fronts a tool server or a model.
        backends = route.pop("backends")
        route["toAgent"] = not backends or any(b[0] != BACKEND[1] or b[1:] not in tool_backends for b in backends)
    return routes, policies, strict


class Graph:
    def __init__(self):
        self.nodes, self.edges = {}, {}

    def node(self, node_id, layer, kind, label, sub="", **extra):
        if node_id not in self.nodes:
            self.nodes[node_id] = {"id": node_id, "layer": layer, "kind": kind, "label": label, "sub": sub,
                                   "namespace": "", "team": "", "source": None, "rules": [], "details": [],
                                   "status": "declared, work-unverified", "inDeclared": True, "inLive": False,
                                   "drift": None, "traffic": None, "liveStatus": None, "liveRules": [],
                                   "liveDetails": [], **extra}
        return self.nodes[node_id]

    def edge(self, start, end, kind, label, **extra):
        edge_id = f"{start}->{end}"
        if edge_id not in self.edges:
            self.edges[edge_id] = {"id": edge_id, "from": start, "to": end, "kind": kind, "label": label,
                                   "tls": "", "rules": [], "source": None, "status": "declared, work-unverified",
                                   "inDeclared": True, "inLive": False, "drift": None, "flow": False,
                                   "liveStatus": None, **extra}
        return self.edges[edge_id]


def declared_graph(map_dict, routes, policies, strict):
    """The graph of the committed files, plus MAP-008 findings for policies that target a missing route."""
    graph, findings = Graph(), []
    caller = graph.node("caller", 0, "caller", "Callers", "people and services")
    covered = {}  # route key -> policy
    for policy in policies:
        for kind, name, node in policy["targets"]:
            if kind == "HTTPRoute" and (policy["namespace"], name) not in routes:
                findings.append(f'{policy["source"]["path"]}:{node.line if node is not None else 1}: MAP-008: '
                                f'AgentgatewayPolicy {policy["namespace"]}/{policy["name"]}: HTTPRoute '
                                f'{policy["namespace"]}/{name} not found')
            elif kind == "HTTPRoute":
                covered[(policy["namespace"], name)] = policy
    for (namespace, name), route in sorted(routes.items()):
        route_id = f"route:{namespace}/{name}"
        policy = covered.get((namespace, name))
        node = graph.node(route_id, 2, "route", name, f"JWT {policy['mode']}" if policy and policy["mode"]
                          else "no JWT policy", namespace=namespace, team=namespace, source=route["source"])
        strict_jwt = bool(policy and policy["mode"] == "Strict")
        node["rules"].append(_rule("SEC-008", "satisfies" if strict_jwt else "breaks"))
        if policy:
            node["details"] += [["JWT policy", f'{policy["namespace"]}/{policy["name"]}'],
                                ["JWT mode", policy["mode"] or "none"],
                                ["JWT audiences", ", ".join(policy["audiences"]) or "any"]]
        for parent in route["parents"]:
            gateway = graph.node(f"gateway:{parent}", 1, "gateway", parent.split("/")[-1], "agentgateway")
            graph.edge(caller["id"], gateway["id"], "unverified", "callers reach the gateway; not checked offline")
            graph.edge(gateway["id"], route_id, "granted", "the route is attached to this gateway",
                       source=route["source"])
        for issuer in (policy or {}).get("issuers", []):
            issuer_node = graph.node(f"issuer:{issuer}", 0, "issuer", "JWT issuer", issuer)
            graph.edge(issuer_node["id"], route_id, "unverified", "tokens validated against this issuer's JWKS; "
                       "the JWKS is not fetched offline", source=policy["source"])
    route_of = {}
    for (namespace, _), _route in sorted(routes.items()):
        route_of.setdefault(namespace, [])
    for key, route in routes.items():
        if route["toAgent"]:
            route_of[key[0]].append(f"route:{key[0]}/{key[1]}")
    for agent in map_dict["agents"]:
        namespace, key = agent["namespace"], f'{agent["namespace"]}/{agent["name"]}'
        agent_id = f"agent:{key}"
        mesh = namespace in strict
        node = graph.node(agent_id, 3, "agent", agent["name"], agent["description"], namespace=namespace,
                          team=namespace, source=agent["source"])
        node["rules"] += [_rule("MAP-001", "satisfies"), _rule("MSH-001", "satisfies" if mesh else "breaks")]
        if agent["instance"]:
            node["details"].append(["KRO instance", f'{agent["instance"]["kind"]} {agent["instance"]["name"]}'])
        if agent["model"]:
            node["details"].append(["Model JWT audiences", ", ".join(agent["model"]["audiences"]) or "none"])
        lock = "mesh mTLS (STRICT PeerAuthentication)" if mesh else ""
        fronted = False
        for route_id in route_of.get(namespace, []):
            strict_jwt = graph.nodes[route_id]["sub"] == "JWT Strict"
            fronted |= strict_jwt
            graph.edge(route_id, agent_id, "granted" if strict_jwt else "unverified",
                       "Strict JWT required on this route" if strict_jwt else "no Strict JWT policy on this route",
                       rules=[_rule("SEC-008", "satisfies" if strict_jwt else "breaks")])
        node["rules"].append(_rule("SEC-008", "satisfies" if fronted else "breaks"))
        for skill in agent["skills"]:
            skill_id = f'skill:{skill["path"]}'
            graph.node(skill_id, 4, "skill", skill["name"], skill["description"],
                       source={"path": skill["path"], "line": 1})
            graph.edge(agent_id, skill_id, "granted", "skill referenced by the agent", source=skill["ref"],
                       rules=[_rule("MAP-002", "satisfies")])
        for grant in agent["grants"]:
            server_id = f'server:{grant["namespace"]}/{grant["server"]}'
            server = graph.node(server_id, 5, "server", grant["server"], "RemoteMCPServer",
                                namespace=grant["namespace"], team=grant["namespace"], source=grant["serverSource"])
            if not server["rules"]:
                server["rules"].append(_rule("MAP-003", "satisfies"))
                server["details"].append(["JWT audiences", ", ".join(grant["audiences"]) or "none"])
            graph.edge(agent_id, server_id, "granted", "tool server granted", tls=lock, source=grant["ref"],
                       rules=[_rule("SEC-002", "satisfies")])
            for tool in grant["declaredTools"]:
                tool_id = f"tool:{grant['namespace']}/{grant['server']}/{tool}"
                graph.node(tool_id, 6, "tool", tool, grant["server"], namespace=grant["namespace"],
                           team=grant["namespace"], source=grant["serverSource"])
                graph.edge(server_id, tool_id, "declares", "declared by the server's agent-map/tools annotation",
                           source=grant["serverSource"], rules=[_rule("MAP-003", "satisfies")])
                if tool in grant["tools"]:
                    graph.edge(agent_id, tool_id, "granted", "tool granted by name", tls=lock, source=grant["ref"],
                               rules=[_rule("SEC-002", "satisfies")])
                else:
                    graph.edge(agent_id, tool_id, "denied", "declared by the server, not granted to this agent",
                               source=grant["ref"], rules=[_rule("SEC-003", "satisfies")])
        model = agent["model"]
        if model:
            model_id = f'model:{model["namespace"]}/{model["name"]}'
            graph.node(model_id, 7, "model", model["name"], "ModelConfig", namespace=model["namespace"],
                       team=model["namespace"], source=model["source"])
            external = f'external:{model["provider"]}/{model["model"]}'
            graph.node(external, 8, "external", model["provider"], model["model"])
            graph.edge(agent_id, model_id, "granted", "model route", tls=lock, source=model["ref"],
                       rules=[_rule("MAP-001", "satisfies")])
            graph.edge(model_id, external, "unverified", "provider egress through the gateway; not checked offline")
    return graph, findings, sorted(strict)


# ----------------------------------------------------------------------- live overlay


def _tag(item, drift, status):
    item["drift"], item["liveStatus"] = drift, f"{status}, {drift}"


def _live_only(item):
    item["inDeclared"], item["inLive"], item["status"] = False, True, "not in the GitOps files"
    return item


def overlay(graph, live, traffic):
    """Marks drift from live-map.json on the graph and adds live-only nodes and edges."""
    status = "live, untested collector" if not live.get("liveModeTested") else "live"
    rows = {row["key"]: row for part in ("agents", "toolServers") for row in live["comparison"][part]}
    for node in graph.nodes.values():
        node["inLive"] = node["kind"] not in ("agent", "server", "tool")
    for edge in graph.edges.values():
        edge["inLive"] = graph.nodes[edge["from"]]["kind"] not in ("agent", "server")
    servers = {f'{s["namespace"]}/{s["name"]}': s for s in live["toolServers"]}
    for key, server in servers.items():
        server_id = f"server:{key}"
        node = graph.node(server_id, 5, "server", server["name"], "RemoteMCPServer", namespace=server["namespace"],
                          team=server["namespace"])
        if not node["source"]:
            _live_only(node)
        node["inLive"] = True
        row = rows.get(key)
        if row and row["status"] != "match":
            _tag(node, {"drifted": "changed", "extra": "extra"}.get(row["status"], row["status"]), status)
            node["liveDetails"].append(["Differences", "; ".join(row["differences"])])
        declared_tools = {n["label"] for n in graph.nodes.values() if n["kind"] == "tool" and
                          n["id"].startswith(f"tool:{key}/")}
        for tool in sorted(declared_tools | set(server["discoveredTools"])):
            tool_node = graph.node(f"tool:{key}/{tool}", 6, "tool", tool, server["name"],
                                   namespace=server["namespace"], team=server["namespace"])
            if not tool_node["source"]:
                _live_only(tool_node)
            tool_node["inLive"] = True
            if tool not in server["discoveredTools"]:
                _tag(tool_node, "missing", status)
            elif tool not in declared_tools:
                _tag(tool_node, "extra", status)
            edge = graph.edge(server_id, tool_node["id"], "declares", "discovered live")
            if not edge["source"]:
                _live_only(edge)
            edge["inLive"] = True
        if server.get("kroInstance"):
            _lineage(graph, server["kroInstance"], server_id)
    for row in live["comparison"]["agents"]:
        if row["status"] == "missing":
            _tag(graph.nodes[f'agent:{row["key"]}'], "missing", status)
    for agent in live["agents"]:
        key = f'{agent["namespace"]}/{agent["name"]}'
        agent_id = f"agent:{key}"
        node = graph.node(agent_id, 3, "agent", agent["name"], f'{agent["kind"]}, Ready {agent["ready"]}',
                          namespace=agent["namespace"], team=agent["namespace"])
        if not node["source"]:
            _live_only(node)
        node["inLive"] = True
        node["liveDetails"].append(["Kind, Ready", f'{agent["kind"]}, {agent["ready"]}'])
        row = rows[key]
        if row["status"] != "match":
            _tag(node, {"drifted": "changed"}.get(row["status"], row["status"]), status)
            node["liveDetails"].append(["Differences", "; ".join(row["differences"])])
            node["liveRules"].append(_rule("MAP-006", "breaks"))
        for edge in graph.edges.values():
            if edge["to"] == agent_id:
                edge["inLive"] = True
        live_tools = set()
        for grant in agent["grants"]:
            server_id = f'server:{grant["namespace"]}/{grant["server"]}'
            if server_id not in graph.nodes:
                continue  # a grant on a server that is not live is a listed difference, not a node
            _live_edge(graph, agent_id, server_id, "granted", "tool server granted live", status)
            for tool in grant["tools"]:
                tool_id = f'tool:{grant["namespace"]}/{grant["server"]}/{tool}'
                live_tools.add(tool_id)
                if tool_id in graph.nodes:
                    _live_edge(graph, agent_id, tool_id, "granted", "tool granted live", status)
            for edge in graph.edges.values():
                if (edge["from"] == agent_id and edge["kind"] == "denied" and
                        edge["to"].startswith(f'tool:{grant["namespace"]}/{grant["server"]}/') and
                        edge["to"] not in live_tools):
                    edge["inLive"] = True
        for edge in graph.edges.values():
            if edge["from"] == agent_id and edge["kind"] == "granted" and edge["to"].startswith("tool:") \
                    and edge["inDeclared"] and edge["to"] not in live_tools:
                _tag(edge, "missing", status)
                edge["inLive"] = True
        if agent["model"]:
            model_id = f'model:{agent["model"]["namespace"]}/{agent["model"]["name"]}'
            if model_id in graph.nodes:
                _live_edge(graph, agent_id, model_id, "granted", "model route live", status)
        for skill_edge in [e for e in graph.edges.values() if e["from"] == agent_id and e["to"].startswith("skill:")]:
            skill_edge["inLive"] = True
        if agent.get("kroInstance"):
            _lineage(graph, agent["kroInstance"], agent_id)
    for item in list(graph.nodes.values()) + list(graph.edges.values()):
        if item["inLive"] and not item["liveStatus"]:
            item["liveStatus"] = f"{status}, matches the files" if item["inDeclared"] else status
    if traffic:
        _traffic(graph, traffic)


def _live_edge(graph, source, target, kind, label, status):
    edge_id = f"{source}->{target}"
    if edge_id in graph.edges:
        edge = graph.edges[edge_id]
        if edge["kind"] == "denied":  # granted live although the files do not grant it
            edge.update(kind="granted", label="granted live, not in the files")
            _tag(edge, "extra", status)
    else:
        edge = _live_only(graph.edge(source, target, kind, label))
        _tag(edge, "extra", status)
    edge["inLive"] = True


def _lineage(graph, instance, target):
    node = _live_only(graph.node(f"kro:{instance}", 2, "kro", instance.split(" ")[-1].split("/")[-1],
                                 f'KRO {instance.split(" ")[0]}'))
    if not node["details"]:
        node["details"].append(["KRO instance", instance])
    _live_only(graph.edge(node["id"], target, "lineage", "generated by this KRO instance (kro.run/instance-* labels)"))


def _traffic(graph, traffic):
    for scope, prefix in (("agents", "agent:"), ("routes", "route:")):
        for key, counts in sorted(traffic.get(scope, {}).items()):
            node = graph.nodes.get(prefix + key)
            if node is None:
                continue
            node["traffic"] = {k: int(counts.get(k, 0)) for k in ("requests", "denied401", "denied403")}
            if node["traffic"]["requests"]:
                for edge in graph.edges.values():
                    if edge["kind"] == "granted" and node["id"] in (edge["from"], edge["to"]):
                        edge["flow"] = True


# ----------------------------------------------------------------------- layout


def layout(graph):
    """Columns by layer; agents grouped by team; tools beside their server. Returns (width, height, groups)."""
    columns = {layer: [] for layer in range(len(LAYERS))}
    for node in graph.nodes.values():
        columns[node["layer"]].append(node)
    order = lambda n: (n["team"], n["label"], n["id"])  # noqa: E731
    groups, height = [], TOP
    for layer, nodes in columns.items():
        y = TOP
        if layer == 6:
            continue
        team = None
        for node in sorted(nodes, key=order):
            if layer == 3 and node["team"] != team:
                team = node["team"]
                groups.append({"label": f"team {team}", "x": 12 + layer * COLUMN, "y": y + 12})
                y += 22
            node["x"], node["y"], node["h"] = 12 + layer * COLUMN, y, NODE_H
            y += NODE_H + GAP
            if layer == 5:  # its tools in the next column, starting level with it
                tool_y = node["y"]
                for tool in sorted((t for t in columns[6] if t["id"].startswith(f'tool:{node["id"][7:]}/')),
                                   key=order):
                    tool["x"], tool["y"], tool["h"] = 12 + 6 * COLUMN, tool_y, TOOL_H
                    tool_y += TOOL_H + 8
                y = max(y, tool_y + GAP)
        height = max(height, y)
    return 12 + len(LAYERS) * COLUMN, height + 20, groups


# ----------------------------------------------------------------------- page

STYLE = """
.bar { margin: 0 auto; padding: 12px 16px; display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: end; }
.bar label, .bar fieldset { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--text); font-weight: 600; }
.bar fieldset { flex-direction: row; border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; margin: 0; }
.bar legend { padding: 0 4px; }
.bar fieldset label { flex-direction: row; align-items: center; font-weight: 400; margin-right: 10px; }
select, input, button { font: inherit; font-size: 14px; color: var(--text); background: var(--surface); border: 1px solid var(--muted); border-radius: 4px; padding: 4px 8px; }
select:focus, input:focus, button:focus, [tabindex]:focus { outline: 3px solid var(--accent); outline-offset: 2px; }
.layout { margin: 0 auto; padding: 0 16px 24px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
@media (min-width: 1720px) { .layout { grid-template-columns: minmax(0, 1fr) 320px; } }
.canvas { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; overflow: auto; }
aside { background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--accent); border-radius: 8px; padding: 14px 16px; align-self: start; }
aside h2 { font-size: 18px; margin: 0 0 6px; }
.flags { margin: 6px 0 0; }
.flag { display: inline-block; margin: 2px 6px 2px 0; padding: 1px 8px; border-radius: 10px; font-size: 12px; font-weight: 700; border: 1px solid var(--text); color: var(--text); background: var(--surface); }
.flag.alert { background: var(--accent-dark); border-color: var(--accent-dark); color: var(--on-accent); }
svg text { fill: var(--text); font: 12px var(--font); }
svg .layer { font-weight: 700; fill: var(--muted); }
svg .group { font-weight: 700; fill: var(--text); }
.node .box { fill: var(--panel); stroke: var(--text); stroke-width: 1.2; }
.node.kind-agent .box { stroke-width: 2.2; }
.node.kind-tool .box { rx: 14; }
.node.kind-route .box, .node.kind-gateway .box { fill: var(--surface); stroke: var(--accent-dark); }
.node .sub { fill: var(--muted); font-size: 11px; }
.node, .edge { cursor: pointer; }
.node.selected .box, .node:focus .box { stroke: var(--accent); stroke-width: 3; }
.edge .hit { stroke: transparent; stroke-width: 12; fill: none; }
.edge .line { fill: none; stroke: var(--text); stroke-width: 1.5; }
.edge.kind-denied .line { stroke: var(--accent); stroke-dasharray: 7 4; }
.edge.kind-unverified .line { stroke: var(--muted); stroke-dasharray: 3 4; }
.edge.kind-declares .line { stroke: var(--muted); stroke-width: 1; }
.edge.kind-lineage .line { stroke: var(--muted); stroke-dasharray: 1 3; stroke-width: 2; }
.edge.selected .line, .edge:focus .line { stroke-width: 3.5; }
.mesh { fill: none; stroke: var(--accent); stroke-width: 1.5; stroke-dasharray: 10 4 2 4; }
.lock { fill: var(--surface); stroke: var(--text); stroke-width: 1.2; }
.tag { font-size: 10px; font-weight: 700; fill: var(--on-accent); }
.tag-bg { fill: var(--accent-dark); }
.drift-mark { display: none; }
body[data-view="live"] .drift-mark { display: inline; }
body[data-view="live"] .node.drift-missing .box { stroke-dasharray: 5 3; fill: var(--backdrop); }
body[data-view="live"] .node.drift-extra .box { stroke-width: 3; }
body[data-view="live"] .node.drift-changed .box { stroke: var(--accent); stroke-width: 3; }
body[data-view="live"] .edge.drift-missing .line { stroke-dasharray: 2 6; stroke-width: 2.5; }
body[data-view="live"] .edge.drift-extra .line { stroke-width: 3; }
.traffic-mark { display: none; }
body[data-view="live"] .traffic-mark { display: inline; }
.edge .pulse { display: none; fill: none; stroke: var(--accent); stroke-width: 5; stroke-linecap: round; stroke-dasharray: 0.1 18; }
body[data-view="live"] .edge .pulse { display: inline; animation: flow 1.2s linear infinite; }
@keyframes flow { to { stroke-dashoffset: -18.1; } }
@media (prefers-reduced-motion: reduce) { body[data-view="live"] .edge .pulse { animation: none; } }
.hidden { display: none; }
.dim { opacity: 0.18; }
.legend { display: flex; flex-wrap: wrap; gap: 8px 20px; padding: 10px 14px; border-top: 1px solid var(--border); font-size: 13px; }
.legend svg { vertical-align: middle; }
.mode { font-weight: 700; color: var(--text); }
@media (max-width: 900px) { .layout { padding: 0 12px 16px; } .bar { padding: 12px; } }
"""

SCRIPT = """(function () {
  var data = JSON.parse(document.getElementById('graph-data').textContent);
  var items = {};
  data.nodes.forEach(function (n) { items[n.id] = n; });
  data.edges.forEach(function (e) { items[e.id] = e; });
  var panel = document.getElementById('panel');
  var controls = ['team', 'namespace', 'rule', 'search'].map(function (id) { return document.getElementById(id); });
  function add(parent, tag, text, cls) {
    var el = document.createElement(tag);
    if (text !== undefined) { el.textContent = text; }
    if (cls) { el.className = cls; }
    parent.appendChild(el);
    return el;
  }
  function rulesOf(it, live) { return it.rules.concat(live && it.liveRules ? it.liveRules : []); }
  function show(id) {
    var it = items[id];
    if (!it) { return; }
    document.querySelectorAll('.selected').forEach(function (el) { el.classList.remove('selected'); });
    document.querySelectorAll('[data-id]').forEach(function (el) { if (el.getAttribute('data-id') === id) { el.classList.add('selected'); } });
    panel.textContent = '';
    add(panel, 'h2', it.label && it.from === undefined ? it.label : (items[it.from].label + ' to ' + items[it.to].label));
    add(panel, 'p', it.from === undefined ? it.kind + (it.sub ? ': ' + it.sub : '') : it.kind + ': ' + it.label);
    var live = document.body.getAttribute('data-view') === 'live';
    var flags = add(panel, 'p', undefined, 'flags');
    add(flags, 'span', live && it.liveStatus ? it.liveStatus : it.status, 'flag');
    if (it.drift && live) { add(flags, 'span', it.drift.toUpperCase(), 'flag alert'); }
    if (it.tls) { add(flags, 'span', 'lock: ' + it.tls, 'flag'); }
    var dl = add(panel, 'dl');
    function row(term, detail) { add(dl, 'dt', term); add(dl, 'dd', detail); }
    row('Source', it.source ? it.source.path + ':' + it.source.line : 'not in the GitOps files');
    if (it.namespace) { row('Namespace', it.namespace); }
    var rules = rulesOf(it, live);
    row('Rules', rules.length ? rules.map(function (r) { return r.id + ' ' + r.outcome; }).join(', ') : 'none');
    (it.details || []).concat(live && it.liveDetails ? it.liveDetails : []).forEach(function (d) { row(d[0], d[1]); });
    if (it.traffic && live) { row('Traffic (' + data.traffic.mode + ')', it.traffic.requests + ' requests, ' + it.traffic.denied401 + ' 401, ' + it.traffic.denied403 + ' 403'); }
  }
  function apply() {
    var view = document.querySelector('input[name="view"]:checked').value;
    document.body.setAttribute('data-view', view);
    var team = controls[0].value, ns = controls[1].value, rule = controls[2].value, q = controls[3].value.trim().toLowerCase();
    var state = {};
    data.nodes.forEach(function (n) {
      var visible = view === 'live' ? n.inLive || n.drift === 'missing' : n.inDeclared;
      var match = (!team || n.team === team) && (!ns || n.namespace === ns) &&
        (!rule || rulesOf(n, view === 'live').some(function (r) { return r.id === rule; })) &&
        (!q || (n.label + ' ' + n.sub + ' ' + n.id).toLowerCase().indexOf(q) >= 0);
      state[n.id] = { visible: visible, match: match };
    });
    document.querySelectorAll('.node').forEach(function (el) {
      var s = state[el.getAttribute('data-id')];
      el.classList.toggle('hidden', !s.visible);
      el.classList.toggle('dim', s.visible && !s.match);
    });
    data.edges.forEach(function (e) {
      var el = document.getElementById('e-' + data.edges.indexOf(e));
      var visible = (view === 'live' ? e.inLive || e.drift === 'missing' : e.inDeclared) && state[e.from].visible && state[e.to].visible;
      var ruled = !rule || e.rules.some(function (r) { return r.id === rule; });
      el.classList.toggle('hidden', !visible);
      el.classList.toggle('dim', visible && (!state[e.from].match || !state[e.to].match) && !(rule && ruled));
    });
  }
  function pick(event) {
    var target = event.target.closest('[data-id]');
    if (target) { show(target.getAttribute('data-id')); }
  }
  var svg = document.getElementById('graph');
  svg.addEventListener('click', pick);
  svg.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); pick(event); }
  });
  controls.forEach(function (el) { el.addEventListener('input', apply); });
  document.querySelectorAll('input[name="view"]').forEach(function (el) { el.addEventListener('change', apply); });
  var link = new URLSearchParams(location.hash.slice(1));
  var wanted = document.querySelector('input[name="view"][value="' + link.get('view') + '"]');
  if (wanted && !wanted.disabled) { wanted.checked = true; }
  if (link.get('q')) { controls[3].value = link.get('q'); }
  apply();
  if (link.get('select')) { show(link.get('select')); }
})();
"""

_esc = agent_map._text


def _json_for_html(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c")
            .replace(">", "\\u003e"))


def _path(edge, nodes):
    a, b = nodes[edge["from"]], nodes[edge["to"]]
    x1, y1 = a["x"] + NODE_W, a["y"] + a["h"] / 2
    x2, y2 = b["x"], b["y"] + b["h"] / 2
    if x2 <= x1:  # same column: loop out to the right
        return f"M{x1:.0f},{y1:.0f} C{x1 + 40:.0f},{y1:.0f} {x2 + NODE_W + 40:.0f},{y2:.0f} {x2 + NODE_W:.0f},{y2:.0f}"
    mid = (x1 + x2) / 2
    return f"M{x1:.0f},{y1:.0f} C{mid:.0f},{y1:.0f} {mid:.0f},{y2:.0f} {x2:.0f},{y2:.0f}"


def _lock(x, y):
    return (f'<g class="lock-mark" aria-hidden="true"><rect class="lock" x="{x - 5:.0f}" y="{y - 2:.0f}" width="10" '
            f'height="8" rx="1"/><path class="lock" d="M{x - 3:.0f},{y - 2:.0f} v-3 a3,3 0 0 1 6,0 v3"/></g>')


def _svg(graph, width, height, groups, strict):
    nodes = graph.nodes
    out = [f'<svg id="graph" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="group" '
           f'aria-label="Agent connection graph">']
    for i, title in enumerate(LAYERS):
        out.append(f'<text class="layer" x="{12 + i * COLUMN}" y="24">{_esc(title)}</text>')
    mesh = [n for n in nodes.values() if n["namespace"] in strict and n["layer"] in (3, 4, 5, 6)]
    if mesh:
        x1 = 4 + 3 * COLUMN
        y1 = min(n["y"] for n in mesh) - 30
        y2 = max(n["y"] + n["h"] for n in mesh) + 10
        out.append(f'<rect class="mesh" x="{x1}" y="{y1:.0f}" width="{4 * COLUMN - 6}" height="{y2 - y1:.0f}" rx="10"/>')
        out.append(f'<text class="group" x="{x1 + 8}" y="{y1 + 14:.0f}">Istio mesh, STRICT mTLS: '
                   f'{_esc(", ".join(strict))}</text>')
    for group in groups:
        out.append(f'<text class="group" x="{group["x"]}" y="{group["y"]}">{_esc(group["label"])}</text>')
    for index, edge in enumerate(graph.edges.values()):
        classes = f'edge kind-{edge["kind"]}' + (f' drift-{edge["drift"]}' if edge["drift"] else "") + \
            (" flow" if edge["flow"] else "")
        label = f'{nodes[edge["from"]]["label"]} to {nodes[edge["to"]]["label"]}: {edge["kind"]}, {edge["label"]}'
        d = _path(edge, nodes)
        a, b = nodes[edge["from"]], nodes[edge["to"]]
        mx, my = (a["x"] + NODE_W + b["x"]) / 2, (a["y"] + a["h"] / 2 + b["y"] + b["h"] / 2) / 2
        extra = _lock(mx, my) if edge["tls"] else ""
        pulse = f'<path class="pulse" d="{d}"/>' if edge["flow"] else ""
        if edge["drift"]:
            sign = {"missing": "− missing", "extra": "+ extra", "changed": "changed"}[edge["drift"]]
            extra += f'<text class="drift-mark" x="{mx + 8:.0f}" y="{my - 4:.0f}">{sign}</text>'
        out.append(f'<g id="e-{index}" class="{classes}" data-id="{_esc(edge["id"])}" tabindex="0" role="button" '
                   f'aria-label="{_esc(label)}"><title>{_esc(label)}</title><path class="hit" d="{d}"/>'
                   f'<path class="line" d="{d}"/>{pulse}{extra}</g>')
    for node in nodes.values():
        classes = f'node kind-{node["kind"]}' + (f' drift-{node["drift"]}' if node["drift"] else "")
        label = f'{node["kind"]} {node["label"]}' + (f', {node["drift"]}' if node["drift"] else "")
        x, y, h = node["x"], node["y"], node["h"]
        parts = [f'<g class="{classes}" data-id="{_esc(node["id"])}" tabindex="0" role="button" '
                 f'aria-label="{_esc(label)}"><title>{_esc(label)}</title>',
                 f'<rect class="box" x="{x}" y="{y}" width="{NODE_W}" height="{h}" rx="6"/>',
                 f'<text x="{x + 8}" y="{y + 18}">{_esc(_short(node["label"]))}</text>']
        if h == NODE_H:
            sub = node["sub"]
            parts.append(f'<text class="sub" x="{x + 8}" y="{y + 36}">{_esc(_short(sub))}</text>')
        if node["traffic"]:
            t = node["traffic"]
            parts.append(f'<text class="sub traffic-mark" x="{x + 8}" y="{y + h - 4}">{t["requests"]} req '
                         f'· {t["denied401"]}×401 · {t["denied403"]}×403</text>')
        if node["drift"]:
            word = node["drift"].upper()
            parts.append(f'<g class="drift-mark"><rect class="tag-bg" x="{x + NODE_W - 64}" y="{y - 8}" width="62" '
                         f'height="15" rx="7"/><text class="tag" x="{x + NODE_W - 58}" y="{y + 3}">{word}</text></g>')
        parts.append("</g>")
        out.append("".join(parts))
    out.append("</svg>")
    return "\n".join(out)


def _short(text, limit=17):
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


LEGEND = [
    ("granted or allowed", "line", ""), ("not granted or denied", "line", "7 4"),
    ("unverified", "line", "3 4"), ("lineage (KRO)", "line", "1 3"),
]


def _legend():
    styles = {"": "stroke:var(--text)", "7 4": "stroke:var(--accent)", "3 4": "stroke:var(--muted)",
              "1 3": "stroke:var(--muted)"}
    items = [f'<span><svg width="40" height="10" aria-hidden="true"><line x1="0" y1="5" x2="40" y2="5" '
             f'style="{styles[dash]};stroke-width:2" stroke-dasharray="{dash or "none"}"/></svg> {text}</span>'
             for text, _, dash in LEGEND]
    items.append('<span><svg width="14" height="14" aria-hidden="true">' + _lock(7, 8) + '</svg> mTLS or TLS on</span>')
    items.append('<span><svg width="40" height="10" aria-hidden="true"><line x1="0" y1="5" x2="40" y2="5" '
                 'style="stroke:var(--accent);stroke-width:5;stroke-linecap:round" stroke-dasharray="0.1 9"/></svg> '
                 'traffic in the window (live view; sample or live as the header says)</span>')
    items.append("<span>Live view: MISSING, EXTRA or CHANGED tag, dashed outline = missing</span>")
    return '<div class="legend">' + "".join(items) + "</div>"


def render_page(data, svg):
    teams = sorted({n["team"] for n in data["nodes"] if n["team"]})
    namespaces = sorted({n["namespace"] for n in data["nodes"] if n["namespace"]})
    rules = sorted({r["id"] for item in data["nodes"] + data["edges"] for r in item["rules"] + item.get("liveRules", [])})

    def options(name, values):
        return "".join([f'<option value="">all {name}</option>'] +
                       [f'<option value="{_esc(v)}">{_esc(v)}</option>' for v in values])

    digest = base64.b64encode(hashlib.sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii")
    live = data["live"]
    view = "live" if live else "declared"
    live_note = (f'Live: {_esc(live["status"])}, collected {_esc(live["collectedAt"])}' if live
                 else "Live: no live-map.json given")
    traffic = data["traffic"]
    traffic_note = (f'Traffic: {_esc(traffic["mode"].upper())} ({_esc(traffic["window"])})' if traffic
                    else "Traffic: none")
    disabled = "" if live else " disabled"
    return "\n".join([
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
        f'script-src \'sha256-{digest}\'">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">', "<title>Agent connection graph</title>",
        f"<style>\n{agent_map.STYLE}{STYLE}</style>", "</head>", f'<body data-view="{view}">', "<header>",
        '<div class="masthead">', "<h1>Agent connection graph</h1>",
        f'<p>{sum(n["kind"] == "agent" for n in data["nodes"])} agents &middot; '
        f'{sum(n["kind"] == "tool" for n in data["nodes"])} tools &middot; {len(data["edges"])} connections</p>',
        f'<p class="muted">Declared: committed GitOps files &middot; <span class="mode">{live_note}</span> &middot; '
        f'<span class="mode">{traffic_note}</span></p>',
        "</div>", "</header>",
        '<form class="bar" aria-label="Graph controls">',
        f'<fieldset><legend>View</legend><label><input type="radio" name="view" value="declared"'
        f'{"" if live else " checked"}> Declared</label><label><input type="radio" name="view" value="live"'
        f'{" checked" if live else ""}{disabled}> Live</label></fieldset>',
        f'<label for="team">Team<select id="team">{options("teams", teams)}</select></label>',
        f'<label for="namespace">Namespace<select id="namespace">{options("namespaces", namespaces)}</select></label>',
        f'<label for="rule">Rule<select id="rule">{options("rules", rules)}</select></label>',
        '<label for="search">Search<input id="search" type="search" placeholder="name"></label>',
        "</form>",
        '<div class="layout">',
        f'<div class="canvas">{svg}{_legend()}</div>',
        '<aside id="panel" aria-live="polite"><h2>Details</h2><p>Select a node or a connection, with the mouse or '
        'with Tab and Enter, to see its source file and line, its rules and its status.</p></aside>',
        "</div>",
        f'<script type="application/json" id="graph-data">{_json_for_html(data)}</script>',
        f"<script>{SCRIPT}</script>", "</body>", "</html>", ""])


# ---------------------------------------------------------------------------- build and CLI


def build(gitops_dir, live=None, traffic=None, terms=None):
    """(graph data, findings). Findings are dangling references; the data is complete only without them."""
    map_dict, map_findings = agent_map.build_map(gitops_dir, terms)
    findings = [f"{f.path}:{f.line}: {f.message}" for f in map_findings]
    routes, policies, strict = _extras(gitops_dir)
    graph, graph_findings, strict_namespaces = declared_graph(map_dict, routes, policies, strict)
    findings += graph_findings
    if findings:
        return None, findings
    if live:
        overlay(graph, live, traffic)
    width, height, groups = layout(graph)
    data = {"schema": SCHEMA, "layers": list(LAYERS), "strictNamespaces": strict_namespaces,
            "live": {"status": "live, untested collector" if not live.get("liveModeTested") else "live",
                     "collectedAt": live["collectedAt"]} if live else None,
            "traffic": {"mode": traffic["mode"], "window": traffic["window"]} if traffic and live else None,
            "nodes": list(graph.nodes.values()), "edges": list(graph.edges.values())}
    return (data, _svg(graph, width, height, groups, strict_namespaces)), []


def _load_json(path, what):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        raise Failed(f"cannot read the {what} file") from None


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise check_bundle.UsageError(f"bad arguments; usage: {USAGE}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        parser = _Parser(prog="graph.py", usage=USAGE, allow_abbrev=False, description=__doc__.splitlines()[0])
        parser.add_argument("gitops_dir", metavar="GITOPS_DIR")
        parser.add_argument("--out", required=True, metavar="OUT_DIR")
        parser.add_argument("--live", metavar="LIVE_MAP_JSON")
        parser.add_argument("--traffic", metavar="TRAFFIC_JSON")
        args = parser.parse_args(argv)
        live = _load_json(args.live, "live map") if args.live else None
        traffic = _load_json(args.traffic, "traffic") if args.traffic else None
        if traffic is not None and traffic.get("mode") not in ("sample", "live"):
            raise Failed("the traffic file must say mode sample or live")
        built, findings = build(args.gitops_dir, live, traffic, check_bundle.load_denylist(None) or [])
        for finding in findings:
            print(f"graph: {finding}", file=sys.stderr)
        if findings:
            return 1
        data, svg = built
        try:
            os.makedirs(args.out, exist_ok=True)
            agent_map._write(args.out, [("graph.json", agent_map.render_json(data)),
                                        ("graph.html", render_page(data, svg))])
        except (OSError, ValueError) as error:
            raise Failed(f"cannot write the output ({type(error).__name__})") from None
        return 0
    except (check_bundle.UsageError, Failed) as error:
        message = f"error: {error}"
    except agent_map.NotADirectory:
        message = "error: GITOPS_DIR is not a directory"
    except (agent_map.Unreadable, agent_map.UnsupportedYaml):
        message = "error: the GitOps files cannot be read; run tools/agent-map/agent_map.py for details"
    except KeyError:
        message = "error: the live map or traffic file has the wrong shape"
    print(f"graph: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
