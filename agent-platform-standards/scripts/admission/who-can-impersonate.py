#!/usr/bin/env python3
"""Read only: who holds the impersonate verb on the cluster (second review, GLM 3).

The uk8s admission policies decide provenance from request.userInfo. A caller allowed to impersonate users, groups or
service accounts can present itself as the replicaset-controller, kro or ate-controller and pass those checks, so the
holders of impersonate are part of the trusted base. This lists every ClusterRole and Role granting impersonate (or *)
on users, groups, serviceaccounts or userextras (or *), and the subjects bound to them. Nothing is changed.
Usage: who-can-impersonate.py --context kind-<CLUSTER>     Exit codes: 0 listed, 2 bad usage or kubectl error.
"""

import argparse
import json
import subprocess
import sys

TARGETS = {"users", "groups", "serviceaccounts", "userextras", "userextras/scopes", "uids", "*"}


def kubectl_json(context, args):
    proc = subprocess.run(["kubectl", "--context", context, "get"] + args + ["-o", "json"], capture_output=True,
                          text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[:300])
    return json.loads(proc.stdout)["items"]


def grants(role):
    for rule in role.get("rules") or []:
        verbs, resources = set(rule.get("verbs") or []), set(rule.get("resources") or [])
        groups = set(rule.get("apiGroups") or [])
        if verbs & {"impersonate", "*"} and resources & TARGETS and groups & {"", "*", "authentication.k8s.io"}:
            return True
    return False


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    args = parser.parse_args(argv)
    try:
        croles = {r["metadata"]["name"] for r in kubectl_json(args.context, ["clusterroles"]) if grants(r)}
        roles = {(r["metadata"]["namespace"], r["metadata"]["name"]) for r in kubectl_json(args.context, ["roles", "-A"]) if grants(r)}
        crbs = kubectl_json(args.context, ["clusterrolebindings"])
        rbs = kubectl_json(args.context, ["rolebindings", "-A"])
    except RuntimeError as err:
        print("who-can-impersonate: kubectl failed: %s" % err, file=sys.stderr)
        return 2
    print("roles granting impersonate: ClusterRole %s; Role %s" % (
        ", ".join(sorted(croles)) or "none", ", ".join("%s/%s" % r for r in sorted(roles)) or "none"))
    rows = []
    for b in crbs:
        if b["roleRef"]["kind"] == "ClusterRole" and b["roleRef"]["name"] in croles:
            rows.append(("ClusterRoleBinding", b["metadata"]["name"], "cluster-wide", b["roleRef"]["name"], b.get("subjects") or []))
    for b in rbs:
        ns = b["metadata"]["namespace"]
        ref = b["roleRef"]
        if (ref["kind"] == "ClusterRole" and ref["name"] in croles) or (ref["kind"] == "Role" and (ns, ref["name"]) in roles):
            rows.append(("RoleBinding", "%s/%s" % (ns, b["metadata"]["name"]), ns, ref["name"], b.get("subjects") or []))
    for kind, name, scope, role, subjects in sorted(rows, key=lambda r: (r[0], r[1])):
        who = ", ".join("%s %s%s" % (s["kind"], s.get("namespace") + "/" if s.get("namespace") else "", s["name"]) for s in subjects) or "no subjects"
        print("%s %s (%s, role %s): %s" % (kind, name, scope, role, who))
    print("who-can-impersonate: %d binding(s) grant impersonate; read only, nothing changed" % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
