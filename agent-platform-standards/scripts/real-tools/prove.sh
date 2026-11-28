#!/usr/bin/env bash
# Prove the real read-only Kubernetes MCP server on the lab cluster after scripts/real-tools/install.sh
# (docs/REAL-TOOLS.md, evidence/real-tools.md). Checks, each PASS or FAIL:
#   1. the server pod: Ready, sidecar, digest-pinned image, non-root, read-only rootfs, no capabilities, read-only mode;
#   2. its Kubernetes identity (kubectl auth can-i --as): the allowed reads in a bound uk8s-* namespace, and refusals
#      for secrets, exec, port-forward, write verbs, other namespaces and cluster-wide lists;
#   3. through the platform gateway (HTTPS, lab CA verified) with agent tokens from the lab issuer: each granted agent
#      lists exactly its grant and reads real cluster data; an agent without the grant, a token for another audience,
#      another agent's subject, no token and an ungranted tool are refused by the gateway; the tool's own reads of
#      secrets and of namespaces outside its RoleBindings are refused by the API server (its error text is recorded);
#   4. the gateway's decision log lines for this run, and the gateway to tool hop over mutual TLS;
#   5. a pod that is not an agent cannot reach the gateway, and a random pod (meshed or not) cannot reach the tool:
#      first the NetworkPolicy, then, with a temporary path opened, Istio (STRICT mTLS, allow-only-the-gateway);
#   6. GitLab: scripts/real-tools/prove-gitlab.sh, when the GitLab settings exist (docs/REAL-TOOLS.md).
# Tokens are minted into a private temporary directory and never printed. Probe pods are removed at the end.
# Exit codes: 0 every check passed, 1 a check failed or too little memory, 2 missing settings.
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[ -f "$SETTINGS" ] || { echo "real-tools prove: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT); agent_issuer=$(setting AGENT_JWT_ISSUER); prefix=$(setting AGENT_SUBJECT_PREFIX)
host="uk8s-$(setting ENV).$(setting GATEWAY_DNS_SUFFIX)"; gateway=$(setting GATEWAY_NAME); gateway_ns=$(setting GATEWAY_NAMESPACE)
[[ "$context" == kind-* ]] || { echo "real-tools prove: refusing context '$context'" >&2; exit 2; }
for v in agent_issuer gateway gateway_ns; do [ -n "${!v}" ] || { echo "real-tools prove: setting for $v is missing" >&2; exit 2; }; done
KEY=${KRO_LAB_KEY:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/kro-lab/issuer.pem}
[ -f "$KEY" ] || { echo "real-tools prove: lab issuer key not found" >&2; exit 2; }
available=$(free -g | awk '/^Mem:/ {print $7}')
(( available >= 5 )) || { echo "real-tools prove: only $available GiB of memory available, need 5 GiB" >&2; exit 1; }

k() { kubectl --context "$context" "$@"; }
failures=0
source scripts/kro/proof-checks.sh
source cluster/lib/port-forward.sh
work=$(mktemp -d); chmod 700 "$work"
port=${REAL_TOOLS_PORT:-18490}
probes_applied=no
# Run-specific probe Events (namespace/name), deleted by name in cleanup. RUN_ID is overridable for the offline test.
run_id=${REAL_TOOLS_RUN_ID:-$(date -u +%Y%m%d%H%M%S)-$$}
probe_events=()
delete_probe_events() {
  local entry
  for entry in "${probe_events[@]}"; do
    k -n "${entry%%/*}" delete event "${entry#*/}" --ignore-not-found --wait=false >/dev/null 2>&1 || true
  done
}
cleanup() {
  delete_probe_events
  stop_port_forwards
  k -n uk8s-tools-k8s delete networkpolicy uk8s-real-tools-probe-open --ignore-not-found --wait=false >/dev/null 2>&1 || true
  # Wait (bounded) for the namespace to go: its unmeshed probe pod would otherwise be a mesh-check offender in the
  # rebuild smoke that follows straight after (cold VM proof, 2026-11-28).
  if [ "$probes_applied" = yes ]; then k delete namespace uk8s-real-tools-probe --ignore-not-found --timeout=180s >/dev/null 2>&1 || true; fi
  rm -rf "$work"
}
trap cleanup EXIT
server=uk8s-k8s-reader-mcp; tns=uk8s-tools-k8s
sa=system:serviceaccount:$tns:uk8s-k8s-reader
mint() { (umask 077 && python3 -I scripts/kro/lab/jwt.py mint "$KEY" "$agent_issuer" "$1" "$2" > "$work/$3"); }
mcp() { PROBE_HOST=$host python3 -I scripts/real-tools/mcp_client.py "$@" 2>&1 || echo "000 client-exit"; }
first() { head -n 1 <<<"$1"; }
excerpt() { sed -n '2,$p' <<<"$1" | head -n "${2:-6}" | cut -c1-160 | sed 's/^/    | /'; }
start=$(date -u +%FT%TZ)
echo "real-tools prove: start $start context=$context available_gib=$available"

# 1. The server pod.
pod=$(k -n "$tns" get pods -l "app.kubernetes.io/name=$server" -o jsonpath='{.items[0].metadata.name}')
check "$server pod Ready" True "$(k -n "$tns" get pod "$pod" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"
check "$server pod has a mesh sidecar" yes "$(k -n "$tns" get pod "$pod" -o jsonpath='{.spec.initContainers[*].name} {.spec.containers[*].name}' | grep -qw istio-proxy && echo yes || echo no)"
check "$server image pinned by digest (kagent-tools 0.3.0)" yes "$(k -n "$tns" get pod "$pod" -o jsonpath='{.spec.containers[?(@.name=="mcp")].image}' | grep -q '^ghcr.io/kagent-dev/kagent/tools@sha256:' && echo yes || echo no)"
check "$server container hardening (non-root, read-only rootfs, no privilege escalation, drop ALL)" "true true false ALL" \
  "$(k -n "$tns" get pod "$pod" -o jsonpath='{.spec.securityContext.runAsNonRoot} {.spec.containers[?(@.name=="mcp")].securityContext.readOnlyRootFilesystem} {.spec.containers[?(@.name=="mcp")].securityContext.allowPrivilegeEscalation} {.spec.containers[?(@.name=="mcp")].securityContext.capabilities.drop[*]}')"
check "$server runs as its own ServiceAccount" uk8s-k8s-reader "$(k -n "$tns" get pod "$pod" -o jsonpath='{.spec.serviceAccountName}')"
server_log=$(k -n "$tns" logs "$pod" -c mcp 2>/dev/null || true)
check "$server started in read-only mode with only the k8s tools" yes \
  "$(grep -q 'Running in read-only mode' <<<"$server_log" && grep -q 'tools=k8s' <<<"$server_log" && echo yes || echo no)"
check "$tns STRICT peer authentication" STRICT "$(k -n "$tns" get peerauthentication uk8s-default -o jsonpath='{.spec.mtls.mode}')"
check "$tns allow-gateway policy names only the gateway identity" "$(setting TRUST_DOMAIN)/ns/$gateway_ns/sa/$(setting GATEWAY_SERVICE_ACCOUNT)" \
  "$(k -n "$tns" get authorizationpolicy uk8s-allow-gateway -o jsonpath='{.spec.rules[*].from[*].source.principals[*]}')"

# 2. The tool's Kubernetes identity.
bound=uk8s-sentinel-investigator
can() { k auth can-i "$@" --as "$sa" 2>/dev/null || true; }
for q in "list pods -n $bound" "get pods --subresource=log -n $bound" "list events -n $bound" "list events.events.k8s.io -n $bound" \
         "list deployments.apps -n $bound" "list replicasets.apps -n $bound" "list services -n $bound" "list configmaps -n $bound" \
         "watch pods -n uk8s-overseer-health"; do
  # shellcheck disable=SC2086
  check "can-i $q (allowed read)" yes "$(can $q)"
done
for q in "get secrets -n $bound" "list secrets -n $bound" "create pods --subresource=exec -n $bound" "get pods --subresource=exec -n $bound" \
         "create pods --subresource=portforward -n $bound" "create pods --subresource=attach -n $bound" \
         "delete pods -n $bound" "create pods -n $bound" "patch deployments.apps -n $bound" "update configmaps -n $bound" \
         "create deployments.apps -n $bound" "list pods -n kagent" "list pods -n kube-system" "list secrets -n kube-system" \
         "list pods -n uk8s-pki" "list pods --all-namespaces" "list namespaces" "list nodes" "impersonate serviceaccounts -n $bound" \
         "create rolebindings.rbac.authorization.k8s.io -n $bound" "list pods -n default" \
         "get namespaces/$bound"; do
  # shellcheck disable=SC2086
  check "can-i $q (refused)" no "$(can $q)"
done
echo "  INFO RoleBindings uk8s-k8s-reader in: $(k get rolebindings -A -l app.kubernetes.io/part-of=uk8s-real-tools -o jsonpath='{range .items[*]}{.metadata.namespace}{" "}{end}')"

# 3. Through the gateway.
REPLICA_CONTEXT=$context bash scripts/replica/tls.sh ca-cert "$work/ca.crt" >/dev/null
export PROBE_CACERT=$work/ca.crt PROBE_RESOLVE=127.0.0.1
start_port_forward "$work/forward.log" port 8443 kubectl --context "$context" -n "$gateway_ns" port-forward "svc/$gateway" \
  || { echo "real-tools prove: port-forward to the gateway failed" >&2; exit 1; }
base="https://$host:$port"
for row in $(jq -r --arg s "$server" '.grants[] | select(.server == $s) | "\(.namespace)=\(.tools | sort | join(","))"' examples/grant-matrix.json); do
  ns=${row%%=*}; granted=${row#*=}
  mint "$ns/$server" "$prefix$ns/$ns-agent" "$ns.tok"
  url="$base/mcp/$ns/$server"
  check "$ns lists exactly its grant on $server" "200 $granted" "$(first "$(mcp list "$url" "$work/$ns.tok")")"
  out=$(mcp call "$url" "$work/$ns.tok" k8s_get_resources "{\"resource_type\":\"pods\",\"namespace\":\"$ns\"}")
  worker=$(k -n "$ns" get pods -l "ate.dev/worker-pool=$ns-workers" -o jsonpath='{.items[0].metadata.name}')
  real=$( [ "$(first "$out")" = "200 ok" ] && [ -n "$worker" ] && grep -qF "$worker" <<<"$out" && echo "200 ok, names $worker" || echo "$(first "$out")")
  check "$ns k8s_get_resources pods in $ns returns real cluster data" "200 ok, names $worker" "$real"
  excerpt "$out" 3
  echo "$ns $real" >> "$work/controls"
  for extra in k8s_describe_resource k8s_get_pod_logs k8s_get_events k8s_get_resource_yaml k8s_get_cluster_configuration k8s_delete_resource k8s_apply_manifest k8s_execute_command; do
    grep -qw "$extra" <<<"${granted//,/ }" && continue
    refused_after "$ns ungranted tool $extra refused by the gateway" "$(first "$out")" "200 ok" "400 refused" \
      "$(first "$(mcp call "$url" "$work/$ns.tok" "$extra" "{\"namespace\":\"$ns\",\"resource_type\":\"pods\"}")")"
  done
  refused_after "$ns $server without a token" "$(first "$out")" "200 ok" "401 authentication-failed" "$(first "$(mcp list "$url" none)")"
done

s=uk8s-sentinel-investigator; surl="$base/mcp/$s/$server"
control=$(first "$(mcp call "$surl" "$work/$s.tok" k8s_get_resources "{\"resource_type\":\"pods\",\"namespace\":\"$s\"}")")
# Events: agent namespaces are often quiet and events expire after about an hour, so each namespace granted
# k8s_get_events gets a harmless, run-specific Event (involvedObject: its worker ServiceAccount) created as the operator,
# and the tool, called with that agent's own token, must return exactly that reason. cleanup deletes each by name.
probe_event() {   # namespace name reason serviceaccount
  local ts; ts=$(date -u +%FT%TZ)
  jq -n --arg ns "$1" --arg name "$2" --arg reason "$3" --arg sa "$4" --arg ts "$ts" '{
    apiVersion: "v1", kind: "Event",
    metadata: {name: $name, namespace: $ns, labels: {"app.kubernetes.io/part-of": "uk8s-real-tools-proof"}},
    involvedObject: {apiVersion: "v1", kind: "ServiceAccount", namespace: $ns, name: $sa},
    reason: $reason, message: "real-tools prove: harmless probe event, deleted at the end of the run",
    type: "Normal", source: {component: "uk8s-real-tools-prove"}, count: 1, firstTimestamp: $ts, lastTimestamp: $ts
  }' | k create -f - >/dev/null
}
for ens in $(jq -r --arg s "$server" '.grants[] | select(.server == $s and any(.tools[]; . == "k8s_get_events")) | .namespace' examples/grant-matrix.json); do
  reason="UK8SProofProbe-$run_id"; ename="uk8s-proof-probe-$run_id"
  esa=$(k -n "$ens" get pods -l "ate.dev/worker-pool=$ens-workers" -o jsonpath='{.items[0].spec.serviceAccountName}' 2>/dev/null || true)
  esa=${esa:-$ens-agent}
  # Register for cleanup only after this run created the Event, so cleanup never deletes an Event it did not make.
  if probe_event "$ens" "$ename" "$reason" "$esa"; then probe_events+=("$ens/$ename"); else echo "  INFO could not create probe event $ename in $ens"; reason=""; fi
  events=$(mcp call "$base/mcp/$ens/$server" "$work/$ens.tok" k8s_get_events "{\"namespace\":\"$ens\"}")
  event_status="no matching event record"
  if [ "$(first "$events")" = "200 ok" ] && [ -n "$reason" ] &&
    jq -e --arg reason "$reason" '
      .kind as $list_kind |
      ($list_kind == "EventList" or $list_kind == "List") and
      any(.items[]?; .reason == $reason and
        (.kind == "Event" or (.kind == null and $list_kind == "EventList")))
    ' >/dev/null 2>&1 <<<"${events#*$'\n'}"; then
    event_status="matched event reason"
  fi
  check "$ens k8s_get_events in $ens returns this run's probe event (reason $reason)" "matched event reason" "$event_status"
  grep -F "\"reason\": \"$reason\"" <<<"$events" | head -n 1 | cut -c1-160 | sed 's/^/    | /' || true
done
# An agent without the grant (Assay is granted only the stub server): no route of its own, and its token is refused on
# Sentinel's route (another audience); a token naming Sentinel's audience but Assay's subject passes JWT checks and is
# then refused by the MCP authorization rule (subject and tool).
a=uk8s-assay-evaluator
mint "$a/$server" "$prefix$a/$a-agent" assay.tok
mint "$s/$server" "$prefix$a/$a-agent" assay-as-sentinel.tok
code=$(curl -s -o /dev/null -w '%{http_code}' --cacert "$work/ca.crt" --resolve "$host:$port:127.0.0.1" -X POST -H 'Content-Type: application/json' \
  "$base/mcp/$a/$server" -d '{}' || true)
refused_after "$a has no route to $server (no grant)" "$control" "200 ok" 404 "$code"
refused_after "$a token on $s route (another audience)" "$control" "200 ok" "401 authentication-failed" "$(first "$(mcp list "$surl" "$work/assay.tok")")"
check "$a subject with $s audience lists no tools" "200 " "$(first "$(mcp list "$surl" "$work/assay-as-sentinel.tok")")"
refused_after "$a subject with $s audience calling k8s_get_resources" "$control" "200 ok" "400 refused" \
  "$(first "$(mcp call "$surl" "$work/assay-as-sentinel.tok" k8s_get_resources "{\"resource_type\":\"pods\",\"namespace\":\"$s\"}")")"
# The tool's own reads outside its RBAC: the call is admitted (granted tool), the tool answers with an error (kagent-tools
# returns only "failed: exit status 1"), and the API server's refusal is in the tool server's own log (kubectl output).
reads_since=$(date -u +%FT%TZ)
for q in "secrets|$s" "pods|kagent" "secrets|kube-system" "pods|uk8s-pki" "pods|*"; do
  r=${q%%|*}; n=${q#*|}
  if [ "$n" = "*" ]; then args="{\"resource_type\":\"$r\",\"all_namespaces\":true}"; else args="{\"resource_type\":\"$r\",\"namespace\":\"$n\"}"; fi
  echo "$r|$n|$(first "$(mcp call "$surl" "$work/$s.tok" k8s_get_resources "$args")")" >> "$work/reads"
done
sleep 2
tool_log=$(k -n "$tns" logs "$pod" -c mcp --since-time="$reads_since" 2>/dev/null | grep -F 'Error from server (Forbidden)' || true)
while IFS='|' read -r r n answer; do
  if [ "$n" = "*" ]; then want="cannot list resource \\\"$r\\\" in API group \\\"\\\" at the cluster scope"; where="all namespaces"
  else want="cannot list resource \\\"$r\\\" in API group \\\"\\\" in the namespace \\\"$n\\\""; where=$n; fi
  denied=$(grep -F "User \\\"$sa\\\" $want" <<<"$tool_log" | head -n 1 || true)
  refused_after "$s k8s_get_resources $r in $where: tool error and API server Forbidden in the tool log" "$control" "200 ok" "200 error, Forbidden" \
    "$answer$( [ -n "$denied" ] && echo ", Forbidden" || echo ", no Forbidden line")"
  [ -n "$denied" ] && echo "    | $(grep -oE 'Error from server \(Forbidden\)[^"]*"[^"]*"[^"]*' <<<"$denied" | head -n 1 | cut -c1-200)" || true
