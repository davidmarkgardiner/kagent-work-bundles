#!/usr/bin/env bash
# Prove SecureAgents on a lab cluster after scripts/kro/install.sh and scripts/kro/lab.sh. Lab-proven on kind
# (kro v0.10.0, kagent 1.0.1, Substrate v1.0.1, agentgateway v1.7.0) on 2026-11-27: evidence/kro-prove.md.
#
# Usage: prove.sh [example ...]   examples are file names in examples/gitops/secure-agents (default: hello).
# For each: apply the owner request, wait for Ready, assert the generated resources, then through the gateway: a valid
# token completes an A2A task, no token is 401, another audience and an unlisted caller are 403, and per tool grant a
# granted tool runs while an ungranted one is refused. With several examples, agent A's token on agent B's route is 403.
# The API server's refusals of bad owner requests are checked once, with server-side dry runs.
# Tokens are minted from the lab issuer key ($KRO_LAB_KEY, see lab.sh) into a private temporary directory and never
# printed. Exit codes: 0 every check passed, 1 a check failed, 2 missing settings.
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[ -f "$SETTINGS" ] || { echo "prove.sh: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT); domain=$(setting EMAIL_DOMAIN)
issuer=$(setting JWT_ISSUER); agent_issuer=$(setting AGENT_JWT_ISSUER); prefix=$(setting AGENT_SUBJECT_PREFIX)
host="uk8s-$(setting ENV).$(setting GATEWAY_DNS_SUFFIX)"
gateway=$(setting GATEWAY_NAME); gateway_ns=$(setting GATEWAY_NAMESPACE)
for v in context domain issuer agent_issuer gateway gateway_ns; do
  [ -n "${!v}" ] || { echo "prove.sh: setting for $v is missing" >&2; exit 2; }
done
KEY=${KRO_LAB_KEY:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/kro-lab/issuer.pem}
[ -f "$KEY" ] || { echo "prove.sh: lab issuer key not found: $KEY (run scripts/kro/lab.sh)" >&2; exit 2; }
available=$(free -g | awk '/^Mem:/ {print $7}')
(( available >= 6 )) || { echo "prove.sh: only $available GiB of memory available, need 6 GiB" >&2; exit 1; }

k() { kubectl --context "$context" "$@"; }
failures=0
# pass, fail, check, positive_control, refuse, refused_after (Sol A4: specific decisions after a matched control)
source scripts/kro/proof-checks.sh
# shellcheck source=../replica/tls-checks.sh
source scripts/replica/tls-checks.sh
example() { sed "s/<EMAIL_DOMAIN>/$domain/" "examples/gitops/secure-agents/$1.yaml"; }

source cluster/lib/port-forward.sh
work=$(mktemp -d); chmod 700 "$work"
port=${PROVE_PORT:-18190}
# Defined before the EXIT trap: an early exit must still be able to remove the probes (cold VM proof, 2026-11-28).
probes() { sed -e "s|<PYTHON_IMAGE>|$python_image|g" -e "s|<ISTIO_REVISION>|$(setting ASM_REVISION)|g" -e "s|<WORKER_NAMESPACE>|$first_ns|g" scripts/kro/lab/mesh-probes.yaml; }
cleanup() {
  stop_port_forwards
  if [ -n "${first_ns:-}" ]; then probes | k delete --ignore-not-found --wait=false -f - >/dev/null 2>&1 || true; fi
  rm -rf "$work"
}
trap cleanup EXIT
[[ "$port" =~ ^[0-9]{1,5}$ ]] && (( 10#$port >= 1 && 10#$port < 65535 )) || {
  echo "gateway port preference must be from 1 to 65534" >&2; exit 1;
}
plain_port=$((10#$port + 1))
mint() { (umask 077 && python3 -I scripts/kro/lab/jwt.py mint "$KEY" "$1" "$2" "$3" > "$work/$4"); }
# A probe that dies (a crash, a kill) is reported as "000 probe-exit-<code>" and fails its check; it never aborts the run.
probe() { local rc=0 out; out=$(PROBE_HOST=$host python3 -I scripts/kro/lab/probe.py "$@" 2>"$work/probe.err") || rc=$?
  if (( rc )); then echo "000 probe-exit-$rc"; sed 's/^/  probe stderr: /' "$work/probe.err" | tail -n 3 >&2; else echo "$out"; fi; }

echo "prove.sh: start $(date -u +%FT%TZ) context=$context available_gib=$available"
check "RGD uk8s-secure-agent Ready" True "$(k get resourcegraphdefinition uk8s-secure-agent -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"

# 1. The API server refuses bad owner requests (KRO-001 to KRO-004) before kro sees them.
hello=$(example hello)
dry() { k create --dry-run=server -f - <<<"$1"; }
# The matched control: the same request with its own team, purpose and name is accepted, so each refusal below is
# caused by the one changed field and not by an unreachable API server, a missing CRD or an admission outage.
# The control's name must be in the reviewed grant matrix (uk8s-grant-matrix admission): it is the matrix's never-created
# dry-run probe agent (VM 202 proof 2026-11-28: the old uk8s-platform-hellodry name was refused by the matrix).
positive_control "valid owner request (hello as uk8s-attack-grant-probe)" \
  dry "$(sed -e 's/^  name: uk8s-platform-hello$/  name: uk8s-attack-grant-probe/' -e 's/^  team: platform$/  team: attack/' \
    -e 's/^  purpose: hello$/  purpose: grant-probe/' <<<"$hello")"
refuse "request without a tool grant list" "spec.tools: Required value" dry "$(sed '/^  tools: \[\]$/d' <<<"$hello")"
refuse "request for a wildcard tool" 'spec.tools[0].tools[0]: Invalid value: "*"' \
  dry "$(sed 's/^  tools: \[\]$/  tools: [{server: uk8s-kubernetes-readonly-mcp, tools: ["*"]}]/' <<<"$hello")"
refuse "grant with an empty tool list" "spec.tools[0].tools in body should have at least 1 items" \
  dry "$(sed 's/^  tools: \[\]$/  tools: [{server: uk8s-kubernetes-readonly-mcp, tools: []}]/' <<<"$hello")"
refuse "request for a wildcard caller" 'spec.callers[0]: Invalid value: "*"' \
  dry "$(sed 's/^    - system:serviceaccount:.*$/    - "*"/' <<<"$hello")"
refuse "request for privileged pods" 'spec.podSecurity: Unsupported value: "privileged"' \
  dry "$(printf '%s\n  podSecurity: privileged\n' "$hello")"
refuse "name without the uk8s- prefix" 'metadata.name: Invalid value: "platform-hello"' \
  dry "$(sed 's/^  name: uk8s-platform-hello$/  name: platform-hello/' <<<"$hello")"
# KRO-003: duplicate audiences. The audience is derived from team and purpose; the identity policy refuses a second
# instance of the same team and purpose under another name, and any audience other than the derived one. The grant
# matrix also refuses that name (it is not a reviewed agent); the API server reports whichever of the two policies it
# evaluates first, so either one's own decision counts, attributed to that policy (refuse_any), and nothing else.
refuse_any "second agent with the same team and purpose (same derived audience)" 2 \
  "uk8s-secure-agent-identity: metadata.name must be uk8s-<team>-<purpose>" \
  "uk8s-grant-matrix: uk8s-platform-hello-two is not in the reviewed grant matrix" \
  dry "$(sed 's/^  name: uk8s-platform-hello$/  name: uk8s-platform-hello-two/' <<<"$hello")"
refuse "request naming another agent's audience" "uk8s-secure-agent-identity: spec.audience is derived" \
  dry "$(printf '%s\n  audience: api://uk8s-assay-evaluator-agent\n' "$hello")"
if k get secureagent uk8s-platform-hello >/dev/null 2>&1; then
  refuse "second instance with the same name" 'secureagents.kro.run "uk8s-platform-hello" already exists' dry "$hello"
fi

# Caller to gateway over TLS: the HTTPS listener (8443) through a port-forward, the server certificate verified against
# the lab CA (public certificate only, from scripts/replica/tls.sh) and the gateway's placeholder host name.
REPLICA_CONTEXT=$context bash scripts/replica/tls.sh ca-cert "$work/ca.crt"
export PROBE_CACERT=$work/ca.crt PROBE_RESOLVE=127.0.0.1
gateway_forward=(kubectl --context "$context" -n "$gateway_ns" port-forward "svc/$gateway")
if ! start_port_forward "$work/https.log" port 8443 "${gateway_forward[@]}" ||
   ! start_port_forward "$work/http.log" plain_port 8080 "${gateway_forward[@]}"; then
  echo "prove.sh: could not forward both gateway ports" >&2
  exit 1
fi
base="https://$host:$port"
tls_checks "$host" "$port" "$plain_port" /agents/uk8s-platform-hello/uk8s-platform-hello-agent/

python_image=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8
gw_principal="spiffe://$(setting TRUST_DOMAIN)/ns/$gateway_ns/sa/$(setting GATEWAY_SERVICE_ACCOUNT)"
# Destination-side requests (HTTP) or connections (TCP: the MCP appProtocol is opaque to Istio) from the gateway
# identity over mutual TLS.
mtls_from_gateway() { # namespace, deployment -> count
  k -n "$1" exec "deploy/$2" -c istio-proxy -- pilot-agent request GET stats/prometheus 2>/dev/null \
    | awk -v p="source_principal=\"$gw_principal\"" '/^istio_(requests|tcp_connections_opened)_total\{/ && /reporter="destination"/ \
        && /connection_security_policy="mutual_tls"/ && index($0, p) {s += $NF} END {print s + 0}'
}
mtls_targets="uk8s-platform-tools/uk8s-kubernetes-readonly-mcp uk8s-platform-tools/uk8s-gitlab-review-mcp"
for target in $mtls_targets; do echo "$target $(mtls_from_gateway "${target%/*}" "${target#*/}")"; done > "$work/mtls.before"

names=("$@"); [ ${#names[@]} -gt 0 ] || names=(hello)
for n in "${names[@]}"; do
  name=$(example "$n" | sed -n 's/^  name: //p' | head -n 1)
  echo "--- $n: $name"
  example "$n" | k apply --server-side --field-manager uk8s-kro-prove -f - >/dev/null
  k wait --for=condition=Ready "secureagent/$name" --timeout="${PROVE_TIMEOUT:-600s}" >/dev/null 2>&1 || true
  spec=$(k get secureagent "$name" -o json)
  ns=$name; agent=$name-agent
  audience="api://$name-agent"; caller=$(jq -r '.spec.callers[0]' <<<"$spec")   # KRO-003: derived, never owner-set
  check "$name SecureAgent Ready" True "$(jq -r '.status.conditions[]? | select(.type=="Ready") | .status' <<<"$spec")"
  check "$name namespace Pod Security audit and warn" "restricted restricted" \
    "$(k get namespace "$ns" -o jsonpath='{.metadata.labels.pod-security\.kubernetes\.io/audit} {.metadata.labels.pod-security\.kubernetes\.io/warn}')"
  check "$name service account mounts no token" false "$(k -n "$ns" get serviceaccount "$agent" -o jsonpath='{.automountServiceAccountToken}')"
  check "$name kagent Agent reconciled in its own namespace (Accepted, ResolvedRefs, Ready)" "True True True" \
    "$(k -n "$ns" get agents.api.kagent.dev "$agent" -o jsonpath='{.status.conditions[?(@.type=="Accepted")].status} {.status.conditions[?(@.type=="ResolvedRefs")].status} {.status.conditions[?(@.type=="Ready")].status}')"
  check "$name Agent tool grants match the request" "$(jq -c '[.spec.tools[] | {server, tools}]' <<<"$spec")" \
    "$(k -n "$ns" get agents.api.kagent.dev "$agent" -o json | jq -c '[.spec.template.inline.tools[]? | {server: .mcp.server.name, tools: .mcp.tools}]')"
  check "$name STRICT peer authentication" STRICT "$(k -n "$ns" get peerauthentication uk8s-default -o jsonpath='{.spec.mtls.mode}')"
  check "$name allow-nothing authorization policy has no rules" "{}" "$(k -n "$ns" get authorizationpolicy uk8s-allow-nothing -o jsonpath='{.spec}')"
  check "$name default-deny network policy" "Ingress Egress" "$(k -n "$ns" get networkpolicy uk8s-default-deny -o jsonpath='{.spec.policyTypes[*]}')"
  check "$name agent route Accepted and ResolvedRefs" "True True" \
    "$(k -n "$ns" get httproute "$agent-route" -o jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status} {.status.parents[0].conditions[?(@.type=="ResolvedRefs")].status}')"
  check "$name route policy binds its own audience" "jwt.aud == \"$audience\"" \
    "$(k -n "$ns" get agentgatewaypolicy "$agent-auth" -o jsonpath='{.spec.traffic.authorization.policy.matchExpressions[0]}' | grep -oE '^jwt.aud == "[^"]+"')"

  mint "$issuer" "$audience" "$caller" "$n.valid"
  mint "$issuer" api://uk8s-other-agent "$caller" "$n.other"
  mint "$issuer" "$audience" system:serviceaccount:uk8s-prove:uk8s-not-a-caller "$n.stranger"
  url="$base/agents/$ns/$agent/"
  # The allowed caller is admitted by the gateway when kagent answers with a task: COMPLETED, or INPUT_REQUIRED when the
  # agent's own prompt asks for more (an agent decision after the gateway admitted the call). Both are the control.
  answer=$(probe a2a "$url" "$work/$n.valid")
  case "$answer" in "200 TASK_STATE_COMPLETED"|"200 TASK_STATE_INPUT_REQUIRED") allowed="200 admitted" ;; *) allowed=$answer ;; esac
  echo "$name $allowed ($answer)" >> "$work/own"
  check "$name allowed caller admitted, agent answered with a task ($answer)" "200 admitted" "$allowed"
  refused_after "$name no token" "$allowed" "200 admitted" "401 authentication-failed" "$(probe a2a "$url" none)"
  refused_after "$name token for another audience" "$allowed" "200 admitted" "403 authorization-failed" "$(probe a2a "$url" "$work/$n.other")"
  refused_after "$name token for a caller not on the list" "$allowed" "200 admitted" "403 authorization-failed" "$(probe a2a "$url" "$work/$n.stranger")"

  for server in $(jq -r '.spec.tools[].server' <<<"$spec"); do
    granted=$(jq -r --arg s "$server" '.spec.tools[] | select(.server == $s) | .tools | sort | join(",")' <<<"$spec")
    first=${granted%%,*}
    mint "$agent_issuer" "$ns/$server" "$prefix$ns/$agent" "$n.$server"
    murl="$base/mcp/$ns/$server"
    echo "$server" >> "$work/servers"
    check "$name $server lists only the granted tools" "200 $granted" "$(probe mcp-list "$murl" "$work/$n.$server")"
    answer=$(probe mcp-call "$murl" "$work/$n.$server" "$first")
    # The probe calls with no arguments: a stub answers ok, a real tool server (uk8s-k8s-reader-mcp, RT-01) answers a
    # JSON-RPC tool error for the missing arguments. Both come from the server, so the gateway admitted the call; a
    # gateway refusal is "400 refused" (VM 202 proof, 2026-11-28).
    case "$answer" in "200 ok"|"200 tool-error") granted_call="200 reached-server" ;; *) granted_call=$answer ;; esac
    check "$name $server granted tool $first ($answer)" "200 reached-server" "$granted_call"
    for extra in k8s_delete_resource lookout_merge_mr k8s_get_resource_yaml k8s_describe_resource; do
      grep -qw "$extra" <<<"${granted//,/ }" && continue
      # 400 with JSON-RPC -32602 "unknown resource" is agentgateway's MCP authorization answer; the stub's own
      # "unknown method or tool" (200, -32601) would mean the call reached the server and is not a refusal.
      refused_after "$name $server ungranted tool $extra" "$granted_call" "200 reached-server" "400 refused" \
        "$(probe mcp-call "$murl" "$work/$n.$server" "$extra")"
    done
    refused_after "$name $server without a token" "$granted_call" "200 reached-server" "401 authentication-failed" \
      "$(probe mcp-call "$murl" none "$first")"
  done
  echo "$name $agent $n" >> "$work/agents"
done

# 2. Mesh: every uk8s-* pod has a data plane, the gateway's hops to the JWKS endpoint and the tool servers are
# mutual TLS (destination sidecar counters for the gateway's identity), and Istio refuses plaintext and callers that
# are not the gateway at the JWKS endpoint, the tool servers and an agent worker (evidence/mesh-tls.md).
# Sol A5: each agent's worker identity (<ns>/<ns>-agent), the JWKS and tool servers (default SA) and the gateway are
# expected identities; sidecars must be synced with istiod now; the gateway's agentgateway-istio row is marker-only
# and is reported UNVERIFIED, never counted as a pass.
mesh_out=$(MESH_EXPECT_NAMESPACES="$gateway_ns uk8s-platform-tools $(cut -d' ' -f1 "$work/agents" | tr '\n' ' ')" \
  MESH_EXPECT_IDENTITIES="$gateway_ns/default $gateway_ns/uk8s-platform-gateway uk8s-platform-tools/default $(cut -d' ' -f1 "$work/agents" | sed 's|.*|&/&-agent|' | tr '\n' ' ')" \
  bash scripts/replica/mesh-check.sh "$context" || true)
grep -E '^(INVENTORY|IDENTITY)' <<<"$mesh_out" | sed 's/^/  /' || true
grep -E '^(OFFENDER|UNVERIFIED)' <<<"$mesh_out" | sed 's/^/  /' || true
check "mesh-check: listed uk8s-* inventory, expected namespaces and identities present, no offender (sidecars Ready and synced with istiod now; marker-only rows listed UNVERIFIED, not passed; configuration state, not traffic)" no-offender "$(sed -n 's/^mesh-check: \(PASS\|UNVERIFIED\).*/no-offender/p; s/^mesh-check: FAIL.*/FAIL/p' <<<"$mesh_out")"
for target in $mtls_targets; do
  if ! grep -qx "${target#*/}" "$work/servers" 2>/dev/null; then echo "  INFO no call to ${target#*/} in this run: hop not counted"; continue; fi
  after=$(mtls_from_gateway "${target%/*}" "${target#*/}")
  before=$(grep "^$target " "$work/mtls.before" | cut -d' ' -f2)
  check "gateway to $target over mutual TLS (destination sidecar, gateway identity)" yes "$( [ "${after%.*}" -gt "${before%.*}" ] && echo yes || echo "no ($before -> $after)")"
done
# The JWKS is fetched by the agentgateway controller (agentgateway-system, outside the mesh), not by the gateway proxy.
jwks_port=$(k -n "$gateway_ns" get svc uk8s-platform-jwks -o jsonpath='{.spec.ports[0].port}')
if [ "$jwks_port" = 8443 ]; then
  # Optional lab step http-hops (jwks, evidence/http-hops.md): the JWKS container serves TLS from the lab CA and the
  # controller fetches through a backend that trusts only that CA. Its last fetch must be https with no error after it.
  jwks_tls=$(k -n agentgateway-system logs deploy/agentgateway --since=12m 2>/dev/null | python3 -I -c '
import json, sys
last, err = None, None
for line in sys.stdin:
    try:
        e = json.loads(line)
    except ValueError:
        continue
    if e.get("msg") == "fetching jwks":
        last, err = e.get("url", ""), None
    elif e.get("msg") == "error fetching jwks":
        err = e.get("error", "")
print("yes" if last and last.startswith("https://") and err is None else "no (last fetch %s, error %s)" % (last, err))')
  check "JWKS fetched by the agentgateway controller over verified HTTPS (lab CA; http-hops)" yes "$jwks_tls"
  jwks_url="https://uk8s-platform-jwks.$gateway_ns.svc.cluster.local:8443/jwks.json"
else
  # Without http-hops that hop is plain HTTP, limited by NetworkPolicy and a GET-only authorization rule.
  # Every JWKS replica (two since the scan fixes): "exec deploy/..." reads one pod, and the fetch may have hit the other
  # (VM 202 proof 2026-11-28: 0 on the pod read, so the check failed with JWT validation working).
  jwks_plain=$(for pod in $(k -n "$gateway_ns" get pods -l app.kubernetes.io/name=uk8s-platform-jwks -o jsonpath='{.items[*].metadata.name}'); do
      k -n "$gateway_ns" exec "$pod" -c istio-proxy -- pilot-agent request GET stats/prometheus 2>/dev/null
    done | awk '/^istio_requests_total\{/ && /reporter="destination"/ && /connection_security_policy="none"/ && /response_code="200"/ {s += $NF} END {print s + 0}')
  check "JWKS fetched by the agentgateway controller (outside the mesh, plain HTTP, recorded as such)" yes "$( [ "${jwks_plain%.*}" -gt 0 ] && echo yes || echo "no ($jwks_plain)")"
  jwks_url="http://uk8s-platform-jwks.$gateway_ns.svc.cluster.local:8080/jwks.json"
fi
first_ns=$(head -n 1 "$work/agents" | cut -d' ' -f1)
worker=$(k -n "$first_ns" get pods -l "ate.dev/worker-pool=$first_ns-workers" -o jsonpath='{.items[0].metadata.name}')
worker_ip=$(k -n "$first_ns" get pod "$worker" -o jsonpath='{.status.podIP}')
check "$first_ns worker has a sidecar (gVisor worker in the mesh)" yes \
  "$(k -n "$first_ns" get pod "$worker" -o jsonpath='{.spec.initContainers[*].name} {.spec.containers[*].name}' | grep -qw istio-proxy && echo yes || echo no)"
# uk8s-agent-pod-connect admits only "pilot-agent request GET stats" in an agent namespace, so the Prometheus view is
# refused there once admission is enforcing (it is, in a rebuild); this INFO line must not end the proof.
if egress=$(k -n "$first_ns" exec "$worker" -c istio-proxy -- pilot-agent request GET stats/prometheus 2>/dev/null \
  | awk '/^istio_tcp_connections_opened_total\{/ && /reporter="source"/ && /destination_service_name="PassthroughCluster"/ {s += $NF} END {print s + 0}'); then
  echo "  INFO $first_ns worker outbound through its sidecar to destinations outside the mesh (PassthroughCluster): $egress connections, not Istio mTLS (Substrate's atunnel carries its own TLS to atenet-egress)"
else
  echo "  INFO $first_ns worker outbound counters not read: the stats/prometheus exec is refused in an agent namespace (uk8s-agent-pod-connect)"
fi
probes | k apply -f - >/dev/null
k -n uk8s-mesh-probe wait --for=condition=Ready pod/uk8s-probe-mesh pod/uk8s-probe-plain --timeout="$ROLLOUT_TIMEOUT" >/dev/null
sleep 5
direct() { k -n uk8s-mesh-probe exec "$1" -c probe -- python -I -c "$(cat scripts/kro/lab/mesh_probe.py)" "$2" 2>&1 | tail -n 1; }
# Sol A4: only a reset by the destination sidecar is Istio refusing plaintext; a timeout (NetworkPolicy, a dead pod)
# or a DNS or connect error is reported as itself and fails the check.
refused() { case "$1" in reset) echo refused ;; *) echo "$1" ;; esac; }
for p in uk8s-probe-plain uk8s-probe-mesh; do
  check "NetworkPolicy: $p to the JWKS endpoint (only the agentgateway controller may connect)" timeout \
    "$(direct "$p" "$jwks_url")"
done
for t in "tool server uk8s-kubernetes-readonly-mcp|http://uk8s-kubernetes-readonly-mcp.uk8s-platform-tools.svc.cluster.local/healthz" \
         "tool server uk8s-gitlab-review-mcp|http://uk8s-gitlab-review-mcp.uk8s-platform-tools.svc.cluster.local/healthz" \
         "$first_ns worker (sidecar port 8080)|http://uk8s-prove-worker.$first_ns.svc.cluster.local:8080/readyz"; do
  what=${t%%|*}; url=${t#*|}
  check "Istio STRICT: plaintext to the $what" refused "$(refused "$(direct uk8s-probe-plain "$url")")"
  check "Istio authorization: meshed caller that is not the gateway, to the $what" http-403 "$(direct uk8s-probe-mesh "$url")"
done
# The atunnel ports are outside Istio capture: Substrate's own mutual TLS (client identity pinned to its router).
check "$first_ns worker atunnel port 443: plain HTTP answered 400 by Substrate's TLS listener, nothing served" http-400 \
  "$(direct uk8s-probe-plain "http://$worker_ip:443/")"
check "$first_ns worker atunnel port 443: TLS without the router's client certificate refused" refused \
  "$(k -n uk8s-mesh-probe exec uk8s-probe-plain -c probe -- python -I -c "$(cat scripts/kro/lab/mesh_probe.py)" tls-noclient "$worker_ip" 443 2>&1 | tail -n 1)"
probes | k delete --ignore-not-found -f - >/dev/null

# 3. Cross-agent, the full caller-by-route matrix (KRO-003): every agent's valid token on every other agent's route
# must be the gateway's authorization refusal (403 authorization failed); the own-route cell is the allowed-caller
# result above (200, kagent answered with a task). A cell counts only when the route's own caller succeeded (its control).
if [ "$(wc -l < "$work/agents")" -gt 1 ]; then
  mapfile -t rows < "$work/agents"
  for a in "${rows[@]}"; do
    read -r a_name _ a_n <<<"$a"
    for b in "${rows[@]}"; do
      read -r b_name b_agent _ <<<"$b"
      if [ "$a_name" = "$b_name" ]; then
        echo "MATRIX $a_name -> $b_name $(sed -n "s/^$b_name //p" "$work/own")"; continue
      fi
      cell=$(probe a2a "$base/agents/$b_name/$b_agent/" "$work/$a_n.valid")
      echo "MATRIX $a_name -> $b_name $cell"
      refused_after "$a_name token on $b_name route" "$(sed -n "s/^$b_name \(200 admitted\).*/\1/p" "$work/own")" "200 admitted" \
        "403 authorization-failed" "$cell"
    done
  done
fi

echo "prove.sh: $failures failed checks on context $context ($(date -u +%FT%TZ))"
if [ "$failures" -eq 0 ]; then exit 0; fi
exit 1
