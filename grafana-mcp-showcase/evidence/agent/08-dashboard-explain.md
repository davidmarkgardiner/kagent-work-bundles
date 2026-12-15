# grafana-showcase-agent: 08-dashboard-explain

- state: `TASK_STATE_COMPLETED`  
- wall time: 48.6s  
- MCP tool calls (3): `search_dashboards`, `get_dashboard_summary`, `get_dashboard_panel_queries`

## Prompt

```text
Explain what the 'Kubernetes Pod Crash Evidence' dashboard shows, panel by panel, and give the exact query behind each panel with the variables filled in for namespace checkout-demo.
```

## Tool calls

- `search_dashboards` `{"query": "Kubernetes Pod Crash Evidence"}`
  - returned: `{"dashboards":[{"uid":"k8s-pod-crash-evidence","title":"Kubernetes Pod Crash Evidence","url":"/d/k8s-pod-crash-evidence/kubernetes-pod-crash-evidence","type":"dash-db","folderUid":"ag7cdjcuinapsa","folderTitle":"SRE Evidence","tags":["crash`
- `get_dashboard_summary` `{"uid": "k8s-pod-crash-evidence"}`
  - returned: `{"uid":"k8s-pod-crash-evidence","title":"Kubernetes Pod Crash Evidence","description":"Focused evidence dashboard for pod crashes, CrashLoopBackOff, OOMKilled, failed probes, and post-remediation verification.","tags":["kubernetes","pod","c`
- `get_dashboard_panel_queries` `{"uid": "k8s-pod-crash-evidence", "variables": {"namespace": "checkout-demo"}}`
  - returned: `[{"title":"Restart increase","query":"sum(increase(kube_pod_container_status_restarts_total{cluster=~\"$cluster\",namespace=\"$namespace\",pod=~\"$pod\",container=~\"$container\"}[$__range])) OR vector(0)","processedQuery":"sum(increase(kub`

## Answer

I'll help you analyze the 'Kubernetes Pod Crash Evidence' dashboard. Let me first find this dashboard and then examine its panels.




Now let me get the detailed panel queries for this dashboard:


Based on the dashboard analysis, here's what the 'Kubernetes Pod Crash Evidence' dashboard shows panel by panel with the exact queries for namespace `checkout-demo`:

## Panel 1: Restart increase
**Type**: Stat panel
**Description**: Restart increase for the selected pod/container during the dashboard time window
**Query**: `sum(increase(kube_pod_container_status_restarts_total{cluster=~".*",namespace="checkout-demo",pod=~"$pod",container=~".*"}[$__range])) OR vector(0)`

## Panel 2: Current readiness
**Type**: Stat panel  
**Description**: Current readiness for the selected pod
**Query**: `max(kube_pod_status_ready{cluster=~".*",namespace="checkout-demo",pod=~"$pod",condition="true"}) OR vector(0)`

## Panel 3: Last terminated reason
**Type**: Table panel
**Description**: Last known termination reason for the selected container
**Query**: `kube_pod_container_status_last_terminated_reason{cluster=~".*",namespace="checkout-demo",pod=~"$pod",container=~".*"} > 0`

## Panel 4: Current waiting reason
**Type**: Table panel
**Description**: Current waiting reason, such as CrashLoopBackOff or ImagePullBackOff
**Query**: `kube_pod_container_status_waiting_reason{cluster=~".*",namespace="checkout-demo",pod=~"$pod",container=~".*"} > 0`

## Panel 5: Readiness timeline
**Type**: Timeseries panel
**Description**: Readiness over time for the selected pod
**Query**: `max by (pod) (kube_pod_status_ready{cluster=~".*",namespace="checkout-demo",pod=~"$pod",condition="true"})`

## Panel 6: Container resource pressure
**Type**: Timeseries panel (2 queries)
**Description**: Memory working set and CPU usage for the selected container
**Memory Query**: `sum by (pod, container) (container_memory_working_set_bytes{cluster=~".*",namespace="checkout-demo",pod=~"$pod",container=~".*",container!="POD"})`
**CPU Query**: `sum by (pod, container) (rate(container_cpu_usage_seconds_total{cluster=~".*",namespace="checkout-demo",pod=~"$pod",container=~".*",container!="POD"}[5m]))`

## Panel 7: Crash-window application logs
**Type**: Logs panel
**Description**: Application logs filtered to the selected pod and crash-related patterns
**Query**: `{cluster=~".*", namespace="checkout-demo", pod=~"$pod", container=~".*"} |~ "panic|fatal|error|exception|oom|killed|back-off|timeout|denied"`

## Panel 8: Pod events and lifecycle logs
**Type**: Logs panel
**Description**: Kubernetes event-style logs for the affected namespace and pod
**Query**: `{cluster=~".*", namespace="checkout-demo"} |~ "$pod|BackOff|Killing|Unhealthy|Failed|Started|Pulled|Created|OOMKilled"`

The dashboard uses variables for `cluster`, `pod`, and `container` to allow filtering to specific pods and containers within the `checkout-demo` namespace. The queries focus on detecting crash-related issues like restarts, OOM kills, CrashLoopBackOff, and resource pressure.
