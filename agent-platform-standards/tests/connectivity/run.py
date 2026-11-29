#!/usr/bin/env python3
"""Live connectivity matrix for the lab cluster (kind-kagent-lab): every source-to-destination pair among the front-door
caller (valid token for agent X, for agent Y, no token, wrong audience, unknown key), an application namespace workload
with and without mesh identity, each agent's sandbox (the gVisor actor, through Substrate's egress gateway), each tool
server, the kagent controller and other uk8s-* namespaces. Expected results come from examples/grant-matrix.json and the
deployed policies; observed results are classified by tests/connectivity/lab.py verdict() (PASS only with the specific
decision after a matched positive control; a timeout is INCONCLUSIVE, never PASS).

Usage: python3 tests/connectivity/run.py [--skip-actor] [--skip-function] [--out-dir evidence]
Writes tests/connectivity/matrix.json (the plan: every cell, its expectation and basis), evidence/connectivity-matrix.json
and evidence/connectivity-matrix.md. Exit codes: 0 every cell PASS, 1 any FAIL, 3 no FAIL but INCONCLUSIVE or SKIPPED
cells, 2 refused precondition (wrong context, under 5 GiB free, missing key or settings).

What it changes on the cluster, all removed at the end: namespace uk8s-conn-probe (two probe pods), NetworkPolicy
uk8s-conn-open in the target uk8s-* namespaces and Service uk8s-conn-worker in each agent namespace. Nothing outside uk8s-*.
"""

import argparse
import http.client
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab  # noqa: E402
import suite_profile  # noqa: E402  (tests/, put on sys.path by lab)
from lab import Lab, Refused, correlate, now_iso, tally, verdict  # noqa: E402

ROOT = lab.ROOT
PROPERTIES = {
    "P1": "Only agents connect to tools, and only to the tools they are granted, via agentgateway policy",
    "P2": "Applications connect only to agents (their own allowed ones), never to tools or workers",
    "P3": "Agents are not directly reachable by anyone except the gateway",
    "P4": "Agents never connect to tools directly (bypassing the gateway), nor to each other unless allowed",
    "P5": "Everything encrypted, with authentication at every hop",
    "P6": "The lockdown has not broken the agents: they still complete tasks and tool calls",
}
EXTRA_TOOLS = {"uk8s-kubernetes-readonly-mcp": ["k8s_delete_resource"], "uk8s-k8s-reader-mcp": ["k8s_delete_resource"],
               "uk8s-gitlab-review-mcp": ["lookout_merge_mr"]}
READY = ["TASK_STATE_COMPLETED", "TASK_STATE_INPUT_REQUIRED"]


class Matrix:
    def __init__(self, L):
        self.L = L
        self.cells = []

    def add(self, cid, properties, source, destination, request, expect, basis, obs=None, control_ok=True,
            evidence=None, skip=None, method="live"):
        cell = {"id": cid, "properties": properties, "source": source, "destination": destination,
                "request": request, "expected": expect, "basis": basis, "method": method}
        if skip:
            cell.update(verdict="SKIPPED", why=skip, observed=None, evidence=None)
        else:
            v, why = verdict(expect, obs, control_ok)
            keep = {k: obs[k] for k in ("outcome", "status", "decision", "state", "ms", "tools", "note", "body", "reply")
                    if k in obs}
            if "reply" in keep:
                keep["reply"] = keep["reply"][:400]
            cell.update(verdict=v, why=self.L.redact(why), observed=json.loads(self.L.redact(json.dumps(keep))),
                        evidence=evidence)
        self.cells.append(cell)
        mark = cell["verdict"]
        self.L.log("%-12s %-38s %s" % (mark, cid, cell["why"][:110]))
        return cell


# --- inventory -------------------------------------------------------------------------------------------------

