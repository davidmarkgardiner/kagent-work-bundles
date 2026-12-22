#!/usr/bin/env bash
# Stage a dedicated Grafana folder, webhook and paused rule. Supply lab credentials from the caller's environment.
set -euo pipefail
: "${GRAFANA_URL:?}" "${GRAFANA_USER:?}" "${GRAFANA_PASSWORD:?}" "${LAB_EVENT_TOKEN:?}"
: "${EVENT_WEBHOOK_URL:=http://events.sentinel-event-lab.svc.cluster.local:8080/lgtm}"
here=$(cd "$(dirname "$0")" && pwd)
grafana() {
  local method=$1 path=$2
  shift 2
  curl --fail-with-body -sS --max-time 20 -u "$GRAFANA_USER:$GRAFANA_PASSWORD" \
    -X "$method" "${GRAFANA_URL%/}$path" "$@"
}
grafana POST /api/folders -H 'Content-Type: application/json' \
  -d '{"uid":"sentinel-event-lab","title":"Sentinel event lab"}' | jq '{uid,title}'
jq -nc --arg url "$EVENT_WEBHOOK_URL" --arg token "$LAB_EVENT_TOKEN" '{
  uid: "sentinel-event-lab-webhook", name: "sentinel-event-lab", type: "webhook", disableResolveMessage: true,
  settings: {url: $url, httpMethod: "POST", authorization_scheme: "Bearer", authorization_credentials: $token}
}' | grafana POST /api/v1/provisioning/contact-points -H 'Content-Type: application/json' -d @- | jq '{uid,name,type}'
grafana POST /api/v1/provisioning/alert-rules -H 'Content-Type: application/json' \
  --data-binary @"$here/grafana-rule.json" | jq '{uid,title,isPaused}'
