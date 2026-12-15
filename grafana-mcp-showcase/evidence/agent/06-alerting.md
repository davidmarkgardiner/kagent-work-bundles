# grafana-showcase-agent: 06-alerting

- state: `TASK_STATE_COMPLETED`  
- wall time: 74.8s  
- MCP tool calls (6): `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `list_datasources`

## Prompt

```text
Which Grafana alert rules exist, which are firing right now and for which pods, what query and threshold each uses, and where notifications are routed?
```

## Tool calls

- `alerting_manage_rules` `{"operation": "list", "rule_limit": 200}`
  - returned: `[{"uid":"pod-crashlooping","title":"PodCrashLooping","state":"firing","health":"ok","folder_uid":"ag7cdjcuinapsa","rule_group":"checkout-demo-crashes","for":"1m0s","last_evaluation":"2026-12-15T11:59:00Z","labels":{"severity":"critical","te`
- `alerting_manage_rules` `{"operation": "get", "rule_uid": "pod-crashlooping"}`
  - returned: `{"uid":"pod-crashlooping","title":"PodCrashLooping","folder_uid":"ag7cdjcuinapsa","rule_group":"checkout-demo-crashes","condition":"C","no_data_state":"NoData","exec_err_state":"Alerting","for":"1m0s","annotations":{"dashboard_uid":"k8s-pod`
- `alerting_manage_rules` `{"operation": "get", "rule_uid": "pod-oomkilled"}`
  - returned: `{"uid":"pod-oomkilled","title":"ContainerOOMKilled","folder_uid":"ag7cdjcuinapsa","rule_group":"checkout-demo-crashes","condition":"C","no_data_state":"NoData","exec_err_state":"Alerting","for":"0s","annotations":{"dashboard_uid":"k8s-pod-c`
- `alerting_manage_rules` `{"operation": "list", "rule_limit": 200, "states": ["normal"]}`
  - returned: `null`
- `alerting_manage_rules` `{"operation": "list", "rule_limit": 200, "states": ["firing", "pending", "normal", "recovering", "nodata", "error"]}`
  - returned: `[{"uid":"pod-crashlooping","title":"PodCrashLooping","state":"firing","health":"ok","folder_uid":"ag7cdjcuinapsa","rule_group":"checkout-demo-crashes","for":"1m0s","last_evaluation":"2026-12-15T12:00:00Z","labels":{"severity":"critical","te`
- `list_datasources` `{"type": "prometheus"}`
  - returned: `{"datasources":[{"id":1,"uid":"prometheus","name":"Prometheus","type":"prometheus","isDefault":true}],"total":1,"hasMore":false}`

## Answer

I'll help you analyze the Grafana alert rules. Let me start by listing all alert rules and then check which ones are firing.












## Grafana Alert Rules Summary

### Current Alert Rules (2 total)

#### 1. PodCrashLooping (Critical)
- **UID**: `pod-crashlooping`
- **State**: Firing
- **Folder**: checkout-demo-crashes
- **For**: 1 minute
- **Query**: 
  ```promql
  sum by (namespace, pod, container) (increase(kube_pod_container_status_restarts_total{namespace="checkout-demo"}[10m]))
  ```
- **Threshold**: > 2 restarts in 10 minutes
- **Affected Pods**:
  - `cart-api-76c78d6c5b-68xkh` (cart-api container) - **Alerting** since 11:58:00Z
  - `payments-api-587b9d5d4c-tkmkd` (payments-api container) - **Pending** since 11:59:00Z
  - `checkout-web-784b858d84-trfhj` (checkout-web container) - Normal
  - `checkout-web-784b858d84-vphxq` (checkout-web container) - Normal

#### 2. ContainerOOMKilled (Warning)
- **UID**: `pod-oomkilled`
- **State**: Firing
- **Folder**: checkout-demo-crashes
- **For**: 0 seconds
- **Query**: 
  ```promql
  max by (namespace, pod, container) (kube_pod_container_status_last_terminated_reason{namespace="checkout-demo", reason="OOMKilled"})
  ```
- **Threshold**: > 0 (any OOM kills)
- **Affected Pods**:
  - `cart-api-76c78d6c5b-68xkh` (cart-api container) - **Alerting** since 11:18:00Z

### Notification Routing
Both rules are labeled with:
- `severity`: critical/warning
- `team`: payments

The notification routing configuration is not visible through the alert rules API, but based on the labels, notifications are likely routed to the payments team's notification channels.

### Dashboard Links
- Crash evidence dashboard: `k8s-pod-crash-evidence`
- Runbook: https://example.invalid/runbooks/pod-crashlooping

**Note**: The `cart-api-76c78d6c5b-68xkh` pod is affected by both alerts, indicating it's experiencing both restart loops and OOM kills.