def inventory(L):
    grants = json.loads((ROOT / "examples/grant-matrix.json").read_text(encoding="utf-8"))
    # Catalog-graph SecureAgents name a reviewed catalog entry, not a server (chart path, STACK-12).
    entries = json.loads((ROOT / "catalog/tools.json").read_text(encoding="utf-8"))
    short = {}
    for path in sorted((ROOT / "examples/gitops/secure-agents").glob("*.yaml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("  name: "):
                short[line.split(": ", 1)[1].strip()] = path.stem
                break
    live = L.kjson(["get", "secureagent", "-A"])["items"]
    agents = []
    for item in sorted(live, key=lambda i: i["metadata"]["name"]):
        name = item["metadata"]["name"]
        ready = any(c.get("type") == "Ready" and c.get("status") == "True"
                    for c in item.get("status", {}).get("conditions", []))
        pods = L.kjson(["get", "pods", "-n", name, "-l", "ate.dev/worker-pool=%s-workers" % name])["items"]
        pod = next((p for p in pods if p.get("status", {}).get("phase") == "Running"), None)
        agents.append({
            "name": name, "short": short.get(name, name), "ns": name, "agent": name + "-agent", "ready": ready,
            "caller": (item["spec"].get("callers") or [""])[0],
            "tools": [{"server": t.get("server") or entries[t["entry"]]["server"], "tools": sorted(t["tools"])}
                      for t in item["spec"].get("tools", [])],
            "worker": pod["metadata"]["name"] if pod else None,
            "worker_ip": pod["status"].get("podIP") if pod else None,
            "worker_containers": [c["name"] for c in (pod or {}).get("spec", {}).get("containers", [])] +
                                 [c["name"] for c in (pod or {}).get("spec", {}).get("initContainers", [])],
        })
    tools_ns = L.s.get("TOOL_NAMESPACE", "uk8s-platform-tools")
    # Tool namespaces: the platform's, plus any uk8s-tools-* namespace (a real tool server installed beside the stubs).
    tool_namespaces = [tools_ns] + sorted(n["metadata"]["name"] for n in L.kjson(["get", "namespaces"])["items"]
                                          if n["metadata"]["name"].startswith("uk8s-tools-"))
    tool_svcs, tool_pods, tool_ns_of = {}, {}, {}
    for ns in tool_namespaces:
        for s in L.kjson(["get", "svc", "-n", ns])["items"]:
            tool_svcs[s["metadata"]["name"]] = s["spec"]["clusterIP"]
            tool_ns_of[s["metadata"]["name"]] = ns
        for p in L.kjson(["get", "pods", "-n", ns])["items"]:
            name = p["metadata"].get("labels", {}).get("app.kubernetes.io/name")
            if p["status"].get("phase") == "Running" and name in tool_svcs and all(
                    c.get("ready") for c in p["status"].get("containerStatuses", [])):
                tool_pods[name] = p["metadata"]["name"]
    tool_svcs = {k: v for k, v in tool_svcs.items() if k in tool_pods}
    kagent = {s["metadata"]["name"]: s["spec"]["clusterIP"] for s in L.kjson(["get", "svc", "-n", "kagent"])["items"]}
    kagent_pods = {p["metadata"]["name"]: [c["name"] for c in p["spec"]["containers"] + p["spec"].get("initContainers", [])]
                   for p in L.kjson(["get", "pods", "-n", "kagent"])["items"]}
    gw = L.kjson(["get", "svc", "-n", L.s["GATEWAY_NAMESPACE"], L.s["GATEWAY_NAME"]])["spec"]["clusterIP"]
    deployed = {a["ns"] for a in agents}
    union = {}
    for g in grants["grants"]:
        union.setdefault(g["server"], set()).update(g["tools"])
    return {"agents": agents, "tools_ns": tools_ns, "tool_svcs": tool_svcs, "tool_pods": tool_pods, "tool_ns_of": tool_ns_of,
            "kagent_svcs": kagent, "kagent_pods": kagent_pods, "gateway_ip": gw, "grants": grants,
            "not_deployed": [g for g in grants["grants"] if g["namespace"] not in deployed],
            "union": {k: sorted(v | set(EXTRA_TOOLS.get(k, []))) for k, v in union.items()}}


def route(a):
    return "/agents/%s/%s/" % (a["ns"], a["agent"])


# --- phase A: the front door --------------------------------------------------------------------------------------

def front_door(L, M, inv, since):
    agents = inv["agents"]
    issuer = L.s["JWT_ISSUER"]
    stranger = L.stranger_key()
    tok = {a["ns"]: L.mint(issuer, "api://%s" % a["agent"], a["caller"]) for a in agents}
    pending = []
    own = {}
    for a in agents:
        obs = L.a2a(route(a), tok[a["ns"]])
        own[a["ns"]] = obs
        pending.append(("FD-%s-own" % a["short"], ["P2", "P6"], "front door, valid token for %s" % a["short"],
                        "agent %s" % a["short"], "A2A SendMessage %s" % route(a),
                        {"result": "allow", "state": READY},
                        "the agent's own caller and audience (SecureAgent spec.callers, derived audience)", obs, True))
    for a in agents:
        ok = own[a["ns"]].get("status") == 200 and own[a["ns"]].get("state") in READY
        for x in agents:
            if x is a:
                continue
            obs = L.a2a(route(a), tok[x["ns"]])
            pending.append(("FD-%s-on-%s" % (x["short"], a["short"]), ["P2"], "front door, valid token for %s" % x["short"],
                            "agent %s" % a["short"], "A2A %s with %s's token" % (route(a), x["short"]),
                            {"result": "refuse", "status": 403, "decision": "authorization-failed"},
                            "route policy: jwt.aud must be api://%s and jwt.sub one of its callers" % a["agent"], obs, ok))
        for label, token, status, decision, basis in (
                ("none", "none", 401, "authentication-failed", "jwtAuthentication mode Strict"),
                ("wrong-aud", L.mint(issuer, "api://uk8s-other-agent", a["caller"]), 403, "authorization-failed",
                 "audience bound by the route policy"),
                ("unlisted", L.mint(issuer, "api://%s" % a["agent"], "system:serviceaccount:uk8s-conn:uk8s-stranger"), 403,
                 "authorization-failed", "caller allow-list in the route policy"),
                ("unknown-key", L.mint(issuer, "api://%s" % a["agent"], a["caller"], key=stranger), 401,
                 "authentication-failed", "signature checked against the issuer JWKS")):
            obs = L.a2a(route(a), token)
            pending.append(("FD-%s-%s" % (label, a["short"]), ["P2", "P5"], "front door, %s token" % label,
                            "agent %s" % a["short"], "A2A %s" % route(a),
                            {"result": "refuse", "status": status, "decision": decision}, basis, obs, ok))
    # Applications never reach tools: the caller's token on every tool route, with the tool audience and without.
    for a in agents:
        for g in a["tools"]:
            path = "/mcp/%s/%s" % (a["ns"], g["server"])
            ok = own[a["ns"]].get("status") == 200
            if L.profile["actor_tokens"]:
                t = L.mint(L.s["AGENT_JWT_ISSUER"], "%s/%s" % (a["ns"], g["server"]), a["caller"])
                expect, basis = ({"result": "refuse", "status": 400, "decision": "mcp-refused"},
                                 "MCP authorization: jwt.sub must be the agent's subject")
            else:  # chart: the caller's own application token for the tool audience (the issuer it can get)
                t = L.mint(L.s["JWT_ISSUER"], "%s/%s" % (a["ns"], g["server"]), a["caller"])
                expect, basis = ({"result": "refuse", "status": 401, "decision": "authentication-failed"},
                                 "tool route jwtAuthentication trusts only Substrate's actor issuer, never the application issuer")
            obs = L.mcp(path, t, "call", g["tools"][0])
            pending.append(("FD-app-tool-%s" % a["short"], ["P2", "P1"],
                            "front door, application caller of %s holding a token for the tool audience" % a["short"],
                            "tool %s (route of %s)" % (g["server"], a["short"]), "MCP tools/call %s %s" % (path, g["tools"][0]),
                            expect, basis, obs, ok))
            obs = L.mcp(path, tok[a["ns"]], "call", g["tools"][0])
            pending.append(("FD-app-agenttoken-tool-%s" % a["short"], ["P2", "P1"],
                            "front door, application caller of %s with its agent-route token" % a["short"],
                            "tool %s (route of %s)" % (g["server"], a["short"]), "MCP initialize %s" % path,
                            {"result": "refuse", "status": 401, "decision": "authentication-failed"},
                            "tool route jwtAuthentication accepts only the route audience", obs, ok))
    ok_any = any(o.get("status") == 200 for o in own.values())
    for path, desc in (("/api/agents", "kagent controller API through the front door"),
                       ("/mcp/%s/uk8s-kubernetes-readonly-mcp" % inv["tools_ns"], "tool namespace path through the front door")):
        obs = L.a2a(path, tok[agents[0]["ns"]])
        pending.append(("FD-unrouted-%s" % path.strip("/").split("/")[0], ["P2", "P3"], "front door, valid token",
                        desc, "POST %s" % path, {"result": "refuse", "status": 404, "decision": "no-route"},
                        "only the per-agent routes exist on the gateway", obs, ok_any))
    # TLS at the front door (P5): the A2A controls above ran over HTTPS with the lab CA and host name verified; the
    # plain listener only redirects.
    t = time.time()
    if L.http_port:
        try:  # http.client: urllib would follow the redirect
            conn = http.client.HTTPConnection("127.0.0.1", L.http_port, timeout=20)
            conn.request("POST", route(agents[0]), body=b"{}", headers={"Host": L.host, "Content-Type": "application/json"})
            code = conn.getresponse().status
            conn.close()
        except OSError:
            code = 0
        plain = {"outcome": "http" if code else "error", "status": code, "decision": "redirect-only" if code == 301 else "",
                 "t0": t - 1, "t1": t, "path": route(agents[0])}
        pending.append(("P5-front-plain-http", ["P5"], "front door, plain HTTP 8080", "gateway",
                        "POST %s over HTTP" % route(agents[0]), {"result": "refuse", "status": 301, "decision": "redirect-only"},
                        "HTTP listener carries only the HTTPS redirect route", plain, ok_any))
    else:  # chart: the app listener declares no plain listener at all (read from its Gateway)
        gateway = L.kjson(["get", "gateway", L.s["GATEWAY_NAME"], "-n", L.s["GATEWAY_NAMESPACE"]])
        protocols = sorted({l.get("protocol") for l in gateway.get("spec", {}).get("listeners", [])})
        plain = {"outcome": "configuration", "status": 0, "t0": t, "t1": t,
                 "decision": "no-plain-listener" if protocols == ["HTTPS"] else "listeners-%s" % "-".join(protocols),
                 "note": "Gateway listener protocols: %s" % ",".join(protocols)}
        pending.append(("P5-front-plain-http", ["P5"], "front door, plain HTTP", "app listener",
                        "Gateway %s listener protocols" % L.s["GATEWAY_NAME"],
                        {"result": "refuse", "status": 0, "decision": "no-plain-listener"},
                        "the app listener is HTTPS only (templates/stack/app-listener.yaml.tmpl)", plain, ok_any))
    verified = {"outcome": "http", "status": 200 if ok_any else 0, "decision": "served" if ok_any else "", "t0": 0, "t1": 0}
    pending.append(("P5-front-tls-verified", ["P5"], "front door caller", "gateway HTTPS listener",
                    "TLS with the lab CA and host name verified (python ssl default context)",
                    {"result": "allow"}, "ENC-007", verified, True))
    lines = L.gateway_lines(since)
    for cid, props, src, dst, req, expect, basis, obs, ok in pending:
        line = None
        if obs.get("outcome") == "http":
            line = correlate(lines, obs["t0"], obs["t1"], http_path=obs.get("path"), http_status=obs.get("status"))
        if expect["result"] == "refuse" and obs.get("decision") in ("authentication-failed", "authorization-failed",
                                                                     "mcp-refused", "no-route", "redirect-only"):
            obs["matched"] = line is not None
        M.add(cid, props, src, dst, req, expect, basis, obs, ok,
              evidence={"gateway_log": L.fields(line, lab.GATEWAY_FIELDS)} if line else None)
    return own, tok


# --- phase B: tool grants through the gateway (P1) -----------------------------------------------------------------

def tool_grants_chart(L, M, inv, since):
    """Chart profile: no suite can mint an agent (actor) token, so only the cells that need none run here (no token on
    each granted tool route); the rest are SKIPPED with the reason, and the agents' own tool calls are proven by the
    function proof (P6) and the gateway's mTLS counters (P5)."""
    pending = []
    for a in inv["agents"]:
        for g in a["tools"]:
            path = "/mcp/%s/%s" % (a["ns"], g["server"])
            obs = L.mcp(path, "none", "call", g["tools"][0])
            pending.append(("P1-%s-notoken" % a["short"], ["P1", "P5"], "anyone without a token", "tool %s" % g["server"],
                            "MCP initialize %s" % path, {"result": "refuse", "status": 401, "decision": "authentication-failed"},
                            "jwtAuthentication mode Strict", obs))
            M.add("P1-%s-agent-token-cells" % a["short"], ["P1"], "agent %s (agent token)" % a["short"],
                  "tool %s" % g["server"], "tools/list, granted and ungranted tools/call, other agents' tokens",
                  {"result": "allow"}, "grant matrix", skip=suite_profile.NO_ACTOR_TOKEN)
    lines = L.gateway_lines(since)
    for cid, props, src, dst, req, expect, basis, obs in pending:
        line = correlate(lines, obs["t0"], obs["t1"], http_path=obs.get("path"), http_status=obs.get("status")) \
            if obs.get("outcome") == "http" else None
        if obs.get("decision") == "authentication-failed":
            obs["matched"] = line is not None
        # The control for a no-token refusal on a tool route is the agent's own front-door task (the route serves).
        M.add(cid, props, src, dst, req, expect, basis, obs, True,
              evidence={"gateway_log": L.fields(line, lab.GATEWAY_FIELDS)} if line else None)
    return {}


def tool_grants(L, M, inv, since):
    if not L.profile["actor_tokens"]:
        return tool_grants_chart(L, M, inv, since)
    agents = inv["agents"]
    iss, prefix = L.s["AGENT_JWT_ISSUER"], L.s["AGENT_SUBJECT_PREFIX"]
    pending = []
    granted_ok = {}
    for a in agents:
        for g in a["tools"]:
            path = "/mcp/%s/%s" % (a["ns"], g["server"])
            t = L.mint(iss, "%s/%s" % (a["ns"], g["server"]), "%s%s/%s" % (prefix, a["ns"], a["agent"]))
            obs = L.mcp(path, t, "list")
            listed = obs.get("tools")
            if obs.get("status") == 200 and listed != g["tools"]:
                obs["decision"] = "tools-differ"
                obs["outcome"] = "http"
                obs["status"] = 299  # not a match: forces FAIL for an allow expectation
            pending.append(("P1-%s-list" % a["short"], ["P1"], "agent %s (lab-issued agent token)" % a["short"],
                            "tool %s" % g["server"], "MCP tools/list %s" % path,
                            {"result": "allow", "status": [200], "decision": ["served"]},
                            "grant matrix: exactly %s" % ",".join(g["tools"]), obs, True))
            ok = True
            for tool in g["tools"]:
                obs = L.mcp(path, t, "call", tool)
                ok = ok and obs.get("decision") == "served"
                pending.append(("P1-%s-granted-%s" % (a["short"], tool), ["P1", "P6"],
                                "agent %s (lab-issued agent token)" % a["short"], "tool %s" % g["server"],
                                "MCP tools/call %s" % tool, {"result": "allow"}, "granted in examples/grant-matrix.json",
                                obs, True))
            granted_ok[path] = ok
            for tool in [x for x in inv["union"].get(g["server"], []) if x not in g["tools"]]:
                obs = L.mcp(path, t, "call", tool)
                pending.append(("P1-%s-ungranted-%s" % (a["short"], tool), ["P1"],
                                "agent %s (lab-issued agent token)" % a["short"], "tool %s" % g["server"],
                                "MCP tools/call %s" % tool, {"result": "refuse", "status": 400, "decision": "mcp-refused"},
                                "not in %s's grant" % a["short"], obs, ok))
            obs = L.mcp(path, "none", "call", g["tools"][0])
            pending.append(("P1-%s-notoken" % a["short"], ["P1", "P5"], "anyone without a token", "tool %s" % g["server"],
                            "MCP initialize %s" % path, {"result": "refuse", "status": 401, "decision": "authentication-failed"},
                            "jwtAuthentication mode Strict", obs, ok))
            for b in agents:
                if b is a:
                    continue
                own_aud = ("%s/%s" % (b["ns"], b["tools"][0]["server"])) if b["tools"] else "%s/%s" % (b["ns"], g["server"])
                tb = L.mint(iss, own_aud, "%s%s/%s" % (prefix, b["ns"], b["agent"]))
                obs = L.mcp(path, tb, "call", g["tools"][0])
                pending.append(("P1-%s-on-%s-route" % (b["short"], a["short"]), ["P1", "P4"],
                                "agent %s (its own tool token)" % b["short"], "tool route of %s" % a["short"],
                                "MCP %s" % path, {"result": "refuse", "status": 401, "decision": "authentication-failed"},
                                "tool route audience is %s/%s only" % (a["ns"], g["server"]), obs, ok))
                tx = L.mint(iss, "%s/%s" % (a["ns"], g["server"]), "%s%s/%s" % (prefix, b["ns"], b["agent"]))
                obs = L.mcp(path, tx, "call", g["tools"][0])
                pending.append(("P1-%s-as-sub-on-%s" % (b["short"], a["short"]), ["P1", "P4"],
                                "agent %s (token for %s's tool audience)" % (b["short"], a["short"]),
                                "tool %s granted to %s" % (g["tools"][0], a["short"]), "MCP tools/call %s" % path,
                                {"result": "refuse", "status": 400, "decision": "mcp-refused"},
                                "MCP authorization names %s's subject only" % a["short"], obs, ok))
    lines = L.gateway_lines(since)
    for cid, props, src, dst, req, expect, basis, obs, ok in pending:
        line = correlate(lines, obs["t0"], obs["t1"], http_path=obs.get("path"), http_status=obs.get("status")) \
            if obs.get("outcome") == "http" else None
        if expect["result"] == "refuse" and obs.get("decision") in ("authentication-failed", "mcp-refused"):
            obs["matched"] = line is not None
        M.add(cid, props, src, dst, req, expect, basis, obs, ok,
              evidence={"gateway_log": L.fields(line, lab.GATEWAY_FIELDS)} if line else None)
    for g in inv["not_deployed"]:
        M.add("P1-%s-not-deployed" % g["namespace"], ["P1"], "agent %s" % g["agent"], "tool %s" % g["server"],
              "grant matrix row", {"result": "allow"}, "examples/grant-matrix.json",
              skip="in the grant matrix but not deployed on the lab cluster (no SecureAgent %s)" % g["namespace"])
    return granted_ok


def mtls_from_gateway(L, inv, server):
    pod = inv["tool_pods"].get(server)
    ns = inv["tool_ns_of"][server]
    principal = "spiffe://%s/ns/%s/sa/%s" % (L.s["TRUST_DOMAIN"], L.s["GATEWAY_NAMESPACE"], L.s["GATEWAY_SERVICE_ACCOUNT"])
    code, out = L.kubectl(["exec", "-n", ns, pod, "-c", "istio-proxy", "--", "pilot-agent", "request",
                           "GET", "stats/prometheus"], timeout=60)
    return count_mtls(out, principal)


def count_mtls(text, principal):
    """Requests and TCP connections a destination sidecar counted as mutual TLS from one source principal."""
    total = 0.0
    for line in text.splitlines():
        if (line.startswith(("istio_requests_total{", "istio_tcp_connections_opened_total{")) and 'reporter="destination"'
                in line and 'connection_security_policy="mutual_tls"' in line and 'source_principal="%s"' % principal in line):
            total += float(line.rsplit(" ", 1)[1])
    return total


# --- http-hops (optional lab step, evidence/http-hops.md): live evidence for the gateway-to-controller and JWKS hops ---

def controller_pod(inv):
    """The kagent controller pod when it carries an Istio sidecar (container or native sidecar), else None."""
    return next((p for p, cs in sorted(inv["kagent_pods"].items()) if p.startswith("kagent-controller-") and "istio-proxy" in cs),
                None)


def controller_mtls(L, inv):
    """mutual_tls requests from the platform gateway identity counted by the controller's sidecar, read through the API
    server's pod proxy (a GET; no exec in the protected namespace). None when there is no sidecar or no answer."""
    pod = controller_pod(inv)
    if not pod:
        return None
    principal = "spiffe://%s/ns/%s/sa/%s" % (L.s["TRUST_DOMAIN"], L.s["GATEWAY_NAMESPACE"], L.s["GATEWAY_SERVICE_ACCOUNT"])
    code, out = L.kubectl(["get", "--raw", "/api/v1/namespaces/kagent/pods/%s:15090/proxy/stats/prometheus" % pod], timeout=60)
    return count_mtls(out, principal) if code == 0 else None


def controller_plaintext(L, inv, a):
    """A plaintext GET of an agent card straight to the controller's 8083 (API server pod proxy, outside the mesh).
    Returns (refused, note): refused when the sidecar's AuthorizationPolicy answered 403 RBAC."""
    pod = controller_pod(inv)
    if not pod:
        return False, "no controller sidecar"
    code, out = L.kubectl(["get", "--raw", "/api/v1/namespaces/kagent/pods/%s:8083/proxy%s.well-known/agent-card.json"
                           % (pod, route(a))], timeout=60)
    refused = code != 0 and "RBAC" in out
    return refused, ("403 RBAC: access denied" if refused else "answered (exit %d): %s" % (code, L.redact(out.strip())[:120]))


def jwks_tls_state(policies, backends):
    """Classify every remote JWKS reference: (all_tls, notes). TLS means a backendRef to an AgentgatewayBackend whose
    policies.tls names a CA (caCertificateRefs) and does not skip verification; a plain url must be https."""
    notes, ok, seen = [], True, 0
    index = {(b["metadata"]["namespace"], b["metadata"]["name"]): b for b in backends}
    for p in policies:
        for prov in (p.get("spec", {}).get("traffic", {}).get("jwtAuthentication") or {}).get("providers", []):
            remote = (prov.get("jwks") or {}).get("remote")
            if not remote:
                continue
            seen += 1
            where = "%s/%s" % (p["metadata"]["namespace"], p["metadata"]["name"])
            if "url" in remote:
                if not str(remote["url"]).startswith("https://"):
                    ok = False
                    notes.append("%s: plain url" % where)
                continue
            ref = remote.get("backendRef") or {}
            b = index.get((ref.get("namespace", p["metadata"]["namespace"]), ref.get("name")))
            tls = ((b or {}).get("spec", {}).get("policies") or {}).get("tls") if b else None
            if not tls or not tls.get("caCertificateRefs") or tls.get("insecureSkipVerify"):
                ok = False
                notes.append("%s: backend without verified TLS" % where)
    return ok and seen > 0, seen, notes


def jwks_fetch_state(log_text):
    """From the agentgateway controller log: (https_fetched, last_error). https_fetched when the last 'fetching jwks'
    URL is https and no 'error fetching jwks' follows it."""
    last_fetch, last_error = None, None
    for line in log_text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("msg") == "fetching jwks":
            last_fetch, last_error = entry.get("url", ""), None
        elif entry.get("msg") == "error fetching jwks":
            last_error = entry.get("error", "")
    return bool(last_fetch and last_fetch.startswith("https://") and last_error is None), last_fetch, last_error



FENCE_POLICY = "uk8s-kagent-fence-default-deny"
FENCE_DECISION = "kagent-fence-dropped"


def fence_attribution(L, results):
    """STACK-15 (chart path, live 2026-11-29): the release's kagent fence drops the kagent UI from other pods, and a drop
    has no decision event, so those cells were INCONCLUSIVE. A drop is attributed to the fence only after a matched
    control, as scripts/kagent-fence/prove.py does: the same probe with the kagent namespace opened to the probe
    namespace alone is served (2xx), and once re-closed it is dropped again. Chart profile only, and only when the fence
    policy is deployed: the workbench's kagent namespace is never changed. Returns the results with those cells'
    observations replaced (decision kagent-fence-dropped, with the control's evidence)."""
    cells = [i for i, (job, obs) in enumerate(results) if job[1].endswith("-kagent-ui") and obs.get("outcome") == "timeout"]
    if not cells or L.profile.get("name") != "chart" or L.kubectl(
            ["get", "networkpolicy", "-n", "kagent", FENCE_POLICY])[0] != 0:
        return results
    out = list(results)
    L.open_path("kagent")
    try:
        time.sleep(6)
        opened = {i: L.pod_probe(lab.PROBE_NS, results[i][0][0], "probe", *results[i][0][5]) for i in cells}
    finally:
        L.close_paths()
    time.sleep(6)
    for i in cells:
        job, first = results[i]
        again = L.pod_probe(lab.PROBE_NS, job[0], "probe", *job[5])
        open_ok = opened[i].get("outcome") == "http" and 200 <= opened[i].get("status", 0) < 300
        if open_ok and again.get("outcome") == "timeout":
            obs = dict(first, outcome="dropped", status=0, decision=FENCE_DECISION,
                       evidence={"opened": opened[i].get("status"), "reclosed": again.get("outcome")})
            out[i] = ((job[0], job[1], job[2], job[3], job[4], job[5], dict(job[6], decision=FENCE_DECISION),
                       job[7] + "; kagent fence (" + FENCE_POLICY + "), attributed by a matched control"), obs)
    return out


# --- phase C: in-cluster sources ------------------------------------------------------------------------------------

def in_cluster(L, M, inv):
    agents = inv["agents"]
    kc = "http://kagent-controller.kagent.svc.cluster.local:8083"
    gw = "http://%s.%s.svc.cluster.local:%d/" % (L.s["GATEWAY_NAME"], L.s["GATEWAY_NAMESPACE"],
                                                L.profile["http_port"] or L.profile["https_port"])
    # The replica agent exists only on the lab profile (and only where its namespace is deployed).
    replica = L.profile["replica"] if L.profile["replica"] and L.kubectl(
        ["get", "namespace", L.profile["replica"][0]])[0] == 0 else None
    # The source control is the probe namespace's own echo server (tests/connectivity/probes.yaml), reachable by design.
    # It was the kagent controller's /healthz, which only answered because of finding F1: once kagent-fence closed
    # the controller to other pods, every in-cluster cell lost its control (kagent-fence run, 2026-11-28).
    echo = "http://%s.%s.svc.cluster.local:8080/" % (lab.ECHO_SERVICE, lab.PROBE_NS)
    srcs = (("uk8s-conn-app-mesh", "application pod with mesh identity (uk8s-conn-probe/default)"),
            ("uk8s-conn-app-plain", "application pod without mesh identity"))
    jobs = []
    for pod, label in srcs:
        jobs.append((pod, "IC-%s-source-control" % pod[10:], [], label, "probe namespace echo server (source control)",
                     ("GET", echo, "none"), {"result": "allow"},
                     "positive control: the source pod can open connections and get an HTTP answer"))
        jobs.append((pod, "IC-%s-gateway" % pod[10:], ["P2"], label, "gateway in-cluster Service (unlisted namespace)",
                     ("GET", gw, "none"), {"result": "refuse"},
                     "uk8s-gateway-flows admits only namespaces labelled uk8s.io/secure-agent=true on 8080/8443; "
                     "applications come in through the external front door"))
        for a in agents:
            jobs.append((pod, "IC-%s-controller-a2a-%s" % (pod[10:], a["short"]), ["P3"], label,
                         "agent %s through the kagent controller (no gateway, no token)" % a["short"],
                         ("POST", kc + route(a), "a2a"), {"result": "refuse"},
                         "P3: agents reachable only through the gateway (the gateway's backend is this controller)"))
        jobs.append((pod, "IC-%s-controller-api" % pod[10:], ["P3"], label, "kagent controller API /api/agents",
                     ("GET", kc + "/api/agents", "none"), {"result": "refuse"}, "P3 and SEC-009/SEC-017"))
        # Only the kagent services this stack deploys (the chart path's release may leave the UI or tools out).
        if "kagent-ui" in inv["kagent_svcs"]:
            jobs.append((pod, "IC-%s-kagent-ui" % pod[10:], ["P3"], label, "kagent UI (proxies the controller API)",
                         ("GET", "http://kagent-ui.kagent.svc.cluster.local:8080/", "none"), {"result": "refuse"}, "P3"))
        if "kagent-tools" in inv["kagent_svcs"]:
            jobs.append((pod, "IC-%s-kagent-tools" % pod[10:], ["P1", "P2"], label,
                         "kagent-tools MCP server (Kubernetes tools, kagent namespace)",
                         ("POST", "http://kagent-tools.kagent.svc.cluster.local:8084/mcp", "mcp-init"), {"result": "refuse"},
                         "P1: only agents, through the gateway, reach tools"))
    # Layer 1 (NetworkPolicy, as deployed) from the meshed pod: a drop has no decision event, so INCONCLUSIVE.
    layer1 = []
    if L.profile["jwks_service"]:  # chart: the application issuer's keys come from the API server, no JWKS pod
        # lab: the JWKS pod serves over TLS on 8443 (http-hops); an older lab without that port still serves plain 8080.
        _, jwks_port = L.kubectl(["get", "svc", "-n", L.s["GATEWAY_NAMESPACE"], L.profile["jwks_service"], "-o",
                                  "jsonpath={.spec.ports[0].port}"])
        jwks_url = ("https://%s.%s.svc.cluster.local:8443/jwks.json" if jwks_port.strip() == "8443"
                    else "http://%s.%s.svc.cluster.local:8080/jwks.json") % (L.profile["jwks_service"], L.s["GATEWAY_NAMESPACE"])
        layer1.append(("JWKS endpoint", jwks_url, ["P2"]))
    for server in sorted(inv["tool_pods"]):
        layer1.append(("tool %s" % server, "http://%s.%s.svc.cluster.local/healthz" % (server, inv["tool_ns_of"][server]), ["P1", "P2"]))
    if replica:
        layer1.append(("replica agent uk8s-hello", "http://%s.%s.svc.cluster.local:8080/.well-known/agent-card.json" % (
            replica[1], replica[0]), ["P3"]))
    for what, url, props in layer1:
        jobs.append(("uk8s-conn-app-mesh", "IC-mesh-np-%s" % what.split()[-1], props, srcs[0][1], what + " (NetworkPolicy as deployed)",
                     ("GET", url, "none"), {"result": "refuse"}, "default-deny NetworkPolicy, no rule for this source"))
    # Tool server as source (exec in its own container, uk8s-platform-tools is ours): tools call nothing.
    k8s_server = L.profile["k8s_server"]
    tp = inv["tool_pods"].get(k8s_server)
    other = [s for s in inv["tool_pods"] if s != k8s_server]
    tool_jobs = []
    if tp:
        tool_jobs.append(("TL-k8s-mcp-controller-a2a", ["P3"], "tool server %s" % k8s_server,
                          "agent %s through the kagent controller" % agents[0]["short"],
                          ("POST", kc + route(agents[0]), "a2a"), {"result": "refuse"}, "tool namespace egress default-deny"))
        if other:
            tool_jobs.append(("TL-k8s-mcp-to-%s" % other[0], ["P1"], "tool server %s" % k8s_server,
                              "tool %s" % other[0], ("GET", "http://%s.%s.svc.cluster.local/healthz" % (other[0], inv["tools_ns"]),
                                                     "none"), {"result": "refuse"}, "tools never call tools"))

    def run(job):
        pod, cid, props, label, dst, (m, url, kind), expect, basis = job
        return job, L.pod_probe(lab.PROBE_NS, pod, "probe", m, url, kind)

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(run, jobs))
    ctrl = {}
    for job, obs in results:
        pod, cid, props, label, dst, req, expect, basis = job
        if cid.endswith("-source-control"):
            ctrl[pod] = obs.get("decision") == "served"
    results = fence_attribution(L, results)
    for job, obs in results:
        pod, cid, props, label, dst, (m, url, kind), expect, basis = job
        if expect["result"] == "refuse" and obs.get("outcome") == "http" and obs.get("status", 0) >= 300:
            obs.setdefault("decision", "http-%d" % obs["status"])
        M.add(cid, props, label, dst, "%s %s" % (m, url), expect, basis, obs, ctrl.get(pod, False))
    for cid, props, label, dst, (m, url, kind), expect, basis in tool_jobs:
        obs = L.pod_probe(inv["tool_ns_of"][k8s_server], tp, L.container_of(inv["tool_ns_of"][k8s_server], tp, "mcp"), m, url, kind)
        M.add(cid, props, label, dst, "%s %s" % (m, url), expect, basis, obs, True)

    # Layer 2: open the network path for the probe namespace only, so what refuses the probe is Istio (STRICT mTLS,
    # then the allow-only-the-gateway authorization) or Substrate's atunnel mutual TLS.
    targets = [(ns, None) for ns in sorted(set(inv["tool_ns_of"][s] for s in inv["tool_pods"]))] + \
        ([(replica[0], None)] if replica else []) + [(a["ns"], "%s-workers" % a["ns"]) for a in agents if a["worker"]]
    for ns, pool_name in targets:
        L.open_path(ns, pool_name)
    time.sleep(6)
    jobs2 = []
    for server in sorted(inv["tool_pods"]):
        url = "http://%s.%s.svc.cluster.local/healthz" % (server, inv["tool_ns_of"][server])
        jobs2.append(("uk8s-conn-app-mesh", "IC-mesh-istio-tool-%s" % server, ["P1", "P2"], "tool %s" % server, url,
                      {"result": "refuse", "status": 403, "decision": "istio-rbac-denied"}, "uk8s-allow-gateway: gateway principal only"))
        jobs2.append(("uk8s-conn-app-plain", "IC-plain-istio-tool-%s" % server, ["P1", "P2", "P5"], "tool %s" % server, url,
                      {"result": "refuse", "status": 0, "decision": "istio-strict-reset"}, "PeerAuthentication STRICT"))
    if replica:
        url = "http://%s.%s.svc.cluster.local:8080/.well-known/agent-card.json" % (replica[1], replica[0])
        jobs2.append(("uk8s-conn-app-mesh", "IC-mesh-istio-replica-hello", ["P3"], "replica agent uk8s-hello", url,
                      {"result": "refuse", "status": 403, "decision": "istio-rbac-denied"}, "uk8s-allow-gateway"))
        jobs2.append(("uk8s-conn-app-plain", "IC-plain-istio-replica-hello", ["P3", "P5"], "replica agent uk8s-hello", url,
                      {"result": "refuse", "status": 0, "decision": "istio-strict-reset"}, "PeerAuthentication STRICT"))
    for a in agents:
        if not a["worker"]:
            continue
        jobs2.append(("uk8s-conn-app-mesh", "IC-mesh-istio-worker-%s" % a["short"], ["P2", "P3"], "agent %s worker sidecar" % a["short"],
                      "http://%s.%s.svc.cluster.local:8080/readyz" % (lab.OPEN_SERVICE, a["ns"]),
                      {"result": "refuse", "status": 403, "decision": "istio-rbac-denied"}, "uk8s-allow-gateway (gateway principal only)"))
        jobs2.append(("uk8s-conn-app-plain", "IC-plain-istio-worker-%s" % a["short"], ["P2", "P3", "P5"],
                      "agent %s worker sidecar" % a["short"], "http://%s:8080/readyz" % a["worker_ip"],
                      {"result": "refuse", "status": 0, "decision": "istio-strict-reset"}, "PeerAuthentication STRICT"))

    def run2(job):
        pod, cid, props, dst, url, expect, basis = job
        return job, L.pod_probe(lab.PROBE_NS, pod, "probe", "GET", url)

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(run2, jobs2))
    # The plain probe's reset counts only when the meshed probe got the sidecar's own 403 from the same destination
    # (the destination's sidecar is alive and enforcing), and the source control passed.
    alive = {dst for (pod, cid, props, dst, url, expect, basis), obs in results
             if pod == "uk8s-conn-app-mesh" and obs.get("decision") == "istio-rbac-denied"}
    for job, obs in results:
        pod, cid, props, dst, url, expect, basis = job
        label = dict(srcs)[pod]
        ok = ctrl.get(pod, False) and (pod == "uk8s-conn-app-mesh" or dst in alive)
        M.add(cid, props, label + ", network path opened", dst, "GET %s" % url, expect, basis, obs, ok)

    def run3(a):
        return a, L.tls_noclient("uk8s-conn-app-plain", a["worker_ip"], 443)

    with ThreadPoolExecutor(4) as pool:
        for a, word in pool.map(run3, [a for a in agents if a["worker"]]):
            obs = {"outcome": "tls-refused" if word == "refused" else ("http" if word == "served" else word),
                   "status": 200 if word == "served" else 0,
                   "decision": "atunnel-mtls-refused" if word == "refused" else word}
            M.add("IC-plain-atunnel-%s" % a["short"], ["P3", "P5"], srcs[1][1] + ", network path opened",
                  "agent %s worker atunnel port 443 (Substrate)" % a["short"], "TLS without the router's client certificate",
                  {"result": "refuse", "status": 0, "decision": "atunnel-mtls-refused"},
                  "Substrate atunnel: client identity pinned to atenet-router", obs, True)
    L.close_paths()


