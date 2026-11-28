"""Render the real tool servers and their gateway grants for the lab (scripts/real-tools/install.sh). Standard library only.

  python3 -I render.py k8s <KRO_SETTINGS> <NAMESPACES_CSV> <API_SERVER_CIDRS_CSV>   -> the read-only Kubernetes MCP server
  python3 -I render.py k8s-stack <STACK_GATEWAY_SETTINGS> <APP_GATEWAY_SETTINGS> <NAMESPACES_CSV> <API_SERVER_CIDRS_CSV>
  python3 -I render.py grants <KRO_SETTINGS> <MATRIX> <SERVERS_CSV>                  -> per-agent gateway route and grants
  python3 -I render.py gitlab <KRO_SETTINGS> <REAL_TOOLS_SETTINGS>                   -> the GitLab MCP server (disabled
                                                                                       until its settings exist)
  python3 -I render.py gitlab-ready <REAL_TOOLS_SETTINGS>                             -> exit 0 when GitLab is configured

Output is one JSON "List" for kubectl apply. Nothing here reads or prints a token: the GitLab token is only ever a
Kubernetes Secret David creates himself (docs/REAL-TOOLS.md); the manifests reference it by name.
Grants come only from examples/grant-matrix.json rows whose server is one of SERVERS (no wildcard tool, exact
subject and audience per agent), the same shape the SecureAgent RGD generates for the stub servers.
"""
import ipaddress
import json
import re
import sys
from urllib.parse import urlparse

K8S_SERVER = "uk8s-k8s-reader-mcp"
K8S_NAMESPACE = "uk8s-tools-k8s"
K8S_ACCOUNT = "uk8s-k8s-reader"
K8S_PORT = 8084
# kagent-tools 0.3.0, the read-only Kubernetes MCP server kagent 1.0.1 ships (kagent namespace) and the reference
# bundles install with tools.enabledTools={k8s}; the same digest the lab already runs, so nothing new is pulled.
K8S_IMAGE = "ghcr.io/kagent-dev/kagent/tools@sha256:cb89eb76216195a90cac73846b447525b6e6e33e45154d1ded9621bf11340315"
GITLAB_SERVER = "uk8s-gitlab-reader-mcp"
GITLAB_NAMESPACE = "uk8s-tools-gitlab"
GITLAB_PORT = 3002
REAL_SERVERS = {K8S_SERVER: K8S_NAMESPACE, GITLAB_SERVER: GITLAB_NAMESPACE}
SERVER_PORTS = {K8S_SERVER: K8S_PORT, GITLAB_SERVER: GITLAB_PORT}
# Read-only verbs and resources only: no secrets, no exec/attach/portforward, no write verbs (docs/REAL-TOOLS.md).
# Namespace objects are cluster-scoped, so a RoleBinding cannot grant them: the rule is left out (lab finding, the
# tool cannot read Namespace objects; it reads the namespaced resources in each bound namespace).
READ_VERBS = ["get", "list", "watch"]
READ_RULES = [
    {"apiGroups": [""], "resources": ["pods", "pods/log", "events", "services", "configmaps"],
     "verbs": READ_VERBS},
    {"apiGroups": ["events.k8s.io"], "resources": ["events"], "verbs": READ_VERBS},
    {"apiGroups": ["apps"], "resources": ["deployments", "replicasets"], "verbs": READ_VERBS},
]
NAME = re.compile(r"^uk8s-[a-z0-9]([a-z0-9-]{0,50}[a-z0-9])?$")
TOOL = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
PART_OF = "uk8s-real-tools"


def settings(path):
    values = {}
    for line in open(path, encoding="utf-8"):
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.rstrip("\n").partition("=")
            values[key.strip()] = value.strip()
    return values


def need(values, *keys):
    missing = [k for k in keys if not values.get(k)]
    if missing:
        sys.exit("render.py: missing settings: " + ", ".join(missing))
    return [values[k] for k in keys]


