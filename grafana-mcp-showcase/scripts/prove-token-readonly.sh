#!/usr/bin/env bash
# Prove the second guardrail: even if write tools were enabled on the MCP server, the Grafana
# service-account token it uses cannot write. Runs a short-lived pod that gets the token from the
# Secret as an env var (never printed) and tries one read and three writes against the Grafana API.
# Expected: read 200; create dashboard, create folder, create silence -> 403.
# Usage: scripts/prove-token-readonly.sh --context KUBE_CONTEXT [--grafana-url URL]
set -euo pipefail
CONTEXT="" URL="http://grafana.grafana-mcp-lab.svc:3000"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --context) CONTEXT="${2:?}"; shift 2 ;;
    --grafana-url) URL="${2:?}"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
[[ -n "$CONTEXT" ]] || { echo "missing --context" >&2; exit 1; }
K=(kubectl --context "$CONTEXT" -n kagent)

PROBE="$(mktemp)"
trap 'rm -f "$PROBE"; "${K[@]}" delete pod grafana-token-probe --ignore-not-found >/dev/null; "${K[@]}" delete configmap grafana-token-probe --ignore-not-found >/dev/null' EXIT
cat >"$PROBE" <<'EOF'
#!/bin/sh
A="Authorization: Bearer ${GRAFANA_SERVICE_ACCOUNT_TOKEN}"
J="Content-Type: application/json"
code() { curl -s -o /dev/null -w '%{http_code}' -H "$A" -H "$J" "$@"; }
echo "read   GET  /api/search                              -> $(code "$U/api/search")"
echo "write  POST /api/dashboards/db                       -> $(code -X POST "$U/api/dashboards/db" -d '{"dashboard":{"title":"agent-write-probe"},"overwrite":false}')"
echo "write  POST /api/folders                             -> $(code -X POST "$U/api/folders" -d '{"title":"agent-write-probe"}')"
echo "write  POST /api/alertmanager/grafana/api/v2/silences -> $(code -X POST "$U/api/alertmanager/grafana/api/v2/silences" -d '{"matchers":[{"name":"alertname","value":"PodCrashLooping","isRegex":false,"isEqual":true}],"startsAt":"2026-01-01T00:00:00Z","endsAt":"2030-01-01T00:00:00Z","createdBy":"probe","comment":"probe"}')"
EOF
"${K[@]}" create configmap grafana-token-probe --from-file=probe.sh="$PROBE" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
"${K[@]}" delete pod grafana-token-probe --ignore-not-found >/dev/null
"${K[@]}" apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: grafana-token-probe
spec:
  restartPolicy: Never
  securityContext: {runAsNonRoot: true, runAsUser: 100, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: probe
      image: curlimages/curl:8.11.1
      command: ["sh", "/probe/probe.sh"]
      env: [{name: U, value: "$URL"}]
      envFrom: [{secretRef: {name: kagent-grafana-mcp-token}}]
      volumeMounts: [{name: probe, mountPath: /probe}]
      securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}
  volumes:
    - name: probe
      configMap: {name: grafana-token-probe}
EOF
"${K[@]}" wait --for=jsonpath='{.status.phase}'=Succeeded pod/grafana-token-probe --timeout=180s >/dev/null
"${K[@]}" logs grafana-token-probe
