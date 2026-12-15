# grafana-showcase-agent: 03-root-cause

- state: `TASK_STATE_COMPLETED`  
- wall time: 236.7s  
- MCP tool calls (16): `list_datasources`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `get_dashboard_summary`, `list_loki_label_names`, `list_loki_label_values`, `query_loki_logs`, `list_prometheus_metric_names`, `query_prometheus`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs`

## Prompt

```text
payments-api in checkout-demo keeps restarting. Find the root cause from its logs and metrics. Quote the exact log lines and queries you used, separate evidence from inference, and say what a human should check or change to fix it.
```

## Tool calls

- `list_datasources` `{}`
  - returned: `{"datasources":[{"id":2,"uid":"loki","name":"Loki","type":"loki","isDefault":false},{"id":1,"uid":"prometheus","name":"Prometheus","type":"prometheus","isDefault":true}],"total":2,"hasMore":false}`
- `search_dashboards` `{"query": "checkout-demo payments-api"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": "checkout demo"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": "payments"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": "api"}`
  - returned: `{"dashboards":[],"total":0,"hasMore":false}`
- `search_dashboards` `{"query": ""}`
  - returned: `{"dashboards":[{"uid":"ag7cdjcuinapsa","title":"SRE Evidence","url":"/dashboards/f/ag7cdjcuinapsa/sre-evidence","type":"dash-folder"},{"uid":"k8s-pod-crash-evidence","title":"Kubernetes Pod Crash Evidence","url":"/d/k8s-pod-crash-evidence/k`
- `get_dashboard_summary` `{"uid": "k8s-pod-crash-evidence"}`
  - returned: `{"uid":"k8s-pod-crash-evidence","title":"Kubernetes Pod Crash Evidence","description":"Focused evidence dashboard for pod crashes, CrashLoopBackOff, OOMKilled, failed probes, and post-remediation verification.","tags":["kubernetes","pod","c`
- `list_loki_label_names` `{"datasourceUid": "loki"}`
  - returned: `["app","cluster","container","instance","job","namespace","pod","service_name"]`
- `list_loki_label_values` `{"datasourceUid": "loki", "labelName": "app"}`
  - returned: `["alloy","cart-api","checkout-web","grafana","kagent-grafana-mcp","kustomize-controller","loki","payments-api","secure-byo-native-controller"]`
- `query_loki_logs` `{"datasourceUid": "loki", "direction": "backward", "limit": 50, "logql": "{app=\"payments-api\"}"}`
  - returned: `{"data":[{"timestamp":"\"1797334640076809806\"","line":"level=fatal msg=\"giving up: database unreachable, exiting\"\n","labels":{"app":"payments-api","cluster":"lab-kind","container":"payments-api","instance":"checkout-demo/payments-api-58`
- `list_prometheus_metric_names` `{"datasourceUid": "prometheus", "regex": "container_.*_restarts|kube_pod_container_status_restarts_total"}`
  - returned: `["kube_pod_container_status_restarts_total","kube_pod_init_container_status_restarts_total"]`
- `query_prometheus` `{"datasourceUid": "prometheus", "endTime": "now", "expr": "kube_pod_container_status_restarts_total{namespace=\"checkout-demo\", pod=~\"payments-api.*\", container=\"payments-api\"}", "queryType": "range", "startTime": "now-2h", "stepSeconds": 30}`
  - returned: `{"data":[{"metric":{"__name__":"kube_pod_container_status_restarts_total","cluster":"lab-kind","container":"payments-api","instance":"kube-state-metrics.grafana-mcp-lab.svc:8080","job":"kube-state-metrics","namespace":"checkout-demo","pod":`
- `query_loki_logs` `{"datasourceUid": "loki", "limit": 20, "logql": "{namespace=\"checkout-demo\"} |~ \"payments-db\""}`
  - returned: `{"data":[{"timestamp":"\"1797334640076777498\"","line":"level=error msg=\"database connection failed\" err=\"dial tcp: lookup payments-db.checkout-demo.svc: no such host\" attempt=2\n","labels":{"app":"payments-api","cluster":"lab-kind","co`
- `query_loki_logs` `{"datasourceUid": "loki", "limit": 30, "logql": "{namespace=\"checkout-demo\"} |~ \"Service|service|payments-db\""}`
  - returned: `{"data":[{"timestamp":"\"1797334640076777498\"","line":"level=error msg=\"database connection failed\" err=\"dial tcp: lookup payments-db.checkout-demo.svc: no such host\" attempt=2\n","labels":{"app":"payments-api","cluster":"lab-kind","co`
- `query_loki_logs` `{"datasourceUid": "loki", "limit": 50, "logql": "{namespace=\"checkout-demo\"} |~ \"Created|Failed|BackOff\""}`
  - returned: `{"data":[{"timestamp":"\"1797334873000000000\"","line":"name=payments-api-587b9d5d4c-tkmkd kind=Pod objectAPIversion=v1 objectRV=6691406 eventRV=6724640 reportinginstance=kagent-alpha17-control-plane reportingcontroller=kubelet sourcecompon`
- `query_loki_logs` `{"datasourceUid": "loki", "limit": 30, "logql": "{namespace=\"checkout-demo\"} |~ \"payments-db|database|postgres|mysql\""}`
  - returned: `{"data":[{"timestamp":"\"1797334640076809806\"","line":"level=fatal msg=\"giving up: database unreachable, exiting\"\n","labels":{"app":"payments-api","cluster":"lab-kind","container":"payments-api","instance":"checkout-demo/payments-api-58`

## Answer

I'll help you investigate the payments-api restart issue. Let me start by discovering the available datasources and then examine logs and metrics.






Let me try a broader search to find dashboards related to payments or checkout:


Let me search for dashboards with "api" in the name:


Let me check what dashboards are available in general:


Great! I found a Kubernetes Pod Crash Evidence dashboard. Let me examine it and then look for payments-api logs and metrics.


Now let me search for payments-api logs in Loki. First, let me check what labels are available:


Let me search for payments-api related pods by checking the app label values:


Perfect! I found the payments-api. Now let me get the logs for payments-api pods:


Now let me check the Prometheus metrics to see if there are any restart-related metrics:


Let me query the restarts metric for the payments-api pod:


Now let me check if the database service exists by looking at Kubernetes events:


Let me check Kubernetes events in the checkout-demo namespace to see if there are any events about the database service:


Let me look for Kubernetes events in the namespace to see what's happening:


Now let me check if there are any other services or deployments in the checkout-demo namespace to understand the full picture:


Based on my investigation, here's the root cause of the payments-api restart issue:

## Evidence

**Log lines showing the problem:**
```
level=fatal msg="giving up: database unreachable, exiting"

level=error msg="database connection failed" err="dial tcp: lookup payments-db.checkout-demo.svc: no such host" attempt=2

level=info msg="loading config" db_host=payments-db.checkout-demo.svc db_port=5432
```

**Restart metrics showing the frequency:**
- `kube_pod_container_status_restarts_total` shows 9 restarts in the last 2 hours
- The restarts are happening every ~60-90 seconds, indicating a CrashLoopBackOff

**Kubernetes events showing the restart pattern:**
```
Back-off restarting failed container payments-api in pod payments-api-587b9d5d4c-tkmkd_checkout-demo
```

## Root Cause

The payments-api is restarting because it cannot connect to the database service `payments-db.checkout-demo.svc`. The error message `"dial tcp: lookup payments-db.checkout-demo.svc: no such host"` indicates that the Kubernetes service `payments-db` does not exist in the `checkout-demo` namespace.

## Inference

The payments-api application is configured to connect to a PostgreSQL database at `payments-db.checkout-demo.svc:5432`, but the database service is either:
1. Not deployed in the checkout-demo namespace
2. Not named correctly 
3. Not running/healthy

## What a human should check or change:

1. **Check if the database service exists:**
   ```bash
   kubectl get services -n checkout-demo
   kubectl get deployments -n checkout-demo | grep -i payment
   ```

2. **Verify the service name and port:**
   - The app expects `payments-db.checkout-demo.svc:5432`
   - Ensure the service name matches exactly

3. **Check if the database deployment is healthy:**
   ```bash
   kubectl get pods -n checkout-demo | grep -i payment
   kubectl describe pod <database-pod> -n checkout-demo
   ```

4. **Check the payments-api configuration:**
   - Verify the database connection string in the deployment/configmap
   - Consider using environment variables instead of hardcoded service names

5. **Alternative fix:**
   - Deploy the missing database service
   - Or modify the payments-api to use a different database service name/location

The immediate fix is to ensure the `payments-db` service exists and is accessible in the `checkout-demo` namespace, or update the payments-api configuration to point to the correct database service.