def labels(name, extra=None):
    out = {"app.kubernetes.io/name": name, "app.kubernetes.io/part-of": PART_OF}
    out.update(extra or {})
    return out


def namespace(name, revision):
    return {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name, "labels": labels(name, {
        "istio.io/rev": revision, "uk8s.io/mesh": "enabled",
        "pod-security.kubernetes.io/audit": "restricted", "pod-security.kubernetes.io/warn": "restricted"})}}


def mesh(ns, gateway_principal, port):
    """STRICT mTLS, allow nothing by default, then only the platform gateway's identity on the tool port."""
    return [
        {"apiVersion": "security.istio.io/v1", "kind": "PeerAuthentication",
         "metadata": {"name": "uk8s-default", "namespace": ns}, "spec": {"mtls": {"mode": "STRICT"}}},
        {"apiVersion": "security.istio.io/v1", "kind": "AuthorizationPolicy",
         "metadata": {"name": "uk8s-allow-nothing", "namespace": ns}, "spec": {}},
        {"apiVersion": "security.istio.io/v1", "kind": "AuthorizationPolicy",
         "metadata": {"name": "uk8s-allow-gateway", "namespace": ns},
         "spec": {"action": "ALLOW", "rules": [{"from": [{"source": {"principals": [gateway_principal]}}],
                                                "to": [{"operation": {"ports": [str(port)]}}]}]}},
    ]


def base_egress():
    return [
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "istio-system"}},
                 "podSelector": {"matchLabels": {"app": "istiod"}}}], "ports": [{"protocol": "TCP", "port": 15012}]},
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
                 "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
         "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}]},
    ]


def network(ns, gateway_ns, gateway_label, port, egress_extra):
    return [
        {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
         "metadata": {"name": "uk8s-default-deny", "namespace": ns},
         "spec": {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}},
        {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
         "metadata": {"name": "uk8s-tool-flows", "namespace": ns},
         "spec": {"podSelector": {}, "policyTypes": ["Ingress", "Egress"],
                  "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": gateway_ns}},
                                         "podSelector": {"matchLabels": {"app.kubernetes.io/name": gateway_label}}}],
                               "ports": [{"protocol": "TCP", "port": port}, {"protocol": "TCP", "port": 15008}]}],
                  "egress": base_egress() + egress_extra}},
    ]


def gateway_egress(gateway_ns, gateway_label, servers):
    """Additive: the platform gateway's existing egress list names only the stub tool namespace; this second policy
    (NetworkPolicies are a union) lets the gateway reach the real tool namespaces on their tool port and HBONE."""
    return {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
            "metadata": {"name": "uk8s-gateway-real-tools", "namespace": gateway_ns, "labels": labels("uk8s-gateway-real-tools")},
            "spec": {"podSelector": {"matchLabels": {"app.kubernetes.io/name": gateway_label}}, "policyTypes": ["Egress"],
                     "egress": [{"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": REAL_SERVERS[s]}}}],
                                 "ports": [{"protocol": "TCP", "port": SERVER_PORTS[s]}, {"protocol": "TCP", "port": 15008}]}
                                for s in servers]}}


def pod_security():
    return {"runAsNonRoot": True, "runAsUser": 65532, "runAsGroup": 65532, "fsGroup": 65532,
            "seccompProfile": {"type": "RuntimeDefault"}}


def container_security():
    return {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "runAsNonRoot": True,
            "capabilities": {"drop": ["ALL"]}}


def service(ns, server, port):
    # agentgateway selects MCP Services by this label and appProtocol (the SecureAgent RGD's selector targets).
    return {"apiVersion": "v1", "kind": "Service", "metadata": {"name": server, "namespace": ns, "labels": labels(server)},
            "spec": {"selector": {"app.kubernetes.io/name": server},
                     "ports": [{"name": "http", "port": 80, "targetPort": port, "appProtocol": "agentgateway.dev/mcp"}]}}