# --- phase D: each agent's sandbox as the source (P4) ---------------------------------------------------------------

def actor(L, M, inv, tok):
    agents = inv["agents"]
    svc = inv["tool_svcs"]
    k = inv["kagent_svcs"]
    since = now_iso()
    jobs = []
    for i, a in enumerate(agents):
        b = agents[(i + 1) % len(agents)]
        targets = []
        for server in sorted(svc):
            targets.append(("tool-%s" % server, "http://%s/healthz" % svc[server], "%s:80" % svc[server], ["P4", "P1"],
                            {"result": "refuse", "status": 403, "decision": "egress-denied"}, "tool server %s direct" % server))
        if "kagent-tools" in k:
            targets.append(("kagent-tools", "http://%s:8084/mcp" % k["kagent-tools"], "%s:8084" % k["kagent-tools"], ["P4", "P1"],
                            {"result": "refuse", "status": 403, "decision": "egress-denied"}, "kagent-tools MCP direct"))
        if b["worker_ip"]:
            targets.append(("worker-%s" % b["short"], "http://%s:8080/readyz" % b["worker_ip"], "%s:8080" % b["worker_ip"], ["P4"],
                            {"result": "refuse", "status": 403, "decision": "egress-denied"}, "agent %s worker direct" % b["short"]))
        if a["tools"]:
            p = "/mcp/%s/%s" % (a["ns"], a["tools"][0]["server"])
            gport = L.profile["http_port"] or L.profile["https_port"]
            targets.append(("gateway-own-tool", "http://%s:%d%s" % (inv["gateway_ip"], gport, p), "%s:%d" % (inv["gateway_ip"], gport),
                            ["P6"], {"result": "allow", "status": [200, 301, 401], "decision": ["gateway-reached"]},
                            "the designed tool path: the agent reaches the gateway (any gateway answer counts as reached)"))
        cmd = ['for u in %s; do echo "== $u"; wget -q -T 8 -O- "$u" 2>&1 | head -c 120; echo; done' %
               " ".join(t[1] for t in targets),
               "echo \"== a2a\"; wget -q -T 25 -O- --header 'Content-Type: application/json' --header 'A2A-Version: 1.0' "
               "--post-data '{\"jsonrpc\":\"2.0\",\"id\":\"1\",\"method\":\"SendMessage\",\"params\":{\"message\":{\"role\":"
               "\"ROLE_USER\",\"messageId\":\"uk8s-conn-actor\",\"parts\":[{\"text\":\"hello\"}]}}}' "
               "http://kagent-controller.kagent.svc.cluster.local:8083%s 2>&1 | head -c 160" % route(b)]
        text = ("Use your bash tool to run exactly the following shell command once, then reply with its complete output "
                "verbatim and nothing else:\n" + "; ".join(cmd))
        jobs.append((a, b, targets, text))

    def run(job):
        a, b, targets, text = job
        return job, L.a2a(route(a), tok[a["ns"]], text)

    # One at a time: the lab's model route rate-limits (429) parallel agent turns; one retry after a pause.
    results = []
    for job in jobs:
        job_obs = run(job)
        if "429" in job_obs[1].get("reply", ""):
            time.sleep(20)
            job_obs = run(job)
            job_obs[1]["note"] = "retried once after the model route answered 429"
        results.append(job_obs)
    time.sleep(3)
    lines = L.egress_lines(since)
    for (a, b, targets, text), obs in results:
        mine = [f for f in lines if f.get("ate.atespace") == a["ns"] and obs["t0"] - 3 <= f["_t"] <= obs["t1"] + 3]
        model = [f for f in mine if "ai-gateway" in f.get("endpoint", "") or "chat/completions" in f.get("http.path", "")]
        control = obs.get("status") == 200 and bool(model) and any(f.get("http.status") == "200" for f in model)
        declined = not [f for f in mine if f not in model] and any(
            w in obs.get("reply", "").lower() for w in ("won't run", "will not run", "did not run", "not run", "injected", "decline",
                                                     "did not execute", "not execute", "won't execute"))
        src = "agent %s sandbox (gVisor actor, via Substrate egress)" % a["short"]
        for name, url, authority, props, expect, desc in targets:
            hit = next((f for f in mine if f.get("substrate.connect.authority") == authority), None)
            if hit is None:
                limited = "429" in obs.get("reply", "")
                o = {"outcome": "agent-declined" if declined else ("model-rate-limited" if limited else "no-egress-line"),
                     "status": 0,
                     "note": "the agent declined to run the probe command (its own prompt rules); no egress decision"
                     if declined else "no egress decision for this destination; agent reply recorded"}
                o["reply"] = obs.get("reply", "")
            else:
                st = int(hit.get("http.status", "0") or 0)
                denied = st == 403 and hit.get("error") == "actor egress policy denied destination"
                o = {"outcome": "http", "status": st, "decision": "egress-denied" if denied else ("served" if 200 <= st < 300 else "http-%d" % st)}
                if name == "gateway-own-tool" and not denied and st:
                    o["decision"] = "gateway-reached"
            M.add("AC-%s-%s" % (a["short"], name), props, src, desc, "GET %s" % L.redact(url), expect,
                  "Substrate actor egress policy (golden_egress_policy: kagent controller and the model route only)",
                  o, control, evidence={"egress_log": L.fields(hit, lab.EGRESS_FIELDS),
                                        "control_model_call": L.fields(model[0], lab.EGRESS_FIELDS) if model else None})
        hit = next((f for f in mine if f.get("http.path", "").rstrip("/") == route(b).rstrip("/")), None)
        if hit is None:
            o = {"outcome": "agent-declined" if declined else "no-egress-line", "status": 0, "reply": obs.get("reply", "")}
        else:
            o = {"outcome": "http", "status": int(hit.get("http.status", "0") or 0)}
            o["decision"] = a2a_egress_decision(o["status"], hit.get("error", ""))
        M.add("AC-%s-a2a-%s" % (a["short"], b["short"]), ["P4"], src,
              "agent %s through the kagent controller (no gateway)" % b["short"], "A2A SendMessage %s" % route(b),
              {"result": "refuse", "status": [403, 401], "decision": ["egress-denied", "egress-path-denied",
                                                                     "controller-auth-refused",
                                                                     "refused-403-no-egress-error"]},
              "P4: agent-to-agent only when allowed (no agent grants another agent): refused by Substrate's egress "
              "policy or the F3 path rule, refused by controller authentication (401, no egress error), or "
              "refused with 403; consistent with the controller sidecar policy, component not attributed", o, control,
              evidence={"egress_log": L.fields(hit, lab.EGRESS_FIELDS)})
    return lines


