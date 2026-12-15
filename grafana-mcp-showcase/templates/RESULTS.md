# Workplace Grafana MCP and fleet-triage results

- Run date and UTC window
- kagent, model and MCP server versions and image digests
- Approved and observed cluster aliases
- Grafana datasource coverage and freshness
- Evidence store reference

| Check | Passed, failed, or blocked | Receipt and finding |
| --- | --- | --- |
| Grafana MCP discovery and read queries | | |
| Tempo search and trace evidence | | |
| Kubernetes MCP scoped reads and Events | | |
| Grafana-only and Kubernetes-only controls | | |
| Dual-MCP A2A task and both tool sources | | |
| Cluster-local acceptance case | | |
| Multi-cluster acceptance case | | |
| Incomplete-evidence acceptance case | | |
| MkDocs strict build | | |

For each case, record the observed scope, incident and baseline windows, exact queries and key values, Kubernetes contexts, and the source or quality gaps. Explain what both MCPs contributed compared with either source alone. Include the owner, proposed action and recovery check. For a failure, record the exact error and first failing step. Keep unredacted receipts in the approved workplace evidence store.
