"""Render the real tool servers and their gateway grants for the lab (scripts/real-tools/install.sh). Standard library only.

  python3 -I render.py k8s <KRO_SETTINGS> <NAMESPACES_CSV> <API_SERVER_CIDRS_CSV>   -> the read-only Kubernetes MCP server
  python3 -I render.py k8s-stack <STACK_GATEWAY_SETTINGS> <APP_GATEWAY_SETTINGS> <NAMESPACES_CSV> <API_SERVER_CIDRS_CSV>
  python3 -I render.py k8s-bindings <AGENT_NAMESPACES_CSV>                           -> only the Kubernetes tool's
                                                                                       per-namespace RoleBindings (STACK-13)
  python3 -I render.py grants <KRO_SETTINGS> <MATRIX> <SERVERS_CSV>                  -> per-agent gateway route and grants
  python3 -I render.py gitlab <KRO_SETTINGS> <REAL_TOOLS_SETTINGS>                   -> the GitLab MCP server (disabled
                                                                                       until its settings exist)
  python3 -I render.py gitlab-stack <CATALOG_SETTINGS> <REAL_TOOLS_SETTINGS> [<STACK_GATEWAY_SETTINGS>]
                                                                                    -> the same for a chart-built stack:
                                                                                       no gateway egress policy (STACK-17);
                                                                                       the release's readiness gateway
                                                                                       admitted too when given (C9)
  python3 -I render.py gitlab-ready <REAL_TOOLS_SETTINGS>                             -> exit 0 when GitLab is configured
  python3 -I render.py gitlab-backend-auth <MATRIX>                                   -> per granted agent: the gateway's
                                                                                       backend credential policy

Output is one JSON "List" for kubectl apply. Nothing here reads or prints a token: the GitLab token and the gateway's
bearer for the GitLab server are only ever Kubernetes Secrets created over stdin by install.sh (docs/REAL-TOOLS.md);
the manifests reference them by name.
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
# The server answers only requests carrying this bearer (STREAMABLE_HTTP_AUTH_TOKEN, required by @zereight/mcp-gitlab 3.x
# whenever it holds server-side GitLab credentials). install.sh generates it into two Secrets: this one for the server
# and GITLAB_BACKEND_AUTH in each granted agent namespace, which the gateway sends as the backend credential. So only
# the gateway can call the server, on top of STRICT mTLS and allow-only-the-gateway (docs/REAL-TOOLS.md).
GITLAB_BEARER_SECRET_NAME = "uk8s-gitlab-reader-mcp-bearer"
GITLAB_BACKEND_AUTH = "uk8s-gitlab-reader-mcp-backend-auth"
# Server-side tool limits: the core toolset only, read-only permission mode (write tools are not registered at all),
# and no runtime toolset discovery (discover_tools could enable more read toolsets). The gateway grant is the allowlist.
GITLAB_TOOLSETS = "core"
GITLAB_DENIED_TOOLS = "^(discover_tools|help)$"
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
    # One release of backward compatibility: GITLAB_TOKEN_SECRET (a Secret NAME) is now GITLAB_TOKEN_SECRET_NAME.
    if "GITLAB_TOKEN_SECRET" in values:
        print("render.py: deprecated key GITLAB_TOKEN_SECRET in %s; rename it to GITLAB_TOKEN_SECRET_NAME" % path,
              file=sys.stderr)
        values.setdefault("GITLAB_TOKEN_SECRET_NAME", values.pop("GITLAB_TOKEN_SECRET"))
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


CATALOG_MANAGED = "uk8s.io/catalog-managed"
CATALOG_READER_ROLE = {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": K8S_ACCOUNT}
CATALOG_READER_SUBJECT = {"kind": "ServiceAccount", "name": K8S_ACCOUNT, "namespace": K8S_NAMESPACE}


def k8s_bindings(namespaces):
    """STACK-13, chart path: only the per-namespace RoleBindings of the catalog Kubernetes tool (the read-only
    ClusterRole template and the server come from scripts/stack/up.sh step tools), for the agent namespaces the catalog
    grants the tool. Read verbs on pods, logs, events, services, configmaps, deployments and replicasets: no secrets,
    no exec, no writes, nothing cluster-wide."""
    targets = sorted({n for n in namespaces if n})
    for n in targets:
        if not NAME.match(n) or n in ("uk8s-pki", K8S_NAMESPACE):
            sys.exit(f"render.py: not an agent uk8s-* namespace: {n}")
    return [{"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
             "metadata": {"name": K8S_ACCOUNT, "namespace": target,
                          "labels": {**labels(K8S_ACCOUNT), CATALOG_MANAGED: "true"}},
             "roleRef": dict(CATALOG_READER_ROLE),
             "subjects": [dict(CATALOG_READER_SUBJECT)]}
            for target in targets]


def owned_agent_namespace(ns):
    """A namespace the SecureAgent graph created (rgd/uk8s-secure-agent.yaml agentNamespace): a uk8s-* name, its own
    name as app.kubernetes.io/part-of, and the graph's recorded worker pod-security exception."""
    meta = ns.get("metadata", {})
    name = meta.get("name", "")
    return (bool(NAME.match(name)) and name not in ("uk8s-pki", K8S_NAMESPACE, "uk8s-stack-proof")
            and (meta.get("labels") or {}).get("app.kubernetes.io/part-of") == name
            and (meta.get("annotations") or {}).get("uk8s.io/pod-security-exception") == "substrate-worker")


