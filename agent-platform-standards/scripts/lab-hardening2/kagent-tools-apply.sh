#!/usr/bin/env bash
# ADM-IMP-01 (lab-hardening2, optional step): take cluster-admin away from kagent/kagent-tools.
#
#   kagent-tools-apply.sh <kind-context>
#
# 1. Applies ClusterRole and ClusterRoleBinding uk8s-kagent-tools-least (kagent-tools-least.yaml: read only, no Secrets).
# 2. Empties the rules of the chart's ClusterRole kagent-tools-cluster-admin-role. The role and its binding stay (Helm
#    owns them; roleRef is immutable), so the binding grants nothing. No restart: RBAC applies to the next request.
# Before-state: evidence/lab-hardening2/before-kagent-tools-clusterrole.json. Undo: kagent-tools-rollback.sh.
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
need_context "${1:-}"
before="$BEFORE/before-kagent-tools-clusterrole.json"
if [[ ! -s "$before" ]]; then   # first apply on this cluster: record the chart role's rules
  mkdir -p "$BEFORE"
  "${K[@]}" get clusterrole kagent-tools-cluster-admin-role -o json |
    python3 -I -c 'import json,sys; print(json.dumps({"rules": json.load(sys.stdin)["rules"]}, indent=2))' > "$before"
  say "recorded the before-state in $before"
fi
grep -q '"rules": \[\]' "$before" && die "the recorded before-state has no rules ($before): refusing to overwrite it with an emptied role"
"${K[@]}" apply -f "$HARDEN/kagent-tools-least.yaml"
"${K[@]}" patch clusterrole kagent-tools-cluster-admin-role --type json -p '[{"op": "replace", "path": "/rules", "value": []}]'
"${K[@]}" auth can-i impersonate users --as system:serviceaccount:kagent:kagent-tools || true
say "applied"
