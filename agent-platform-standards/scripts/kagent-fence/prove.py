#!/usr/bin/env python3
"""Live proof for kagent-fence (policies/network/kagent-fence.yaml) on the lab cluster. Standard library only.

  python3 scripts/kagent-fence/prove.py --phase before|after [--context kind-kagent-lab] [--out FILE] [--profile lab|chart]

--profile chart (STACK-15): a cluster built by scripts/stack/up.sh, where the fence is part of the uk8s-agent-stack
release (hardening.kagentFence): kagent pods carry app.kubernetes.io/instance=substrate, kagent-tools is not installed
(its cells are left out when its Service is absent) and PostgreSQL is Substrate's, in ate-system.

A probe pod with no token and no mesh identity (namespace uk8s-fence-probe) calls each fenced kagent destination:
controller /health, controller /api/agents, an agent's A2A card through the controller, the UI, kagent-tools (MCP
initialize), the tools metrics port and Postgres (an SSLRequest: Postgres answers one byte). before: every destination
answers (the finding). after: every destination is DROPPED (timeout), then, as the matched positive control, a temporary
policy kagent-fence-probe-open admits the probe namespace only and the same pod reaches the same destinations again, so
the NetworkPolicy is what decides; the temporary policy is deleted by name and one destination is re-probed closed.
after also checks, from the host: kubectl port-forward to the UI still works, the UI still reaches the controller
(/api/agents through the UI), and the kagent pods stay Ready with no new restarts.
Writes a JSON packet with outcomes only (no IP addresses, no bodies beyond 120 characters, no tokens: none are used).
Exit 0 every expectation met, 1 any not met, 2 refused (context, memory).
"""
import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE_NS = "uk8s-fence-probe"
OPEN_POLICY = "uk8s-kagent-fence-probe-open"
PYTHON_IMAGE = ("docker.io/library/python:3.14.10-alpine3.23"
                "@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8")
C = "http://kagent-controller.kagent.svc.cluster.local:8083"
DESTINATIONS = [
    ("controller-health", "http", "GET", C + "/health", "none"),
    ("controller-api", "http", "GET", C + "/api/agents", "none"),
    ("controller-a2a-card", "http", "GET",
     C + "/api/a2a/uk8s-platform-hello/uk8s-platform-hello-agent/.well-known/agent.json", "none"),
    ("ui", "http", "GET", "http://kagent-ui.kagent.svc.cluster.local:8080/", "none"),
    ("tools-mcp", "http", "POST", "http://kagent-tools.kagent.svc.cluster.local:8084/mcp", "mcp-init"),
    ("tools-metrics", "http", "GET", "http://kagent-tools-metrics.kagent.svc.cluster.local:8085/metrics", "none"),
    ("postgres", "pg", "", "kagent-postgresql.kagent.svc.cluster.local:5432", ""),
]
KAGENT_PODS = "app.kubernetes.io/instance=kagent"
CHART_DESTINATIONS = [
    ("controller-health", "http", "GET", C + "/health", "none"),
    ("controller-api", "http", "GET", C + "/api/agents", "none"),
    ("controller-a2a-card", "http", "GET", C + "/api/a2a/kagent/uk8s-stack-test-agent/.well-known/agent.json", "none"),
    ("ui", "http", "GET", "http://kagent-ui.kagent.svc.cluster.local:8080/", "none"),
    ("tools-mcp", "http", "POST", "http://kagent-tools.kagent.svc.cluster.local:8084/mcp", "mcp-init"),
    ("postgres", "pg", "", "postgres.ate-system.svc.cluster.local:5432", ""),
]
PROFILES = {
    "lab": {"destinations": DESTINATIONS, "pods": {"app.kubernetes.io/instance": "kagent"}},
    "chart": {"destinations": CHART_DESTINATIONS,
              "pods": {"app.kubernetes.io/instance": "substrate", "app.kubernetes.io/name": "kagent"}},
}


def selector(labels):
    return ",".join("%s=%s" % kv for kv in sorted(labels.items()))

IN_POD = r'''
import json, socket, sys, time, urllib.request, urllib.error
kind, method, url, body = sys.argv[1:5]
start = time.time(); r = {"outcome": "error", "status": 0, "body": ""}
try:
    if kind == "pg":
        host, port = url.rsplit(":", 1)
        s = socket.create_connection((host, int(port)), timeout=6)
        s.settimeout(6); s.sendall(b"\x00\x00\x00\x08\x04\xd2\x16\x2f")
        b = s.recv(1); s.close()
        r.update(outcome="answered" if b in (b"N", b"S") else "other", body=b.decode("latin-1"))
    else:
        data = None; h = {"Accept": "application/json, text/event-stream"}
        if body == "mcp-init":
            data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion":
                "2025-06-18", "capabilities": {}, "clientInfo": {"name": "uk8s-fence", "version": "1"}}}).encode()
            h["Content-Type"] = "application/json"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method), timeout=6) as x:
                r.update(outcome="http", status=x.status, body=x.read(120).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            r.update(outcome="http", status=e.code, body=e.read(120).decode("utf-8", "replace"))
except Exception as e:
    reason = getattr(e, "reason", e)
    n = type(reason).__name__
    r["outcome"] = "timeout" if n in ("timeout", "TimeoutError") else ("refused" if n == "ConnectionRefusedError" else
                   ("reset" if n in ("ConnectionResetError", "RemoteDisconnected") else "error-" + n))
r["ms"] = int((time.time() - start) * 1000)
print(json.dumps(r))
'''


