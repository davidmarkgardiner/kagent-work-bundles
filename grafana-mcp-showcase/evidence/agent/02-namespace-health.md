# grafana-showcase-agent: 02-namespace-health

- state: `TASK_STATE_COMPLETED`  
- wall time: 172.8s  
- MCP tool calls (10): `list_datasources`, `list_prometheus_metric_names`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs`

## Prompt

```text
Which pods in namespace checkout-demo are unhealthy right now, and why? Use Prometheus metrics for restarts and waiting/termination reasons, and confirm with Loki logs. Give a table: pod, state, restarts, likely cause.
```

## Tool calls

- `list_datasources` `{}`
  - returned: `{"datasources":[{"id":2,"uid":"loki","name":"Loki","type":"loki","isDefault":false},{"id":1,"uid":"prometheus","name":"Prometheus","type":"prometheus","isDefault":true}],"total":2,"hasMore":false}`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "kube_pod_status_phase|kube_pod_container_status_restarts_total|kube_pod_container_status_waiting|kube_pod_container_status_terminated"}`
  - returned: `["kube_pod_container_status_restarts_total","kube_pod_container_status_terminated","kube_pod_container_status_terminated_reason","kube_pod_container_status_waiting","kube_pod_container_status_waiting_reason","kube_pod_status_phase"]`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "sum(kube_pod_container_status_restarts_total{namespace=\"checkout-demo\"}) by (pod)", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"pod":"payments-api-587b9d5d4c-tkmkd"},"value":[1797334596.593,"8"]},{"metric":{"pod":"checkout-web-784b858d84-vphxq"},"value":[1797334596.593,"0"]},{"metric":{"pod":"cart-api-76c78d6c5b-68xkh"},"value":[1797334596.593,"`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_status_phase{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_status_phase","cluster":"lab-kind","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"checkout-demo","phase":"Pending","pod":"checkout-web-784b858d84-vph`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_waiting_reason{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_container_status_waiting_reason","cluster":"lab-kind","container":"payments-api","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"checkout-demo","pod":`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_terminated_reason{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[],"hints":{"summary":"The Prometheus query returned no data for the specified time range.","possibleCauses":["The metric may not exist in this Prometheus instance","The label selectors may not match any time series","The time range`
- `query_loki_logs` `{"datasourceUid": "loki", "endRfc3339": "now", "limit": 20, "logql": "{namespace=\"checkout-demo\", pod=~\"payments-api-.*|cart-api-.*\"} |= \"error\" |~ \"CrashLoopBackOff|OOMKilled|ImagePullBackOff\" | head 20"}`
  - returned: `{"error": "Tool execution failed. Details: loki API returned status code 400: parse error at line 1, col 132: syntax error: unexpected NUMBER"}`
- `query_loki_logs` `{"datasourceUid": "loki", "endRfc3339": "now", "limit": 20, "logql": "{namespace=\"checkout-demo\", pod=~\"payments-api-.*|cart-api-.*\"} |= \"error\""}`
  - returned: `{"data":[{"timestamp":"\"1797334640076777498\"","line":"level=error msg=\"database connection failed\" err=\"dial tcp: lookup payments-db.checkout-demo.svc: no such host\" attempt=2\n","labels":{"app":"payments-api","cluster":"lab-kind","co`
- `query_loki_logs` `{"datasourceUid": "loki", "endRfc3339": "now", "limit": 20, "logql": "{namespace=\"checkout-demo\", pod=\"cart-api-76c78d6c5b-68xkh\"} |= \"error\""}`
  - returned: `{"data":[],"hints":{"summary":"The Loki query returned no log entries for the specified time range.","possibleCauses":["The stream selector labels may not match any log streams","No logs were ingested during the specified time range","The f`
- `query_loki_logs` `{"datasourceUid": "loki", "endRfc3339": "now", "limit": 20, "logql": "{namespace=\"checkout-demo\", pod=\"cart-api-76c78d6c5b-68xkh\"}"}`
  - returned: `{"data":[{"timestamp":"\"1797334455083942832\"","line":"level=info msg=\"warming cart cache\"\n","labels":{"app":"cart-api","cluster":"lab-kind","container":"cart-api","instance":"checkout-demo/cart-api-76c78d6c5b-68xkh:cart-api","job":"lok`

## Answer

I'll help you identify unhealthy pods in the checkout-demo namespace. Let me start by checking the available datasources and then gather metrics and logs.




















Based on the Prometheus metrics and Loki logs analysis, here are the unhealthy pods in the checkout-demo namespace:

| Pod | State | Restarts | Likely Cause |
|-----|-------|----------|--------------|
| payments-api-587b9d5d4c-tkmkd | Running (CrashLoopBackOff) | 8 | Database connection failure - cannot resolve hostname `payments-db.checkout-demo.svc` |
| cart-api-76c78d6c5b-68xkh | Running (CrashLoopBackOff) | 8 | Unknown (logs show normal startup behavior) |

**Evidence:**

**Prometheus Metrics:**
- `payments-api-587b9d5d4c-tkmkd`: 8 restarts, `CrashLoopBackOff` waiting reason
- `cart-api-76c78d6c5b-68xkh`: 8 restarts, `CrashLoopBackOff` waiting reason
- All pods show `Running` phase but with crash loop status

**Loki Logs:**
- **payments-api**: Shows repeated "database connection failed" errors with "dial tcp: lookup payments-db.checkout-demo.svc: no such host"
- **cart-api**: Shows normal startup logs but no recent errors, suggesting the crashes may be happening outside the log retention window or in a different container

The payments-api issue is clearly a DNS resolution failure for the database service. The cart-api issue is less clear from the available logs - it may be a different container failing or the application crashing for other reasons not captured in the recent logs.
