#!/usr/bin/env python3
"""Server-side dry run of the admission fixtures (tests/fixtures/admission/cases.json) against one kind context.

Every call is `kubectl --context <ctx> create --dry-run=server` (or, for the "live" cases, `delete --dry-run=server` or
`patch --dry-run=server` on an object that exists on the lab), so nothing is created, deleted or changed; `get` before
and after each case confirms it. A case with "as" is sent impersonating that identity (kubectl --as), which is how the
worker provenance rules are tested: the same pod is refused from any identity but the replicaset-controller. In deny mode a bad manifest must be refused by the named ValidatingAdmissionPolicy with its
message; in audit mode it must be accepted with a warning naming the policy. A good manifest must be accepted with
no warning from a uk8s policy other than uk8s-image-digest (Warn only, see policies/admission/uk8s-admission.yaml).
Usage: python3 scripts/admission/check.py --context kind-<CLUSTER> [--mode deny|audit] [--gateway-identity NS/SA]
--gateway-identity: the platform gateway's namespace and service account when it is not the legacy lab gateway
(uk8s-platform-gateway): the chart path's app listener is uk8s-stack-app/uk8s-stack-app (STACK-10). Fixtures that name the
legacy gateway principal are sent with it replaced; nothing else changes.
Exit codes: 0 every case as expected, 1 a case was not, 2 bad usage.
"""

import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "admission"
POLICY = re.compile(r"ValidatingAdmissionPolicy '([^']+)' with binding '[^']+' denied request: (.*)")
WARNING = re.compile(r"Validation failed for ValidatingAdmissionPolicy '([^']+)' with binding '[^']+': (.*)")
KIND_RESOURCE = {"Pod": "pod", "Namespace": "namespace", "AuthorizationPolicy": "authorizationpolicies.security.istio.io",
                 "PeerAuthentication": "peerauthentications.security.istio.io", "Deployment": "deployments.apps",
                 "ReplicaSet": "replicasets.apps", "WorkerPool": "workerpools.ate.dev"}


def identity(path):
    text = path.read_text(encoding="utf-8")
    kind = re.search(r"^kind: (\S+)", text, re.M).group(1)
    name = re.search(r"^  name: (\S+)", text, re.M).group(1)
    ns = re.search(r"^  namespace: (\S+)", text, re.M)
    return KIND_RESOURCE[kind], name, ns.group(1) if ns else None


LEGACY_GATEWAY = "ns/uk8s-platform-gateway/sa/uk8s-platform-gateway"
GATEWAY = None  # "ns/<namespace>/sa/<service account>" from --gateway-identity


def fixture_file(path, gateway=None):
    """The fixture to send: the file itself, or a private copy naming the configured gateway principal."""
    text = path.read_text(encoding="utf-8")
    if not gateway or LEGACY_GATEWAY not in text:
        return str(path)
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", prefix="uk8s-adm-", delete=False, encoding="utf-8")
    with handle:
        handle.write(text.replace(LEGACY_GATEWAY, gateway))
    return handle.name


def kubectl(context, args):
    proc = subprocess.run(["kubectl", "--context", context] + args, capture_output=True, text=True, timeout=60)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def exists(context, resource, name, ns):
    """The object's resourceVersion, or False when it does not exist (a live case must leave it unchanged)."""
    code, out = kubectl(context, ["get", resource, name, "-o", "jsonpath={.metadata.resourceVersion}"] + (["-n", ns] if ns else []))
    return out or True if code == 0 else False


def impersonate(case):
    return ["--as=" + case["as"]] if case.get("as") else []


def check(context, mode, case):
    if "verb" in case:
        resource, name = case["target"].split("/", 1)
        ns = case.get("namespace")
        scope = ["-n", ns] if ns else []
        if case["verb"] == "delete":
            args = ["delete", "--dry-run=server", "--wait=false", resource, name] + scope
            done = "deleted"
        else:
            args = ["patch", "--dry-run=server", "--type=merge", "-p", json.dumps(case["patch"]), resource, name] + scope
            done = "patched"
        return judge(context, mode, case, args + impersonate(case), resource, name, ns, True, done)
    path = FIXTURES / case["file"]
    resource, name, ns = identity(path)
    sent = fixture_file(path, GATEWAY)
    args = ["create", "--dry-run=server", "-f", sent] + impersonate(case)
    try:
        return judge(context, mode, case, args, resource, name, ns, False, "created (server dry run)")
    finally:
        if sent != str(path):
            pathlib.Path(sent).unlink()


def judge(context, mode, case, args, resource, name, ns, present, done):
    before = exists(context, resource, name, ns)
    code, out = kubectl(context, args)
    after = exists(context, resource, name, ns)
    denied = POLICY.search(out)
    warned = [(p, m) for p, m in WARNING.findall(out) if p != "uk8s-image-digest"]
    if case["expect"] == "refused" and mode == "deny":
        ok = code != 0 and denied and denied.group(1) == case["policy"] and case["message"] in denied.group(2)
        seen = "refused by %s: %s" % (denied.group(1), denied.group(2)) if denied else "exit %d: %s" % (code, out[:200])
    elif case["expect"] == "refused":
        ok = code == 0 and any(p == case["policy"] and case["message"] in m for p, m in warned)
        seen = "accepted with warning %s" % warned if warned else "exit %d, no warning: %s" % (code, out[:200])
    else:
        ok = code == 0 and not warned and done in out
        seen = "accepted (server dry run)" if ok else "exit %d: %s" % (code, out[:300])
    same = before == after and bool(before) == present
    ok = bool(ok) and same
    return ok, seen + ("" if same else " [object %s or changed]" % ("missing" if present else "exists"))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    parser.add_argument("--mode", choices=("deny", "audit"), default="deny")
    parser.add_argument("--gateway-identity", help="NS/SA of the platform gateway (default: the legacy lab gateway)")
    args = parser.parse_args(argv)
    global GATEWAY
    if args.gateway_identity:
        if not re.fullmatch(r"[a-z0-9-]{1,63}/[a-z0-9-]{1,63}", args.gateway_identity):
            print("check.py: --gateway-identity must be NS/SA", file=sys.stderr)
            return 2
        GATEWAY = "ns/%s/sa/%s" % tuple(args.gateway_identity.split("/"))
    if not args.context.startswith("kind-"):
        print("check.py: refusing context %s: not a kind context" % args.context, file=sys.stderr)
        return 2
    data = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
    cases = data["cases"] + data.get("live", [])
    failures = 0
    for case in cases:
        ok, seen = check(args.context, args.mode, case)
        failures += not ok
        label = case.get("file") or "%s %s" % (case["verb"], case["target"])
        label += " as %s" % case["as"] if case.get("as") else ""
        print("%s %s (%s): %s" % ("OK  " if ok else "FAIL", label, case["expect"], seen))
    print("check.py: %d of %d as expected in %s mode; nothing created, deleted or changed" % (len(cases) - failures, len(cases), args.mode))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