def run(ctx, args, data=None, timeout=120, check=False):
    p = subprocess.run(["kubectl", "--context", ctx] + args, input=data, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise SystemExit("kagent-fence prove: kubectl %s failed: %s" % (" ".join(args[:3]), p.stderr.strip()[:300]))
    return p.returncode, p.stdout


def free_gib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // (1024 * 1024)
    return 0


def probe_manifest():
    pod = {"apiVersion": "v1", "kind": "Pod",
           "metadata": {"name": "probe", "namespace": PROBE_NS,
                        "labels": {"app.kubernetes.io/name": "uk8s-fence-probe",
                                   "app.kubernetes.io/part-of": "uk8s-kagent-fence",
                                   "sidecar.istio.io/inject": "false"}},
           "spec": {"automountServiceAccountToken": False, "terminationGracePeriodSeconds": 1,
                    "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
                    "containers": [{"name": "probe", "image": PYTHON_IMAGE, "command": ["sleep", "3600"],
                                    "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                                        "capabilities": {"drop": ["ALL"]}},
                                    "resources": {"limits": {"memory": "64Mi", "cpu": "200m"}}}]}}
    ns = {"apiVersion": "v1", "kind": "Namespace",
          "metadata": {"name": PROBE_NS, "labels": {"app.kubernetes.io/name": PROBE_NS,
                                                    "app.kubernetes.io/part-of": "uk8s-kagent-fence",
                                                    # the namespace guard (uk8s-agent-namespace-guard) needs these;
                                                    # the probe pod itself opts out of injection: no mesh identity
                                                    "istio.io/rev": "1-31", "uk8s.io/mesh": "enabled",
                                                    "pod-security.kubernetes.io/audit": "restricted",
                                                    "pod-security.kubernetes.io/warn": "restricted"}}}
    return json.dumps({"apiVersion": "v1", "kind": "List", "items": [ns, pod]})


def open_policy(pods=None):
    pods = pods or {"app.kubernetes.io/instance": "kagent"}
    return json.dumps({"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
                       "metadata": {"name": OPEN_POLICY, "namespace": "kagent",
                                    "labels": {"app.kubernetes.io/name": OPEN_POLICY,
                                               "app.kubernetes.io/part-of": "uk8s-kagent-fence"}},
                       "spec": {"podSelector": {"matchLabels": pods},
                                "policyTypes": ["Ingress"],
                                "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {
                                    "kubernetes.io/metadata.name": PROBE_NS}}}]}]}})


def probe(ctx, dest):
    _, kind, method, url, body = dest
    code, out = run(ctx, ["exec", "-n", PROBE_NS, "probe", "-c", "probe", "--", "python", "-I", "-c", IN_POD,
                          kind, method or "-", url, body or "-"], timeout=60)
    try:
        r = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        r = {"outcome": "exec-failed", "status": 0, "body": ""}
    r["body"] = r.get("body", "")[:120]
    return r


def reached(r):
    return r["outcome"] in ("http", "answered")


def pods_state(ctx, pods=KAGENT_PODS):
    _, out = run(ctx, ["get", "pods", "-n", "kagent", "-l", pods, "-o", "json"], check=True)
    state = {}
    for p in json.loads(out)["items"]:
        ready = all(c.get("ready") for c in p["status"].get("containerStatuses", []))
        restarts = sum(c.get("restartCount", 0) for c in p["status"].get("containerStatuses", []))
        state[p["metadata"]["labels"].get("app.kubernetes.io/component") or p["metadata"]["labels"]["app.kubernetes.io/name"]] = {
            "ready": ready, "restarts": restarts}
    return state


