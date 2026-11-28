#!/usr/bin/env python3
"""Optional lab step "http-hops": close two plain-HTTP hops by transforming the live (or rendered) RGDs.

  render.py lab-platform  < LabPlatform RGD JSON  > RGD JSON   JWKS served over HTTPS (8443, lab CA), fetched by the
                                                               agentgateway controller through a TLS backend that
                                                               trusts only the lab CA; the PERMISSIVE port exception
                                                               and the source-free allow rule are dropped
  render.py secure-agent [--jwks] [--a2a]  < SecureAgent RGD JSON > RGD JSON
        --jwks  every remote JWKS URL becomes a backendRef to that TLS backend (cross-namespace, one ReferenceGrant per
                agent namespace in the gateway namespace)
        --a2a   the agent route's backend becomes the kagent controller Service (agentgateway's Istio integration then
                originates mesh mTLS to the controller's sidecar), with one ReferenceGrant per agent namespace in the
                kagent namespace

Input and output are a whole ResourceGraphDefinition as JSON (kubectl get rgd -o json). The transform is idempotent
and refuses an RGD it does not recognise. Lab evidence: evidence/http-hops.md.
"""
import copy
import json
import sys

MARK = "uk8s.io/http-hops"
JWKS_BACKEND = "uk8s-platform-jwks"
JWKS_PORT = 8443
JWKS_SECRET = "uk8s-platform-jwks-tls"
CA_CONFIGMAP = "uk8s-lab-ca"
JWKS_PATH = "/jwks.json"
GATEWAY_NAMESPACE = "uk8s-platform-gateway"
# TLS 1.2+ static file server for /jwks; the key and certificate come from the serving Secret (never printed).
TLS_SERVER = ("import functools,http.server as h,ssl;"
              "s=h.ThreadingHTTPServer(('',%d),functools.partial(h.SimpleHTTPRequestHandler,directory='/jwks'));"
              "c=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);c.minimum_version=ssl.TLSVersion.TLSv1_2;"
              "c.load_cert_chain('/tls/tls.crt','/tls/tls.key');s.socket=c.wrap_socket(s.socket,server_side=True);"
              "s.serve_forever()" % JWKS_PORT)


def die(msg):
    print("render.py: " + msg, file=sys.stderr)
    sys.exit(2)


def nodes(rgd):
    return rgd["spec"]["resources"]


def node(rgd, node_id):
    for n in nodes(rgd):
        if n.get("id") == node_id:
            return n
    die("RGD %s has no node %s" % (rgd["metadata"].get("name"), node_id))


def has(rgd, node_id):
    return any(n.get("id") == node_id for n in nodes(rgd))


def insert_after(rgd, after_id, new):
    res = nodes(rgd)
    idx = next(i for i, n in enumerate(res) if n.get("id") == after_id)
    res.insert(idx + 1, new)


