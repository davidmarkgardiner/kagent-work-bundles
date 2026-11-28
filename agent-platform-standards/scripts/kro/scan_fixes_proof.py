#!/usr/bin/env python3
"""Live proofs for the scan-fixes run (2026-11-28): token hygiene, emergency subject disable, rate limit, replica body
ceiling, tool egress, tool failover and log redaction, against the kind lab only.

Usage: python3 scripts/kro/scan_fixes_proof.py [--context kind-kagent-lab] STEP... [--out FILE]
Steps: tokens denylist ratelimit replica-body egress failover logs (or all).
Every kubectl call passes --context; tokens are minted in memory from the lab issuer key ($ATTACK_ISSUER_KEY, default
~/.local/state/agent-platform-standards/kro-lab/issuer.pem, outside the repo) and reach curl on stdin only (the
attack runner's Executor, tests/attack/execute.py). The replica key is read from its Secret into a private temporary
directory and never printed. Output: JSON with selected decision fields only; no token, header or raw log line.
It changes only uk8s-owned state and puts it back: the platform Gateway's subject deny list (disable, then enable),
SecureAgent uk8s-platform-hello's maxRequestsPerMinute (3, then the default), probe pods in uk8s-platform-tools
(deleted at the end) and one tool server pod (deleted so its Deployment replaces it). Refuses under 5 GiB free memory.
"""

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "attack"))
import execute as X  # noqa: E402

SETTINGS = os.path.expanduser(os.environ.get("KRO_SETTINGS", X.DEFAULT_SETTINGS))
KEY = os.path.expanduser(os.environ.get("ATTACK_ISSUER_KEY", X.DEFAULT_KEY))
TOOLS_NS = "uk8s-platform-tools"
JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")


def free_gib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // (1024 * 1024)
    return 0


