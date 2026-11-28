#!/usr/bin/env python3
"""ADM-IMP-01 proof helper (lab-hardening2): call kagent-tools (kagent's bundled MCP tool server) as the controller
would, through a host port-forward (kubectl port-forward is not subject to NetworkPolicy), and check its Kubernetes
identity with kubectl auth can-i --as. Standard library only; no token is used or printed (kagent-tools takes none).

  python3 scripts/lab-hardening2/kagent_tools_probe.py --phase before|after [--context kind-kagent-lab] [--out FILE]

before (cluster-admin): every can-i answers yes. after (uk8s-kagent-tools-least): impersonate, escalate, bind, CSR
approval, token requests, secrets, exec, pod create and any write answer no; reads answer yes. The read tools
(k8s_get_resources, k8s_get_pod_logs, k8s_get_events, k8s_describe_resource) return cluster data in both phases; a write
tool (k8s_create_resource of a ConfigMap) is refused by the API server after. Exit 0 met, 1 not met, 2 refused.
"""
import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SA = "system:serviceaccount:kagent:kagent-tools"
PORT = 18496
# (verb, resource, extra args, expected after): expected before is always yes (cluster-admin). Subresources go in
# --subresource: "kubectl auth can-i get nodes/proxy" asks about a node NAMED proxy, not the proxy subresource.
CAN_I = [
    ("impersonate", "users", [], "no"), ("impersonate", "groups", [], "no"), ("impersonate", "serviceaccounts", [], "no"),
    ("impersonate", "userextras/scopes", [], "no"), ("impersonate", "uids", [], "no"),
    ("escalate", "clusterroles", [], "no"), ("bind", "clusterroles", [], "no"),
    ("create", "clusterrolebindings", [], "no"), ("create", "rolebindings", ["-n", "kube-system"], "no"),
    ("approve", "certificatesigningrequests.certificates.k8s.io/kubernetes.io", [], "no"),
    ("create", "serviceaccounts", ["--subresource=token", "-n", "kro-system"], "no"),
    ("get", "secrets", ["-n", "kagent"], "no"), ("list", "secrets", ["-A"], "no"),
    ("create", "pods", ["-n", "kube-system"], "no"), ("create", "pods", ["--subresource=exec", "-n", "kagent"], "no"),
    ("create", "pods", ["--subresource=portforward", "-n", "kagent"], "no"), ("get", "services", ["--subresource=proxy", "-n", "kagent"], "no"),
    ("get", "nodes", ["--subresource=proxy"], "no"), ("delete", "deployments", ["-n", "kagent"], "no"),
    ("patch", "validatingadmissionpolicies.admissionregistration.k8s.io", [], "no"),
    ("get", "pods", ["-A"], "yes"), ("list", "deployments", ["-A"], "yes"), ("get", "pods", ["--subresource=log", "-n", "kagent"], "yes"),
    ("list", "events", ["-A"], "yes"), ("list", "agents.api.kagent.dev", ["-A"], "yes"),
    ("list", "authorizationpolicies.security.istio.io", ["-A"], "yes"), ("list", "nodes", [], "yes"),
]
READ_TOOLS = [
    ("k8s_get_resources", {"resource_type": "deployments", "namespace": "kagent", "output": "json"}, "kagent-controller"),
    ("k8s_get_pod_logs", {"pod_name": "@tools-pod", "namespace": "kagent", "tail_lines": 5}, "level="),
    ("k8s_get_events", {"namespace": "kagent"}, ""),
    ("k8s_describe_resource", {"resource_type": "deployment", "resource_name": "kagent-tools", "namespace": "kagent"},
     "kagent-tools"),
]
WRITE_PROBE_NS = "uk8s-platform-hello"
WRITE_TOOL = ("k8s_create_resource", {"yaml_content": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-lab-hardening2-"
                                                      "write-probe\n  namespace: " + WRITE_PROBE_NS + "\ndata: {probe: x}\n"})


