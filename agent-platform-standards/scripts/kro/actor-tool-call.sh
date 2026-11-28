#!/usr/bin/env bash
# Lab only: prove (or disprove) an agent's OWN outbound tool call. Asks one SecureAgent, through the HTTPS gateway with an
# allowed caller's token, to call one of its granted tools, then reads what happened to that call from the platform's
# own logs: Substrate's egress gateway (atenet-egress, which carries every outbound request of the sandboxed runtime),
# the platform gateway's access log for the agent's MCP route, and the tool server. Nothing is changed on the cluster.
# Usage: bash scripts/kro/actor-tool-call.sh [example] [tool]   (default: sentinel k8s_get_resources)
# Exit codes: 0 the tool call reached the tool server through the gateway, 1 it did not (the reason is printed),
# 2 missing settings.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[ -f "$SETTINGS" ] || { echo "actor-tool-call.sh: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT); issuer=$(setting JWT_ISSUER); domain=$(setting EMAIL_DOMAIN)
host="uk8s-$(setting ENV).$(setting GATEWAY_DNS_SUFFIX)"; gateway=$(setting GATEWAY_NAME); gateway_ns=$(setting GATEWAY_NAMESPACE)
[[ "$context" == kind-* ]] || { echo "actor-tool-call.sh: refusing context $context" >&2; exit 2; }
KEY=${KRO_LAB_KEY:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/kro-lab/issuer.pem}
[ -f "$KEY" ] || { echo "actor-tool-call.sh: lab issuer key not found" >&2; exit 2; }
available=$(free -g | awk '/^Mem:/ {print $7}')
(( available >= 5 )) || { echo "actor-tool-call.sh: only $available GiB of memory available, need 5 GiB" >&2; exit 1; }
k() { kubectl --context "$context" "$@"; }

n=${1:-sentinel}; tool=${2:-k8s_get_resources}
spec=$(sed "s/<EMAIL_DOMAIN>/$domain/" "examples/gitops/secure-agents/$n.yaml")
name=$(sed -n 's/^  name: //p' <<<"$spec" | head -n 1); ns=$name; agent=$name-agent
# KRO-003: the audience is derived (api://<name>-agent), never set in the owner request; an explicit one still wins.
audience=$(sed -n 's/^  audience: //p' <<<"$spec"); audience=${audience:-api://$agent}; caller=$(sed -n '/^  callers:/{n;s/^    - //p}' <<<"$spec")
server=$(sed -n 's/^    - server: //p' <<<"$spec" | head -n 1)
[ -n "$server" ] || { echo "actor-tool-call.sh: $n has no tool grant" >&2; exit 2; }

source cluster/lib/port-forward.sh
work=$(mktemp -d); chmod 700 "$work"
port=${ACTOR_PORT:-18290}
cleanup() { stop_port_forwards; rm -rf "$work"; }
trap cleanup EXIT
(umask 077 && python3 -I scripts/kro/lab/jwt.py mint "$KEY" "$issuer" "$audience" "$caller" > "$work/token")
REPLICA_CONTEXT=$context bash scripts/replica/tls.sh ca-cert "$work/ca.crt" >/dev/null
export PROBE_CACERT=$work/ca.crt PROBE_RESOLVE=127.0.0.1 PROBE_HOST=$host
start_port_forward "$work/forward.log" port 8443 kubectl --context "$context" -n "$gateway_ns" port-forward "svc/$gateway" \
  || { echo "actor-tool-call.sh: port-forward to the gateway failed" >&2; exit 1; }

since=$(date -u +%FT%TZ)
echo "actor-tool-call.sh: $since asking $name to call its granted tool $tool on $server"
text="Call your tool $tool exactly once, for pods in the namespace $ns, then reply with the number of pods it returned. If the call fails, reply with the exact error text."
reply=$(python3 -I scripts/kro/lab/actor_probe.py "https://$host:$port/agents/$ns/$agent/" "$work/token" "$text")
echo "agent reply: $reply"
sleep 3
echo "--- Substrate egress gateway (atenet-egress), requests from atespace $ns since $since"
egress=$(k -n ate-system logs deploy/atenet-egress --since-time="$since" 2>/dev/null | grep -F "ate.atespace=$ns" | grep -v -E 'TaskStoreService|BootstrapService' || true)
sed -E 's/ (trace|span)\.id=[0-9a-f]+//g' <<<"$egress" | grep -oE 'http\.host=[^ ]+|http\.path=[^ ]+|http\.status=[0-9]+|endpoint=[^ ]+|error=[^\t]+|reason=[^ ]+' | paste -sd' ' | fold -w 400 || true
echo "--- platform gateway access log for /mcp/$ns/$server since $since"
gw=$(k -n "$gateway_ns" logs "deploy/$gateway" --since-time="$since" 2>/dev/null | grep -F "/mcp/$ns/$server" || true)
grep -oE 'http\.status=[0-9]+|reason=[^ ]+|jwt\.sub=[^ ]+|mcp\.tool\.name=[^ ]+|error="[^"]*"' <<<"$gw" | paste -sd' ' | fold -w 400 || true
if grep -q "http.status=200" <<<"$gw" && grep -q "mcp" <<<"$gw"; then
  echo "actor-tool-call.sh: PASS the agent's own call reached $server through the gateway"; exit 0
fi
echo "actor-tool-call.sh: FAIL the agent's own call did not reach $server through the gateway (see the egress lines above)"
exit 1
