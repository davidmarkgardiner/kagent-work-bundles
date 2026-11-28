# Grafana dashboards

[`grafana/agent-gateway.json`](grafana/agent-gateway.json) is a Grafana OSS dashboard for agents and the gateway: 401 and
403 denials in the selected window, then requests, 401 and 403 denials and latency (p50, p95, p99) per route (one route
per agent and one per agent tool server), denials per route, MCP requests per route and method, a table of 401 and 403
per route in the window and the p95 latency in the window. [`grafana/mesh-agents.json`](grafana/mesh-agents.json) shows
the mesh (Istio requests, mTLS, istiod), the gateway spans and kro. Rule [MAP-007](../rules/map.md#map-007-the-gateway-dashboard-uses-upstream-metric-names-and-a-datasource-variable)
covers them and `tests/test_dashboard.py` checks the first. Specialists: kagent, Substrate and agentgateway; Documentation
and visual design.

Status: **lab-proven, work-unverified**. On 2026-11-27 both dashboards were provisioned into the lab Grafana by
[scripts/observability/up.sh](../scripts/observability/up.sh) and showed real 401 and 403 counts per route, latency and
traces from the two lab gateways ([evidence/observability.md](../evidence/observability.md),
[docs/OBSERVABILITY.md](../docs/OBSERVABILITY.md)). Never shown data from the work cluster.

## Import

In Grafana, Dashboards, New, Import, upload the JSON, then pick the Prometheus datasource that scrapes agentgateway in
the `Prometheus` variable. Or provision it from a file
([provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/), checked 2026-11-27). The file holds no
datasource identifier, host name or environment value. Its variables are `datasource`, `gateway` and `route`.

## Metrics and labels

| Panel | Metric (agentgateway v1.7.0) | Labels used |
| --- | --- | --- |
| 401 and 403 denials in window | `agentgateway_requests_total` | `gateway`, `status` |
| Requests, 401 and 403 per route | `agentgateway_requests_total` | `gateway`, `route`, `status` |
| Latency per route, p95 in window | `agentgateway_request_duration_seconds` (histogram, `_bucket` series) | `gateway`, `route`, `le` |
| 401 and 403 per route (rate, and in window) | `agentgateway_requests_total` | `gateway`, `route`, `status` |
| MCP requests per route and method | `agentgateway_mcp_requests_total` | `gateway`, `route`, `method` |

Sources, checked 2026-11-27, tag `v1.7.0`, commit `26f5aebe99a3`: the metric names are in
[`schema/metrics.md`](https://github.com/agentgateway/agentgateway/blob/v1.7.0/schema/metrics.md), and the labels
`status`, `gateway`, `route` (`HTTPLabels` with the flattened `RouteIdentifier`) and `server` (`MCPCall`) are in
[`crates/agentgateway/src/telemetry/metrics.rs`](https://github.com/agentgateway/agentgateway/blob/v1.7.0/crates/agentgateway/src/telemetry/metrics.rs).
Quantiles use [`histogram_quantile`](https://prometheus.io/docs/prometheus/latest/querying/functions/#histogram_quantile)
(Prometheus v3.16.0 documentation). `schemaVersion` 42 is `LATEST_VERSION` in
[Grafana v13.3.2](https://github.com/grafana/grafana/blob/v13.3.2/apps/dashboard/pkg/migration/schemaversion/migrations.go)
(commit `b8e90ef2a99c`), the latest stable Grafana release on 2026-11-27.

## Why per route and not per agent (fixed 2026-11-27)

The first version grouped by an `agent` label. No gateway on the lab cluster had one, so those panels showed no data; they
now group by `route`, a label the real gateways expose (checked against the scraped label names in
`tests/fixtures/observability/agentgateway-v1.7.0-labels.json`). Values are namespaced: `gateway` is
`<namespace>/<gateway>` and `route` is `<namespace>/<route>`.

## An optional `agent` label

agentgateway has no built-in label that names the calling agent, so the per-agent panels need one. An AgentgatewayPolicy
can add request attributes to the metrics with CEL
([upstream example](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/pkg/agentgateway/plugins/testdata/frontendpolicy/metrics.yaml),
tag `v1.7.0`, checked 2026-11-27). Which JWT claim names the agent is an assumption to confirm on the platform; `sub` is
used here. **work-unverified.**

```yaml
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: uk8s-agent-metrics
  namespace: <GATEWAY_NAMESPACE>
spec:
  targetRefs:
    - group: gateway.networking.k8s.io
      kind: Gateway
      name: <GATEWAY_NAME>
  frontend:
    metrics:
      attributes:
        add:
          - name: agent
            expression: jwt.sub
```

A request whose JWT is missing or invalid has no verified claim, so a 401 cannot be put against an agent by this label.
That is why the window totals and the per-route panel count denials without it.

## What was checked

- `tests/test_dashboard.py`: the schema version, the datasource variable in every query, only the metric names and
  labels above, and the per-agent request, 401, 403 and latency queries.
- On 2026-11-27 the file was provisioned into a throwaway local Grafana 13.2.4 (the one installed on the build host, not
  the pinned 13.3.2) with a Prometheus datasource that pointed nowhere. Grafana accepted it, kept `schemaVersion` 42 and
  rendered all panels with "No data". That proves the file loads, not that any query returns data.

- On 2026-11-27 every panel's query ran through the lab Grafana's query API against the lab Prometheus with real
  traffic (evidence/observability.md). Not checked: the panel layout in a browser screenshot, the optional `agent`
  attribute policy, the work cluster.
