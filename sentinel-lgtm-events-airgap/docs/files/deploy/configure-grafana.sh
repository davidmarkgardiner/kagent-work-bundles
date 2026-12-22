#!/usr/bin/env bash
# Stage a dedicated Grafana folder, webhook and paused rule. Supply lab credentials from the caller's environment.
set -euo pipefail
: "${GRAFANA_URL:?}" "${GRAFANA_USER:?}" "${GRAFANA_PASSWORD:?}" "${LAB_EVENT_TOKEN:?}"
: "${EVENT_WEBHOOK_URL:?}" "${GRAFANA_RULE_PATH:?}"
case "$EVENT_WEBHOOK_URL" in
  https://*/lgtm) ;;
  *) echo 'Use the approved HTTPS /lgtm URL' >&2; exit 2 ;;
esac
test -r "$GRAFANA_RULE_PATH"
grafana() {
  local method=$1 path=$2
  shift 2
  curl --fail-with-body -sS --max-time 20 -u "$GRAFANA_USER:$GRAFANA_PASSWORD" \
    -X "$method" "${GRAFANA_URL%/}$path" "$@"
}
grafana POST /api/folders -H 'Content-Type: application/json' \
  -d '{"uid":"sentinel-event-pilot","title":"Sentinel event lab"}' | jq '{uid,title}'
jq -nc --arg url "$EVENT_WEBHOOK_URL" --arg token "$LAB_EVENT_TOKEN" '{
  uid: "sentinel-event-pilot-webhook", name: "sentinel-event-pilot", type: "webhook", disableResolveMessage: true,
  settings: {url: $url, httpMethod: "POST", authorization_scheme: "Bearer", authorization_credentials: $token}
}' | grafana POST /api/v1/provisioning/contact-points -H 'Content-Type: application/json' -d @- | jq '{uid,name,type}'
grafana POST /api/v1/provisioning/alert-rules -H 'Content-Type: application/json' \
  --data-binary @"$GRAFANA_RULE_PATH" | jq '{uid,title,isPaused}'
