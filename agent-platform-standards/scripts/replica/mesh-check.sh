#!/usr/bin/env bash
# Checks the mesh data plane of everything in the uk8s-* namespaces, and fails on any gap (Sol A5, second review):
#   - every uk8s-* namespace carries uk8s.io/mesh=enabled (the label istiod discovers, scripts/replica/istiod-values.yaml);
#   - the inventory is not empty, and every namespace named in $MESH_EXPECT_NAMESPACES (space-separated) has at least
#     one running pod;
#   - every workload identity named in $MESH_EXPECT_IDENTITIES (space-separated <namespace>/<serviceaccount>, the
#     SPIFFE identity spiffe://cluster.local/ns/<namespace>/sa/<serviceaccount>) has a running pod whose data plane is
#     VERIFIED; an expected identity with no running pod is an offender, one with only unverified pods is UNVERIFIED;
#   - every running pod has a mesh data plane, classified per mode:
#       sidecar             an istio-proxy container (or native sidecar) that is Ready AND that istiod itself reports as
#                           synced now: istiod's /debug/syncz (what istioctl proxy-status reads, fetched live with
#                           pilot-discovery request in each istiod pod) lists the proxy <pod>.<namespace> with CDS, LDS
#                           and RDS sent and acknowledged at the same version. Not listed or sent != acked is an offender.
#                           Cached Envoy version counters are no longer accepted.
#       agentgateway-istio  a Ready container whose CA_ADDRESS points at istiod. This is a marker only: agentgateway takes
#                           its xDS from the agentgateway control plane, not istiod, and has no admin interface this script
#                           can read, so the row is UNVERIFIED (the gateway-to-backend mTLS hops are measured separately,
#                           at the destination sidecars, by scripts/kro/prove.sh and evidence/mesh-tls.md).
#       ambient             the annotation ambient.istio.io/redirection=enabled. A marker only (no ztunnel capture is
#                           read), so the row is UNVERIFIED.
#   - a pending pod is an offender (no running data plane yet).
# Every pod is listed (INVENTORY lines, with its identity and VERIFIED or UNVERIFIED). This is configuration and
# control-plane sync only: it proves no traffic was mTLS. Read only.
#
# Usage: mesh-check.sh [<kind-context>]   (default: $MESH_CHECK_CONTEXT, then $REPLICA_CONTEXT)
# Exit codes: 0 every row VERIFIED (PASS), 1 offenders (FAIL), 2 usage or kubectl error, 3 no offenders but some rows or
# expected identities UNVERIFIED (the last line then reads "mesh-check: UNVERIFIED ...", never PASS).
# Wired into scripts/replica/smoke.sh and scripts/kro/prove.sh.
set -euo pipefail

context=${1:-${MESH_CHECK_CONTEXT:-${REPLICA_CONTEXT:-}}}
[[ -n "$context" ]] || { echo "mesh-check: name the kubectl context (argument, MESH_CHECK_CONTEXT or REPLICA_CONTEXT)" >&2; exit 2; }
command -v jq >/dev/null || { echo "mesh-check: missing tool: jq" >&2; exit 2; }
istio_ns=${MESH_ISTIOD_NAMESPACE:-istio-system}

namespaces=$(kubectl --context "$context" get namespaces -o json) || { echo "mesh-check: cannot list namespaces" >&2; exit 2; }
pods=$(kubectl --context "$context" get pods --all-namespaces -o json) || { echo "mesh-check: cannot list pods" >&2; exit 2; }
# Live sync state from every istiod pod (the same source as istioctl proxy-status). An unreadable istiod leaves the
# list empty, so every sidecar becomes an offender rather than passing on its own readiness.
syncz='[]'
for istiod in $(kubectl --context "$context" -n "$istio_ns" get pods -l app=istiod --field-selector=status.phase=Running \
                  -o jsonpath='{.items[*].metadata.name}' 2>/dev/null || true); do
  one=$(kubectl --context "$context" -n "$istio_ns" exec "$istiod" -c discovery -- pilot-discovery request GET /debug/syncz 2>/dev/null || true)
  if jq -e 'type == "array"' >/dev/null 2>&1 <<<"$one"; then syncz=$(jq -c --argjson a "$syncz" '$a + .' <<<"$one"); fi
done

