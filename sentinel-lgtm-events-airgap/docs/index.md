# Sentinel and LGTM event delivery

**For the MCP Events integration, start with [MCP Events for Sentinel](mcp-events.md).** It shows the image to build, what the Job runs, and how it reaches the existing agent.

One event starts the existing Sentinel agent. The agent uses its read-only MCP tools to investigate. The receiving gateway and the evidence MCP are separate integration points.

[Open the interactive walkthrough](visual.html) · [Air-gap import inventory](airgap.md) · [Deployment walkthrough](setup.md) · [Acceptance checks](verify.md)

| Path | What to deploy | What to reuse |
| --- | --- | --- |
| **Grafana first** | One dedicated ClusterIP agentgateway instance, two routes and their credentials, an optional Istio VirtualService, one paused alert and contact point | Existing agentgateway controller and approved proxy image, kagent and the Sentinel agent, Grafana, its Prometheus datasource, and the separate Kubernetes evidence MCP |
| **MCP Events pilot** | One optional custom image and a one-shot Job with a detector report | The same gateway and Sentinel agent. The Job contains an Events publisher and subscriber over stdio and calls A2A only after it receives the matching finding |
| **Continuous subscriptions** | A supported application-side Events source, a persistent subscriber and a durable delivery record | Procurement and ownership depend on the selected source, delivery mode and replay contract |

```text
Grafana alert ────────── HTTPS /lgtm ───┐
                                       ├─ Istio (if used) → agentgateway → Sentinel (A2A)
Detector → MCP publisher → subscriber ─┘                                     │
                                                                              └─ Read-only Kubernetes MCP
```

Both [Proxmox paths](evidence.md) produced completed A2A tasks and tool receipts. The workplace workflow in this guide starts with an inventory and requires target-specific proof.
