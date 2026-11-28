#!/usr/bin/env bash
# Real traffic through the kro platform gateway for the observability proof: for each Ready SecureAgent, per round,
# one valid A2A call, one call with no token (401), one with a token for another audience (403) and one MCP call with
# no token (401). Tokens are minted with scripts/kro/lab/jwt.py from the lab issuer key ($KRO_LAB_KEY, outside the
# repository) into a private temporary directory, handed to curl in a config file and never printed or put in argv.
# HTTPS (the gateway's https listener on 8443, verified against the gateway's own certificate) when the Gateway has
# one, else plain HTTP on 8080. Issuer, audiences, callers and the host name are
# read from the cluster (kubectl get only). Prints one line per call: "<agent> <case> <http status>", then totals.
# Usage: OBS_CONTEXT=<KIND_CONTEXT> bash scripts/observability/traffic.sh [rounds]
set -euo pipefail
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

rounds=${1:-3}
[[ "$rounds" =~ ^[1-9][0-9]?$ ]] || die "rounds must be 1 to 99"
preflight
memory_guard
KEY=${KRO_LAB_KEY:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/kro-lab/issuer.pem}
[[ -f "$KEY" ]] || die "lab issuer key not found (set KRO_LAB_KEY)"
lab="$repo_root/scripts/kro/lab"
command -v curl >/dev/null || die "missing tool: curl"

source "$repo_root/cluster/lib/port-forward.sh"
work=$(mktemp -d)
chmod 700 "$work"
port=${OBS_TRAFFIC_PORT:-18290}
cleanup() { stop_port_forwards; rm -rf -- "$work"; }
trap cleanup EXIT

gw=(-n uk8s-platform-gateway)
if [[ "$("${K[@]}" "${gw[@]}" get gateway uk8s-platform-gateway -o jsonpath='{.spec.listeners[?(@.port==8443)].protocol}')" == HTTPS ]]; then
  scheme=https target=8443
  "${K[@]}" "${gw[@]}" get secret uk8s-platform-gateway-tls -o jsonpath='{.data.tls\.crt}' | base64 -d > "$work/ca.crt"
else
  scheme=http target=8080
fi
start_port_forward "$work/forward.log" port "$target" "${K[@]}" "${gw[@]}" port-forward svc/uk8s-platform-gateway \
  || die "port-forward to the platform gateway failed"

a2a_body='{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"role":"ROLE_USER","messageId":"uk8s-traffic","parts":[{"text":"hello"}]}}}'
mcp_body='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"uk8s-traffic","version":"1"}}}'
call() { # host, path, curl config file, body -> HTTP status
  local tls=()
  [[ "$scheme" == https ]] && tls=(--cacert "$work/ca.crt")
  curl --noproxy '*' -s -o /dev/null -w '%{http_code}' --max-time 240 "${tls[@]}" --config "$work/$3" \
    --resolve "$1:$port:127.0.0.1" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
    -H 'A2A-Version: 1.0' -d "$4" "$scheme://$1:$port$2"
}
printf '' > "$work/none.cfg"

mapfile -t agents < <("${K[@]}" get secureagents.kro.run -o json | jq -r '.items[]
  | select([.status.conditions[]? | select(.type == "Ready" and .status == "True")] | length > 0)
  | "\(.metadata.name) \(.spec.audience) \(.spec.callers[0]) \(.spec.tools[0].server // "")"')
(( ${#agents[@]} )) || die "no Ready SecureAgent"

for row in "${agents[@]}"; do
  read -r name audience caller server <<<"$row"
  agent=$name-agent
  issuer=$("${K[@]}" -n "$name" get agentgatewaypolicy "$agent-auth" -o jsonpath='{.spec.traffic.jwtAuthentication.providers[0].issuer}')
  host=$("${K[@]}" -n "$name" get httproute "$agent-route" -o jsonpath='{.spec.hostnames[0]}')
  (umask 077 && printf 'header = "Authorization: Bearer %s"\n' "$(python3 -I "$lab/jwt.py" mint "$KEY" "$issuer" "$audience" "$caller" 600)" > "$work/$name.valid")
  (umask 077 && printf 'header = "Authorization: Bearer %s"\n' "$(python3 -I "$lab/jwt.py" mint "$KEY" "$issuer" api://uk8s-other-agent "$caller" 600)" > "$work/$name.other")
  for _ in $(seq 1 "$rounds"); do
    path="/agents/$name/$agent/"
    printf '%s valid %s\n' "$name" "$(call "$host" "$path" "$name.valid" "$a2a_body")"
    printf '%s no-token %s\n' "$name" "$(call "$host" "$path" none.cfg "$a2a_body")"
    printf '%s wrong-audience %s\n' "$name" "$(call "$host" "$path" "$name.other" "$a2a_body")"
    if [[ -n "$server" ]]; then
      printf '%s mcp-no-token %s\n' "$name" "$(call "$host" "/mcp/$name/$server" none.cfg "$mcp_body")"
    fi
  done
done | tee "$work/calls"
printf 'totals:\n'
awk '{print $2, $3}' "$work/calls" | sort | uniq -c
