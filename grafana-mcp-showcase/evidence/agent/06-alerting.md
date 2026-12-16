# grafana-showcase-agent: 06-alerting

- state: `TASK_STATE_COMPLETED`  
- wall time: 282.4s  
- MCP tool calls (6): `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_routing`, `alerting_manage_routing`

## Prompt

```text
Which Grafana alert rules exist, which are firing right now and for which pods, what query and threshold each uses, and where notifications are routed?
```

## Tool calls

- `alerting_manage_rules` `{"operation": "list", "rule_limit": 200}`
  - returned: `[{"uid":"pod-crashlooping","title":"PodCrashLooping","state":"normal","health":"nodata","folder_uid":"eg7czd74ctp1ca","rule_group":"checkout-demo-crashes","for":"1m0s","last_evaluation":"2026-12-15T15:25:50Z","labels":{"severity":"critical"`
- `alerting_manage_rules` `{"operation": "list", "rule_limit": 200, "states": ["firing"]}`
  - returned: `null`
- `alerting_manage_rules` `{"operation": "get", "rule_uid": "pod-crashlooping"}`
  - returned: `{"uid":"pod-crashlooping","title":"PodCrashLooping","folder_uid":"eg7czd74ctp1ca","rule_group":"checkout-demo-crashes","condition":"C","no_data_state":"NoData","exec_err_state":"Alerting","for":"1m0s","annotations":{"dashboard_uid":"k8s-pod`
- `alerting_manage_rules` `{"operation": "get", "rule_uid": "pod-oomkilled"}`
  - returned: `{"uid":"pod-oomkilled","title":"ContainerOOMKilled","folder_uid":"eg7czd74ctp1ca","rule_group":"checkout-demo-crashes","condition":"C","no_data_state":"NoData","exec_err_state":"Alerting","for":"0s","annotations":{"dashboard_uid":"k8s-pod-c`
- `alerting_manage_routing` `{"operation": "get_notification_policies"}`
  - returned: `{"active_time_intervals":null,"group_by":["grafana_folder","alertname"],"mute_time_intervals":null,"receiver":"grafana-default-email","routes":null}`
- `alerting_manage_routing` `{"operation": "get_contact_points"}`
  - returned: `[{"uid":"","name":"email receiver","type":"email"}]`

## Answer

I'll help you analyze the Grafana alert rules. Let me start by listing all alert rules to see what exists, then examine the firing ones in detail.




Let me get the full details of the existing alert rules to see their queries and thresholds:




Now let me check the notification routing configuration to see where alerts are sent:




## Grafana Alert Rules Summary

**Currently Active Rules (2 total):**

### 1. PodCrashLooping (Critical)
- **UID**: `pod-crashlooping`
- **State**: Normal (not firing)
- **Query**: `sum by (namespace, pod, container) (increase(kube_pod_container_status_restarts_total{namespace="checkout-demo"}[10m]))`
- **Threshold**: > 2 restarts in 10 minutes
- **For**: 1 minute
- **Scope**: checkout-demo namespace only
- **Labels**: severity=critical, team=payments
- **Dashboard**: k8s-pod-crash-evidence

### 2. ContainerOOMKilled (Warning)
- **UID**: `pod-oomkilled`
- **State**: Normal (not firing)
- **Query**: `max by (namespace, pod, container) (kube_pod_container_status_last_terminated_reason{namespace="checkout-demo", reason="OOMKilled"})`
- **Threshold**: > 0 (detects any OOM kill)
- **For**: 0 seconds (immediate)
- **Scope**: checkout-demo namespace only
- **Labels**: severity=warning, team=payments
- **Dashboard**: k8s-pod-crash-evidence

**Firing Status**: No alerts are currently firing.

**Notification Routing**:
- **Grouped by**: grafana_folder, alertname
- **Receiver**: grafana-default-email (email receiver)
- **No custom routes or mute intervals configured**

Both rules are scoped to the `checkout-demo` namespace and monitor container restarts and OOM kills. The crashlooping rule requires 2+ restarts in 10 minutes before triggering, while the OOM rule triggers immediately if any container is killed due to out-of-memory conditions.