def stale_bindings(bindings, namespaces, granted):
    """Find catalog-created RoleBindings in owned agent namespaces with no current grant."""
    owned = {n["metadata"]["name"] for n in namespaces if owned_agent_namespace(n)}
    keep = set(granted)
    stale = []
    for binding in bindings:
        meta = binding["metadata"]
        ns, name = meta["namespace"], meta["name"]
        if (meta.get("labels") or {}).get(CATALOG_MANAGED) != "true":
            continue
        if (name != K8S_ACCOUNT or binding.get("roleRef") != CATALOG_READER_ROLE
                or binding.get("subjects") != [CATALOG_READER_SUBJECT] or ns not in owned):
            print(f"leaving catalog-labeled RoleBinding {ns}/{name}: ownership checks did not match", file=sys.stderr)
        elif ns not in keep:
            stale.append(meta)
    return sorted(stale, key=lambda meta: meta["namespace"])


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
    """None until GITLAB_URL, GITLAB_TOKEN_SECRET_NAME, GITLAB_EGRESS_CIDR and GITLAB_MCP_IMAGE are all set."""
    try:
        values = settings(path)
    except OSError:
        return None
    keys = ("GITLAB_URL", "GITLAB_TOKEN_SECRET_NAME", "GITLAB_EGRESS_CIDR", "GITLAB_MCP_IMAGE")
    if not all(values.get(k) for k in keys):
        return None
    url = urlparse(values["GITLAB_URL"])
    if url.scheme != "https" or not url.hostname or url.path not in ("", "/") or url.username or url.password:
        sys.exit("render.py: GITLAB_URL must be https://<host> with no path or credentials")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", values["GITLAB_TOKEN_SECRET_NAME"]):
        sys.exit("render.py: GITLAB_TOKEN_SECRET_NAME must be a Secret name")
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
    # Open-source GitLab MCP server (@zereight/mcp-gitlab 3.0.0, built from the pinned lockfile in
    # scripts/real-tools/gitlab-image), GITLAB_PERMISSION_MODE=readonly (3.x removed GITLAB_READ_ONLY_MODE and refuses
    # to start with it), streamable HTTP behind a bearer only the gateway holds. The token should be read_api only
    # (docs/REAL-TOOLS.md, BACKLOG RT-04); it is only in the Secret, never in a manifest.
    # The server's DNS-rebinding guard answers 403 to an unknown Host header. agentgateway forwards the client's Host
    # (the gateway's public name, lab finding 2026-11-28), so that name and the Service names are allowed.
    svc = f"{GITLAB_SERVER}.{ns}.svc"
    env, suffix = need(kro, "ENV", "GATEWAY_DNS_SUFFIX")
    allowed_hosts = ",".join([f"uk8s-{env}.{suffix}", GITLAB_SERVER, f"{GITLAB_SERVER}.{ns}", svc, svc + ".cluster.local"])
    pod = {"metadata": {"labels": labels(GITLAB_SERVER)},
           "spec": {"serviceAccountName": GITLAB_SERVER, "automountServiceAccountToken": False,
                    "securityContext": pod_security(),
                    "containers": [{"name": "mcp", "image": values["GITLAB_MCP_IMAGE"], "imagePullPolicy": "IfNotPresent",
                                    "env": [{"name": "GITLAB_API_URL", "value": f"https://{host}/api/v4"},
                                            {"name": "GITLAB_PERMISSION_MODE", "value": "readonly"},
                                            {"name": "GITLAB_TOOLSETS", "value": GITLAB_TOOLSETS},
                                            {"name": "GITLAB_DENIED_TOOLS_REGEX", "value": GITLAB_DENIED_TOOLS},
                                            {"name": "GITLAB_DISABLE_VERSION_CHECK", "value": "true"},
                                            {"name": "STREAMABLE_HTTP", "value": "true"},
                                            {"name": "MCP_ALLOWED_HOSTS", "value": allowed_hosts},
                                            {"name": "HOST", "value": "0.0.0.0"},
                                            {"name": "PORT", "value": str(GITLAB_PORT)},
                                            {"name": "HOME", "value": "/tmp"},
                                            {"name": "GITLAB_PERSONAL_ACCESS_TOKEN", "valueFrom": {"secretKeyRef": {
                                                "name": values["GITLAB_TOKEN_SECRET_NAME"], "key": "token"}}},
                                            {"name": "STREAMABLE_HTTP_AUTH_TOKEN", "valueFrom": {"secretKeyRef": {
                                                "name": GITLAB_BEARER_SECRET_NAME, "key": "bearer"}}}],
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
    # Its own name: the Kubernetes server's uk8s-gateway-real-tools stays as it is (NetworkPolicies are a union, and
    # re-applying that name with only this server would drop the Kubernetes server's entry).
    egress_policy = gateway_egress(gateway_ns, label, [GITLAB_SERVER])
    egress_policy["metadata"]["name"] = "uk8s-gateway-real-tools-gitlab"
    egress_policy["metadata"]["labels"] = labels("uk8s-gateway-real-tools-gitlab")
    items.append(egress_policy)
    return items


def gitlab_stack(kro, values, stack_gateway=None):
    """The GitLab server for a chart-built stack (catalog-up.sh step gitlab). The app listener has no egress
    NetworkPolicy there, so a standalone egress allow would isolate it and cut every other upstream (live 2026-11-29:
    uk8s-gateway-real-tools-gitlab left the listener only uk8s-tools-gitlab, and every agent route answered 503
    "Connect: deadline has elapsed" towards the kagent controller, so all seven self-tests failed). Same rule as
    k8s_stack."""
    items = [item for item in gitlab(kro, values) if item["metadata"]["name"] != "uk8s-gateway-real-tools-gitlab"]
    if stack_gateway:
        # Defect C9 (live 2026-11-29): the release's readiness gateway (helm test tools hook) reaches the server too,
        # as it does the Kubernetes tool (k8s_stack); without it in the mesh and network allow lists the hook only ever
        # saw an error status and helm test failed after its deadline.
        gateway_ns, account, trust, label, tools_host = need(stack_gateway, "GATEWAY_NAMESPACE", "GATEWAY_SERVICE_ACCOUNT",
                                                             "TRUST_DOMAIN", "GATEWAY_POD_LABEL", "TOOLS_HOST")
        # The server's DNS-rebinding guard compares the whole Host header (port included) and answered 403 to the
        # readiness host and to the per-server tool host agents call (<server>.uk8s-<ENV>.<suffix>:<port>, STACK-14).
        env, suffix = need(kro, "ENV", "GATEWAY_DNS_SUFFIX")
        per_server = f"{GITLAB_SERVER}.uk8s-{env}.{suffix}"
        extra = [tools_host, per_server]
        origin = urlparse(kro.get("SELF_TEST_AGENT_ORIGIN", ""))
        if origin.port:
            extra += [f"{per_server}:{origin.port}", f"uk8s-{env}.{suffix}:{origin.port}"]
        for item in items:
            if item["kind"] == "Deployment" and item["metadata"]["name"] == GITLAB_SERVER:
                for var in item["spec"]["template"]["spec"]["containers"][0]["env"]:
                    if var["name"] == "MCP_ALLOWED_HOSTS":
                        hosts = var["value"].split(",")
                        var["value"] = ",".join(hosts + [h for h in extra if h not in hosts])
        for item in items:
            name = item["metadata"]["name"]
            if item["kind"] == "AuthorizationPolicy" and name == "uk8s-allow-gateway":
                item["spec"]["rules"][0]["from"][0]["source"]["principals"].insert(0, f"{trust}/ns/{gateway_ns}/sa/{account}")
            if item["kind"] == "NetworkPolicy" and name == "uk8s-tool-flows":
                item["spec"]["ingress"][0]["from"].insert(0, {
                    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": gateway_ns}},
                    "podSelector": {"matchLabels": {"app.kubernetes.io/name": label}}})
    return items


def gitlab_backend_auth(matrix):
    """The gateway's credential for the GitLab server, one policy per granted agent namespace: it targets the
    AgentgatewayBackend the SecureAgent RGD generates for the grant and sends the bearer from the Secret install.sh
    created there (key Authorization). Its other policies on that backend (MCP tool authorization) stay the RGD's."""
    items = []
    for row in matrix["grants"]:
        if row["server"] != GITLAB_SERVER:
            continue
        ns = row["namespace"]
        if not NAME.match(ns) or row.get("server_namespace") != GITLAB_NAMESPACE:
            sys.exit(f"render.py: GitLab grant row for {ns} must name server_namespace {GITLAB_NAMESPACE}")
        items.append({"apiVersion": "agentgateway.dev/v1alpha1", "kind": "AgentgatewayPolicy",
                      "metadata": {"name": GITLAB_BACKEND_AUTH, "namespace": ns,
                                   "labels": labels(GITLAB_BACKEND_AUTH, {"uk8s.io/real-tool": GITLAB_SERVER})},
                      "spec": {"targetRefs": [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend", "name": GITLAB_SERVER}],
                               "backend": {"auth": {"secretRef": {"name": GITLAB_BACKEND_AUTH}}}}})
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
    elif len(argv) == 2 and argv[0] == "k8s-bindings":
        emit(k8s_bindings(argv[1].split(",")))
    elif len(argv) == 2 and argv[0] == "k8s-stale":
        # Print the exact binding identity and version for each conditional delete.
        doc = json.load(sys.stdin)
        for meta in stale_bindings(doc["bindings"], doc["namespaces"], argv[1].split(",")):
            print(meta["namespace"], meta["name"], meta["uid"], meta["resourceVersion"], sep="\t")
    elif len(argv) == 4 and argv[0] == "grants":
        emit(grants(settings(argv[1]), json.load(open(argv[2], encoding="utf-8")), set(argv[3].split(","))))
    elif len(argv) == 2 and argv[0] == "gitlab-backend-auth":
        emit(gitlab_backend_auth(json.load(open(argv[1], encoding="utf-8"))))
    elif (len(argv) == 3 and argv[0] in ("gitlab", "gitlab-stack")) or (len(argv) == 4 and argv[0] == "gitlab-stack"):
        values = gitlab_settings(argv[2])
        if not values:
            sys.exit("render.py: GitLab is not configured (docs/REAL-TOOLS.md)")
        if argv[0] == "gitlab-stack":
            emit(gitlab_stack(settings(argv[1]), values, settings(argv[3]) if len(argv) == 4 else None))
        else:
            emit(gitlab(settings(argv[1]), values))
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