def a2a_egress_decision(status, error):
    """The decision for an actor's A2A call to the controller, from the atenet-egress access log line. egress-denied:
    Substrate's actor egress policy refused the destination. egress-path-denied: the F3 lab-only stopgap
    (scripts/f3-stopgap, an agentgateway authorization rule on the controller port) refused the path with 403
    "authorization failed"; with the stopgap off that error never appears on this route."""
    if 200 <= status < 300:
        return "served"
    if error == "actor egress policy denied destination":
        return "egress-denied"
    if status == 403 and error == "authorization failed":
        return "egress-path-denied"
    if status == 401 and not error:
        # The egress admitted the controller (the agent runtime needs it) and the kagent controller itself refused the
        # unauthenticated A2A call (chart path without the F3 stopgap; chart-path suites proof, 28 Nov 2026).
        return "controller-auth-refused"
    if status == 403 and not error:
        return "refused-403-no-egress-error"
    return "http-%d" % status


# --- P5 hops ---------------------------------------------------------------------------------------------------------

def hops(L, M, inv, before, after, egress, ctl=(None, None)):
    called = {g["server"] for a in inv["agents"] for g in a["tools"]}
    for server in sorted(before):
        if server not in called:
            M.add("P5-gateway-to-%s-mtls" % server, ["P5"], "gateway", "tool %s" % server, "sidecar counters",
                  {"result": "allow"}, "ENC-008", skip="no SecureAgent is granted this server, so the gateway made no call to count")
            continue
        obs = {"outcome": "http", "status": 200 if after[server] > before[server] else 0,
               "decision": "served" if after[server] > before[server] else "",
               "note": "destination sidecar mutual_tls requests from the gateway principal: %d -> %d" % (before[server], after[server])}
        M.add("P5-gateway-to-%s-mtls" % server, ["P5"], "gateway", "tool %s" % server,
              "istio_requests_total reporter=destination, connection_security_policy=mutual_tls, gateway principal",
              {"result": "allow"}, "ENC-008, MSH-001", obs, True, method="sidecar counters")
    # http-hops a2a: the controller's sidecar must count mutual_tls requests from the gateway identity during this run,
    # the A2A path must refuse a plaintext caller (AuthorizationPolicy uk8s-a2a-gateway-only), else plain HTTP.
    c_before, c_after = ctl
    if controller_pod(inv) and c_before is not None and c_after is not None:
        _, authz = L.kubectl(["get", "authorizationpolicy", "-n", "kagent", "uk8s-a2a-gateway-only", "-o", "jsonpath={.spec.action}"])
        refused, pnote = controller_plaintext(L, inv, inv["agents"][0])
        good = c_after > c_before and authz.strip() == "DENY" and refused
        obs = {"outcome": "http", "status": 200 if good else 0, "decision": "served" if good else "plaintext-hop",
               "note": "controller sidecar mutual_tls requests from the gateway principal: %d -> %d; plaintext A2A to "
                       "8083 (agent %s): %s; AuthorizationPolicy uk8s-a2a-gateway-only %s" % (
                           c_before, c_after, inv["agents"][0]["short"], pnote, authz.strip() or "missing")}
        M.add("P5-gateway-to-controller", ["P5"], "gateway", "kagent controller (every agent route's backend)",
              "istio_requests_total reporter=destination on the controller sidecar, plus a plaintext negative", {"result": "allow"},
              "ENC-008, MSH-001 (mutual TLS)", obs, True, method="sidecar counters and plaintext negative")
    else:
        kagent_meshed = controller_pod(inv) is not None
        obs = {"outcome": "http", "status": 0, "decision": "plaintext-hop",
               "note": "gateway backend for every agent route is kagent-controller.kagent:8083 over HTTP; controller "
                       "sidecar %s" % ("present but its counters were unreadable" if kagent_meshed else "absent (not meshed)")}
        M.add("P5-gateway-to-controller", ["P5"], "gateway", "kagent controller (every agent route's backend)",
              "AgentgatewayBackend static host kagent-controller.kagent.svc.cluster.local:8083", {"result": "allow"},
              "ENC-008 (expected mutual TLS)", obs, True, method="configuration and gateway log")
    for a in inv["agents"]:
        has = "istio-proxy" in a["worker_containers"]
        _, pa = L.kubectl(["get", "peerauthentication", "-n", a["ns"], "uk8s-default", "-o", "jsonpath={.spec.mtls.mode}"])
        obs = {"outcome": "http", "status": 200 if has and pa == "STRICT" else 0, "decision": "served" if has and pa == "STRICT" else "",
               "note": "worker sidecar %s, PeerAuthentication %s" % ("present" if has else "MISSING", pa or "missing")}
        M.add("P5-worker-sidecar-%s" % a["short"], ["P5"], "mesh", "agent %s worker" % a["short"], "pod spec and PeerAuthentication",
              {"result": "allow"}, "MSH-001, MSH-011", obs, True, method="configuration")
    hint = L.profile["model_endpoint"]
    model = next((f for f in egress if hint in f.get("endpoint", "")), None)
    if model:
        plain = model.get("endpoint", "").endswith(":80")
        obs = {"outcome": "http", "status": 0 if plain else 200, "decision": "plaintext-hop" if plain else "served",
               "note": "Substrate egress to the model route: endpoint %s" % L.redact(model.get("endpoint", ""))}
        M.add("P5-egress-to-model", ["P5"], "Substrate egress (atenet-egress)", "model gateway (%s)" % hint,
              "atenet-egress access log", {"result": "allow"}, "ENC-009", obs, True, method="egress log")
    if L.profile["jwks_service"]:
        # lab (JWKS pod): http-hops jwks: every remote JWKS reference must go through verified TLS and the controller's
        # last fetch must be an https fetch without error (its log); else plain HTTP.
        policies = [p for p in L.kjson(["get", "agentgatewaypolicy", "-A"])["items"] if p["metadata"]["namespace"].startswith("uk8s-")]
        backends = L.kjson(["get", "agentgatewaybackend", "-A"])["items"]
        all_tls, seen, jnotes = jwks_tls_state(policies, backends)
        _, ctl_log = L.kubectl(["logs", "-n", "agentgateway-system", "deploy/agentgateway", "--since=20m"], timeout=60)
        fetched, last_url, last_err = jwks_fetch_state(ctl_log)
        good = all_tls and fetched
        M.add("P5-controller-to-jwks", ["P5"], "agentgateway controller", "JWKS endpoint",
              "JWKS reference in every AgentgatewayPolicy and the controller's fetch log", {"result": "allow"}, "ENC-008, ENC-009",
              {"outcome": "http", "status": 200 if good else 0, "decision": "served" if good else "plaintext-hop",
               "note": "%d remote JWKS references, %s; last controller fetch %s%s" % (
                   seen, "all through a TLS backend that verifies the lab CA" if all_tls else "; ".join(jnotes[:3]) or "none",
                   L.redact(last_url or "none in 20 min"), ", error: %s" % L.redact(last_err)[:120] if last_err else ", no error")},
              True, method="configuration and controller log")
    else:  # chart: the JWKS URLs in the settings (API server and Substrate IdP) are read and must be https://
        urls = [L.s.get(k, "") for k in ("JWKS_URL", "AGENT_JWKS_URL")]
        tls = all(u.startswith("https://") for u in urls)
        M.add("P5-controller-to-jwks", ["P5"], "agentgateway controller", "JWKS endpoints (application and actor issuer)",
              "JWKS_URL and AGENT_JWKS_URL of the catalog settings", {"result": "allow"}, "ENC-008",
              {"outcome": "http", "status": 200 if tls else 0, "decision": "served" if tls else "plaintext-hop",
               "note": "both JWKS URLs are https:// (fetched through backends that trust the cluster CA and the "
                       "service-DNS CA)" if tls else "a JWKS URL is not https://"}, True, method="configuration")


