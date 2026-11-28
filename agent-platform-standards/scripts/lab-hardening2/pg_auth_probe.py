#!/usr/bin/env python3
"""P1-21 proof (lab-hardening2): Postgres itself refuses unauthenticated connections. Standard library only.

  python3 scripts/lab-hardening2/pg_auth_probe.py [--context kind-kagent-lab] [--out FILE]

The kagent fence admits only the kagent controller and ate-system/ate-api-server to kagent-postgresql:5432, so a
probe elsewhere would only show the NetworkPolicy. To test Postgres's own decision from the controller's network
position (pg_hba matches any source address, "all"), a temporary NetworkPolicy uk8s-lab-hardening2-pg-probe admits
one probe pod (namespace uk8s-lab-hardening2-probe, no mesh identity, no token) to the Postgres pod on 5432 only.
Positive control: an SSLRequest is answered "S" (the probe reaches Postgres). Then, each over the same path:
  plaintext  StartupMessage as kagent_owner_user without TLS          -> refused (no pg_hba entry, no encryption)
  nocert-*   TLS without a client certificate as each client user      -> refused (requires a valid client certificate)
  postgres   TLS as the superuser                                      -> refused (pg_hba rejects)
  forged     TLS with a self-signed certificate CN=kagent_owner_user   -> refused (TLS alert: unknown ca)
The policy is deleted by name, then the probe namespace. Writes outcomes only (no addresses, no keys).
Exit 0 every expectation met, 1 any not met, 2 refused (context, memory).
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROBE_NS = "uk8s-lab-hardening2-probe"
POLICY = "uk8s-lab-hardening2-pg-probe"
PG = "kagent-postgresql.kagent.svc.cluster.local"
PYTHON_IMAGE = ("docker.io/library/python:3.14.10-alpine3.23"
                "@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8")

IN_POD = r'''
import json, socket, ssl, struct, sys
mode, user, host = sys.argv[1:4]
pem = sys.stdin.read() if mode == "forged" else ""
def startup(user):
    body = struct.pack("!I", 196608) + b"user\0" + user.encode() + b"\0database\0kagent\0\0"
    return struct.pack("!I", len(body) + 4) + body
def reply(s):
    head = b""
    while len(head) < 5:
        chunk = s.recv(5 - len(head))
        if not chunk: return {"outcome": "closed"}
        head += chunk
    kind, n = head[:1], struct.unpack("!I", head[1:5])[0]
    body = b""
    while len(body) < n - 4:
        chunk = s.recv(n - 4 - len(body))
        if not chunk: break
        body += chunk
    if kind == b"E":
        f = {p[:1].decode(): p[1:].decode("utf-8", "replace") for p in body.split(b"\0") if p}
        return {"outcome": "error", "code": f.get("C", ""), "message": f.get("M", "")[:160]}
    if kind == b"R":
        return {"outcome": "auth-request", "code": str(struct.unpack("!I", body[:4])[0])}
    return {"outcome": "other-" + kind.decode("latin-1")}
r = {}
try:
    s = socket.create_connection((host, 5432), timeout=8); s.settimeout(8)
    if mode == "control":
        s.sendall(struct.pack("!II", 8, 80877103)); r = {"outcome": "answered", "code": s.recv(1).decode("latin-1")}
    elif mode == "plaintext":
        s.sendall(startup(user)); r = reply(s)
    else:
        s.sendall(struct.pack("!II", 8, 80877103))
        if s.recv(1) != b"S": raise RuntimeError("no TLS offered")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        if pem:
            open("/tmp/c.pem", "w").write(pem); ctx.load_cert_chain("/tmp/c.pem")
        t = ctx.wrap_socket(s); t.sendall(startup(user)); r = reply(t)
except ssl.SSLError as e:
    r = {"outcome": "tls-refused", "code": "", "message": str(e)[:160]}
except Exception as e:
    r = {"outcome": "error-" + type(e).__name__, "code": "", "message": str(e)[:160]}
print(json.dumps(r))
'''

# (name, mode, user, refusal text Postgres or TLS must give)
CASES = [
    ("plaintext-kagent_owner_user", "plaintext", "kagent_owner_user", "no encryption"),
    ("nocert-kagent_owner_user", "nocert", "kagent_owner_user", "requires a valid client certificate"),
    ("nocert-kagent_readwrite_user", "nocert", "kagent_readwrite_user", "requires a valid client certificate"),
    ("nocert-substrate_owner_user", "nocert", "substrate_owner_user", "requires a valid client certificate"),
    ("nocert-substrate_readwrite_user", "nocert", "substrate_readwrite_user", "requires a valid client certificate"),
    ("postgres-superuser", "nocert", "postgres", "pg_hba.conf rejects connection"),
    ("forged-cert-kagent_owner_user", "forged", "kagent_owner_user", "unknown ca"),
]


def run(ctx, args, data=None, timeout=120, check=False):
    p = subprocess.run(["kubectl", "--context", ctx] + args, input=data, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise SystemExit("pg-auth probe: kubectl %s failed: %s" % (" ".join(args[:3]), p.stderr.strip()[:300]))
    return p.returncode, p.stdout


def free_gib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // (1024 * 1024)
    return 0


def manifests():
    ns = {"apiVersion": "v1", "kind": "Namespace",
          "metadata": {"name": PROBE_NS, "labels": {"app.kubernetes.io/name": PROBE_NS,
                                                    "app.kubernetes.io/part-of": "uk8s-lab-hardening2",
                                                    "istio.io/rev": "1-31", "uk8s.io/mesh": "enabled",
                                                    "pod-security.kubernetes.io/audit": "restricted",
                                                    "pod-security.kubernetes.io/warn": "restricted"}}}
    pod = {"apiVersion": "v1", "kind": "Pod",
           "metadata": {"name": "probe", "namespace": PROBE_NS,
                        "labels": {"app.kubernetes.io/name": PROBE_NS, "app.kubernetes.io/part-of": "uk8s-lab-hardening2",
                                   "sidecar.istio.io/inject": "false"}},
           "spec": {"automountServiceAccountToken": False, "terminationGracePeriodSeconds": 1,
                    "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
                    "volumes": [{"name": "tmp", "emptyDir": {"medium": "Memory", "sizeLimit": "1Mi"}}],
                    "containers": [{"name": "probe", "image": PYTHON_IMAGE, "command": ["sleep", "3600"],
                                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                                    "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                                        "capabilities": {"drop": ["ALL"]}},
                                    "resources": {"limits": {"memory": "64Mi", "cpu": "200m"}}}]}}
    return json.dumps({"apiVersion": "v1", "kind": "List", "items": [ns, pod]})


def policy():
    return json.dumps({"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
                       "metadata": {"name": POLICY, "namespace": "kagent",
                                    "labels": {"app.kubernetes.io/name": POLICY,
                                               "app.kubernetes.io/part-of": "uk8s-lab-hardening2"}},
                       "spec": {"podSelector": {"matchLabels": {"app.kubernetes.io/component": "database",
                                                                "app.kubernetes.io/instance": "kagent"}},
                                "policyTypes": ["Ingress"],
                                "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {
                                    "kubernetes.io/metadata.name": PROBE_NS}},
                                    "podSelector": {"matchLabels": {"app.kubernetes.io/name": PROBE_NS}}}],
                                    "ports": [{"protocol": "TCP", "port": 5432}]}]}})


def forged_pem():
    """A throwaway self-signed certificate and key for CN=kagent_owner_user (never written to the repository)."""
    with tempfile.TemporaryDirectory() as d:
        key, crt = Path(d, "k.pem"), Path(d, "c.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                        "-keyout", str(key), "-out", str(crt), "-days", "1", "-subj", "/CN=kagent_owner_user"],
                       check=True, capture_output=True)
        return crt.read_text() + key.read_text()


def probe(ctx, mode, user, data=None):
    code, out = run(ctx, ["exec", "-i", "-n", PROBE_NS, "probe", "-c", "probe", "--", "python", "-I", "-c", IN_POD,
                          mode, user, PG], data=data or "", timeout=60)
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"outcome": "exec-failed", "code": "", "message": ""}


def scrub(r):
    """No addresses in the packet: Postgres names the client's host in its refusals."""
    if "message" in r:
        r["message"] = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "<PROBE_POD_IP>", r["message"])
    return r


