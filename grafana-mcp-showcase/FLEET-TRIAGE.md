# Triage an alert across the fleet

**Start with Grafana to establish scope.** Compare the alert signal and its historical baseline across the approved clusters using the same UTC window. Use Kubernetes MCP to inspect the current pods, recent Events, and previous container logs in the firing cluster and, when needed, an affected peer. One kagent Agent uses both MCP servers and returns a single incident report for the operator.

```mermaid
flowchart LR
    A[Grafana alert or operator report] --> B[Platform workflow or manual A2A]
    B --> C[Fleet incident triage agent]
    C --> D[Grafana MCP<br/>Fleet metrics, logs, traces and history]
    C --> E[Kubernetes MCP<br/>Current pod state, Events and container logs]
    D --> F[Scope, impact, evidence and mitigation proposal]
    E --> F
    classDef primary fill:#141414,color:#FFFFFF,stroke:#141414
    classDef support fill:#F6F6F6,color:#141414,stroke:#DEDEDE
    class C primary
    class A,B,D,E,F support
    linkStyle default stroke:#E60000,stroke-width:2px
```

## Select and verify the target

| Component | Contract |
|---|---|
| Grafana MCP | Reuse the approved Grafana route and a datasource-scoped Viewer identity. For the 2.7.0 demo, use the [official release](https://github.com/grafana/mcp-grafana/releases/tag/v2.7.0) and pin the approved mirror of `grafana/mcp-grafana:2.7.0` (upstream image index `sha256:e01df3c489fd9efcc93c768b0bcc6db7d4884e2b814bd64a7c61f97f8249d67b`). Set `--disable-write` and use `--enabled-tools search,datasource,prometheus,loki,tempo,alerting,dashboard,navigation,annotations`. Keep the [Host allowlist](README.md#gotchas-found-in-the-15-dec-run-read-before-deploying-at-work) when using HTTP. |
| Kubernetes MCP | Use the approved read-only route. Require an explicit approved context in the gateway or server and enforce RBAC at the target. Use one scoped endpoint per cluster if the route cannot enforce context. The bundled Agent templates expect a context-aware route. See the [bundled access notes](references/INTEGRATION.md#kubernetes-mcp-context-boundary). |
| Telemetry | Record which clusters each datasource covers, the cluster label or resource attribute in each signal, and the verified mapping to Kubernetes contexts. Prometheus or Mimir supplies metrics. Loki supplies collected logs and archived Events if ingested. Tempo requires instrumented workloads, ingested spans, accessible data, and a known trace. Include a traffic or scrape-freshness measure for each peer. |
| Agent | Configure `RemoteMCPServer` objects named `kagent-grafana-mcp` and `kubernetes-mcp-readonly` in `kagent`, using approved endpoints and identity. Use [kagent 0.x](lab/40-fleet-triage.v1alpha2.yaml) or [kagent 1.x](lab/40-fleet-triage.v1alpha3.yaml). Set the approved model and Harness where applicable. Deploy only through the approved test change path. |

Use the [direct Kubernetes read calls](references/INTEGRATION.md#direct-kubernetes-reads) to collect pod and Event evidence separately when diagnosing a tool or routing failure.

Inventory both servers with `tools/list` and save their versions, image digests, and tool names. Compare the Grafana inventory with the [2.7.0 read-only tool list](evidence/grafana-mcp-v2.7.0-tools.txt). Remove unavailable tools from a target copy of the Agent template and record the coverage gap. In particular, the earlier lab's `alerting_manage_rules` differs from 2.7.0's `alerting_rules_read`. The older lab used a moving image tag and reported `(devel)`. Its receipts record the original scaffold. For a new disposable setup, copy [its Grafana MCP manifest](lab/20-grafana-mcp.yaml), replace the image and enabled categories with the values above, and point `GRAFANA_URL` at the Grafana instance with the test datasources. Apply the target API version of the Grafana RemoteMCPServer. Use the fleet Agent manifest with the revised tool names.

For workplace use, keep the Grafana route read-only and the tool set explicit. Give Kubernetes MCP only `pods_list_in_namespace`, `pods_get`, `pods_log`, and `events_list` for this agent. Report the agent's recommendation to the operator. Any remediation through a workflow needs its own authorization.

## Show the signals

| Signal | What to demonstrate | Evidence to capture |
|---|---|---|
| Metrics | Group the user-facing error ratio, request volume, and latency by cluster. Compare with a matched-duration baseline. Check scrape freshness and restart or readiness trends. | Exact PromQL, UTC range, sample times, numerator and denominator where applicable, one row per observed peer. Show a histogram or quantile with the correct instrument units. |
| Logs | Find relevant streams with labels, then retrieve a short tail. Use LogQL range counts for error trends, pattern detection when enabled, and stream statistics to bound broad searches. | Exact LogQL, app and cluster, one or two redacted lines, time and trace ID if present. Show how volume changed from baseline. |
| Traces | Compare an incident trace to a known-good trace. Follow its failing or slow dependency span. Search with TraceQL when a log lacks a trace ID. | Trace IDs, exact filters, UTC windows, span names, observed durations and error attributes. State sampling limits. |
| Tempo diagnostics | Discover resource attributes and values. Run TraceQL metrics grouped by service or the verified cluster attribute, and group common exceptions if the target exposes them. | Tool names, bounded TraceQL, time window, sample or aggregation scope, and any unsupported operation. |
| Kubernetes Events | Read recent namespaced Events and correlate their involved object UID and timestamps with pod status. Query Loki for the earlier period if an Event collector retained it. | Cluster context, namespace, pod UID, reason, time, count or series details. Mention when history was unavailable or a pod was replaced. |
| Live Kubernetes | Use pod state, owner references, waiting and last termination reasons, and a bounded tail of current or previous container logs. | Context, pod and container, termination reason, and a confirming log or Event. Keep the log tail bounded. Use the previous container only when it exists. |
| Grafana context | Read alert instances, the rule query and threshold, notification routes, annotations, and dashboard panel queries. Generate links to the original evidence. | Rule UID and labels, linked dashboard, annotations as context, and the route when accessible. |

Run the [direct Tempo calls](scripts/tempo-calls.json) against the installed server before running the agent demo. Copy the file to `evidence-work/tempo-calls.json`, fill in the Tempo UID, service, time bounds, and a known-good and known-bad trace ID. Review the schema with `scripts/mcp_capture.py --schema TOOL` when the installed version differs. Then run:

```bash
python3 scripts/mcp_capture.py --url http://127.0.0.1:18000/mcp \
  --calls evidence-work/tempo-calls.json --out evidence-work/tempo
```

Use the approved Grafana MCP port-forward or route and pass its configured Host header if it differs from the original lab. A tool returning without error proves the request completed. For trace search, lookup, metrics, exceptions, and trace comparison, also check that usable data matches the test window and IDs. [Tempo tools in 2.7.0](https://github.com/grafana/mcp-grafana/blob/v2.7.0/README.md)

## Start from a firing alert

Use the [synthetic alert](prompts/fleet-triage-alert.json) to demonstrate the input shape. The alert supplies its own fingerprint, workload labels, severity, and start time. It does not grant cluster access. Map validated cluster aliases to approved Kubernetes contexts through trusted workflow configuration or an operator-provided inventory. Never take a kubecontext, query endpoint, or action from an alert annotation.

A production adapter can reuse the [Grafana alert intake pattern](references/INTEGRATION.md#alert-intake). Normalize each firing alert separately and deduplicate by fingerprint and start time. Attach the approved fleet inventory and known datasource UIDs. Submit the normalized alert to the same Agent used by the manual test. Store the report with the incident record and keep failed or partial calls visible. This bundle provides the manual A2A commands. Automated dispatch still needs wiring to the approved receiver.

For a manual run, make `evidence-work/triage-input.md` with the approved scope and cluster-to-context mapping, datasource UIDs and labels, incident window, and normalized alert. Use a real test alert whose telemetry is accessible. For a tabletop rehearsal, use the synthetic alert and the example observations below. Keep that rehearsal out of the live results. With the controller port-forward active on 8083:

```bash
python3 scripts/ask_agent.py --protocol 0x \
  --base http://127.0.0.1:8083/api/a2a/kagent \
  --agent fleet-incident-triage --text "$(cat evidence-work/triage-input.md)" \
  --out evidence-work/fleet-triage
```

On kagent 1.x use `--protocol 1x --base http://127.0.0.1:8083/agents/kagent`. Inspect task state, tool receipts, actual query results, and answer quality. Keep raw operational evidence inside the target environment and redact before sharing.

Review the [benchmark and reference comparison](BENCHMARK.md) before collecting workplace acceptance evidence.

## Rehearse three outcomes

| Scenario | Pass condition |
|---|---|
| One-cluster DNS failure | Frontend errors rise only in the firing cluster. Peers show fresh traffic and their normal error ratio. A trace shows the failed dependency and Kubernetes evidence corroborates a recent failure in the named workload. Report **cluster-local among observed peers**. |
| Shared dependency degradation | Two or more clusters show the same symptom in the same window, with matching dependency evidence in traces or logs. Current Kubernetes evidence can be healthy. Report **multi-cluster** and treat a common root cause as a hypothesis unless independently established. |
| Partial visibility | The firing cluster shows the issue, but a peer has no fresh samples or the alert label has no verified context mapping. Report **inconclusive** for wider scope. Identify each gap. Do not issue a Kubernetes call for an unmapped cluster. |

A report should name the observed clusters, affected users or requests, incident and baseline periods, and the last known good observation. Give the supporting evidence before the suspected cause. Bind each proposed mitigation to an owner and a rollback condition. Say which repeat query, trace or readiness observation would prove recovery.

**Example, synthetic.** Checkout 5xx increased in `lab-east` while peers with fresh traffic remained near baseline. A failed trace shows a DNS error on the payment dependency span. The previous container log and a restart Event match the affected pod and incident window. Ask the workload owner to verify the configured DNS name and recent rollout before choosing a fix. After an approved change, verify that the per-cluster 5xx ratio returns to baseline and that a fresh checkout trace reaches the dependency successfully. These are demonstration observations, not a captured incident.

## Evidence boundary

The earlier lab verified metrics, Loki, dashboards, and alert reads with the Grafana-only agent. This extension verified the 2.7.0 release binary's read-only MCP tool inventory and successfully called its bundled TraceQL documentation tool locally. The [Tempo search fixture receipt](evidence/grafana-mcp-tempo-search-fixture.json) records a bounded TraceQL query forwarded through the real MCP binary to a synthetic Grafana proxy. The response contained the expected fixture trace ID. Live traces, archived Kubernetes Events, multi-cluster joins, and the combined Agent have yet to be exercised on a target with both MCP routes. The [Kubernetes MCP fixture receipt](evidence/kubernetes-mcp-fleet-fixture.json) records five successful reads from the actual 0.0.66 server against a synthetic Kubernetes API. The same pod name returned different UIDs for the two explicit contexts. This validates the tool bindings and context selection in the fixture. The three cases above are acceptance scenarios.
