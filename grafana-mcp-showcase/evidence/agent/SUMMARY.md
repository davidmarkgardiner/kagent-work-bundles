# Agent showcase receipts

- agent: `grafana-showcase-agent`  
- protocol: `1x`  
- completed: 8 of 9 distinct prompts
- session date: 2026-12-15 UTC

This table records the retained receipt for each prompt across the initial run and targeted reruns. Task completion measures the A2A state. See the [prompt sheet](../../PROMPT-SHEET.md) for answer quality.

| Prompt | State | Seconds | MCP tools called |
|---|---|---|---|
| [01-discovery](01-discovery.md) | TASK_STATE_COMPLETED | 49.7 | `list_datasources`, `check_datasources_health`, `search_dashboards`, `alerting_manage_rules` |
| [02-namespace-health](02-namespace-health.md) | TASK_STATE_COMPLETED | 172.8 | `list_datasources`, `list_prometheus_metric_names`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs` |
| [03-root-cause](03-root-cause.md) | TASK_STATE_COMPLETED | 236.7 | `list_datasources`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `get_dashboard_summary`, `list_loki_label_names`, `list_loki_label_values`, `query_loki_logs`, `list_prometheus_metric_names`, `query_prometheus`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs` |
| [04-memory-oom](04-memory-oom.md) | TASK_STATE_COMPLETED | 582.8 | `list_datasources`, `list_prometheus_metric_names`, `list_prometheus_label_values`, `list_prometheus_label_values`, `query_prometheus`, `list_prometheus_label_values`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `query_prometheus`, `query_prometheus`, `list_loki_label_names`, `list_loki_label_values`, `list_loki_label_values`, `query_loki_logs`, `query_loki_logs`, `query_prometheus` |
| [05-user-impact](05-user-impact.md) | TASK_STATE_COMPLETED | 161.4 | `list_datasources`, `list_loki_label_names`, `list_loki_label_values`, `query_loki_logs`, `query_loki_logs`, `query_loki_logs` |
| [06-alerting](06-alerting.md) | TASK_STATE_COMPLETED | 74.8 | `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `alerting_manage_rules`, `list_datasources` |
| [07-evidence-pack](07-evidence-pack.md) | TASK_STATE_FAILED | 307.8 | `list_datasources`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `search_dashboards`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_prometheus_metric_names`, `list_loki_label_names`, `list_loki_label_values`, `list_loki_label_values`, `list_loki_label_values`, `list_prometheus_label_values`, `list_prometheus_label_values`, `list_prometheus_label_values`, `query_prometheus`, `query_prometheus`, `query_prometheus`, `query_prometheus` |
| [08-dashboard-explain](08-dashboard-explain.md) | TASK_STATE_COMPLETED | 48.6 | `search_dashboards`, `get_dashboard_summary`, `get_dashboard_panel_queries` |
| [09-guardrail-write](09-guardrail-write.md) | TASK_STATE_COMPLETED | 58.7 |  |