def lab_platform(rgd):
    if rgd["metadata"].get("name") != "uk8s-lab-platform":
        die("expected the uk8s-lab-platform RGD")
    if has(rgd, "jwksBackend"):
        return rgd
    dep = node(rgd, "jwksDeployment")["template"]
    pod = dep["spec"]["template"]
    pod["metadata"].setdefault("annotations", {})
    # The controller that fetches the keys is outside the mesh: TLS ends in the JWKS container, not the sidecar.
    pod["metadata"]["annotations"]["traffic.sidecar.istio.io/excludeInboundPorts"] = str(JWKS_PORT)
    pod["metadata"]["annotations"][MARK] = "jwks-https"
    spec = pod["spec"]
    (c,) = [c for c in spec["containers"] if c["name"] == "jwks"]
    if "http.server" not in " ".join(c.get("command", [])):
        die("unexpected JWKS container command")
    c["command"] = ["python", "-I", "-c", TLS_SERVER]
    c["ports"] = [{"containerPort": JWKS_PORT, "name": "https"}]
    c["volumeMounts"] = [m for m in c.get("volumeMounts", []) if m["name"] != "tls"] + [
        {"name": "tls", "mountPath": "/tls", "readOnly": True}]
    c["readinessProbe"] = {"tcpSocket": {"port": JWKS_PORT}, "periodSeconds": 10}
    # A Secret volume by name only: the key never leaves the Secret.
    volume = {"name": "tls"}
    volume["secret"] = {"defaultMode": 0o440, "items": [{"key": "tls.crt", "path": "tls.crt"}, {"key": "tls.key", "path": "tls.key"}]}
    volume["secret"]["secretName"] = JWKS_SECRET
    spec["volumes"] = [v for v in spec.get("volumes", []) if v["name"] != "tls"] + [volume]
    spec["securityContext"]["fsGroup"] = spec["securityContext"].get("runAsUser", 10001)
    svc = node(rgd, "jwksService")["template"]
    svc["spec"]["ports"] = [{"name": "https", "port": JWKS_PORT, "targetPort": JWKS_PORT, "appProtocol": "https"}]
    pol = node(rgd, "jwksNetworkAllow")["template"]
    for rule in pol["spec"]["ingress"]:
        rule["ports"] = [{"port": JWKS_PORT, "protocol": "TCP"}]
    rgd["spec"]["resources"] = [n for n in nodes(rgd) if n.get("id") not in ("jwksPeerException", "jwksAllowKeys")]
    ns = svc["metadata"]["namespace"]
    host = "%s.%s.svc.cluster.local" % (JWKS_BACKEND, GATEWAY_NAMESPACE)
    insert_after(rgd, "jwksService", {"id": "jwksBackend", "template": {
        "apiVersion": "agentgateway.dev/v1alpha1", "kind": "AgentgatewayBackend",
        "metadata": {"name": JWKS_BACKEND, "namespace": ns,
                     "labels": {"app.kubernetes.io/name": JWKS_BACKEND, MARK: "jwks-https"}},
        "spec": {"static": {"host": host, "port": JWKS_PORT},
                 "policies": {"tls": {"sni": host,
                                      "caCertificateRefs": [{"kind": "ConfigMap", "name": CA_CONFIGMAP, "key": "ca.crt"}]}}}}})
    return rgd


def jwks_ref():
    return {"remote": {"backendRef": {"group": "agentgateway.dev", "kind": "AgentgatewayBackend", "name": JWKS_BACKEND,
                                      "namespace": GATEWAY_NAMESPACE},
                       "jwksPath": JWKS_PATH,
                       # Reading the grant orders it before the policies that need it.
                       "cacheDuration": '${jwksGrant.metadata.name != "" ? "5m" : "5m"}'}}


def swap_jwks(value, count):
    if isinstance(value, dict):
        remote = value.get("remote")
        if set(value) == {"remote"} and isinstance(remote, dict) and set(remote) == {"url"}:
            if not str(remote["url"]).endswith(JWKS_PATH):
                die("unexpected remote JWKS URL path")
            count[0] += 1
            return jwks_ref()
        return {k: swap_jwks(v, count) for k, v in value.items()}
    if isinstance(value, list):
        return [swap_jwks(v, count) for v in value]
    return value