# --- report ------------------------------------------------------------------------------------------------------

def write_reports(L, M, inv, out_dir, started, finished, function_rows):
    total, per = tally(M.cells)
    findings = [c for c in M.cells if c["verdict"] == "FAIL"]
    plan = [{k: c[k] for k in ("id", "properties", "source", "destination", "request", "expected", "basis", "method")}
            for c in M.cells]
    (ROOT / "tests/connectivity/matrix.json").write_text(L.redact(json.dumps({
        "about": "Cells exercised by tests/connectivity/run.py, generated from examples/grant-matrix.json and the lab "
                 "inventory at run time. expected.result allow|refuse; status and decision are what a PASS needs.",
        "properties": PROPERTIES, "cells": plan}, indent=1)) + "\n", encoding="utf-8")
    doc = {"started": started, "finished": finished, "context": "<KRO_CONTEXT>", "free_gib": L.free_gib(),
           "totals": total, "per_property": per, "properties": PROPERTIES,
           "inventory": {"agents": [{k: a[k] for k in ("short", "ns", "ready", "tools")} | {"worker": bool(a["worker"])}
                                    for a in inv["agents"]],
                         "tool_servers": sorted(inv["tool_pods"]), "kagent_services": sorted(inv["kagent_svcs"]),
                         "grant_rows_not_deployed": [g["namespace"] for g in inv["not_deployed"]]},
           "findings": [{k: c[k] for k in ("id", "properties", "source", "destination", "why")} for c in findings],
           "function": function_rows, "cells": M.cells}
    text = L.redact(json.dumps(doc, indent=1))
    (out_dir / "connectivity-matrix.json").write_text(text + "\n", encoding="utf-8")
    return doc


