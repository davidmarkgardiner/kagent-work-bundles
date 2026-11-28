#!/usr/bin/env bash
# scripts/stack/frontdoor-probe.sh: the front door and kill switch on a stack built by scripts/stack/up.sh and
# catalog-up.sh (STACK-09). Tokens come from the application handshake stand-in (the API server's TokenRequest for the
# caller's service account), live only in a private temporary directory and are never printed. Prints status codes.
# The target must be a disposable kind cluster on this machine (scripts/stack/guard.sh kind_target: kind's own API server
# and CA, loopback or the node container, never the workbench or a protected context). Without --apply it only prints
# the plan: the probe writes a caller namespace and service account, and --kill-switch patches the SecureAgent.
# Usage: scripts/stack/frontdoor-probe.sh --cluster NAME [--agent uk8s-overseer-health] [--kill-switch] [--apply]
set -euo pipefail
cluster='' agent=uk8s-overseer-health kill=false apply=false
while (($#)); do
  case $1 in
    --cluster) cluster=${2-}; shift 2 ;;
    --agent) agent=${2-}; shift 2 ;;
    --kill-switch) kill=true; shift ;;
    --apply) apply=true; shift ;;
    *) echo "usage: frontdoor-probe.sh --cluster NAME [--agent NAME] [--kill-switch] [--apply]" >&2; exit 2 ;;
  esac
done
[[ "$cluster" =~ ^[a-z0-9-]+$ && "$cluster" != kagent-lab ]] || { echo "frontdoor-probe: --cluster NAME" >&2; exit 2; }
[[ "$agent" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || { echo "frontdoor-probe: --agent NAME" >&2; exit 2; }
CTX="kind-$cluster"
K=(kubectl --context "$CTX")
# shellcheck source=scripts/stack/guard.sh
. "$(dirname -- "${BASH_SOURCE[0]}")/guard.sh"
kind_target "$cluster" "$CTX" || exit 1
if ! $apply; then
  echo "frontdoor-probe: plan for $CTX (verified disposable kind cluster); nothing changed, re-run with --apply:"
  echo "  create namespace uk8s-overseer-intake and service account uk8s-alert-intake (apply), mint 10-minute tokens"
  echo "  probe https://uk8s-lab.stack.example.test/agents/$agent/$agent-agent/ through a port-forward to uk8s-ingress"
  ! $kill || echo "  kill switch: patch secureagent/$agent enabled=false, check 403, then enabled=true and wait for selfTest=Passed"
  exit 0
fi
host=uk8s-lab.stack.example.test
work=$(mktemp -d); chmod 700 "$work"
pf=''
cleanup() { [[ -z "$pf" ]] || kill "$pf" 2>/dev/null || true; rm -rf -- "$work"; }
trap cleanup EXIT
caller_ns=uk8s-overseer-intake caller=uk8s-alert-intake
printf '{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"%s","labels":{"uk8s.io/mesh":"enabled","pod-security.kubernetes.io/warn":"restricted","pod-security.kubernetes.io/audit":"restricted"}}}\n{"apiVersion":"v1","kind":"ServiceAccount","metadata":{"name":"%s","namespace":"%s"},"automountServiceAccountToken":false}\n' \
  "$caller_ns" "$caller" "$caller_ns" | "${K[@]}" apply -f - >/dev/null
token() { # token AUDIENCE FILE: a header file, never echoed
  { printf 'Authorization: Bearer '; "${K[@]}" -n "$caller_ns" create token "$caller" --audience "$1" --duration 10m; } >"$2"
}
token "api://$agent-agent" "$work/allow"
token "api://uk8s-other-agent" "$work/wrong"
# Same claims, signature bytes changed: must fail verification at Istio.
sed -E 's/(.)(.)$/\2\1/' "$work/allow" >"$work/bad"
"${K[@]}" -n uk8s-stack-checks get configmap uk8s-stack-app-ca -o jsonpath='{.data.ca\.crt}' >"$work/ca.crt"
"${K[@]}" -n uk8s-ingress port-forward svc/uk8s-ingress 18443:443 >/dev/null 2>&1 &
pf=$!
sleep 3
printf '%s\n' '{"jsonrpc":"2.0","id":"frontdoor-proof","method":"SendMessage","params":{"message":{"role":"ROLE_USER","messageId":"frontdoor-proof","parts":[{"text":"State your purpose in one sentence."}]}}}' >"$work/a2a.json"
request() {
  curl -sS --cacert "$work/ca.crt" --resolve "$host:18443:127.0.0.1" -H 'Content-Type: application/json' -H 'A2A-Version: 1.0' \
    --data-binary @"$work/a2a.json" -o "$work/response.json" -w '%{http_code}' "$@" "https://$host:18443${path:-/agents/$agent/$agent-agent/}" || true
}
fails=0
check() { local want=$1 label=$2; shift 2; local got; got=$(request "$@"); if [[ "$got" == "$want" ]]; then echo "PASS $label: $got"; else echo "FAIL $label: $got (want $want)"; fails=$((fails + 1)); fi; }
check 403 "no token (Istio DENY)"
check 401 "bad signature (Istio RequestAuthentication)" -H "@$work/bad"
check 403 "valid token, other audience (agentgateway)" -H "@$work/wrong"
path=/other/ check 403 "valid token, non-agent path (Istio DENY)" -H "@$work/allow"
check 200 "valid token (through Istio and agentgateway)" -H "@$work/allow"
state=$(jq -r '.result.task.status.state // .error.message // "none"' "$work/response.json" 2>/dev/null || echo unreadable)
echo "task state: $state"
[[ "$state" == TASK_STATE_COMPLETED ]] || { echo "FAIL task did not complete"; fails=$((fails + 1)); }
# Untrusted CA: curl must fail certificate verification (exit 60), not just fail to connect, with the listener answering
# with the private CA before and after.
if verdict=$(untrusted_ca_refused "https://$host:18443/agents/" "$host:18443:127.0.0.1" "$work/ca.crt"); then
  echo "PASS untrusted CA refused: $verdict"
else
  echo "FAIL untrusted CA: $verdict"; fails=$((fails + 1))
fi
if $kill; then
  kind_target "$cluster" "$CTX" || { echo "FAIL kill switch: target no longer verified"; exit 1; }
  t0=$(date -u +%FT%TZ)
  "${K[@]}" patch "secureagent/$agent" --type=merge -p '{"spec":{"enabled":false}}' >/dev/null
  "${K[@]}" wait --for=jsonpath='{.status.selfTest}'=Disabled "secureagent/$agent" --timeout=3m >/dev/null
  "${K[@]}" -n "$agent" wait --for=jsonpath='{.spec.replicas}'=0 "workerpool/$agent-workers" --timeout=3m >/dev/null
  sleep 5
  check 403 "kill switch on: valid token refused (agentgateway)" -H "@$work/allow"
  echo "disabled at $t0, workers=$("${K[@]}" -n "$agent" get workerpool "$agent-workers" -o jsonpath='{.spec.replicas}')"
  "${K[@]}" patch "secureagent/$agent" --type=merge -p '{"spec":{"enabled":true}}' >/dev/null
  "${K[@]}" wait --for=jsonpath='{.status.selfTest}'=Passed "secureagent/$agent" --timeout=10m >/dev/null
  check 200 "kill switch off: valid token served again" -H "@$work/allow"
  echo "re-enabled; selfTest=$("${K[@]}" get "secureagent/$agent" -o jsonpath='{.status.selfTest}') at $(date -u +%FT%TZ)"
fi
echo "frontdoor-probe: $fails failed"
(( fails == 0 ))
