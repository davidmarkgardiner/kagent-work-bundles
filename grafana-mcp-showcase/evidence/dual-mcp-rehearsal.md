# Dual-MCP reference rehearsal

**15 December 2026.** A local Codex agent followed the fleet-triage prompt and queried the actual Grafana MCP 2.7.0 and Kubernetes MCP 0.0.66 binaries against loopback fixture APIs. Two separate Codex sessions reviewed one source each. No Kubernetes cluster, live Grafana datasource, kagent controller, or alert receiver participated.

Input was a synthetic 5xx alert for checkout at 10:00 UTC. The caller supplied two approved contexts.

| Run | Observed evidence | Decision |
|---|---|---|
| Grafana only | One sampled `checkout-web` error trace around the alert, 480 ms. The TraceQL result lacked cluster, namespace, HTTP status and child spans. | Checkout scope, customer impact and cause remain unknown. Retrieve spans and compare peer request counts and error rates. |
| Kubernetes only | Both contexts had unready `checkout-api` pods with three restarts and `OOMKilled`. The east previous log mentioned a cache allocation exceeding its limit. The warning Event carried a placeholder timestamp. | Shared pod symptom. The different workload names and missing timestamps prevent attribution to the checkout alert. |
| Both sources | The agent read the trace, pod status, previous log and Event. It observed different pod UIDs in the two contexts and flagged the missing time, dependency and cluster join. | **Inconclusive checkout blast radius.** Investigate the observed memory pressure with the workload owner. Check per-cluster 5xx ratios with traffic and freshness, pod readiness and restart deltas, and a trace with cluster and dependency spans. |

The dual-source run completed one TraceQL search and five Kubernetes reads. The evidence supported a more specific next investigation while ruling out a confident claim that the pod OOMs caused a fleet-wide checkout incident. The synthetic data did not support a customer-impact estimate, a causally established remediation, or a complete workplace pass.

[Grafana MCP search receipt](grafana-mcp-tempo-search-fixture.json) · [Kubernetes MCP read receipt](kubernetes-mcp-fleet-fixture.json)