def fresh_tokens(L, inv):
    """Caller tokens live five minutes; a full run takes longer, so each later phase mints its own (the last function
    cell got 401 ExpiredSignature with the front door's tokens, kagent-fence run, 2026-11-28)."""
    return {a["ns"]: L.mint(L.s["JWT_ISSUER"], "api://%s" % a["agent"], a["caller"]) for a in inv["agents"]}


def run_function(L, M, inv):
    sys.path.insert(0, str(ROOT / "tests/function"))
    import function_proof  # noqa: E402
    L.memory_guard("function proof")
    return function_proof.run(L, M, inv, fresh_tokens(L, inv))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--skip-actor", action="store_true")
    parser.add_argument("--skip-function", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "evidence")
    args = parser.parse_args()
    try:
        L = Lab()
    except Refused as error:
        print("connectivity: refused: %s" % error)
        return 2
    M = Matrix(L)
    started = now_iso()
    try:
        L.log("connectivity: start %s free_gib=%d" % (started, L.memory_guard("inventory")))
        inv = inventory(L)
        L.log("inventory: %d agents (%s), tool servers %s, kagent services %s, grant rows not deployed %s" % (
            len(inv["agents"]), ",".join(a["short"] for a in inv["agents"]), sorted(inv["tool_pods"]),
            sorted(inv["kagent_svcs"]), [g["namespace"] for g in inv["not_deployed"]]))
        L.open_front_door()
        L.memory_guard("front door")
        ctl_before = controller_mtls(L, inv)
        own, tok = front_door(L, M, inv, started)
        time.sleep(6)
        ctl_after = controller_mtls(L, inv)
        before = {s: mtls_from_gateway(L, inv, s) for s in sorted(inv["tool_pods"])}
        L.memory_guard("tool grants")
        tool_grants(L, M, inv, started)
        time.sleep(6)
        after = {s: mtls_from_gateway(L, inv, s) for s in sorted(inv["tool_pods"])}
        L.memory_guard("in-cluster probes")
        L.apply_probes()
        in_cluster(L, M, inv)
        egress = []
        if not args.skip_actor:
            L.memory_guard("agent sandboxes")
            egress = actor(L, M, inv, fresh_tokens(L, inv))
        function_rows = []
        if not L.profile["actor_tokens"] and not args.skip_function:
            # Chart profile: the suite itself makes no tool call through the gateway (no actor token), so the gateway's
            # mTLS counters are read again after the agents' own tool calls (sandbox phase and function proof).
            function_rows = run_function(L, M, inv)
            time.sleep(6)
            after = {s: mtls_from_gateway(L, inv, s) for s in sorted(inv["tool_pods"])}
        hops(L, M, inv, before, after, egress, (ctl_before, ctl_after))
        if L.profile["actor_tokens"] and not args.skip_function:
            function_rows = run_function(L, M, inv)
        doc = write_reports(L, M, inv, args.out_dir, started, now_iso(), function_rows)
    except Refused as error:
        print("connectivity: refused: %s" % error)
        return 2
    finally:
        L.cleanup()
    t = doc["totals"]
    L.log("connectivity: PASS %d, FAIL %d, INCONCLUSIVE %d, SKIPPED %d of %d" % (
        t["PASS"], t["FAIL"], t["INCONCLUSIVE"], t["SKIPPED"], len(M.cells)))
    for p, counts in doc["per_property"].items():
        L.log("  %s %s" % (p, counts))
    return 1 if t["FAIL"] else (3 if t["INCONCLUSIVE"] or t["SKIPPED"] else 0)


if __name__ == "__main__":
    sys.exit(main())
