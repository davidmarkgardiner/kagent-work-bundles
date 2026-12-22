# Proxmox evidence

Recorded on 22 December 2026 in the isolated Proxmox lab. The agent was the original `sentinel-investigator` on kagent 1.0.0-alpha17. Agentgateway was 1.7.0. Grafana was 12.3.0 and Prometheus was 3.5.0. The dedicated gateway was ClusterIP, with a narrow ingress allowance to the controller.

| Check | Observed result |
| --- | --- |
| Detector | Found one restarting deliberately broken Whisky deployment. |
| Events publisher | Official TypeScript SDK discovery and push over stdio. One matching event reached the subscriber. The duplicate and another cluster's event produced no extra dispatch. |
| Sentinel | Original agent returned `TASK_STATE_COMPLETED`. Its task recorded six read-only Kubernetes MCP calls and an evaluator handoff. The report named `WHISKY_DB_URL`. |
| LGTM | Prometheus returned zero available replicas. The real Grafana alert fired. The asynchronous gateway transform returned HTTP 200 and `TASK_STATE_SUBMITTED`; a separate `GetTask` read-back returned `TASK_STATE_COMPLETED` with six Kubernetes MCP calls and the same fault. |
| Startup and recovery | The lab controller and worker needed to recover after boot. The worker rollout restored intake. The first blocking Grafana request timed out. An asynchronous A2A request fixed the webhook acknowledgement. |
| Containment | The lab gateway rejected a missing credential. The Grafana rule was paused and the fault workload scaled to zero afterwards. |

The lab tested the gateway Service directly with a temporary bearer check and did not traverse Istio. The work templates use route-scoped Secret-backed authentication, a private registry and an optional Istio VirtualService. The workplace must prove those settings, secret handling, TLS, model connectivity and the named real agent against its own target. The optional Job uses the same events flow but adds image packaging and a deployment manifest.

The [lab manifest](files/lab/gateway.yaml), [lab rule](files/lab/grafana-rule.json), [lab network policy](files/lab/controller-access.yaml) and [lab fixture](files/lab/whisky.yaml) are preserved for reference. Use the workplace templates for the deployment walkthrough. Runtime logs and raw A2A receipts stay in the originating environment.