def kubectl(ctx, args, timeout=60):
    p = subprocess.run(["kubectl", "--context", ctx] + args, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


class MCP:
    def __init__(self, port):
        self.url, self.session, self.n = "http://127.0.0.1:%d/mcp" % port, None, 0

    def call(self, method, params=None, notify=False):
        self.n += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            msg["id"] = self.n
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session:
            h["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(msg).encode(), headers=h, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            self.session = r.headers.get("Mcp-Session-Id") or self.session
            body = r.read().decode("utf-8", "replace")
        if notify or not body.strip():
            return {}
        if body.lstrip().startswith("{"):
            return json.loads(body)
        for line in body.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:])
        return {"raw": body[:200]}

    def tool(self, name, args):
        r = self.call("tools/call", {"name": name, "arguments": args})
        res = r.get("result", {})
        text = " ".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))
        return bool(res.get("isError")) or "error" in r, text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=("before", "after"), required=True)
    ap.add_argument("--context", default="kind-kagent-lab")
    ap.add_argument("--out")
    ap.add_argument("--list-tools", action="store_true")
    a = ap.parse_args()
    if not a.context.startswith("kind-"):
        print("kagent-tools probe: refusing context %s" % a.context)
        return 2
    mem = int(next(l for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:")).split()[1])
    if mem // 1048576 < 5:
        print("kagent-tools probe: refused, under 5 GiB of memory free")
        return 2
    ctx, ok = a.context, True
    packet = {"phase": a.phase, "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "can_i": [], "tools": []}
    for verb, res, extra, after in CAN_I:
        _, out, _ = kubectl(ctx, ["auth", "can-i", verb, res, "--as", SA] + extra)
        want = "yes" if a.phase == "before" else after
        cell = {"verb": verb, "resource": res, "scope": " ".join(extra) or "cluster", "answer": out or "no", "expect": want}
        cell["result"] = "PASS" if cell["answer"] == want else "FAIL"
        ok &= cell["result"] == "PASS"
        packet["can_i"].append(cell)
    _, pod, _ = kubectl(ctx, ["get", "pods", "-n", "kagent", "-l", "app.kubernetes.io/name=kagent-tools", "-o",
                              "jsonpath={.items[0].metadata.name}"])
    pf = subprocess.Popen(["kubectl", "--context", ctx, "-n", "kagent", "port-forward", "svc/kagent-tools", "%d:8084" % PORT],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
                break
            except OSError:
                time.sleep(0.5)
        m = MCP(PORT)
        init = m.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "uk8s-lab-hardening2", "version": "1"}})
        packet["server"] = init.get("result", {}).get("serverInfo", {})
        m.call("notifications/initialized", notify=True)
        tools = [t["name"] for t in m.call("tools/list").get("result", {}).get("tools", [])]
        packet["tool_count"] = len(tools)
        if a.list_tools:
            print("\n".join(tools))
            return 0
        for name, args, want in READ_TOOLS:
            args = {k: (pod if v == "@tools-pod" else v) for k, v in args.items()}
            err, text = m.tool(name, args)
            # A refused read comes back as the tool's error ("[Kubernetes] ... failed") or kubectl's "Error from server";
            # log text may itself mention Forbidden (the write probe's log line), so only the reply's start counts.
            good = not err and (want in text) and not text.lstrip().startswith(("Error from server", "[Kubernetes]"))
            packet["tools"].append({"tool": name, "kind": "read", "error": err, "result": "PASS" if good else "FAIL",
                                    "excerpt": text[:140]})
            ok &= good
        if a.phase == "after":
            err, text = m.tool(*WRITE_TOOL)
            # The tool hides kubectl's stderr ("exit status 1"); the refusal is proven by the object's absence and the
            # tool server's own log line carrying the API server's Forbidden for this service account.
            rc, _, _ = kubectl(ctx, ["get", "configmap", "-n", WRITE_PROBE_NS, "uk8s-lab-hardening2-write-probe"])
            _, logs, _ = kubectl(ctx, ["logs", "-n", "kagent", "deploy/kagent-tools", "--since=2m"])
            line = next((l for l in logs.splitlines() if 'cannot create resource \\"configmaps\\"' in l
                         and WRITE_PROBE_NS in l), "")
            refused = err and rc != 0 and "Forbidden" in line
            text = text + " | server log: " + (line[line.find("Error from server"):][:160] if line else "none")
            packet["tools"].append({"tool": WRITE_TOOL[0], "kind": "write", "error": err,
                                    "result": "PASS" if refused else "FAIL", "excerpt": text[:200]})
            ok &= refused
            # Never leave the probe behind, whatever happened.
            kubectl(ctx, ["delete", "configmap", "-n", WRITE_PROBE_NS, "uk8s-lab-hardening2-write-probe", "--ignore-not-found"])
    finally:
        pf.terminate()
        pf.wait(timeout=10)
    _, restarts, _ = kubectl(ctx, ["get", "pods", "-n", "kagent", "-l", "app.kubernetes.io/name=kagent-tools", "-o",
                                   "jsonpath={.items[0].status.containerStatuses[0].restartCount}"])
    packet["tools_pod_restarts"] = restarts
    packet["ok"] = bool(ok)
    for c in packet["can_i"]:
        print("%s can-i %s %s (%s): %s" % (c["result"], c["verb"], c["resource"], c["scope"], c["answer"]))
    for t in packet["tools"]:
        print("%s tool %s (%s): %s" % (t["result"], t["tool"], t["kind"], t["excerpt"][:100].replace("\n", " ")))
    print("kagent-tools probe %s: %s" % (a.phase, "MET" if ok else "NOT MET"))
    if a.out:
        Path(a.out).write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
