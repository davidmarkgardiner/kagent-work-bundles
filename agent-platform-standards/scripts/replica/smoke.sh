#!/usr/bin/env bash
# Smoke test of the replica on the real cluster. Prints one PASS or FAIL line per
# check and exits non-zero if any check fails. Tokens and keys stay in a private
# temporary directory and are passed to curl through a config file, never argv.
# Usage: REPLICA_CONTEXT=<KIND_CONTEXT> bash scripts/replica/smoke.sh
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

preflight
for ns in "${REPLICA_NAMESPACES[@]}"; do owned "$ns" || die "run up.sh first: $ns is missing"; done

source "$repo_root/cluster/lib/port-forward.sh"
work=$(mktemp -d)
chmod 700 "$work"
port=${REPLICA_SMOKE_PORT:-18080}
render() { sed -e "s|<PYTHON_IMAGE>|$PYTHON_IMAGE|g" "$replica_dir/manifests/$1"; }
cleanup() {
  stop_port_forwards
  render smoke-open.yaml | "${K[@]}" delete --ignore-not-found -f - >/dev/null 2>&1 || true
  render smoke-probes.yaml | "${K[@]}" delete --ignore-not-found -f - >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
[[ "$port" =~ ^[0-9]{1,5}$ ]] && (( 10#$port >= 1 && 10#$port < 65535 )) || {
  echo "gateway port preference must be from 1 to 65534" >&2; exit 1;
}
plain_port=$((10#$port + 1))

failures=0
check() { # name, expected, actual
  if [[ "$2" == "$3" ]]; then printf 'PASS %s: %s\n' "$1" "$3"; else printf 'FAIL %s: expected %s, got %s\n' "$1" "$2" "$3"; failures=$((failures + 1)); fi
}

# --- Gateway: JWT authentication and authorization -----------------------------
(umask 077 && "${K[@]}" -n uk8s-gateway get secret uk8s-jwt-issuer-signing -o jsonpath='{.data.key\.pem}' | base64 -d > "$work/key.pem")
(umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$work/stranger.pem" 2>/dev/null)
token_config() { # file, key, audience
  (umask 077 && printf 'header = "Authorization: Bearer %s"\n' \
    "$(python3 -I "$replica_dir/jwt.py" mint "$2" "$JWT_ISSUER" "$3" uk8s-smoke-caller)" > "$work/$1")
}
token_config valid.cfg "$work/key.pem" uk8s-hello
token_config other-audience.cfg "$work/key.pem" uk8s-other
token_config wrong-key.cfg "$work/stranger.pem" uk8s-hello
printf '' > "$work/none.cfg"

# --- Mesh: every pod in every uk8s-* namespace has a data plane -----------------
mesh_out=$(MESH_EXPECT_NAMESPACES="uk8s-agents uk8s-gateway" MESH_EXPECT_IDENTITIES="uk8s-agents/uk8s-hello uk8s-gateway/uk8s-replica-gateway" \
  bash "$replica_dir/mesh-check.sh" "$REPLICA_CONTEXT" || true)
grep -E '^(OFFENDER|UNVERIFIED)' <<<"$mesh_out" | sed 's/^/  /' || true
check "mesh-check: listed uk8s-* inventory, expected namespaces and identities present, no offender (sidecars synced with istiod now; marker-only rows listed UNVERIFIED, not passed; configuration state, not traffic)" "no-offender" "$(sed -n 's/^mesh-check: \(PASS\|UNVERIFIED\).*/no-offender/p; s/^mesh-check: FAIL.*/FAIL/p' <<<"$mesh_out")"

# --- Caller to gateway over TLS --------------------------------------------------
# The HTTPS listener through a port-forward; the certificate is verified against the lab CA (public certificate
# only) and the gateway's TLS name (curl --cacert and --resolve, never -k).
bash "$replica_dir/tls.sh" ca-cert "$work/ca.crt"
gateway_forward=("${K[@]}" -n uk8s-gateway port-forward svc/uk8s-replica-gateway)
start_port_forward "$work/https.log" port "$GATEWAY_HTTPS_PORT" "${gateway_forward[@]}" &&
  start_port_forward "$work/http.log" plain_port 8080 "${gateway_forward[@]}" || die "port-forward to the gateway failed"
source "$replica_dir/tls-checks.sh"
tls_checks "$GATEWAY_HOST" "$port" "$plain_port" /uk8s-hello/

body='{"jsonrpc":"2.0","id":"1","method":"message/send","params":{"message":{"kind":"message","role":"user","messageId":"uk8s-smoke","parts":[{"kind":"text","text":"hello"}]}}}'
call() { # config file -> HTTP status; the response body is left in $work/out
  curl --noproxy '*' --max-time 20 -s -o "$work/out" -w '%{http_code}' --config "$work/$1" -H 'Content-Type: application/json' \
    --cacert "$work/ca.crt" --resolve "$GATEWAY_HOST:$port:127.0.0.1" -d "$body" "https://$GATEWAY_HOST:$port/uk8s-hello/"
}
mtls_count() { # destination-side requests to uk8s-hello from the gateway identity over mutual TLS
  "${K[@]}" -n uk8s-agents exec deploy/uk8s-hello -c istio-proxy -- pilot-agent request GET stats/prometheus \
    2>/dev/null | awk '/^istio_requests_total\{/ && /reporter="destination"/ && /connection_security_policy="mutual_tls"/ \
        && /source_principal="spiffe:\/\/cluster.local\/ns\/uk8s-gateway\/sa\/uk8s-replica-gateway"/ \
        && /destination_principal="spiffe:\/\/cluster.local\/ns\/uk8s-agents\/sa\/uk8s-hello"/ \
        && /response_code="200"/ {sum += $NF} END {print sum + 0}'
}

before=$(mtls_count)
valid=$(call valid.cfg)
printf '  valid token response: %s %s\n' "$valid" "$(jq -c '.result | {kind, status, artifacts: [.artifacts[].parts[].text], metadata}' "$work/out" 2>/dev/null)"
check "valid token, route audience" "200 completed" "$valid $(jq -r '.result.status.state' "$work/out" 2>/dev/null)"
check "gateway to agent hop identity" "spiffe://cluster.local/ns/uk8s-gateway/sa/uk8s-replica-gateway" \
  "$(jq -r '.result.metadata.meshPeer' "$work/out" 2>/dev/null)"
sleep 6
after=$(mtls_count)
check "destination sidecar counted the call as mutual_tls" "yes" "$( (( ${after%.*} > ${before%.*} )) && echo yes || echo "no ($before -> $after)")"
check "no token" "401" "$(call none.cfg)"
check "token for another audience" "403" "$(call other-audience.cfg)"
check "token signed by an unknown key" "401" "$(call wrong-key.cfg)"
# Sol 8 (scan-fixes 2026-11-28): the route's body ceiling (1 MiB, traffic.buffer in manifests/agent.yaml).
head -c 2097152 /dev/zero | tr '\0' 'A' > "$work/big.body"
check "2 MiB body with a valid token (body ceiling)" "413" "$(curl --noproxy '*' --max-time 20 -s -o /dev/null -w '%{http_code}' \
  --config "$work/valid.cfg" -H 'Content-Type: application/json' --cacert "$work/ca.crt" \
  --resolve "$GATEWAY_HOST:$port:127.0.0.1" --data-binary @"$work/big.body" "https://$GATEWAY_HOST:$port/uk8s-hello/")"

# --- Mesh: STRICT mTLS declared in every replica namespace ---------------------
for ns in "${REPLICA_NAMESPACES[@]}"; do
  check "PeerAuthentication in $ns" "STRICT" "$("${K[@]}" -n "$ns" get peerauthentication uk8s-default -o jsonpath='{.spec.mtls.mode}')"
done

# --- Direct calls around the gateway --------------------------------------------
render smoke-open.yaml | "${K[@]}" delete --ignore-not-found -f - >/dev/null
render smoke-probes.yaml | "${K[@]}" delete --ignore-not-found -f - >/dev/null
render smoke-probes.yaml | "${K[@]}" apply -f - >/dev/null
"${K[@]}" -n uk8s-observability wait --for=condition=Ready pod/uk8s-probe-plain pod/uk8s-probe-mesh --timeout="$ROLLOUT_TIMEOUT" >/dev/null
probe='
import socket, sys, urllib.request, urllib.error
try:
    r = urllib.request.urlopen(urllib.request.Request("http://uk8s-hello.uk8s-agents.svc.cluster.local:8080/.well-known/agent-card.json"), timeout=5)
    print("http-%d" % r.status)
except urllib.error.HTTPError as e:
    print("http-%d" % e.code)
except (ConnectionResetError, ConnectionRefusedError, urllib.error.URLError) as e:
    reason = getattr(e, "reason", e)
    print("timeout" if isinstance(reason, (socket.timeout, TimeoutError)) else "reset" if isinstance(reason, (ConnectionResetError, ConnectionRefusedError)) else "error-%s" % type(reason).__name__)
except (socket.timeout, TimeoutError):
    print("timeout")
'
direct() { "${K[@]}" -n uk8s-observability exec "$1" -c probe -- python -I -c "$probe" 2>&1 | tail -1; }

# NetworkPolicy alone: no allow rule reaches uk8s-hello, so an enforcing CNI drops it.
check "NetworkPolicy: plaintext pod outside the mesh, direct to the agent" "timeout" "$(direct uk8s-probe-plain)"
check "NetworkPolicy: pod in the mesh, direct to the agent" "timeout" "$(direct uk8s-probe-mesh)"

# Istio alone: open the network path for the probes, so Istio is what refuses them.
render smoke-open.yaml | "${K[@]}" apply -f - >/dev/null
sleep 5
check "Istio STRICT: plaintext into the mesh" "reset" "$(direct uk8s-probe-plain)"
check "Istio authorization: meshed caller that is not the gateway" "http-403" "$(direct uk8s-probe-mesh)"
render smoke-open.yaml | "${K[@]}" delete -f - >/dev/null

if (( failures )); then printf 'smoke: %d check(s) failed\n' "$failures"; exit 1; fi
printf 'smoke: all checks passed\n'