def judge(name, r, want):
    r = scrub(r)
    refused = r["outcome"] in ("error", "tls-refused") and want.lower() in r.get("message", "").lower()
    return {"case": name, "result": "PASS" if refused else "FAIL", "expect": want, **r}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--context", default="kind-kagent-lab")
    ap.add_argument("--out")
    a = ap.parse_args()
    if not a.context.startswith("kind-"):
        print("pg-auth probe: refusing context %s" % a.context)
        return 2
    if free_gib() < 5:
        print("pg-auth probe: refused, under 5 GiB of memory free")
        return 2
    ctx = a.context
    packet = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "free_gib": free_gib(), "cells": []}
    ok = True
    try:
        run(ctx, ["apply", "-f", "-"], data=manifests(), check=True)
        run(ctx, ["wait", "-n", PROBE_NS, "--for=condition=Ready", "pod/probe", "--timeout=180s"], timeout=200, check=True)
        closed = probe(ctx, "control", "-")
        packet["control_without_policy"] = scrub(closed)
        run(ctx, ["apply", "-f", "-"], data=policy(), check=True)
        control = {}
        for _ in range(12):
            control = probe(ctx, "control", "-")
            if control.get("outcome") == "answered":
                break
            time.sleep(5)
        packet["control"] = control
        if control.get("outcome") != "answered" or control.get("code") != "S":
            ok = False
            packet["cells"].append({"case": "control", "result": "FAIL", **control})
        else:
            pem = forged_pem()
            for name, mode, user, want in CASES:
                cell = judge(name, probe(ctx, mode, user, pem if mode == "forged" else None), want)
                ok &= cell["result"] == "PASS"
                packet["cells"].append(cell)
    finally:
        run(ctx, ["delete", "networkpolicy", "-n", "kagent", POLICY, "--ignore-not-found"])
        run(ctx, ["delete", "namespace", PROBE_NS, "--ignore-not-found", "--wait=false"])
    _, left = run(ctx, ["get", "networkpolicy", "-n", "kagent", POLICY, "--ignore-not-found", "-o", "name"])
    packet["policy_left"] = left.strip()
    ok &= not left.strip()
    packet["ok"] = bool(ok)
    for c in packet["cells"]:
        print("%s %-34s %s %s" % (c["result"], c["case"], c.get("outcome"), c.get("message", "")[:110]))
    print("pg-auth probe: control %s, %s" % (packet.get("control"), "ALL REFUSED AS EXPECTED" if ok else "NOT MET"))
    if a.out:
        Path(a.out).write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