report=$(printf '%s\n%s\n%s\n' "$namespaces" "$pods" "$syncz" | jq -rs --arg expect "${MESH_EXPECT_NAMESPACES:-}" \
  --arg identities "${MESH_EXPECT_IDENTITIES:-}" '
  def statuses: [(.status.containerStatuses // [])[], (.status.initContainerStatuses // [])[]];
  def sidecar: [(.spec.containers // [])[], (.spec.initContainers // [])[]] | map(.name) | index("istio-proxy") != null;
  def gwnames: [(.spec.containers // [])[] | select([(.env // [])[] | select(.name == "CA_ADDRESS") | (.value // "")
                 | test("^https://istiod[-.a-z0-9]*:15012$")] | any) | .name];
  def ambient: (.metadata.annotations // {})["ambient.istio.io/redirection"] == "enabled";
  def ident: "\(.metadata.namespace)/\(.spec.serviceAccountName // "default")";
  def synced($sz): (.metadata.name + "." + .metadata.namespace) as $id
    | [$sz[] | select(.proxy == $id)] as $e
    | if ($e | length) == 0 then "not listed by istiod (no live xDS stream)"
      elif ([$e[] | ((.cluster_sent // "") != "" and .cluster_sent == .cluster_acked
                    and (.listener_sent // "") != "" and .listener_sent == .listener_acked
                    and (.route_sent // "") == (.route_acked // ""))] | any) then "synced"
      else "stale (sent != acked: CDS \($e[0].cluster_sent // "-")/\($e[0].cluster_acked // "-"), LDS \($e[0].listener_sent // "-")/\($e[0].listener_acked // "-"))" end;
  def plane($sz):
    . as $p | ($p | statuses) as $st
    | if ($p | sidecar) then
        ([$st[] | select(.name == "istio-proxy") | .ready] | any) as $r
        | ($p | synced($sz)) as $s
        | {kind: "sidecar", ready: $r, verified: ($r and $s == "synced"), sync: $s}
      elif ($p | gwnames | length) > 0 then
        ($p | gwnames) as $g | ([$st[] | select(.name as $n | $g | index($n)) | .ready] | (length > 0 and all)) as $r
        | {kind: "agentgateway-istio", ready: $r, verified: false, sync: "marker only (CA_ADDRESS); not readable from istiod"}
      elif ($p | ambient) then {kind: "ambient", ready: true, verified: false, sync: "marker only (annotation); no ztunnel capture"}
      else {kind: "none", ready: false, verified: false, sync: "none"} end;
  .[0] as $ns | .[1] as $pods | .[2] as $sz | ($ns.items | map(select(.metadata.name | startswith("uk8s-")))) as $mine
  | ($mine | map(.metadata.name)) as $names
  | [$pods.items[] | select(.metadata.namespace as $n | $names | index($n))] as $all
  | [$all[] | select((.status.phase // "Pending") == "Running") | . + {plane: plane($sz)}] as $running
  | ($mine[] | select((.metadata.labels // {})["uk8s.io/mesh"] != "enabled")
      | "OFFENDER namespace \(.metadata.name): not labelled uk8s.io/mesh=enabled"),
    ($all[] | select((.status.phase // "Pending") == "Pending")
      | "OFFENDER pod \(.metadata.namespace)/\(.metadata.name): pending, no running data plane"),
    ($running[] | .plane as $d
      | "INVENTORY \(.metadata.namespace)/\(.metadata.name) identity=\(ident) plane=\($d.kind) ready=\($d.ready) \(if $d.verified then "VERIFIED" else "UNVERIFIED" end) sync=\($d.sync)",
        (if $d.kind == "none" then "OFFENDER pod \(.metadata.namespace)/\(.metadata.name): no mesh data plane (no istio-proxy, no ambient redirection, no agentgateway Istio integration)"
         elif ($d.ready | not) then "OFFENDER pod \(.metadata.namespace)/\(.metadata.name): \($d.kind) data plane not Ready"
         elif $d.kind == "sidecar" and ($d.verified | not) then "OFFENDER pod \(.metadata.namespace)/\(.metadata.name): sidecar \($d.sync)"
         elif ($d.verified | not) then "UNVERIFIED pod \(.metadata.namespace)/\(.metadata.name): \($d.kind) \($d.sync)"
         else empty end)),
    ($expect | split(" ") | map(select(length > 0))[] as $e
      | select([$running[] | select(.metadata.namespace == $e)] | length == 0)
      | "OFFENDER expected namespace \($e): no running pod"),
    ($identities | split(" ") | map(select(length > 0))[] as $i
      | [$running[] | select(ident == $i)] as $w
      | if ($w | length) == 0 then "OFFENDER expected identity \($i): no running pod"
        elif ([$w[] | .plane.verified] | any) then "IDENTITY \($i) VERIFIED"
        else "UNVERIFIED expected identity \($i): no pod with a verified data plane" end),
    "SUMMARY \($mine | length) \($running | length) \([$running[] | select(.plane.verified)] | length)"
')

offenders=$(grep -c '^OFFENDER' <<<"$report" || true)
unverified=$(grep -c '^UNVERIFIED' <<<"$report" || true)
read -r _ ns_count pod_count verified_count < <(grep '^SUMMARY' <<<"$report")
grep '^INVENTORY' <<<"$report" || true
grep '^IDENTITY' <<<"$report" || true
grep '^OFFENDER' <<<"$report" || true
grep '^UNVERIFIED' <<<"$report" || true
if (( ns_count == 0 )); then
  echo "mesh-check: FAIL no uk8s-* namespaces on $context"
  exit 1
fi
if (( pod_count == 0 )); then
  echo "mesh-check: FAIL no running pods in $ns_count uk8s-* namespaces on $context (empty inventory)"
  exit 1
fi
if (( offenders > 0 )); then
  echo "mesh-check: FAIL $offenders offender(s) in $ns_count uk8s-* namespaces ($pod_count running pods) on $context"
  exit 1
fi
if (( unverified > 0 )); then
  echo "mesh-check: UNVERIFIED $unverified row(s) marker-only or unverified; $verified_count of $pod_count running pods verified (sidecars synced with istiod) in $ns_count uk8s-* namespaces on $context"
  exit 3
fi
echo "mesh-check: PASS $pod_count running pods in $ns_count uk8s-* namespaces have a Ready sidecar that istiod reports synced now (CDS, LDS, RDS acked) on $context; control-plane sync only, not traffic proof"
