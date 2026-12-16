# grafana-showcase-agent: 07-evidence-pack

- state: `TASK_STATE_FAILED`  
- wall time: 102.7s  
- MCP tool calls (3): `query_prometheus`, `query_prometheus`, `query_loki_logs`

## Prompt

```text
Build an incident evidence pack for payments-api in checkout-demo that I can paste into a ticket: scope (one pod / workload / namespace), metrics with the PromQL used, logs with the LogQL used, a Grafana dashboard deeplink with the cluster/namespace/pod variables set, and a verification query that will prove the fix worked. Use Prometheus datasource UID prometheus, Loki datasource UID loki, and dashboard UID k8s-pod-crash-evidence. Use at most 8 tool calls. Query kube_pod_container_status_restarts_total for pods matching payments-api.* and Loki logs for app=payments-api. State any evidence gaps. Use Prometheus datasource uid prometheus, Loki datasource uid loki, dashboard uid k8s-pod-crash-evidence and cluster label lab-kind. Use at most 8 tool calls; do not search for dashboards or list metric names.
```

## Tool calls

- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_restarts_total{app=\"payments-api\", cluster=\"lab-kind\"}", "queryType": "instant"}`
  - returned: `{"data":[],"hints":{"summary":"The Prometheus query returned no data for the specified time range.","possibleCauses":["The metric may not exist in this Prometheus instance","The label selectors may not match any time series","The time range`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_restarts_total{cluster=\"lab-kind\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_container_status_restarts_total","cluster":"lab-kind","container":"kube-scheduler","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"kube-system","pod":`
- `query_loki_logs` `{"datasourceUid": "loki", "direction": "backward", "limit": 10, "logql": "{app=\"payments-api\", cluster=\"lab-kind\"}"}`
  - returned: `{"data":[{"timestamp":"\"1797349136072692360\"","line":"level=fatal msg=\"giving up: database unreachable, exiting\"\n","labels":{"app":"payments-api","cluster":"lab-kind","container":"payments-api","instance":"checkout-demo/payments-api-58`

## Answer

llm error response (code STREAM_ERROR): "OpenAI API error: 429 Too Many Requests"
