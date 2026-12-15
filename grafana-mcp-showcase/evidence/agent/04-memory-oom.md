# grafana-showcase-agent: 04-memory-oom

- state: `TASK_STATE_COMPLETED`  
- wall time: 582.8s  
- MCP tool calls (19): `list_datasources`, `list_prometheus_metric_names`, `list_prometheus_label_values`, `list_prometheus_label_values`, `query_prometheus`, `list_prometheus_label_values`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `query_prometheus`, `query_prometheus`, `list_loki_label_names`, `list_loki_label_values`, `list_loki_label_values`, `query_loki_logs`, `query_loki_logs`, `query_prometheus`

## Prompt

```text
Is any container in checkout-demo running out of memory? Show memory use against its limit, the last termination reason, and any log lines that explain why memory grows.
```

## Tool calls

- `list_datasources` `{}`
  - returned: `{"datasources":[{"id":2,"uid":"loki","name":"Loki","type":"loki","isDefault":false},{"id":1,"uid":"prometheus","name":"Prometheus","type":"prometheus","isDefault":true}],"total":2,"hasMore":false}`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "container_memory"}`
  - returned: `["container_memory_cache","container_memory_failcnt","container_memory_failures_total","container_memory_kernel_usage","container_memory_mapped_file","container_memory_max_usage_bytes","container_memory_rss","container_memory_swap","contain`
- `list_prometheus_label_values` `{"datasourceUid": "prometheus", "labelName": "pod", "matches": [{"name": "pod", "type": "=", "value": "checkout-demo"}]}`
  - returned: `{"error": "Tool execution failed. Details: listing Prometheus label values: listing Prometheus label values: bad_data: match[] must contain at least one non-empty matcher"}`
- `list_prometheus_label_values` `{"datasourceUid": "prometheus", "labelName": "pod", "matches": [{"filters": [{"name": "pod", "type": "=", "value": "checkout-demo"}]}]}`
  - returned: `[]`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_running{pod=~\"checkout-demo.*\"}", "queryType": "instant"}`
  - returned: `{"data":[],"hints":{"summary":"The Prometheus query returned no data for the specified time range.","possibleCauses":["The metric may not exist in this Prometheus instance","The label selectors may not match any time series","The time range`
- `list_prometheus_label_values` `{"datasourceUid": "prometheus", "labelName": "namespace"}`
  - returned: `["agent-flow-demo","agentshield-demo","agentshield-poc-observer","ate-system","checkout-demo","classic-agents","classic-gateway","classic-system","dapr-triage-lab","dapr-triage-system","default","eval-live-1795470811","grafana-mcp-lab","gra`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_running{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_container_status_running","cluster":"lab-kind","container":"cart-api","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"checkout-demo","pod":"cart-api-7`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_memory_usage_bytes{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"container_memory_usage_bytes","cluster":"lab-kind","id":"/kubelet.slice/kubelet-kubepods.slice/kubelet-kubepods-burstable.slice/kubelet-kubepods-burstable-pod0222e4fa_1287_43a1_8991_c3f0b16171e8.slice","insta`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_memory_limit_bytes{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[],"hints":{"summary":"The Prometheus query returned no data for the specified time range.","possibleCauses":["The metric may not exist in this Prometheus instance","The label selectors may not match any time series","The time range`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "container_memory_limit"}`
  - returned: `[]`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "kube_pod_container_resource"}`
  - returned: `["kube_pod_container_resource_limits","kube_pod_container_resource_requests"]`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_resource_limits{namespace=\"checkout-demo\", resource=\"memory\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_container_resource_limits","cluster":"lab-kind","container":"checkout-web","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"checkout-demo","node":"kage`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_last_terminated_reason{namespace=\"checkout-demo\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_container_status_last_terminated_reason","cluster":"lab-kind","container":"payments-api","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"checkout-demo`
- `list_loki_label_names` `{"datasourceUid": "loki"}`
  - returned: `["app","cluster","container","instance","job","namespace","pod","service_name"]`
- `list_loki_label_values` `{"datasourceUid": "loki", "endRfc3339": "now", "labelName": "namespace", "startRfc3339": "now-1h"}`
  - returned: `["checkout-demo","grafana-mcp-lab","kagent"]`
- `list_loki_label_values` `{"datasourceUid": "loki", "endRfc3339": "now", "labelName": "pod", "startRfc3339": "now-1h"}`
  - returned: `["agentshield-poc-7bf55cb8b6-g6x7z","alloy-6ccd6bdf-h8kh5","cart-api-76c78d6c5b-68xkh","checkout-web-784b858d84-trfhj","checkout-web-784b858d84-vphxq","grafana-6c6fdd46f5-7d82f","graph-context-lab-546994c555-2rn82","hostprobe","kagent-contr`
- `query_loki_logs` `{"datasourceUid": "loki", "endRfc3339": "now", "limit": 20, "logql": "{namespace=\"checkout-demo\", pod=\"cart-api-76c78d6c5b-68xkh\"}", "startRfc3339": "now-1h"}`
  - returned: `{"data":[{"timestamp":"\"1797335125593451422\"","line":"level=info msg=\"warming cart cache\"\n","labels":{"app":"cart-api","cluster":"lab-kind","container":"cart-api","instance":"checkout-demo/cart-api-76c78d6c5b-68xkh:cart-api","job":"lok`
- `query_loki_logs` `{"datasourceUid": "loki", "endRfc3339": "now", "limit": 20, "logql": "{namespace=\"checkout-demo\", pod=\"payments-api-587b9d5d4c-tkmkd\"}", "startRfc3339": "now-1h"}`
  - returned: `{"data":[{"timestamp":"\"1797335286082274670\"","line":"level=fatal msg=\"giving up: database unreachable, exiting\"\n","labels":{"app":"payments-api","cluster":"lab-kind","container":"payments-api","instance":"checkout-demo/payments-api-58`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_memory_usage_bytes{namespace=\"checkout-demo\", pod=\"cart-api-76c78d6c5b-68xkh\", container=\"cart-api\"}", "queryType": "range", "startTime": "now-30m", "stepSeconds": 60}`
  - returned: `{"data":[{"metric":{"__name__":"container_memory_usage_bytes","cluster":"lab-kind","container":"cart-api","id":"/kubelet.slice/kubelet-kubepods.slice/kubelet-kubepods-burstable.slice/kubelet-kubepods-burstable-pod09860a0e_99e7_4ad0_8952_adb`

## Answer

I'll help you investigate memory issues in checkout-demo containers. Let me start by checking what datasources are available and then look for memory-related metrics and logs.








Let me search for checkout-demo pods using a different approach:


Let me check for any checkout-demo related metrics without strict pod filtering:


Great! I found the checkout-demo namespace. Now let me check for pods in that namespace:


I can see there are containers in checkout-demo namespace. Let me check memory usage for these containers. First, let me get memory usage metrics:


Now let me get memory limits for these containers:


Let me check for container memory limit metrics with a different approach:


Let me try a different approach and look for kube_pod_container_resource_limits:




Now let me check for container termination reasons:


Perfect! I found that the cart-api container was terminated due to OOMKilled. Now let me check the logs to understand why memory usage is growing:






Now let me query logs for the cart-api pod to understand the memory growth:


Let me also check the payments-api logs since it was terminated with an "Error" reason:


Now let me get a more detailed view of the memory usage trends for the cart-api container:


Based on my analysis of the checkout-demo namespace, here are the findings:

## Memory Usage Analysis

### Current Memory Usage vs Limits:

| Container | Pod | Memory Usage | Memory Limit | Usage % |
|-----------|-----|--------------|--------------|---------|
| **cart-api** | cart-api-76c78d6c5b-68xkh | 380,928 bytes | 25,165,824 bytes | 1.5% |
| checkout-web | checkout-web-784b858d84-trfhj | 487,424 bytes | 33,554,432 bytes | 1.5% |
| checkout-web | checkout-web-784b858d84-vphxq | 380,928 bytes | 33,554,432 bytes | 1.1% |
| payments-api | payments-api-587b9d5d4c-tkmkd | 552,960 bytes | 33,554,432 bytes | 1.6% |

### Termination Reasons:

- **cart-api**: Last terminated with **OOMKilled** (Out of Memory)
- **payments-api**: Last terminated with **Error** (database connection failure)

### Memory Growth Analysis:

The **cart-api** container shows concerning memory growth patterns:

1. **Cache Configuration Issue**: The logs show:
   ```
   level=warn msg="cache eviction disabled by config" key=CART_CACHE_EVICT value=false
   level=info msg="warming cart cache"
   ```

2. **Memory Usage Trend**: The container's memory usage has been fluctuating significantly, reaching up to ~3.5MB at points, which suggests the in-memory cache is growing without proper eviction.

3. **Root Cause**: The cart-api service is using an in-memory cache with **eviction disabled**, causing memory to accumulate over time until it hits the OOM limit and gets terminated.

### Additional Issues Found:

The **payments-api** container is also experiencing issues:
- **Database Connectivity**: Cannot connect to `payments-db.checkout-demo.svc`
- **Repeated Restarts**: The container keeps restarting due to fatal database connection errors

### Recommendations:

1. **Immediate Action**: Enable cache eviction in cart-api by setting `CART_CACHE_EVICT=true` to prevent memory accumulation
2. **Database Fix**: Resolve the payments-db service connectivity issue for payments-api
3. **Monitoring**: Set up alerts for memory usage exceeding 80% of limits
4. **Resource Limits**: Consider increasing the cart-api memory limit from 24MB to a higher value if cache eviction cannot be enabled

The cart-api container is the primary concern for memory issues, with the disabled cache eviction being the root cause of the OOMKilled termination.
