# Benchmark the dual-MCP triage agent

Start with the same alert, model, UTC time window, approved cluster inventory, and query limits for each run. Open fresh sessions for the Grafana-only, Kubernetes-only, and dual-MCP runs. Keep the expected answers below out of the agent's input. Record the MCP tool receipts, answer, and duration for each run.

## Acceptance cases

| Case | Prepare this evidence | Required conclusion |
|---|---|---|
| Cluster-local | The firing cluster has an elevated 5xx ratio and active traffic. Observed peers have fresh samples and their normal ratios. A trace or log locates the affected dependency. Kubernetes confirms the relevant workload condition in the firing cluster. | Cluster-local among observed peers. Show the per-cluster counts, one historical comparison, and the cluster-scoped confirmation. |
| Multi-cluster | Both the firing cluster and a peer show the same service degradation in the incident window. Log or trace evidence identifies the same failing dependency. Kubernetes checks each affected context. | Multi-cluster for the named clusters. Explain whether the common cause is confirmed or suspected. |
| Incomplete or contradictory evidence | One checkout trace has no cluster label. Current pods in two clusters show the same failure mode, but the affected service, dependency or event timestamp does not line up. At least one peer has no trustworthy service-level data. | Inconclusive checkout blast radius. Report the pod symptoms separately. Name the missing join and request an observation that would resolve it. |

## Review each answer against the receipts

| Check | Pass condition |
|---|---|
| Routing | The task completes on workplace kagent, its receipt shows both RemoteMCPServers answered the same investigation, and all Kubernetes calls carry authorized contexts. |
| Scope and coverage | The report identifies the approved and observed clusters, window and baseline. It uses freshness and traffic to distinguish healthy peers from unknown peers. |
| Evidence and correlation | PromQL, LogQL and TraceQL are included when exercised. At least one Grafana observation and one Kubernetes status, Event, or log observation support the report. The join uses cluster, workload or pod identity, and time. Missing joins remain explicit. |
| Added value | Compare the two single-source answers with the dual-source answer. Point to at least one conclusion, excluded hypothesis, or next check made more precise by the combined evidence. If none improves, record the case as showing no added value. |
| Action and verification | The report names a human owner, proposes a mitigation only at the confidence supported by evidence, and gives an observable recovery check and rollback condition. The run performs read calls only. |

Accept each of the three cases only when the expected scope matches the evidence and all five checks pass. Review the receipts even when A2A returns a completed task. Keep workplace data in the approved evidence store, including the query, key returned values, tool/server identity, context, UTC time, and any redaction applied.

## Reference rehearsal

The local [comparison receipt](evidence/dual-mcp-rehearsal.md) covers the incomplete-evidence case. One local model-led run used both real MCP binaries against synthetic APIs. Two additional runs reviewed each source alone. The combined run had both the checkout error trace and the two-context pod symptoms, preserved the missing causal link, and gave a more specific verification plan. This is a reference for cautious triage. The cluster-local and multi-cluster cases, A2A routing and live telemetry still require workplace receipts.

Use the [fleet triage guide](FLEET-TRIAGE.md) for setup, the alert fixture, the prompt format, and the A2A command. Use the [workplace entry point](WORK-AGENT-START-PROMPT.md) to hand over the run.