def host_checks(ctx):
    """Port-forward from the host to the UI, then the UI's own call to the controller (/api/agents)."""
    port = 18495
    pf = subprocess.Popen(["kubectl", "--context", ctx, "-n", "kagent", "port-forward", "svc/kagent-ui",
                           "%d:8080" % port], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = {}
    try:
        for _ in range(30):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.5)
        for name, path in (("port-forward-ui", "/"), ("ui-to-controller", "/api/agents")):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=15) as x:
                    out[name] = {"outcome": "http", "status": x.status}
            except urllib.error.HTTPError as e:
                out[name] = {"outcome": "http", "status": e.code}
            except Exception as e:  # noqa: BLE001
                out[name] = {"outcome": "error-" + type(e).__name__, "status": 0}
    finally:
        pf.terminate()
        pf.wait(timeout=10)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=("before", "after"), required=True)
    ap.add_argument("--context", default="kind-kagent-lab")
    ap.add_argument("--out")
    ap.add_argument("--profile", choices=sorted(PROFILES), default="lab")
    a = ap.parse_args()
    if not a.context.startswith("kind-"):
        print("kagent-fence prove: refusing context %s" % a.context)
        return 2
    if free_gib() < 5:
        print("kagent-fence prove: refused, under 5 GiB of memory free")
        return 2
    ctx = a.context
    profile = PROFILES[a.profile]
    pods = selector(profile["pods"])
    _, svcs = run(ctx, ["get", "service", "-n", "kagent", "-o", "jsonpath={.items[*].metadata.name}"])
    destinations = [d for d in profile["destinations"] if not d[3].startswith("http://kagent-tools")
                    or "kagent-tools" in svcs.split()]
    packet = {"phase": a.phase, "profile": a.profile, "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "free_gib": free_gib(), "cells": [], "host": {}, "pods_before": pods_state(ctx, pods)}
    _, pol = run(ctx, ["get", "networkpolicy", "-n", "kagent", "-o", "jsonpath={.items[*].metadata.name}"])
    packet["kagent_policies"] = pol.split()
    ok = True
    try:
        run(ctx, ["apply", "-f", "-"], data=probe_manifest(), check=True)
        run(ctx, ["wait", "-n", PROBE_NS, "--for=condition=Ready", "pod/probe", "--timeout=180s"], timeout=200, check=True)
        for dest in destinations:
            r = probe(ctx, dest)
            want = "reach" if a.phase == "before" else "drop"
            met = reached(r) if want == "reach" else r["outcome"] == "timeout"
            # Redacted like the matrix: the port only, never the observed Service host (public-safety check).
            cell = {"id": "fence-%s" % dest[0], "destination": "%s port %s" % (dest[0], dest[3].rsplit(":", 1)[-1].split("/")[0]),
                    "expected": want,
                    "observed": r, "met": met}
            if a.phase == "after":
                cell["note"] = "a drop has no decision event; the positive control below decides"
            packet["cells"].append(cell)
            ok &= met
        if a.phase == "after":
            run(ctx, ["apply", "-f", "-"], data=open_policy(profile["pods"]), check=True)
            time.sleep(3)
            for dest in destinations:
                if dest[3].startswith("postgres.ate-system"):
                    continue  # Substrate's namespace: the probe-only control policy is never written there
                r = probe(ctx, dest)
                packet["cells"].append({"id": "fence-%s-control-opened" % dest[0], "expected": "reach",
                                        "observed": r, "met": reached(r),
                                        "note": "positive control: same pod, same destination, %s admits %s only" % (
                                            OPEN_POLICY, PROBE_NS)})
                ok &= reached(r)
            run(ctx, ["-n", "kagent", "delete", "networkpolicy", OPEN_POLICY, "--ignore-not-found"], check=True)
            time.sleep(3)
            r = probe(ctx, destinations[1])
            packet["cells"].append({"id": "fence-controller-api-reclosed", "expected": "drop", "observed": r,
                                    "met": r["outcome"] == "timeout"})
            ok &= r["outcome"] == "timeout"
        packet["host"] = host_checks(ctx)
        for name, r in packet["host"].items():
            if a.phase == "after":
                ok &= r["outcome"] == "http" and r["status"] < 500
        packet["pods_after"] = pods_state(ctx, pods)
        for comp, st in packet["pods_after"].items():
            before = packet["pods_before"].get(comp, {})
            ok &= st["ready"] and st["restarts"] == before.get("restarts", st["restarts"])
    finally:
        run(ctx, ["-n", "kagent", "delete", "networkpolicy", OPEN_POLICY, "--ignore-not-found"])
        run(ctx, ["delete", "namespace", PROBE_NS, "--ignore-not-found", "--timeout=120s"], timeout=150)
    packet["result"] = "PASS" if ok else "FAIL"
    out = Path(a.out) if a.out else ROOT / ("evidence/kagent-fence-probe-%s.json" % a.phase)
    out.write_text(json.dumps(packet, indent=1) + "\n", encoding="utf-8")
    for c in packet["cells"]:
        print("%-40s expected %-6s observed %-10s %s %s" % (c["id"], c["expected"], c["observed"]["outcome"],
                                                          c["observed"].get("status", ""), "ok" if c["met"] else "NOT MET"))
    print("host:", json.dumps(packet["host"]), "pods:", json.dumps(packet["pods_after"]))
    print("kagent-fence prove %s: %s" % (a.phase, packet["result"]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
