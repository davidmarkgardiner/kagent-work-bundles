#!/usr/bin/env python3
"""Worker admission gate (second review A1): run before kro's SecureAgent RGDs are activated (scripts/kro/install.sh)
and before SecureAgent instances are applied (cluster/rebuild.sh step agents). Fails closed: any doubt is exit 1.

1. Every expected uk8s admission binding exists, enforces exactly [Deny] and points at its policy; the policy exists,
   its CEL type-checked for this generation and has no expression warnings.
2. Namespace guard, matched pair (server-side dry run, nothing created): a worker-capable namespace
   (uk8s.io/secure-agent=true, enforce=privileged) is refused for the caller by uk8s-agent-namespace-guard and admitted
   for kro. Only kro can make a namespace that the worker exception applies to.
3. Worker pod, matched pair (server-side dry run) in every existing agent namespace: the exact worker pod is admitted
   as the replicaset-controller and the same pod is refused for the caller by uk8s-agent-pod-shape. A pod dry run needs
   its namespace and service account, so on a cluster with no agent namespace yet this pair cannot run: the gate says
   so and passes on checks 1 and 2 only, unless --require-worker-pair is given.
Usage: gate.py --context kind-<CLUSTER> --worker-image <ref@sha256:...> --trust-domain <domain> [--require-worker-pair]
Exit codes: 0 gate passed, 1 gate failed (do not activate), 2 bad usage.
"""

import argparse
import json
import re
import subprocess
import sys

BINDINGS = ("uk8s-agent-pod-shape", "uk8s-worker-provenance", "uk8s-pod-baseline", "uk8s-agent-namespace-guard",
            "uk8s-mesh-authorization", "uk8s-mesh-peer-authentication", "uk8s-agent-pod-connect")
KRO = "system:serviceaccount:kro-system:kro"
RS_CONTROLLER = "system:serviceaccount:kube-system:replicaset-controller"
DENIED = re.compile(r"ValidatingAdmissionPolicy '([^']+)' with binding '[^']+' denied request: (.*)")
PROBE_NS = "uk8s-admission-gate-probe"
WORKER_ARGS = ["--pod-uid=$(POD_UID)", "--pod-ips=$(POD_IPS)", "--atunnel-listen-address=:443",
               "--atunnel-connect-listen-address=:8443",
               "--atunnel-credential-bundle=/run/podidentity.podcert.ate.dev/credential-bundle.pem",
               "--atunnel-trust-bundle=/run/podidentity.podcert.ate.dev/trust-bundle.pem",
               "--atunnel-client-identity=spiffe://{td}/ns/ate-system/sa/atenet-router",
               "--atunnel-egress-listen-address=0.0.0.0:15001",
               "--atunnel-egress-trust-bundle=/run/servicedns.podcert.ate.dev/trust-bundle.pem",
               "--dns-egress-policy=enforce-in-atunnel", "--preview=GoldenEgressPolicy,PerTemplateSnapshotLocation"]
CAPS = ["NET_ADMIN", "SYS_ADMIN", "SETUID", "SETGID", "DAC_OVERRIDE", "FOWNER", "CHOWN", "NET_RAW", "SETFCAP"]


def kubectl(context, args, stdin=None):
    proc = subprocess.run(["kubectl", "--context", context] + args, input=stdin, capture_output=True, text=True,
                          timeout=60)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def probe_namespace():
    return {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": PROBE_NS, "labels": {
        "uk8s.io/secure-agent": "true", "uk8s.io/mesh": "enabled", "pod-security.kubernetes.io/enforce": "privileged",
        "pod-security.kubernetes.io/warn": "restricted", "pod-security.kubernetes.io/audit": "restricted"}}}


def worker_pod(ns, image, trust_domain):
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {
        "name": "uk8s-admission-gate-worker", "namespace": ns, "labels": {"ate.dev/worker-pool": ns + "-workers"},
        "ownerReferences": [{"apiVersion": "apps/v1", "kind": "ReplicaSet", "name": ns + "-workers-0000000000",
                             "uid": "uk8s-admission-gate-owner", "controller": True}]},
        "spec": {"serviceAccountName": ns + "-agent", "automountServiceAccountToken": False,
                 "containers": [{"name": "worker", "image": image,
                                 "args": [a.format(td=trust_domain) for a in WORKER_ARGS],
                                 "securityContext": {"allowPrivilegeEscalation": False, "runAsUser": 0,
                                                     "capabilities": {"drop": ["ALL"], "add": CAPS},
                                                     "seccompProfile": {"type": "Unconfined"}},
                                 "volumeMounts": [{"name": "ate-base", "mountPath": "/var/lib/ate"}]}],
                 "volumes": [{"name": "ate-base", "hostPath": {"path": "/var/lib/ate", "type": "DirectoryOrCreate"}}]}}


