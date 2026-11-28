#!/usr/bin/env python3
"""Live check of the app listener to kagent controller mutual TLS on a chart-built stack (STACK-16).

  python3 -I scripts/stack/controller_mtls_check.py --context kind-NAME [--out FILE] [--app NS/SA] [--stack NS/SA]

Reads only (GETs through the API server; no exec in kagent, nothing written in the cluster):
  1. the controller pod carries an Istio sidecar (istio-proxy) and is Ready;
  2. AuthorizationPolicy kagent/uk8s-a2a-gateway-only is DENY on /agents/* for every principal but the app listener's
     and the stack gateway's;
  3. every agent route (catalog SecureAgents and the readiness agent) names the controller Service, not a static host;
  4. plaintext negative: an agent card on /agents/... straight to the controller's 8083 through the API server's pod
     proxy (outside the mesh) is refused by the sidecar (403 RBAC); positive control: /health on the same pod and port
     answers (the rule covers /agents/* only);
  5. the controller's sidecar counted mutual-TLS traffic from the app listener's identity (run after the front door).
Prints one line per check and a JSON packet with outcomes only (no addresses, tokens or bodies beyond 120 characters).
Exit 0 every check met, 1 any not met, 2 refused (context, memory).
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

POLICY = "uk8s-a2a-gateway-only"
SERVICE = "kagent-controller"


def free_gib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // (1024 * 1024)
    return 0


def kubectl(ctx, args, timeout=60):
    p = subprocess.run(["kubectl", "--context", ctx] + args, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + (p.stderr if p.returncode else "")


def kjson(ctx, args):
    code, out = kubectl(ctx, args + ["-o", "json"])
    if code:
        raise SystemExit("controller-mtls: kubectl %s failed: %s" % (" ".join(args[:3]), out.strip()[:200]))
    return json.loads(out)


def count_mtls(text, principal):
    total = 0.0
    for line in text.splitlines():
        if (line.startswith(("istio_requests_total{", "istio_tcp_connections_opened_total{")) and 'reporter="destination"'
                in line and 'connection_security_policy="mutual_tls"' in line and 'source_principal="%s"' % principal in line):
            total += float(line.rsplit(" ", 1)[1])
    return total


def sidecar(pod):
    names = [c["name"] for c in pod["spec"].get("containers", []) + pod["spec"].get("initContainers", [])]
    return "istio-proxy" in names


def policy_ok(policy, principals):
    spec = policy.get("spec", {})
    if spec.get("action") != "DENY":
        return False, "action %s" % spec.get("action")
    for rule in spec.get("rules", []):
        sources = [s.get("source", {}) for s in rule.get("from", [])]
        paths = [p for op in rule.get("to", []) for p in op.get("operation", {}).get("paths", [])]
        if "/agents/*" in paths and any(sorted(s.get("notPrincipals", [])) == sorted(principals) for s in sources):
            return True, "DENY /agents/* unless %s" % ", ".join(principals)
    return False, "no DENY rule on /agents/* with exactly the two gateway principals"


def agent_routes(routes):
    """(name, backend kinds) for every HTTPRoute whose path is an agent path (/agents/<ns>/<agent>/)."""
    out = []
    for r in routes:
        for rule in r.get("spec", {}).get("rules", []):
            if any(str(m.get("path", {}).get("value", "")).startswith("/agents/") for m in rule.get("matches", [])):
                kinds = ["%s/%s" % (b.get("kind", "Service"), b.get("name")) for b in rule.get("backendRefs", [])]
                out.append(("%s/%s" % (r["metadata"]["namespace"], r["metadata"]["name"]), kinds,
                            rule["matches"][0]["path"]["value"]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--context", required=True)
    ap.add_argument("--out")
    ap.add_argument("--trust-domain", default="cluster.local")
    ap.add_argument("--app", default="uk8s-stack-app/uk8s-stack-app", help="app listener NAMESPACE/SERVICEACCOUNT")
    ap.add_argument("--stack", default="ate-system/uk8s-stack-gateway", help="stack gateway NAMESPACE/SERVICEACCOUNT")
    a = ap.parse_args(argv)
    if not a.context.startswith("kind-") or a.context == "kind-kagent-lab":
        print("controller-mtls: refusing context %s (a chart-built kind cluster only)" % a.context)
        return 2
    if free_gib() < 5:
        print("controller-mtls: refused, under 5 GiB of memory free")
        return 2
    ctx = a.context
    app = "%s/ns/%s/sa/%s" % ((a.trust_domain,) + tuple(a.app.split("/", 1)))
    stack = "%s/ns/%s/sa/%s" % ((a.trust_domain,) + tuple(a.stack.split("/", 1)))
    checks = []

    def check(name, met, note):
        checks.append({"id": name, "met": bool(met), "note": note})

    pods = kjson(ctx, ["get", "pods", "-n", "kagent", "-l", "app.kubernetes.io/name=kagent,app.kubernetes.io/component=controller"])["items"]
    pod = next((p for p in pods if p["status"].get("phase") == "Running"), None)
    ready = bool(pod) and all(c.get("ready") for c in pod["status"].get("containerStatuses", []))
    check("controller-sidecar", pod is not None and sidecar(pod) and ready,
          "controller pod %s, sidecar %s" % ("Ready" if ready else "not Ready", "present" if pod and sidecar(pod) else "MISSING"))
    code, out = kubectl(ctx, ["get", "authorizationpolicy", "-n", "kagent", POLICY, "-o", "json"])
    # Istio AuthorizationPolicy principals are written without the spiffe:// prefix.
    ok, note = policy_ok(json.loads(out), [app, stack]) if code == 0 else (False, "missing")
    check("authorization-policy", ok, note)
    routes = agent_routes(kjson(ctx, ["get", "httproute", "-A"])["items"])
    bad = [n for n, kinds, _ in routes if kinds != ["Service/%s" % SERVICE]]
    check("agent-routes-to-service", routes and not bad,
          "%d agent routes, %d name the controller Service%s" % (len(routes), len(routes) - len(bad),
                                                                   "; static: %s" % ", ".join(bad) if bad else ""))
    if pod:
        name = pod["metadata"]["name"]
        path = next((p for n, _, p in routes if not n.startswith("ate-system/")), "/agents/kagent/uk8s-stack-test-agent/")
        code, out = kubectl(ctx, ["get", "--raw", "/api/v1/namespaces/kagent/pods/%s:8083/proxy%s.well-known/agent-card.json"
                                  % (name, path)])
        check("plaintext-a2a-refused", code != 0 and "RBAC" in out,
              "403 RBAC: access denied" if code != 0 and "RBAC" in out else "answered (exit %d): %s" % (code, out.strip()[:120]))
        code, out = kubectl(ctx, ["get", "--raw", "/api/v1/namespaces/kagent/pods/%s:8083/proxy/health" % name])
        check("plaintext-health-control", code == 0, "answered" if code == 0 else "not answered: %s" % out.strip()[:120])
        code, out = kubectl(ctx, ["get", "--raw", "/api/v1/namespaces/kagent/pods/%s:15090/proxy/stats/prometheus" % name])
        n = count_mtls(out, "spiffe://" + app) if code == 0 else 0
        check("app-listener-mtls-counted", n > 0, "controller sidecar mutual_tls from the app listener identity: %d" % n)
    packet = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "checks": checks,
              "result": "PASS" if all(c["met"] for c in checks) else "FAIL"}
    for c in checks:
        print("controller-mtls: %-28s %s  %s" % (c["id"], "ok" if c["met"] else "NOT MET", c["note"]))
    print("controller-mtls: %s" % packet["result"])
    if a.out:
        Path(a.out).write_text(json.dumps(packet, indent=1) + "\n", encoding="utf-8")
    return 0 if packet["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