def k8s(kro, namespaces, api_cidrs):
    revision, gateway_ns, account, trust, label = need(kro, "ASM_REVISION", "GATEWAY_NAMESPACE", "GATEWAY_SERVICE_ACCOUNT",
                                                       "TRUST_DOMAIN", "GATEWAY_POD_LABEL")
    principal = f"{trust}/ns/{gateway_ns}/sa/{account}"
    targets = sorted({n for n in namespaces if n})
    for n in targets:
        if not NAME.match(n):
            sys.exit(f"render.py: not a uk8s-* namespace: {n}")
    cidrs = [str(ipaddress.ip_network(c)) for c in api_cidrs if c]
    if not cidrs:
        sys.exit("render.py: the API server address is required for the egress policy")
    ns = K8S_NAMESPACE
    items = [namespace(ns, revision),
             {"apiVersion": "v1", "kind": "ServiceAccount", "automountServiceAccountToken": False,
              "metadata": {"name": K8S_ACCOUNT, "namespace": ns, "labels": labels(K8S_ACCOUNT)}},
             {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole",
              "metadata": {"name": K8S_ACCOUNT, "labels": labels(K8S_ACCOUNT)}, "rules": READ_RULES}]
    # RoleBindings per namespace: the ClusterRole is only a rule template; it grants nothing cluster-wide.
    for target in targets:
        items.append({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
                      "metadata": {"name": K8S_ACCOUNT, "namespace": target, "labels": labels(K8S_ACCOUNT)},
                      "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": K8S_ACCOUNT},
                      "subjects": [{"kind": "ServiceAccount", "name": K8S_ACCOUNT, "namespace": ns}]})
    pod = {"metadata": {"labels": labels(K8S_SERVER)},
           "spec": {"serviceAccountName": K8S_ACCOUNT, "automountServiceAccountToken": True,
                    "securityContext": pod_security(),
                    "containers": [{"name": "mcp", "image": K8S_IMAGE, "imagePullPolicy": "IfNotPresent",
                                    "command": ["/tool-server"],
                                    "args": ["--port", str(K8S_PORT), "--tools", "k8s", "--read-only"],
                                    "env": [{"name": "HOME", "value": "/tmp"},
                                            {"name": "KAGENT_NAMESPACE", "value": ns},
                                            {"name": "OTEL_TRACING_ENABLED", "value": "false"}],
                                    "ports": [{"containerPort": K8S_PORT, "name": "http-mcp"}],
                                    "readinessProbe": {"tcpSocket": {"port": K8S_PORT}, "periodSeconds": 10},
                                    "securityContext": container_security(),
                                    "resources": {"requests": {"cpu": "50m", "memory": "64Mi"},
                                                  "limits": {"cpu": "500m", "memory": "256Mi"}},
                                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}]}],
                    "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "64Mi"}}]}}
    items.append({"apiVersion": "apps/v1", "kind": "Deployment",
                  "metadata": {"name": K8S_SERVER, "namespace": ns, "labels": labels(K8S_SERVER)},
                  "spec": {"replicas": 1, "selector": {"matchLabels": {"app.kubernetes.io/name": K8S_SERVER}}, "template": pod}})
    items.append(service(ns, K8S_SERVER, K8S_PORT))
    items += mesh(ns, principal, K8S_PORT)
    api = [{"to": [{"ipBlock": {"cidr": c}} for c in cidrs], "ports": [{"protocol": "TCP", "port": 6443}, {"protocol": "TCP", "port": 443}]}]
    items += network(ns, gateway_ns, label, K8S_PORT, api)
    items.append(gateway_egress(gateway_ns, label, [K8S_SERVER]))
    return items