done < "$work/reads"

# 4. Decision log and mTLS.
sleep 2
echo "--- gateway decision log for /mcp/*/$server since $start (status, reason, subject, tool)"
k -n "$gateway_ns" logs "deploy/$gateway" --since-time="$start" 2>/dev/null | grep -F "/$server" \
  | grep -oE 'http\.path=[^ ]+|http\.status=[0-9]+|reason=[^ ]+|jwt\.sub=[^ ]+|mcp\.method=[^ ]+|mcp\.tool\.name=[^ ]+|error="[^"]*"' \
  | paste -sd' ' | sed 's/ http\.path=/\nhttp.path=/g' | sort | uniq -c | sort -rn | head -n 25 | cut -c1-260 | sed 's/^/    /' || true
gw_principal="spiffe://$(setting TRUST_DOMAIN)/ns/$gateway_ns/sa/$(setting GATEWAY_SERVICE_ACCOUNT)"
mtls=$(k -n "$tns" exec "$pod" -c istio-proxy -- pilot-agent request GET stats/prometheus 2>/dev/null \
  | awk -v p="source_principal=\"$gw_principal\"" '/^istio_(requests|tcp_connections_opened)_total\{/ && /reporter="destination"/ \
      && /connection_security_policy="mutual_tls"/ && index($0, p) {s += $NF} END {print s + 0}')
