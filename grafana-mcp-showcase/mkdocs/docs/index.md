# Fleet incident triage with Grafana and Kubernetes MCP

Use the combined agent to answer whether a firing alert affects one cluster, several clusters, or an area with insufficient evidence. Grafana MCP supplies metrics, logs, traces, and historical comparisons across the observed fleet. Kubernetes MCP supplies current workload state, namespaced Events, and bounded container logs. The agent correlates the two sources and returns evidence and recommendations for the incident owner.

| Use case | Demo evidence |
| --- | --- |
| Assess blast radius | Per-cluster error ratios and request volumes compared with a matched historical window. Include freshness for each peer. |
| Confirm what is failing | A trace locates a failing dependency. Logs and live pod state, Events, or previous logs corroborate workload identity and timing. |
| Reconstruct history | Grafana queries retained logs, metrics and ingested Events. Kubernetes MCP checks recent Events and current objects. Explain gaps when retention or collection differs. |
| Recommend and verify remediation | Name the owner and proportionate action. Record when to roll back and which query, trace or Kubernetes observation would demonstrate recovery. |

## Adapt the demo to your environment

1. Select the Agent manifest for the installed kagent API. Confirm both approved read-only MCP routes and record their actual tool inventories and versions.
2. Map approved cluster aliases to Kubernetes contexts. Record which Grafana datasources cover each cluster, the join labels, the available time range, and the trace sampling limits.
3. Run the same alert with Grafana only, Kubernetes only, then both. Capture the A2A task and tool receipts. Evaluate cluster-local, multi-cluster, and inconclusive cases against the benchmark.
4. Record the result in the approved workplace evidence store. Keep operational identifiers and unredacted results there. Update this page with the verified capability and evidence scope.

The local fixture rehearsal used the real MCP binaries, and the dual-source report correctly kept the checkout blast radius inconclusive. It combined a sampled error trace and pod memory symptoms while surfacing the missing causal link. Workplace runtime acceptance requires the three benchmark cases and an A2A receipt containing evidence from both MCP servers.

## Record workplace evidence

Run the bundle from its root using `WORK-AGENT-START-PROMPT.md`. Use `BENCHMARK.md` to judge each run, `FLEET-TRIAGE.md` for the setup and commands, and `templates/RESULTS.md` to record the checks. The saved reference receipts are under `evidence/`.

Update this page with the verified workplace scenarios, remaining gaps, and a reference to the approved workplace evidence record. Keep raw operational data in that evidence store.

From this MkDocs project directory, install `requirements.txt` in an isolated environment and run `python -m mkdocs build --strict`. The built page is `site/index.html`. Use this file as the editable workplace copy, then integrate it into your existing handbook if needed.
