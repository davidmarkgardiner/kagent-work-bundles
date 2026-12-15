#!/usr/bin/env bash
# Build the Grafana MCP showcase lab on an existing kagent cluster.
# Usage: scripts/lab-up.sh --context KUBE_CONTEXT [--api v1alpha2|v1alpha3]
#   v1alpha2 = kagent 0.x (work, 0.9); v1alpha3 = kagent 1.x. Default v1alpha2.
# Needs: kubectl, curl, jq, openssl. Creates namespaces grafana-mcp-lab and checkout-demo,
# and the Grafana MCP Deployment/Service/RemoteMCPServer in namespace kagent.
# Never prints the Grafana admin password or the service-account token.
set -euo pipefail

CONTEXT=""
API="v1alpha2"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --context) CONTEXT="${2:?}"; shift 2 ;;
    --api) API="${2:?}"; shift 2 ;;
    -h|--help) sed -n 2,8p "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
[[ -n "$CONTEXT" ]] || { echo "missing --context" >&2; exit 1; }

HERE="$(cd "$(dirname "$0")/.." && pwd)"
K=(kubectl --context "$CONTEXT")
PF_PORT=13000

"${K[@]}" apply -f - <<<'{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"grafana-mcp-lab"}}' >/dev/null

if ! "${K[@]}" -n grafana-mcp-lab get secret grafana-admin >/dev/null 2>&1; then
  "${K[@]}" -n grafana-mcp-lab create secret generic grafana-admin \
    --from-literal=password="$(openssl rand -hex 16)" >/dev/null
fi

"${K[@]}" -n grafana-mcp-lab create configmap grafana-dashboards \
  --from-file="$HERE/lab/dashboards/" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null

"${K[@]}" apply -f "$HERE/lab/00-observability-stack.yaml"
"${K[@]}" apply -f "$HERE/lab/10-incident-scenario.yaml"
for d in kube-state-metrics prometheus loki alloy grafana; do
  "${K[@]}" -n grafana-mcp-lab rollout status deploy/$d --timeout=240s
done

# Viewer service account + token for Grafana MCP (idempotent)
PF_LOG="$(mktemp)"
"${K[@]}" -n grafana-mcp-lab port-forward svc/grafana $PF_PORT:3000 >"$PF_LOG" 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true; rm -f "$PF_LOG"' EXIT
for i in $(seq 1 60); do
  curl -fsS "http://127.0.0.1:$PF_PORT/api/health" >/dev/null 2>&1 && break
  kill -0 $PF 2>/dev/null || { echo "port-forward to Grafana died:" >&2; cat "$PF_LOG" >&2; exit 1; }
  [[ $i == 60 ]] && { echo "Grafana not healthy after 60s" >&2; exit 1; }
  sleep 1
done
PW="$("${K[@]}" -n grafana-mcp-lab get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d)"
G=(curl -fsS -u "admin:$PW" -H 'Content-Type: application/json')
SA_ID="$("${G[@]}" "http://127.0.0.1:$PF_PORT/api/serviceaccounts/search?query=kagent-grafana-mcp" | jq -r '.serviceAccounts[0].id // empty')"
if [[ -z "$SA_ID" ]]; then
  SA_ID="$("${G[@]}" -X POST "http://127.0.0.1:$PF_PORT/api/serviceaccounts" \
    -d '{"name":"kagent-grafana-mcp","role":"Viewer","isDisabled":false}' | jq -r .id)"
fi
TOKEN="$("${G[@]}" -X POST "http://127.0.0.1:$PF_PORT/api/serviceaccounts/$SA_ID/tokens" \
  -d "{\"name\":\"kagent-$(date +%s)\"}" | jq -r .key)"
"${K[@]}" -n kagent create secret generic kagent-grafana-mcp-token \
  --from-literal=GRAFANA_SERVICE_ACCOUNT_TOKEN="$TOKEN" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
unset TOKEN PW
echo "Grafana service account kagent-grafana-mcp (id $SA_ID, role Viewer) token stored in kagent/kagent-grafana-mcp-token"

"${K[@]}" apply -f "$HERE/lab/20-grafana-mcp.yaml"
"${K[@]}" -n kagent rollout restart deploy/kagent-grafana-mcp >/dev/null
"${K[@]}" -n kagent rollout status deploy/kagent-grafana-mcp --timeout=120s
"${K[@]}" apply -f "$HERE/lab/25-remotemcpserver.$API.yaml"
"${K[@]}" apply -f "$HERE/lab/30-agent.$API.yaml"
echo "Lab up. Wait ~5 minutes for restarts/OOM kills to accumulate before capturing evidence."
