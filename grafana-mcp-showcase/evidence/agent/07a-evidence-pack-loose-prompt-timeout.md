# grafana-showcase-agent: 07-evidence-pack

- state: `TASK_STATE_FAILED`  
- wall time: 307.8s  
- MCP tool calls (25): `list_datasources`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_loki_label_names`, `list_loki_label_values`, `list_loki_label_values`, `list_loki_label_values`, `list_prometheus_label_values`, `list_prometheus_label_values`, `list_prometheus_label_values`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `query_prometheus`

## Prompt

```text
Build an incident evidence pack for payments-api in checkout-demo that I can paste into a ticket: scope (one pod / workload / namespace), metrics with the PromQL used, logs with the LogQL used, a Grafana dashboard deeplink with the cluster/namespace/pod variables set, and a verification query that will prove the fix worked.
```

## Tool calls

- `list_datasources` `{}`
  - returned: `{"datasources":[{"id":2,"uid":"loki","name":"Loki","type":"loki","isDefault":false},{"id":1,"uid":"prometheus","name":"Prometheus","type":"prometheus","isDefault":true}],"total":2,"hasMore":false}`
- `search_dashboards` `{"query": "payments-api checkout-demo"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": "payments"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": "checkout"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": "api"}`
  - returned: `{"error": "Tool execution failed. Details: search dashboards for &{GrafanaHTTPAPI:0x1a02742fc2c8 PublicURL:http://localhost:3000}: [GET /search][500] searchInternalServerError {\"message\":\"InternalError\"}"}`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "payments"}`
  - returned: `[]`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "checkout"}`
  - returned: `[]`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "api"}`
  - returned: `["prometheus_api_notification_active_subscribers","prometheus_api_notification_updates_dropped_total","prometheus_api_notification_updates_sent_total"]`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus"}`
  - returned: `["cadvisor_version_info","container_blkio_device_usage_total","container_cpu_cfs_periods_total","container_cpu_cfs_throttled_periods_total","container_cpu_cfs_throttled_seconds_total","container_cpu_load_average_10s","container_cpu_load_d_a`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "limit": 50}`
  - returned: `["cadvisor_version_info","container_blkio_device_usage_total","container_cpu_cfs_periods_total","container_cpu_cfs_throttled_periods_total","container_cpu_cfs_throttled_seconds_total","container_cpu_load_average_10s","container_cpu_load_d_a`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "limit": 100}`
  - returned: `["cadvisor_version_info","container_blkio_device_usage_total","container_cpu_cfs_periods_total","container_cpu_cfs_throttled_periods_total","container_cpu_cfs_throttled_seconds_total","container_cpu_load_average_10s","container_cpu_load_d_a`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "kube_"}`
  - returned: `["kube_daemonset_created","kube_daemonset_metadata_generation","kube_daemonset_status_current_number_scheduled","kube_daemonset_status_desired_number_scheduled","kube_daemonset_status_number_available","kube_daemonset_status_number_missched`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "pod_"}`
  - returned: `["kube_pod_completion_time","kube_pod_container_info","kube_pod_container_resource_limits","kube_pod_container_resource_requests","kube_pod_container_state_started","kube_pod_container_status_last_terminated_exitcode","kube_pod_container_st`
- `list_prometheus_metric_names` `{"datasource Loki datasource\n<tool_call>regex": "payments"}`
  - returned: `{"error": "Tool execution failed. Details: getting backend: get datasource by uid : [GET /datasources/uid/{uid}][400] getDataSourceByUidBadRequest {\"message\":\"id is invalid\"}"}`
- `list_loki_label_names` `{"datasourceUid": "loki"}`
  - returned: `["app","cluster","container","instance","job","namespace","pod","service_name"]`
- `list_loki_label_values` `{"datasourceUid": "loki", "labelName": "app"}`
  - returned: `["alloy","cart-api","checkout-web","grafana","kagent-grafana-mcp","kustomize-controller","loki","payments-api","secure-byo-native-controller","source-controller"]`
- `list_loki_label_values` `{"datasourceUid": "loki", "labelName": "namespace"}`
  - returned: `["checkout-demo","grafana-mcp-lab","kagent"]`
- `list_loki_label_values` `{"datasourceUid": "loki", "labelName": "pod"}`
  - returned: `["agentshield-poc-7bf55cb8b6-g6x7z","alloy-6ccd6bdf-h8kh5","cart-api-76c78d6c5b-68xkh","checkout-web-784b858d84-trfhj","checkout-web-784b858d84-vphxq","grafana-6c6fdd46f5-7d82f","graph-context-lab-546994c555-2rn82","hostprobe","kagent-contr`
- `list_prometheus_label_values` `{"datasourceUid": "prometheus", "labelName": "namespace"}`
  - returned: `["agent-flow-demo","agentshield-demo","agentshield-poc-observer","ate-system","checkout-demo","classic-agents","classic-gateway","classic-system","dapr-triage-lab","dapr-triage-system","default","eval-live-1795470811","grafana-mcp-lab","gra`
- `list_prometheus_label_values` `{"datasourceUid": "prometheus", "labelName": "pod", "matches": [{"name": "namespace", "type": "=", "value": "checkout-demo"}]}`
  - returned: `{"error": "Tool execution failed. Details: listing Prometheus label values: listing Prometheus label values: bad_data: match[] must contain at least one non-empty matcher"}`
- `list_prometheus_label_values` `{"datasourceUid": "prometheus", "labelName": "pod", "matches": [{"filters": [{"name": "namespace", "type": "=", "value": "checkout-demo"}]}]}`
  - returned: `["cart-api-76c78d6c5b-68xkh","checkout-web-784b858d84-trfhj","checkout-web-784b858d84-vphxq","payments-api-587b9d5d4c-tkmkd"]`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_cpu_usage_seconds_total{namespace=\"checkout-demo\", pod=\"payments-api-587b9d5d4c-tkmkd\"}[5m]", "queryType": "range", "stepSeconds": 30}`
  - returned: `{"error": "Tool execution failed. Details: parsing start time: syntax error: unexpected $end, expecting tNOW or tDIGIT at character 2 starting with \"\""}`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_cpu_usage_seconds_total{namespace=\"checkout-demo\", pod=\"payments-api-587b9d5d4c-tkmkd\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"container_cpu_usage_seconds_total","cluster":"lab-kind","cpu":"total","id":"/kubelet.slice/kubelet-kubepods.slice/kubelet-kubepods-burstable.slice/kubelet-kubepods-burstable-pod0222e4fa_1287_43a1_8991_c3f0b16`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_memory_usage_bytes{namespace=\"checkout-demo\", pod=\"payments-api-587b9d5d4c-tkmkd\"}", "queryType": "instant"}`
  - returned: `{"data":[{"metric":{"__name__":"container_memory_usage_bytes","cluster":"lab-kind","id":"/kubelet.slice/kubelet-kubepods.slice/kubelet-kubepods-burstable.slice/kubelet-kubepods-burstable-pod0222e4fa_1287_43a1_8991_c3f0b16171e8.slice","insta`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "container_network_receive_bytes_total{namespace=\"checkout-demo\", pod=\"payments-api-587b9d5d4c-tkmkd\"}[5m]", "queryType": "range", "startTime": "now-5m", "stepSeconds": 30}`
  - returned: `{"error": "Tool execution failed. Details: querying Prometheus range: bad_data: invalid parameter \"query\": invalid expression type \"range vector\" for range query, must be Scalar or instant Vector"}`

## Answer

llm error response (code STREAM_ERROR): "context deadline exceeded (Client.Timeout or context cancellation while reading body)"