def dry_run(context, manifest, as_user=None):
    args = ["create", "--dry-run=server", "-f", "-"] + (["--as=" + as_user] if as_user else [])
    return kubectl(context, args, json.dumps(manifest))


def pair(context, manifest, policy, message, admitted_as, label):
    """The same object: admitted for the owning identity, refused for the caller by the named policy."""
    problems = []
    code, out = dry_run(context, manifest, admitted_as)
    if code != 0 or "created (server dry run)" not in out:
        problems.append("%s: not admitted as %s: %s" % (label, admitted_as, out[:300]))
    code, out = dry_run(context, manifest)
    denied = DENIED.search(out)
    if code == 0 or not denied or denied.group(1) != policy or message not in denied.group(2):
        problems.append("%s: not refused by %s for the caller: %s" % (label, policy, out[:300]))
    return problems


def bindings(context):
    problems = []
    code, out = kubectl(context, ["get", "validatingadmissionpolicybindings,validatingadmissionpolicies", "-o", "json"])
    if code != 0:
        return ["cannot list admission policies: " + out[:300]]
    items = json.loads(out)["items"]
    have_b = {i["metadata"]["name"]: i for i in items if i["kind"] == "ValidatingAdmissionPolicyBinding"}
    have_p = {i["metadata"]["name"]: i for i in items if i["kind"] == "ValidatingAdmissionPolicy"}
    for name in BINDINGS:
        b, p = have_b.get(name), have_p.get(name)
        if not b:
            problems.append("binding %s is missing" % name)
            continue
        if b["spec"].get("validationActions") != ["Deny"]:
            problems.append("binding %s enforces %s, not [Deny]" % (name, b["spec"].get("validationActions")))
        if b["spec"].get("policyName") != name:
            problems.append("binding %s points at %s" % (name, b["spec"].get("policyName")))
        if not p:
            problems.append("policy %s is missing" % name)
            continue
        status = p.get("status", {})
        if status.get("observedGeneration") != p["metadata"].get("generation"):
            problems.append("policy %s is not type-checked for its generation yet" % name)
        if (status.get("typeChecking") or {}).get("expressionWarnings"):
            problems.append("policy %s has type-check warnings" % name)
        if p["spec"].get("failurePolicy") != "Fail":
            problems.append("policy %s does not fail closed" % name)
    return problems


def agent_namespaces(context):
    code, out = kubectl(context, ["get", "namespaces", "-l", "uk8s.io/secure-agent=true", "-o", "json"])
    if code != 0:
        raise RuntimeError("cannot list agent namespaces: " + out[:300])
    return sorted(i["metadata"]["name"] for i in json.loads(out)["items"])


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    parser.add_argument("--worker-image", required=True)
    parser.add_argument("--trust-domain", required=True)
    parser.add_argument("--require-worker-pair", action="store_true")
    args = parser.parse_args(argv)
    if not args.context.startswith("kind-"):
        print("gate: refusing context %s: not a kind context" % args.context, file=sys.stderr)
        return 2
    if not re.search(r"@sha256:[0-9a-f]{64}$", args.worker_image):
        print("gate: the worker image must be pinned by digest", file=sys.stderr)
        return 2
    problems = bindings(args.context)
    print("gate: bindings %s" % ("FAIL" if problems else "ok: " + " ".join(BINDINGS) + " enforce [Deny]"))
    ns_problems = pair(args.context, probe_namespace(), "uk8s-agent-namespace-guard", "only kro", KRO,
                       "namespace guard pair")
    print("gate: namespace guard pair %s" % ("FAIL" if ns_problems else "ok (refused for the caller, admitted for kro)"))
    problems += ns_problems
    try:
        namespaces = agent_namespaces(args.context)
    except RuntimeError as err:
        namespaces, problems = [], problems + [str(err)]
    for ns in namespaces:
        found = pair(args.context, worker_pod(ns, args.worker_image, args.trust_domain), "uk8s-agent-pod-shape",
                     "admitted only from the replicaset-controller", RS_CONTROLLER, "worker pair in " + ns)
        print("gate: worker pair in %s %s" % (ns, "FAIL" if found else "ok (admitted as replicaset-controller, refused for the caller)"))
        problems += found
    if not namespaces:
        if args.require_worker_pair:
            problems.append("no agent namespace exists, so the worker pair cannot run (--require-worker-pair)")
        else:
            print("gate: worker pair not run: no agent namespace exists yet (a pod dry run needs its namespace)")
    for p in problems:
        print("gate: FAIL " + p, file=sys.stderr)
    print("gate: %s" % ("FAILED, do not activate worker-capable namespaces" if problems else "passed"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