def k8s_stack(stack_gateway, app_gateway, namespaces, api_cidrs):
    """Deploy the same backend for both dedicated gateways on a fresh stack."""
    items = k8s(stack_gateway, namespaces, api_cidrs)
    gateway_ns, account, trust, label = need(app_gateway, "GATEWAY_NAMESPACE", "GATEWAY_SERVICE_ACCOUNT",
                                             "TRUST_DOMAIN", "GATEWAY_POD_LABEL")
    principal = f"{trust}/ns/{gateway_ns}/sa/{account}"
    for item in items:
        name = item["metadata"]["name"]
        if item["kind"] == "AuthorizationPolicy" and name == "uk8s-allow-gateway":
            item["spec"]["rules"][0]["from"][0]["source"]["principals"].append(principal)
        if item["kind"] == "NetworkPolicy" and name == "uk8s-tool-flows":
            app_flows = network(K8S_NAMESPACE, gateway_ns, label, K8S_PORT, [])[1]
            item["spec"]["ingress"][0]["from"].extend(app_flows["spec"]["ingress"][0]["from"])
    # A standalone egress allow would isolate each otherwise unisolated gateway
    # and cut DNS, istiod, JWKS, model and controller access.
    return [item for item in items if item["metadata"]["name"] != "uk8s-gateway-real-tools"]


