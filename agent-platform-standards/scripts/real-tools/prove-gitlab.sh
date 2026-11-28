#!/usr/bin/env bash
# Prove the real GitLab MCP server on the lab cluster after scripts/real-tools/install.sh with GitLab settings
# (docs/REAL-TOOLS.md, evidence/gitlab-tool.md). Run by scripts/real-tools/prove.sh when GitLab is configured, or alone.
# Checks, each PASS or FAIL:
#   1. the server pod: Ready, sidecar, the configured digest-pinned image, restricted security context, its own
#      ServiceAccount without a token, read-only permission mode, the GitLab token and gateway bearer only from Secrets,
#      limits; STRICT mTLS and allow-only-the-gateway in its namespace;
#   2. inside the pod on loopback: no bearer and a wrong bearer refused (401); the server's own tool list is read-only
#      (every tool readOnlyHint true, no write tool name) and every listed tool is labelled read in catalog/tool-access.json;
#   3. through the platform gateway with Lookout's token: exactly its grant listed; one merge request and the repository
#      tree of GITLAB_PROVE_PROJECT read (counts only, never content); an ungranted read tool and write tools refused by
#      the gateway; no token, another audience, another agent's subject, another agent's own token and an agent with no
#      grant refused; the decision log and the gateway to tool hop over mutual TLS;
#   4. non-agent pods (meshed and plain) cannot reach the gateway or the tool (NetworkPolicy), then with the network path
#      opened, Istio refuses them (STRICT mTLS, allow-only-the-gateway);
#   5. egress: the GitLab host reachable; other hosts and a bare address refused by the NetworkPolicy (seen from the
#      sidecar's own account, which bypasses the sidecar) and by the sidecar's REGISTRY_ONLY policy (seen from the
#      server container with the NetworkPolicy opened).
# The project path and merge request come from the private settings file and are printed only as placeholders.
# Exit codes: 0 every check passed, 1 a check failed or too little memory, 2 missing settings.
set -euo pipefail
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
REAL=${REAL_TOOLS_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/real-tools.env}
[ -f "$SETTINGS" ] || { echo "gitlab prove: settings file not found: $SETTINGS" >&2; exit 2; }
python3 -I scripts/real-tools/render.py gitlab-ready "$REAL" || { echo "gitlab prove: GitLab is not configured ($REAL)" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
real() { local v; v=$(sed -n "s/^$1=//p" "$REAL" | tail -n 1)
  # One release of backward compatibility: *_SECRET_NAME keys were spelled *_SECRET.
  [[ -n "$v" || "$1" != *_SECRET_NAME ]] || v=$(sed -n "s/^${1%_NAME}=//p" "$REAL" | tail -n 1)
  printf '%s\n' "$v"; }
context=$(setting KRO_CONTEXT); agent_issuer=$(setting AGENT_JWT_ISSUER); prefix=$(setting AGENT_SUBJECT_PREFIX)
host="uk8s-$(setting ENV).$(setting GATEWAY_DNS_SUFFIX)"; gateway=$(setting GATEWAY_NAME); gateway_ns=$(setting GATEWAY_NAMESPACE)
project=$(real GITLAB_PROVE_PROJECT); mr=$(real GITLAB_PROVE_MR); image=$(real GITLAB_MCP_IMAGE); gitlab_host=$(real GITLAB_URL)
gitlab_host=${gitlab_host#https://}; gitlab_host=${gitlab_host%/}
[[ "$context" == kind-* ]] || { echo "gitlab prove: refusing context '$context'" >&2; exit 2; }
for v in agent_issuer gateway gateway_ns project mr image; do [ -n "${!v}" ] || { echo "gitlab prove: setting for $v is missing (GITLAB_PROVE_PROJECT and GITLAB_PROVE_MR in $REAL)" >&2; exit 2; }; done
KEY=${KRO_LAB_KEY:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/kro-lab/issuer.pem}
[ -f "$KEY" ] || { echo "gitlab prove: lab issuer key not found" >&2; exit 2; }
available=$(free -g | awk '/^Mem:/ {print $7}')
(( available >= 5 )) || { echo "gitlab prove: only $available GiB of memory available, need 5 GiB" >&2; exit 1; }

k() { kubectl --context "$context" "$@"; }
failures=0
source scripts/kro/proof-checks.sh
source cluster/lib/port-forward.sh
work=$(mktemp -d); chmod 700 "$work"
port=${GITLAB_PROVE_PORT:-18491}
probe_ns=uk8s-gitlab-tool-probe
probes_applied=no
cleanup() {
  stop_port_forwards
  k -n uk8s-tools-gitlab delete networkpolicy uk8s-gitlab-probe-open uk8s-gitlab-probe-egress-open --ignore-not-found --wait=false >/dev/null 2>&1 || true
  if [ "$probes_applied" = yes ]; then k delete namespace "$probe_ns" --ignore-not-found --timeout=180s >/dev/null 2>&1 || true; fi
  rm -rf "$work"
}
trap cleanup EXIT
server=uk8s-gitlab-reader-mcp; tns=uk8s-tools-gitlab
mint() { (umask 077 && python3 -I scripts/kro/lab/jwt.py mint "$KEY" "$agent_issuer" "$1" "$2" > "$work/$3"); }
mcp() { PROBE_HOST=$host python3 -I scripts/real-tools/mcp_client.py "$@" 2>&1 || echo "000 client-exit"; }
first() { head -n 1 <<<"$1"; }
second() { sed -n '2p' <<<"$1"; }
start=$(date -u +%FT%TZ)
echo "gitlab prove: start $start context=$context available_gib=$available project=<GITLAB_PROVE_PROJECT> mr=<GITLAB_PROVE_MR>"

# 1. The server pod.
pod=$(k -n "$tns" get pods -l "app.kubernetes.io/name=$server" --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')
jp() { k -n "$tns" get pod "$pod" -o jsonpath="$1"; }
check "$server pod Ready" True "$(jp '{.status.conditions[?(@.type=="Ready")].status}')"
check "$server pod has a mesh sidecar" yes "$(jp '{.spec.initContainers[*].name} {.spec.containers[*].name}' | grep -qw istio-proxy && echo yes || echo no)"
check "$server image is the configured digest-pinned build" "$image" "$(jp '{.spec.containers[?(@.name=="mcp")].image}')"
check "$server image pinned by digest" yes "$(jp '{.spec.containers[?(@.name=="mcp")].image}' | grep -qE '@sha256:[0-9a-f]{64}$' && echo yes || echo no)"
check "$server container hardening (non-root, read-only rootfs, no privilege escalation, drop ALL, seccomp)" "true true false ALL RuntimeDefault" \
  "$(jp '{.spec.securityContext.runAsNonRoot} {.spec.containers[?(@.name=="mcp")].securityContext.readOnlyRootFilesystem} {.spec.containers[?(@.name=="mcp")].securityContext.allowPrivilegeEscalation} {.spec.containers[?(@.name=="mcp")].securityContext.capabilities.drop[*]} {.spec.securityContext.seccompProfile.type}')"
check "$server ServiceAccount, and Kubernetes credentials automounted" "$server false" "$(jp '{.spec.serviceAccountName} {.spec.automountServiceAccountToken}')"
check "$server limits" "500m 384Mi" "$(jp '{.spec.containers[?(@.name=="mcp")].resources.limits.cpu} {.spec.containers[?(@.name=="mcp")].resources.limits.memory}')"
env_json=$(jp '{.spec.containers[?(@.name=="mcp")].env}')
envv() { jq -r --arg n "$1" '.[] | select(.name == $n) | if .valueFrom then "secretKeyRef " + .valueFrom.secretKeyRef.name + "/" + .valueFrom.secretKeyRef.key else "value " + .value end' <<<"$env_json"; }
check "$server permission mode" "value readonly" "$(envv GITLAB_PERMISSION_MODE)"
check "$server toolsets (core only) and no runtime toolset discovery" "value core value ^(discover_tools|help)$" "$(envv GITLAB_TOOLSETS) $(envv GITLAB_DENIED_TOOLS_REGEX)"
check "$server GitLab credential only by secretKeyRef" "secretKeyRef $(real GITLAB_TOKEN_SECRET_NAME)/token" "$(envv GITLAB_PERSONAL_ACCESS_TOKEN)"
check "$server gateway bearer only by secretKeyRef" "secretKeyRef uk8s-gitlab-reader-mcp-bearer/bearer" "$(envv STREAMABLE_HTTP_AUTH_TOKEN)"
check "$server GitLab API URL" "value https://$gitlab_host/api/v4" "$(envv GITLAB_API_URL)"
server_log=$(k -n "$tns" logs "$pod" -c mcp 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g' || true)
check "$server started (configuration validation passed, streamable HTTP)" yes \
  "$(grep -q 'Configuration validation passed' <<<"$server_log" && grep -q 'running with Streamable HTTP' <<<"$server_log" && echo yes || echo no)"
check "$tns STRICT peer authentication" STRICT "$(k -n "$tns" get peerauthentication uk8s-default -o jsonpath='{.spec.mtls.mode}')"
check "$tns allow-gateway policy names only the gateway identity" "$(setting TRUST_DOMAIN)/ns/$gateway_ns/sa/$(setting GATEWAY_SERVICE_ACCOUNT)" \
  "$(k -n "$tns" get authorizationpolicy uk8s-allow-gateway -o jsonpath='{.spec.rules[*].from[*].source.principals[*]}')"
check "$tns sidecar outbound policy" REGISTRY_ONLY "$(k -n "$tns" get sidecar default -o jsonpath='{.spec.outboundTrafficPolicy.mode}')"
check "$tns ServiceEntry names only the GitLab host" "$gitlab_host" "$(k -n "$tns" get serviceentry uk8s-gitlab-host -o jsonpath='{.spec.hosts[*]}')"

# 2. Inside the pod (loopback): the bearer guard and the server's own tool list.
self=$(k -n "$tns" exec "$pod" -c mcp -- node -e "$(cat scripts/real-tools/gitlab-selfcheck.js)" 2>/dev/null | tail -n 1)
check "$server refuses a request without the gateway bearer" 401 "$(jq -r '.no_bearer' <<<"$self" 2>/dev/null)"
check "$server refuses a wrong bearer" 401 "$(jq -r '.wrong_bearer' <<<"$self" 2>/dev/null)"
check "$server tools/list with the bearer" 200 "$(jq -r '.list' <<<"$self" 2>/dev/null)"
server_tools=$(jq -r '.tools | join(",")' <<<"$self" 2>/dev/null || true)
echo "  INFO $server lists $(jq -r '.tools | length' <<<"$self" 2>/dev/null) tools: $server_tools"
check "$server every listed tool annotated readOnlyHint true" true "$(jq -r '.all_read_only' <<<"$self" 2>/dev/null)"
writes=$(tr ',' '\n' <<<"$server_tools" | grep -E '^(create|update|delete|merge|approve|unapprove|rebase|push|fork|resolve|publish|bulk|mark|reorder|retry|cancel|play|upload|execute)_' | paste -sd, - || true)
check "$server lists no write tool" "" "$writes"
unlabelled=$(tr ',' '\n' <<<"$server_tools" | while read -r t; do [ -z "$t" ] && continue
  [ "$(jq -r --arg s "$server" --arg t "$t" '.servers[$s][$t] // "missing"' catalog/tool-access.json)" = read ] || echo "$t"; done | paste -sd, -)
check "every listed tool labelled read in catalog/tool-access.json" "" "$unlabelled"

# 3. Through the gateway.
REPLICA_CONTEXT=$context bash scripts/replica/tls.sh ca-cert "$work/ca.crt" >/dev/null
export PROBE_CACERT=$work/ca.crt PROBE_RESOLVE=127.0.0.1
start_port_forward "$work/forward.log" port 8443 kubectl --context "$context" -n "$gateway_ns" port-forward "svc/$gateway" \
  || { echo "gitlab prove: port-forward to the gateway failed" >&2; exit 1; }
base="https://$host:$port"
l=uk8s-lookout-review; s=uk8s-sentinel-investigator; a=uk8s-assay-evaluator
url="$base/mcp/$l/$server"
granted=$(jq -r --arg s "$server" --arg n "$l" '.grants[] | select(.server == $s and .namespace == $n) | .tools | sort | join(",")' examples/grant-matrix.json)
mint "$l/$server" "$prefix$l/$l-agent" lookout.tok
check "$l lists exactly its grant on $server" "200 $granted" "$(first "$(mcp list "$url" "$work/lookout.tok")")"
args=$(jq -cn --arg p "$project" --arg m "$mr" '{project_id: $p, merge_request_iid: $m}')
out=$(mcp count "$url" "$work/lookout.tok" get_merge_request "$args" iid)
control=$(first "$out")
# The IID is compared, never printed (public-safety: the configured merge request stays private).
iid_seen=$(grep -oE 'iid=[^ ]+' <<<"$(second "$out")" || true)
iid_match=iid-mismatch; [[ "$iid_seen" == "iid=$mr" ]] && iid_match=iid-match
check "$l get_merge_request on <GITLAB_PROVE_PROJECT> !<GITLAB_PROVE_MR>" "200 ok iid-match" "$control $iid_match"
echo "    | merge request: $(second "$out" | sed -E 's/ iid=[^ ]+//')"
out=$(mcp count "$url" "$work/lookout.tok" get_merge_request_diffs "$args")
check "$l get_merge_request_diffs on the same merge request" "200 ok" "$(first "$out")"
echo "    | diffs: $(second "$out")"
out=$(mcp count "$url" "$work/lookout.tok" get_repository_tree "$(jq -cn --arg p "$project" '{project_id: $p}')")
check "$l get_repository_tree on <GITLAB_PROVE_PROJECT>" "200 ok" "$(first "$out")"
echo "    | tree: $(second "$out")"
for extra in list_projects list_merge_requests get_project whoami; do
  refused_after "$l ungranted read tool $extra refused by the gateway" "$control" "200 ok" "400 refused" \
    "$(first "$(mcp call "$url" "$work/lookout.tok" "$extra" "$(jq -cn --arg p "$project" '{project_id: $p}')")")"
done
# Write probes never name the real project or merge request: they target a project path and IID that do not exist
# (WRITE_PROBE_*), so even a regression in the gateway's tool authorization or the server's read-only tool list could
# not write anything. The gateway must still refuse each call (400 refused) before it reaches the server.
WRITE_PROBE_PROJECT=uk8s-proof-nonexistent/write-probe-target
WRITE_PROBE_MR=999999999
for write in create_merge_request_note create_merge_request update_merge_request merge_merge_request approve_merge_request push_files create_or_update_file delete_merge_request_note; do
  refused_after "$l write tool $write refused by the gateway (nonexistent target)" "$control" "200 ok" "400 refused" \
    "$(first "$(mcp call "$url" "$work/lookout.tok" "$write" "$(jq -cn --arg p "$WRITE_PROBE_PROJECT" --arg m "$WRITE_PROBE_MR" '{project_id: $p, merge_request_iid: $m, body: "uk8s proof: must be refused"}')")")"
done
refused_after "$l $server without a token" "$control" "200 ok" "401 authentication-failed" "$(first "$(mcp list "$url" none)")"
mint "$l/uk8s-gitlab-review-mcp" "$prefix$l/$l-agent" lookout-stub.tok
refused_after "$l token for another audience (its stub server) on $server" "$control" "200 ok" "401 authentication-failed" "$(first "$(mcp list "$url" "$work/lookout-stub.tok")")"
mint "$l/$server" "$prefix$s/$s-agent" sentinel-as-lookout.tok
check "$s subject with $l audience lists no tools" "200 " "$(first "$(mcp list "$url" "$work/sentinel-as-lookout.tok")")"
refused_after "$s subject with $l audience calling get_merge_request" "$control" "200 ok" "400 refused" \
  "$(first "$(mcp count "$url" "$work/sentinel-as-lookout.tok" get_merge_request "$args")")"
mint "$s/uk8s-k8s-reader-mcp" "$prefix$s/$s-agent" sentinel.tok
refused_after "$s own token (its Kubernetes tool audience) on $l's $server route" "$control" "200 ok" "401 authentication-failed" "$(first "$(mcp list "$url" "$work/sentinel.tok")")"
for n in "$s" "$a"; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --cacert "$work/ca.crt" --resolve "$host:$port:127.0.0.1" -X POST -H 'Content-Type: application/json' \
    "$base/mcp/$n/$server" -d '{}' || true)
  refused_after "$n has no route to $server (no grant)" "$control" "200 ok" 404 "$code"
done

sleep 2
echo "--- gateway decision log for /mcp/*/$server since $start (status, reason, subject, method, tool)"
k -n "$gateway_ns" logs "deploy/$gateway" --since-time="$start" 2>/dev/null | grep -F "/$server" \
  | grep -oE 'http\.path=[^ ]+|http\.status=[0-9]+|reason=[^ ]+|jwt\.sub=[^ ]+|mcp\.method\.name=[^ ]+|mcp\.tool\.name=[^ ]+' \
  | paste -sd' ' | sed 's/ http\.path=/\nhttp.path=/g' | sort | uniq -c | sort -rn | head -n 25 | cut -c1-260 | sed 's/^/    /' || true
gw_principal="spiffe://$(setting TRUST_DOMAIN)/ns/$gateway_ns/sa/$(setting GATEWAY_SERVICE_ACCOUNT)"
mtls=$(k -n "$tns" exec "$pod" -c istio-proxy -- pilot-agent request GET stats/prometheus 2>/dev/null \
  | awk -v p="source_principal=\"$gw_principal\"" '/^istio_(requests|tcp_connections_opened)_total\{/ && /reporter="destination"/ \
      && /connection_security_policy="mutual_tls"/ && index($0, p) {s += $NF} END {print s + 0}')
check "gateway to $server over mutual TLS (destination sidecar counted the gateway identity)" yes "$( [ "${mtls%.*}" -gt 0 ] && echo yes || echo "no ($mtls)")"

# 4. Pods that are not agents.
k wait --for=delete "namespace/$probe_ns" --timeout=180s >/dev/null 2>&1 || true
python_image=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8
sed -e "s|<PYTHON_IMAGE>|$python_image|g" -e "s|<ISTIO_REVISION>|$(setting ASM_REVISION)|g" -e "s|uk8s-real-tools-probe|$probe_ns|g" \
  scripts/real-tools/probes.yaml | k apply -f - >/dev/null
probes_applied=yes
k -n "$probe_ns" wait --for=condition=Ready pod/uk8s-rt-probe-mesh pod/uk8s-rt-probe-plain --timeout="$ROLLOUT_TIMEOUT" >/dev/null
sleep 5
direct() { k -n "$probe_ns" exec "$1" -c probe -- python -I -c "$(cat scripts/kro/lab/mesh_probe.py)" "$2" 2>&1 | tail -n 1; }
tool_url="http://$server.$tns.svc.cluster.local/mcp"
for p in uk8s-rt-probe-plain uk8s-rt-probe-mesh; do
  check "NetworkPolicy: $p (not an agent) to the platform gateway" timeout "$(direct "$p" "http://$gateway.$gateway_ns.svc.cluster.local:8080/")"
  check "NetworkPolicy: $p to $server directly" timeout "$(direct "$p" "$tool_url")"
done

# 5. Egress, first layer: the NetworkPolicy, seen from the sidecar's own account (uid 1337, not redirected to Envoy).
egress_np() { k -n "$tns" exec "$pod" -c istio-proxy -- curl -s -o /dev/null -m 6 -w '%{http_code}' "$1" 2>/dev/null || echo " timeout"; }
check "NetworkPolicy egress: $gitlab_host:443 reachable (an unauthenticated API call answers 401)" 401 "$(egress_np "https://$gitlab_host/api/v4/version")"
# A bare address of another host (github.com's, resolved here), so no host name or registry entry is involved.
bare=https://$(getent ahostsv4 github.com | awk 'NR == 1 {print $1}')/
for target in https://registry.npmjs.org/ https://github.com/ "$bare" http://example.com/; do
  check "NetworkPolicy egress: ${target/"$bare"/https://<a github.com address>/} refused" "000 timeout" "$(egress_np "$target")"
done
k apply -f scripts/real-tools/probe-open-gitlab.yaml >/dev/null
sleep 5
check "Istio STRICT mTLS: plaintext from uk8s-rt-probe-plain to $server (network path open)" reset "$(direct uk8s-rt-probe-plain "$tool_url")"
check "Istio authorization: uk8s-rt-probe-mesh (mesh identity, not the gateway) to $server (network path open)" http-403 "$(direct uk8s-rt-probe-mesh "$tool_url")"
# Egress, second layer: the NetworkPolicy now allows any address on 443, the sidecar still sends only to the GitLab host.
check "egress opened at the NetworkPolicy: the sidecar's own account now reaches github.com (control)" yes \
  "$(code=$(egress_np https://github.com/); [[ "$code" =~ ^[23] ]] && echo yes || echo "no ($code)")"
egress_app() { k -n "$tns" exec "$pod" -c mcp -- node -e "$(cat scripts/real-tools/egress-probe.js)" "$1" 2>/dev/null | tail -n 1; }
check "REGISTRY_ONLY: the server container reaches $gitlab_host (control)" http-401 "$(egress_app "https://$gitlab_host/api/v4/version")"
blackhole_before=$(k -n "$tns" exec "$pod" -c istio-proxy -- pilot-agent request GET stats 2>/dev/null | awk '/istio_tcp_connections_opened_total/ && /destination_service_name\.BlackHoleCluster\./ {s += $NF} END {print s + 0}')
for target in https://github.com/ https://registry.npmjs.org/ "$bare"; do
  check "REGISTRY_ONLY: the server container to ${target/"$bare"/https://<a github.com address>/} refused by the sidecar (network path open)" reset "$(egress_app "$target")"
done
blackhole_after=$(k -n "$tns" exec "$pod" -c istio-proxy -- pilot-agent request GET stats 2>/dev/null | awk '/istio_tcp_connections_opened_total/ && /destination_service_name\.BlackHoleCluster\./ {s += $NF} END {print s + 0}')
check "the sidecar sent those connections to its BlackHoleCluster" yes "$( (( ${blackhole_after:-0} - ${blackhole_before:-0} >= 3 )) && echo yes || echo "no (${blackhole_before:-?} -> ${blackhole_after:-?})")"
k -n "$tns" delete networkpolicy uk8s-gitlab-probe-open uk8s-gitlab-probe-egress-open --wait=false >/dev/null
sleep 3
check "egress closed again after the probe: github.com from the sidecar's own account" "000 timeout" "$(egress_np https://github.com/)"

echo "gitlab prove: end $(date -u +%FT%TZ) failures=$failures"
(( failures == 0 ))