check "gateway to $server over mutual TLS (destination sidecar counted the gateway identity)" yes "$( [ "${mtls%.*}" -gt 0 ] && echo yes || echo "no ($mtls)")"

# 5. Pods that are not agents.
k wait --for=delete namespace/uk8s-real-tools-probe --timeout=180s >/dev/null 2>&1 || true   # a previous run's probes
python_image=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8
sed -e "s|<PYTHON_IMAGE>|$python_image|g" -e "s|<ISTIO_REVISION>|$(setting ASM_REVISION)|g" scripts/real-tools/probes.yaml | k apply -f - >/dev/null
probes_applied=yes
k -n uk8s-real-tools-probe wait --for=condition=Ready pod/uk8s-rt-probe-mesh pod/uk8s-rt-probe-plain --timeout="$ROLLOUT_TIMEOUT" >/dev/null
sleep 5
direct() { k -n uk8s-real-tools-probe exec "$1" -c probe -- python -I -c "$(cat scripts/kro/lab/mesh_probe.py)" "$2" 2>&1 | tail -n 1; }
tool_url="http://$server.$tns.svc.cluster.local/mcp"
for p in uk8s-rt-probe-plain uk8s-rt-probe-mesh; do
  check "NetworkPolicy: $p (not an agent) to the platform gateway" timeout "$(direct "$p" "http://$gateway.$gateway_ns.svc.cluster.local:8080/")"
  check "NetworkPolicy: $p to $server directly" timeout "$(direct "$p" "$tool_url")"