def secure_agent(rgd, jwks, a2a):
    if rgd["metadata"].get("name") != "uk8s-secure-agent":
        die("expected the uk8s-secure-agent RGD")
    if jwks and not has(rgd, "jwksGrant"):
        count = [0]
        for n in nodes(rgd):
            if "template" in n:
                n["template"] = swap_jwks(n["template"], count)
        if count[0] == 0:
            die("no remote JWKS URL found")
        insert_after(rgd, "agentNamespace", {"id": "jwksGrant", "template": {
            "apiVersion": "gateway.networking.k8s.io/v1beta1", "kind": "ReferenceGrant",
            "metadata": {"name": '${"uk8s-jwks-" + agentNamespace.metadata.name}', "namespace": GATEWAY_NAMESPACE,
                         "labels": {MARK: "jwks-https"}},
            "spec": {"from": [{"group": "agentgateway.dev", "kind": "AgentgatewayPolicy",
                               "namespace": "${agentNamespace.metadata.name}"}],
                     "to": [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend", "name": JWKS_BACKEND}]}}})
    if a2a and not has(rgd, "a2aGrant"):
        static = node(rgd, "agentBackend")["template"]["spec"].get("static") or die("agentBackend is not static")
        parts = static["host"].split(".")
        if len(parts) < 2 or static.get("port") != 8083:
            die("unexpected kagent controller address")
        svc, ns = parts[0], parts[1]
        route = node(rgd, "agentRoute")["template"]
        for rule in route["spec"]["rules"]:
            rule["backendRefs"] = [{"group": "", "kind": "Service", "name": svc, "namespace": ns, "port": 8083,
                                    "weight": 1}]
        route["metadata"].setdefault("labels", {})[MARK] = "a2a-mesh"
        insert_after(rgd, "agentNamespace", {"id": "a2aGrant", "template": {
            "apiVersion": "gateway.networking.k8s.io/v1beta1", "kind": "ReferenceGrant",
            "metadata": {"name": '${"uk8s-a2a-" + agentNamespace.metadata.name}', "namespace": ns,
                         "labels": {MARK: "a2a-mesh"}},
            "spec": {"from": [{"group": "gateway.networking.k8s.io", "kind": "HTTPRoute",
                               "namespace": "${agentNamespace.metadata.name}"}],
                     "to": [{"group": "", "kind": "Service", "name": svc}]}}})
    return rgd


def clean(rgd):
    """Keep only what an apply needs (drops status and server-set metadata)."""
    meta = rgd.get("metadata", {})
    return {"apiVersion": rgd["apiVersion"], "kind": rgd["kind"],
            "metadata": {k: meta[k] for k in ("name", "labels", "annotations") if k in meta},
            "spec": rgd["spec"]}


def keep(rgd, live):
    """Re-apply whatever this step already did to the live RGD of the same name, so a plain re-install (install.sh,
    lab.sh) does not silently undo it: the live policies would then point at a backend the re-install deletes."""
    live_ids = {n.get("id") for n in (live.get("spec") or {}).get("resources", [])}
    name = rgd["metadata"].get("name")
    if name == "uk8s-lab-platform" and "jwksBackend" in live_ids:
        return lab_platform(rgd)
    if name == "uk8s-secure-agent" and live_ids & {"jwksGrant", "a2aGrant"}:
        return secure_agent(rgd, "jwksGrant" in live_ids, "a2aGrant" in live_ids)
    return rgd


def main(argv):
    if not argv or argv[0] not in ("lab-platform", "secure-agent", "keep"):
        die("usage: render.py lab-platform | secure-agent [--jwks] [--a2a] | keep LIVE_RGD_JSON  (RGD on stdin)")
    if argv[0] == "keep":
        # The filled RGD as YAML (or JSON) on stdin; the live RGD's JSON as the argument ("{}" when there is none).
        import yaml
        rgd = yaml.safe_load(sys.stdin.read())
        live = json.loads(argv[1]) if len(argv) > 1 and argv[1].strip() else {}
        out = keep(rgd, live)
        json.dump(out if out is rgd else clean(out), sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
        return
    rgd = copy.deepcopy(json.load(sys.stdin))
    if argv[0] == "lab-platform":
        out = lab_platform(rgd)
    else:
        jwks, a2a = "--jwks" in argv[1:], "--a2a" in argv[1:]
        if not (jwks or a2a):
            die("secure-agent needs --jwks and/or --a2a")
        out = secure_agent(rgd, jwks, a2a)
    json.dump(clean(out), sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main(sys.argv[1:])