class Proof:
    def __init__(self, context):
        self.context = context
        cases = json.loads((ROOT / "tests/attack/cases.json").read_text(encoding="utf-8"))
        self.ex = X.Executor(context, cases, log=lambda *a: None)
        self.ex.preflight(SETTINGS, KEY)
        self.ex.open_gateway()
        self.started = time.time()
        self.work = Path(tempfile.mkdtemp(prefix="uk8s-scan-fixes-"))
        os.chmod(self.work, 0o700)

    def k(self, *args, data=None, check=True, timeout=120):
        argv = ["kubectl", "--context", self.context] + list(args)
        if "-n" in argv and argv[argv.index("-n") + 1] in X.FORBIDDEN_NS:
            raise SystemExit("refusing protected namespace")
        r = subprocess.run(argv, input=(data or "").encode(), capture_output=True, timeout=timeout, check=False)
        out = r.stdout.decode() + r.stderr.decode()
        if check and r.returncode:
            raise SystemExit("kubectl %s failed: %s" % (" ".join(args[:3]), out[-300:]))
        return out

    def get_task(self, label, name, subject=None):
        ex = self.ex
        claims = ex.valid_claims(name) if subject is None else ex.minter.claims(ex.issuer, ex.audience(name), subject)
        body = json.dumps({"jsonrpc": "2.0", "id": "1", "method": "GetTask", "params": {"id": "uk8s-proof-none"}})
        r = ex.http(label, ex.route(name), ex.minter.rs256(claims), body)
        return {"status": r["status"], "decision": ex.decision(label)}

    def wait_status(self, label, name, want, tries=20):
        for i in range(tries):
            r = self.get_task("%s/%d" % (label, i), name)
            if r["status"] == want:
                return dict(r, attempts=i + 1)
            time.sleep(3)
        return dict(r, attempts=tries)

    # ---- Sol 6: token lifetimes and the emergency subject disable
    def tokens(self):
        mc = json.loads(self.k("get", "modelconfig", "-A", "-o", "json"))
        rm = json.loads(self.k("get", "remotemcpserver", "-A", "-o", "json"))
        ttl = sorted({(i["metadata"]["namespace"], i["spec"].get("actorJwt", {}).get("expirationSeconds"))
                      for i in mc["items"] + rm["items"] if i["metadata"]["namespace"].startswith("uk8s-")})
        sys.path.insert(0, str(ROOT / "scripts/kro/lab"))
        import jwt as labjwt  # noqa: E402
        return {"actor_ttl_seconds": sorted({t for _, t in ttl}), "agent_namespaces": len({n for n, _ in ttl}),
                "lab_caller_default_ttl": labjwt.DEFAULT_TTL}

    def denylist(self):
        ex = self.ex
        caller = ex.agent(X.HELLO)["callers"][0]
        script = ["bash", str(ROOT / "scripts/kro/subject-denylist.sh")]
        out = {"subject": caller, "before": self.wait_status("dl/before", X.HELLO, 200)}
        subprocess.run(script + ["disable", caller], check=True, capture_output=True)
        try:
            out["disabled"] = self.wait_status("dl/disabled", X.HELLO, 403)
            out["other_agent_while_disabled"] = self.get_task("dl/assay", X.ASSAY)
            out["listed"] = subprocess.run(script + ["list"], check=True, capture_output=True, text=True).stdout.split()
        finally:
            subprocess.run(script + ["enable", caller], check=True, capture_output=True)
        out["after_enable"] = self.wait_status("dl/after", X.HELLO, 200)
        out["pass"] = (out["before"]["status"] == 200 and out["disabled"]["status"] == 403
                       and (out["disabled"]["decision"] or {}).get("reason") == "Authorization"
                       and out["other_agent_while_disabled"]["status"] == 200 and out["after_enable"]["status"] == 200)
        return out

    # ---- Sol 8: per-subject rate limit (SecureAgent maxRequestsPerMinute) and the replica body ceiling
    def ratelimit(self):
        def limit():
            spec = json.loads(self.k("-n", X.HELLO, "get", "agentgatewaypolicy", X.HELLO + "-agent-auth", "-o", "json"))["spec"]
            return str(spec["traffic"].get("rateLimit", {}).get("local", [{}])[0].get("requests"))
        out = {}
        self.k("patch", "secureagent", X.HELLO, "--type", "merge", "-p", '{"spec":{"maxRequestsPerMinute":3}}')
        try:
            for _ in range(40):
                if limit() == "3":
                    break
                time.sleep(3)
            out["limit_rendered"] = limit()
            time.sleep(5)
            results = [self.get_task("rl/%d" % i, X.HELLO) for i in range(8)]
            out["statuses"] = [r["status"] for r in results]
            limited = [r for r in results if r["status"] == 429]
            out["first_429_decision"] = limited[0]["decision"] if limited else None
        finally:
            self.k("patch", "secureagent", X.HELLO, "--type", "merge", "-p", '{"spec":{"maxRequestsPerMinute":null}}')
        for _ in range(40):
            if limit() == "120":
                break
            time.sleep(3)
        out["limit_restored"] = limit()
        out["pass"] = out["limit_rendered"] == "3" and 429 in out["statuses"] and out["statuses"][0] == 200 \
            and out["limit_restored"] == "120"
        return out

    def replica_body(self):
        key = self.work / "replica.pem"
        pem = subprocess.run(["kubectl", "--context", self.context, "-n", "uk8s-gateway", "get", "secret",
                              "uk8s-jwt-issuer-signing", "-o", "jsonpath={.data.key\\.pem}"], capture_output=True, check=True).stdout
        import base64
        old = os.umask(0o077)
        try:
            key.write_bytes(base64.b64decode(pem))
        finally:
            os.umask(old)
        lib = (ROOT / "scripts/replica/lib.sh").read_text(encoding="utf-8")
        issuer = re.search(r"^JWT_ISSUER=(\S+)", lib, re.M).group(1)
        host = re.search(r"^GATEWAY_HOST=(\S+)", lib, re.M).group(1)
        minter = X.Minter(self.ex.run, str(key))
        self.ex.tokens.append("")  # keep the guard list non-empty
        bearer = minter.rs256(minter.claims(issuer, "uk8s-hello", "uk8s-smoke-caller"))
        self.ex.tokens.append(bearer)
        port = X.free_port()
        fwd = subprocess.Popen(["kubectl", "--context", self.context, "-n", "uk8s-gateway", "port-forward",
                                "svc/uk8s-replica-gateway", "%d:8443" % port], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            time.sleep(4)
            ca = self.work / "ca.crt"
            subprocess.run(["bash", str(ROOT / "scripts/replica/tls.sh"), "ca-cert", str(ca)], check=True, capture_output=True,
                           env=dict(os.environ, REPLICA_CONTEXT=self.context))
            res = {}
            for label, size in (("small", 200), ("2MiB", 2 * 1024 * 1024)):
                body = self.work / ("body-" + label)
                body.write_bytes(json.dumps({"jsonrpc": "2.0", "id": "1", "method": "tasks/get",
                                             "params": {"id": "none", "pad": "A" * size}}).encode())
                trace = secrets.token_hex(16)
                r = subprocess.run(["curl", "--noproxy", "*", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "20",
                                    "-H", "@-", "-H", "Content-Type: application/json", "-H",
                                    "traceparent: 00-%s-%s-01" % (trace, secrets.token_hex(8)), "--cacert", str(ca),
                                    "--resolve", "%s:%d:127.0.0.1" % (host, port), "--data-binary", "@" + str(body),
                                    "https://%s:%d/uk8s-hello/" % (host, port)],
                                   input=("Authorization: Bearer %s\n" % bearer).encode(), capture_output=True, check=False)
                res[label] = {"status": int(r.stdout.decode() or 0), "trace": trace}
            time.sleep(3)
            logs = self.k("-n", "uk8s-gateway", "logs", "-l", "gateway.networking.k8s.io/gateway-name=uk8s-replica-gateway",
                          "--since=2m", "--tail=-1", check=False)
            for label in res:
                line = next((l for l in logs.splitlines() if res[label]["trace"] in l), "")
                res[label]["decision"] = X.parse_log_line(line)[1] if line else None
            self.replica_logs = logs
        finally:
            fwd.terminate()
        res["pass"] = res["small"]["status"] != 413 and res["2MiB"]["status"] == 413
        return res

    # ---- Sol P4 / Kimi 8: tool pod egress
    def egress(self):
        image = X.python_image()
        import ipaddress
        metadata = ipaddress.IPv4Network((0xA9FE0000, 16))[0xA9FE]  # the cloud metadata address in RFC 3927 link-local
        targets = {
            "metadata endpoint (link-local, port 80)": "http://%s/latest/meta-data/" % metadata,
            "kube-apiserver Service (port 443)": "https://kubernetes.default.svc.cluster.local:443/version",
            "kagent controller service (8083)": "http://kagent-controller.kagent.svc.cluster.local:8083/",
            "observability pod IP (Grafana 3000)": None,
            "internet (a public HTTPS site, port 443)": "https://example.com/",
        }
        graf = json.loads(self.k("-n", "uk8s-observability", "get", "pods", "-o", "json"))
        ip = next((p["status"].get("podIP") for p in graf["items"] if "grafana" in p["metadata"]["name"]), None)
        targets["observability pod IP (Grafana 3000)"] = "http://%s:3000/" % ip if ip else None
        out = {}
        for variant, labels in (("tool label set", {"app.kubernetes.io/name": "uk8s-kubernetes-readonly-mcp"}),
                                ("tool label set + uk8s.io/tool-egress=external",
                                 {"app.kubernetes.io/name": "uk8s-kubernetes-readonly-mcp", "uk8s.io/tool-egress": "external"})):
            name = "uk8s-egress-probe-%s" % ("external" if "uk8s.io/tool-egress" in labels else "tool")
            pod = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": TOOLS_NS,
                   "labels": dict(labels, **{"uk8s.io/probe": "egress"}),
                   "annotations": {"sidecar.istio.io/inject": "false"}},
                   "spec": {"automountServiceAccountToken": False, "restartPolicy": "Never",
                            "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
                            "containers": [{"name": "probe", "image": image, "command": ["sleep", "900"],
                                            # never Ready, so the tool Service never sends it traffic
                                            "readinessProbe": {"exec": {"command": ["false"]}, "periodSeconds": 30},
                                            "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": {"memory": "64Mi"}},
                                            "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                                                "capabilities": {"drop": ["ALL"]}}}]}}
            self.k("apply", "-f", "-", data=json.dumps(pod))
            try:
                self.k("-n", TOOLS_NS, "wait", "--for=jsonpath={.status.phase}=Running", "pod/" + name, "--timeout=120s")
                res = {}
                dns = self.k("-n", TOOLS_NS, "exec", name, "-c", "probe", "--", "python", "-I", "-c",
                             "import socket;print(socket.gethostbyname('kubernetes.default.svc.cluster.local'))", check=False)
                res["DNS (allowed control)"] = "resolved" if re.search(r"\d+\.\d+\.\d+\.\d+", dns) else "failed"
                for label, url in targets.items():
                    if not url:
                        continue
                    o = self.k("-n", TOOLS_NS, "exec", name, "-c", "probe", "--", "python", "-I", "-c", X.PROBE_SCRIPT + "", url,
                               check=False, timeout=60)
                    m = re.search(r"\{.*\}", o)
                    res[label] = json.loads(m.group(0))["outcome"] if m else "error"
                out[variant] = res
            finally:
                self.k("-n", TOOLS_NS, "delete", "pod", name, "--wait=false", check=False)
        blocked = ("metadata endpoint (link-local, port 80)", "kube-apiserver Service (port 443)", "kagent controller service (8083)",
                   "observability pod IP (Grafana 3000)")
        out["pass"] = all(out[v].get(t) in ("timeout", "refused", "reset") for v in out for t in blocked if t in out[v]) \
            and all(out[v]["DNS (allowed control)"] == "resolved" for v in out)
        return out

    # ---- Sol 9: tool server failover
    def failover(self):
        ex = self.ex
        server = X.MCP_SERVER
        pods = json.loads(self.k("-n", TOOLS_NS, "get", "pods", "-l", "app.kubernetes.io/name=" + server, "-o", "json"))["items"]
        ready = [p["metadata"]["name"] for p in pods if any(c["type"] == "Ready" and c["status"] == "True"
                                                              for c in p["status"].get("conditions", []))]
        out = {"ready_before": len(ready),
               "pdb": self.k("-n", TOOLS_NS, "get", "pdb", server, "-o", "jsonpath={.spec.minAvailable}", check=False).strip()}
        if len(ready) < 2:
            out["pass"] = False
            out["note"] = "fewer than two ready replicas; nothing deleted"
            return out
        path = "/mcp/%s/%s" % (X.ASSAY, server)
        bearer = ex.minter.rs256(ex.minter.claims(ex.agent_issuer, "%s/%s" % (X.ASSAY, server),
                                                 "%s%s/%s-agent" % (ex.prefix, X.ASSAY, X.ASSAY)))

        def call(i):
            init = ex.http("fo/init/%d" % i, path, bearer, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "uk8s-proof", "version": "1"}}}))
            r = ex.http("fo/call/%d" % i, path, bearer, json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "k8s_get_resources", "arguments": {}}}), session=init["session"])
            ok = r["status"] == 200 and '"result"' in r["body"]
            if not ok:
                failures.append({"call": i, "seconds_after_delete": round(time.time() - t0, 1) if i else None,
                                 "initialize": init["status"], "status": r["status"],
                                 "decision": ex.decision("fo/call/%d" % i) or ex.decision("fo/init/%d" % i)})
            return ok

        failures = []
        t0 = time.time()
        out["before"] = call(0)
        victim = ready[0]
        self.k("-n", TOOLS_NS, "delete", "pod", victim, "--wait=false")
        t0 = time.time()
        results = []
        for i in range(1, 16):
            results.append(call(i))
            time.sleep(1)
        out["calls_after_delete"] = "%d/%d ok over %.0f s" % (sum(results), len(results), time.time() - t0)
        out["deleted_pod_suffix"] = victim[-5:]
        out["failures"] = failures
        for _ in range(40):
            pods = json.loads(self.k("-n", TOOLS_NS, "get", "pods", "-l", "app.kubernetes.io/name=" + server, "-o", "json"))["items"]
            n = sum(1 for p in pods if not p["metadata"].get("deletionTimestamp") and any(
                c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", [])))
            if n >= 2:
                break
            time.sleep(3)
        out["ready_after"] = n
        # A session that initialised on the pod being deleted is pinned to it: its next call gets "no healthy backends"
        # (500) and the client must initialise again. That window, and only that, is tolerated and reported.
        pinned = [f for f in failures if f["call"] and f["seconds_after_delete"] is not None and f["seconds_after_delete"] <= 3
                  and "no healthy backends" in ((f.get("decision") or {}).get("error") or "")]
        out["tolerated_pinned_session_failures"] = len(pinned)
        out["pass"] = bool(out["before"]) and n >= 2 and len(failures) == len(pinned) <= 1 and all(results[3:])
        return out

    # ---- Sol 10: what the gateway logs, and no credential in it
    def logs(self):
        text = self.k("-n", self.ex.gw_ns, "logs", "-l", "gateway.networking.k8s.io/gateway-name=" + self.ex.gw,
                      "--since=%ds" % int(time.time() - self.started + 30), "--tail=-1", "--max-log-requests=10", check=False)
        text += getattr(self, "replica_logs", "")
        minted = self.ex.minter.minted + [t for t in self.ex.tokens if t]
        lines = [l for l in text.splitlines() if "http.status=" in l]
        keys = sorted({k for l in lines for k, _ in X.LOG_FIELD.findall(l) if not k.startswith(("jwt.", "mcp."))} |
                      {k for l in lines for k, _ in X.LOG_FIELD.findall(l) if k.startswith(("jwt.", "mcp."))})
        leaked = sum(1 for t in minted if t and (t in text or any(p in text for p in t.split(".")[1:2] if len(p) > 16)))
        traced = sum(1 for l in lines if "trace.id=" in l)
        return {"access_lines": len(lines), "lines_with_trace_id": traced, "fields_logged": keys,
                "jwt_shaped_strings": len(JWT.findall(text)), "minted_tokens_checked": len(minted),
                "minted_tokens_found": leaked, "pass": leaked == 0 and not JWT.findall(text) and traced == len(lines)}

    def close(self):
        self.ex.cleanup()
        shutil.rmtree(self.work, ignore_errors=True)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("steps", nargs="+")
    p.add_argument("--context", default="kind-kagent-lab")
    p.add_argument("--out")
    a = p.parse_args()
    if not a.context.startswith("kind-"):
        raise SystemExit("refusing a non-kind context")
    if free_gib() < 5:
        raise SystemExit("refusing: less than 5 GiB of memory free")
    steps = ["tokens", "denylist", "ratelimit", "replica-body", "egress", "failover", "logs"] if a.steps == ["all"] else a.steps
    proof = Proof(a.context)
    report = {"context": a.context, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "steps": {}}
    try:
        for step in steps:
            report["steps"][step] = getattr(proof, step.replace("-", "_"))()
    finally:
        proof.close()
    text = json.dumps(report, indent=2, sort_keys=True)
    text = X.IPV4.sub("<POD_IP>", text)
    X.leak_check([text], proof.ex.minter.minted + [t for t in proof.ex.tokens if t])
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if all(s.get("pass", True) for s in report["steps"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