done
k apply -f scripts/real-tools/probe-open.yaml >/dev/null
sleep 5
check "Istio STRICT mTLS: plaintext from uk8s-rt-probe-plain to $server (network path open)" reset "$(direct uk8s-rt-probe-plain "$tool_url")"
check "Istio authorization: uk8s-rt-probe-mesh (mesh identity, not the gateway) to $server (network path open)" http-403 "$(direct uk8s-rt-probe-mesh "$tool_url")"
k -n "$tns" delete networkpolicy uk8s-real-tools-probe-open --wait=false >/dev/null

# 6. GitLab, when its settings exist (docs/REAL-TOOLS.md): its own script, own probe namespace and port.
REAL=${REAL_TOOLS_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/real-tools.env}
if python3 -I scripts/real-tools/render.py gitlab-ready "$REAL"; then
  echo "--- GitLab: scripts/real-tools/prove-gitlab.sh"
  if bash scripts/real-tools/prove-gitlab.sh; then pass "GitLab proof (prove-gitlab.sh exit 0)"; else fail "GitLab proof (prove-gitlab.sh failed)"; fi
else
  echo "  INFO GitLab not configured: skipped (docs/REAL-TOOLS.md)"
fi

echo "real-tools prove: end $(date -u +%FT%TZ) failures=$failures"
(( failures == 0 ))