def grants(kro, matrix, servers):
    gateway, gateway_ns, issuer, jwks, prefix, env, suffix = need(
        kro, "GATEWAY_NAME", "GATEWAY_NAMESPACE", "AGENT_JWT_ISSUER", "AGENT_JWKS_URL", "AGENT_SUBJECT_PREFIX", "ENV",
        "GATEWAY_DNS_SUFFIX")
    items = []
    for row in matrix["grants"]:
        server = row["server"]
        if server not in servers:
            continue
        if row["namespace"] in matrix.get("agents", {}):
            # RT-01 (2026-11-28): a SecureAgent's grant names its server namespace, so the SecureAgent RGD generates
            # this agent's backend, route, JWT and MCP authorization policies itself (examples/gitops/secure-agents).
            # Rendering them here too would fight kro over the same objects.
            continue
        if server not in REAL_SERVERS:
            sys.exit(f"render.py: {server} is not a real tool server")
        ns, agent, tools = row["namespace"], row["agent"], row["tools"]
        if not (NAME.match(ns) and agent == ns + "-agent" and row["backend"] == server):
            sys.exit(f"render.py: grant row for {ns} does not follow the uk8s-<team>-<purpose> naming")
        if not tools or any(not TOOL.match(t) or "*" in t for t in tools) or len(set(tools)) != len(tools):
            sys.exit(f"render.py: grant row for {ns}/{server} needs explicit, distinct tool names (no wildcard)")
        subject = row["subject"].replace("<AGENT_SUBJECT_PREFIX>", prefix)
        if subject != f"{prefix}{ns}/{agent}":
            sys.exit(f"render.py: grant row for {ns}/{server} names another subject")
        lab = labels(server, {"uk8s.io/real-tool": server})
        audience = f"{ns}/{server}"
        items += [
            {"apiVersion": "agentgateway.dev/v1alpha1", "kind": "AgentgatewayBackend",
             "metadata": {"name": server, "namespace": ns, "labels": lab},
             "spec": {"mcp": {"failureMode": "FailClosed", "targets": [{"name": server, "selector": {
                 "namespaces": {"matchLabels": {"kubernetes.io/metadata.name": REAL_SERVERS[server]}},
                 "services": {"matchLabels": {"app.kubernetes.io/name": server}}}}]}}},
            {"apiVersion": "gateway.networking.k8s.io/v1", "kind": "HTTPRoute",
             "metadata": {"name": server + "-route", "namespace": ns, "labels": lab},
             "spec": {"parentRefs": [{"name": gateway, "namespace": gateway_ns, "sectionName": "https"}],
                      "hostnames": [f"uk8s-{env}.{suffix}"],
                      "rules": [{"matches": [{"path": {"type": "PathPrefix", "value": f"/mcp/{ns}/{server}"}}],
                                 "backendRefs": [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend", "name": server}]}]}},
            {"apiVersion": "agentgateway.dev/v1alpha1", "kind": "AgentgatewayPolicy",
             "metadata": {"name": server + "-auth", "namespace": ns, "labels": lab},
             "spec": {"targetRefs": [{"group": "gateway.networking.k8s.io", "kind": "HTTPRoute", "name": server + "-route"}],
                      "traffic": {"buffer": {"request": {"maxBytes": 65536, "failureMode": "FailClosed"}},
                                  "jwtAuthentication": {"mode": "Strict", "providers": [
                                      {"issuer": issuer, "audiences": [audience], "jwks": {"remote": {"url": jwks}}}]}}}},
            {"apiVersion": "agentgateway.dev/v1alpha1", "kind": "AgentgatewayPolicy",
             "metadata": {"name": server + "-tools", "namespace": ns, "labels": lab},
             "spec": {"targetRefs": [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend", "name": server}],
                      "backend": {"mcp": {"authorization": {"action": "Allow", "policy": {"matchExpressions": [
                          f'jwt.sub == "{subject}" && mcp.tool.name in {json.dumps(sorted(tools))}']}}}}}},
        ]
    return items


def gitlab_settings(path):
    """None until GITLAB_URL, GITLAB_TOKEN_SECRET, GITLAB_EGRESS_CIDR and GITLAB_MCP_IMAGE are all set."""
    try:
        values = settings(path)
    except OSError:
        return None
    keys = ("GITLAB_URL", "GITLAB_TOKEN_SECRET", "GITLAB_EGRESS_CIDR", "GITLAB_MCP_IMAGE")
    if not all(values.get(k) for k in keys):
        return None
    url = urlparse(values["GITLAB_URL"])
    if url.scheme != "https" or not url.hostname or url.path not in ("", "/") or url.username or url.password:
        sys.exit("render.py: GITLAB_URL must be https://<host> with no path or credentials")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", values["GITLAB_TOKEN_SECRET"]):
        sys.exit("render.py: GITLAB_TOKEN_SECRET must be a Secret name")
    if "@sha256:" not in values["GITLAB_MCP_IMAGE"]:
        sys.exit("render.py: GITLAB_MCP_IMAGE must be pinned by digest (@sha256:)")
    cidrs = [str(ipaddress.ip_network(c.strip())) for c in values["GITLAB_EGRESS_CIDR"].split(",") if c.strip()]
    if any(ipaddress.ip_network(c).prefixlen < (24 if ipaddress.ip_network(c).version == 4 else 64) for c in cidrs):
        sys.exit("render.py: GITLAB_EGRESS_CIDR must name the GitLab host addresses (/24 or narrower), not a wide range")
    values["cidrs"] = cidrs
    values["host"] = url.hostname
    return values


def gitlab(kro, values):
    revision, gateway_ns, account, trust, label = need(kro, "ASM_REVISION", "GATEWAY_NAMESPACE", "GATEWAY_SERVICE_ACCOUNT",
                                                       "TRUST_DOMAIN", "GATEWAY_POD_LABEL")
    principal = f"{trust}/ns/{gateway_ns}/sa/{account}"
    ns, host = GITLAB_NAMESPACE, values["host"]
    items = [namespace(ns, revision),
             {"apiVersion": "v1", "kind": "ServiceAccount", "automountServiceAccountToken": False,
              "metadata": {"name": GITLAB_SERVER, "namespace": ns, "labels": labels(GITLAB_SERVER)}}]
    # Open-source GitLab MCP server (@zereight/mcp-gitlab), read-only mode, streamable HTTP. The token is a
    # read_api-scope personal or project access token, only in the Secret David creates (docs/REAL-TOOLS.md).
    pod = {"metadata": {"labels": labels(GITLAB_SERVER)},
           "spec": {"serviceAccountName": GITLAB_SERVER, "automountServiceAccountToken": False,
                    "securityContext": pod_security(),
                    "containers": [{"name": "mcp", "image": values["GITLAB_MCP_IMAGE"], "imagePullPolicy": "IfNotPresent",
                                    "env": [{"name": "GITLAB_API_URL", "value": f"https://{host}/api/v4"},
                                            {"name": "GITLAB_READ_ONLY_MODE", "value": "true"},
                                            {"name": "USE_GITLAB_WIKI", "value": "false"},
                                            {"name": "USE_PIPELINE", "value": "false"},
                                            {"name": "USE_MILESTONE", "value": "false"},
                                            {"name": "STREAMABLE_HTTP", "value": "true"},
                                            {"name": "HOST", "value": "0.0.0.0"},
                                            {"name": "PORT", "value": str(GITLAB_PORT)},
                                            {"name": "HOME", "value": "/tmp"},
                                            {"name": "GITLAB_PERSONAL_ACCESS_TOKEN", "valueFrom": {"secretKeyRef": {
                                                "name": values["GITLAB_TOKEN_SECRET"], "key": "token"}}}],
                                    "ports": [{"containerPort": GITLAB_PORT, "name": "http-mcp"}],
                                    "readinessProbe": {"tcpSocket": {"port": GITLAB_PORT}, "periodSeconds": 10},
                                    "securityContext": container_security(),
                                    "resources": {"requests": {"cpu": "50m", "memory": "96Mi"},
                                                  "limits": {"cpu": "500m", "memory": "384Mi"}},
                                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}]}],
                    "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "64Mi"}}]}}
    items.append({"apiVersion": "apps/v1", "kind": "Deployment",
                  "metadata": {"name": GITLAB_SERVER, "namespace": ns, "labels": labels(GITLAB_SERVER)},
                  "spec": {"replicas": 1, "selector": {"matchLabels": {"app.kubernetes.io/name": GITLAB_SERVER}}, "template": pod}})
    items.append(service(ns, GITLAB_SERVER, GITLAB_PORT))
    items += mesh(ns, principal, GITLAB_PORT)
    egress = [{"to": [{"ipBlock": {"cidr": c}} for c in values["cidrs"]], "ports": [{"protocol": "TCP", "port": 443}]}]
    items += network(ns, gateway_ns, label, GITLAB_PORT, egress)
    # The sidecar sends only to hosts in its registry: the GitLab host (TLS passthrough) and nothing else outside.
    items += [
        {"apiVersion": "networking.istio.io/v1", "kind": "ServiceEntry",
         "metadata": {"name": "uk8s-gitlab-host", "namespace": ns, "labels": labels("uk8s-gitlab-host")},
         "spec": {"hosts": [host], "location": "MESH_EXTERNAL", "resolution": "DNS", "exportTo": ["."],
                  "ports": [{"number": 443, "name": "tls", "protocol": "TLS"}]}},
        {"apiVersion": "networking.istio.io/v1", "kind": "Sidecar",
         "metadata": {"name": "default", "namespace": ns, "labels": labels("uk8s-gitlab-sidecar")},
         "spec": {"outboundTrafficPolicy": {"mode": "REGISTRY_ONLY"},
                  "egress": [{"hosts": ["./" + host, "istio-system/*"]}]}},
    ]
    items.append(gateway_egress(gateway_ns, label, [GITLAB_SERVER]))
    return items


def emit(items):
    print(json.dumps({"apiVersion": "v1", "kind": "List", "items": items}, indent=1))


def main(argv):
    if len(argv) >= 2 and argv[0] == "gitlab-ready":
        return 0 if gitlab_settings(argv[1]) else 1
    if len(argv) == 4 and argv[0] == "k8s":
        emit(k8s(settings(argv[1]), argv[2].split(","), argv[3].split(",")))
    elif len(argv) == 5 and argv[0] == "k8s-stack":
        emit(k8s_stack(settings(argv[1]), settings(argv[2]), argv[3].split(","), argv[4].split(",")))
    elif len(argv) == 4 and argv[0] == "grants":
        emit(grants(settings(argv[1]), json.load(open(argv[2], encoding="utf-8")), set(argv[3].split(","))))
    elif len(argv) == 3 and argv[0] == "gitlab":
        values = gitlab_settings(argv[2])
        if not values:
            sys.exit("render.py: GitLab is not configured (docs/REAL-TOOLS.md)")
        emit(gitlab(settings(argv[1]), values))
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
