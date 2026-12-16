# Grafana MCP in kagent: showcase, prompts and evidence

Copy this entire folder into your workspace and open [WORK-AGENT-START-PROMPT.md](WORK-AGENT-START-PROMPT.md). It includes the prompts, manifests, scripts, reference evidence and a standalone MkDocs project. Run the work checks against your approved MCP endpoints and keep new receipts in `evidence-work/`.

**Answer first:** yes, Grafana MCP has been tested with kagent, twice.

| When | Where | What was proven | Gap |
|---|---|---|---|
| 8 Jun 2026 | old home-lab cluster (now retired) | Direct MCP path: `initialize`, `tools/list`, `list_datasources` (Alertmanager, Loki, Mimir, Prometheus), `query_prometheus count(up)` = 48. `RemoteMCPServer` and `grafana-evidence-agent` Accepted/Ready. See the [June lab notes](https://github.com/davidmarkgardiner/kagent-public/blob/main/docs/observability/grafana-mcp-home-lab.md). | The agent never answered: the model backend was broken. |
| **15 Dec 2026** | home-lab kind cluster, kagent 1.0.0-alpha17 + Substrate | **This bundle.** Direct MCP 26/26, token write-denial 3/3, agent completed all 9 showcase prompts end to end (prompt 07 after adding UIDs and a call cap). | Prompt 07 timed out until tightened; some completed answers are partial (see the sheet). The 0.9 manifests passed lab server-side validation. Workplace runtime proof is pending. |

Start with [`PROMPT-SHEET.md`](PROMPT-SHEET.md) (what to ask and what you get back) or the
[per-prompt receipts and results](evidence/agent/SUMMARY.md). To hand this to the work agent, give it
[`WORK-AGENT-START-PROMPT.md`](WORK-AGENT-START-PROMPT.md).

## Fleet incident triage

The [fleet triage guide](FLEET-TRIAGE.md) adds a read-only Agent that combines Grafana fleet and historical evidence with current Kubernetes state, Events, and logs. It includes Tempo checks for Grafana MCP 2.7.0 and three alert scenarios. The results above describe the original Grafana-only lab.

Use the [dual-MCP benchmark](BENCHMARK.md) for workplace acceptance and the [MkDocs page](mkdocs/docs/index.md) for the editable handbook overview.

## What Grafana MCP gives a kagent agent

One read path over everything Grafana already connects to, with no direct access to
Prometheus, Loki or the cluster:

- **Find things**: datasources and their health, dashboards by keyword, folders.
- **Read dashboards cheaply**: a compact summary, or the exact query behind each panel with
  the variables filled in (so the agent re-uses the queries the team already trusts).
- **Metrics**: discover metric and label names, then run instant or range PromQL.
- **Logs**: label discovery, LogQL log and metric queries, detected log patterns, and stream
  stats to check the cost of a big query first.
- **Alerting (read)**: alert rules with live state, one rule's query and threshold, contact
  points and notification policies.
- **Hand-off**: deeplinks to a dashboard with variables set, or to Explore with the exact query.

## How it is wired

```text
kagent Agent (grafana-showcase-agent)
  -> RemoteMCPServer kagent-grafana-mcp           (kagent CRD, streamable HTTP)
  -> Service kagent-grafana-mcp:8000/mcp          (mcp-grafana, --disable-write)
  -> Grafana API with a Viewer service-account token
  -> Prometheus / Loki / alert rules / dashboards
```

Read-only is enforced twice, and both were tested:

1. `--disable-write`: the server never registers create/update tools. Calling
   `update_dashboard` returns `tool 'update_dashboard' not found` (`evidence/mcp/25-*`).
2. The Grafana token has the **Viewer** role. With that token, creating a dashboard, a folder
   or an alert silence returns **403** (`evidence/token-readonly-proof.txt`).

The agent's tool list is a further allowlist: it names 17 read tools, not all 26.

## Gotchas found in the 15 Dec run (read before deploying at work)

1. **Host allowlist (403 Forbidden).** Current `mcp-grafana` rejects any `Host` header that is
   not loopback unless it is in `--allowed-hosts`. kagent calls the Service by DNS name, so
   those names must be listed. Symptom: `RemoteMCPServer` discovery fails, or the agent run
   fails with `failed to init MCP session ... Forbidden`. Older images did not have this check.
2. **A proxy can drop the port from Host.** On the lab, the Substrate egress proxy (an
   agentgateway) normalised `kagent-grafana-mcp.kagent.svc.cluster.local:8000` to the same name
   without `:8000`, so the agent got 403 while discovery (no proxy) worked. List every name both
   with and without the port. Any agentgateway or ingress in front of the MCP server can do
   the same.
3. **Through a port-forward**, the Host is `127.0.0.1:<port>`. `scripts/mcp_capture.py` sends
   the in-cluster Service name as Host instead, so the allowlist stays tight.
4. **`query_loki_patterns` needs Loki's pattern ingester** (`pattern_ingester.enabled: true`),
   otherwise it returns 404. `query_loki_stats` reads the index, so it shows zeros for recent
   logs that are still in the ingester; not an error.
5. **Model quota is the usual failure, not MCP.** On the lab, GLM-4.6 returned 429; switching
   the agent to `glm-4.5-flash` fixed it. kagent reports this inside an HTTP 200 with task
   state `failed`, so always read the state.
6. **Discovery is a better first test than a chat.** `RemoteMCPServer` `Accepted=True` with
   `discoveredTools` filled proves kagent can reach the server, before any model tokens are
   spent.

## Files

| Path | What |
|---|---|
| `PROMPT-SHEET.md` | The prompts, what each one shows, and the real lab answers |
| `WORK-AGENT-START-PROMPT.md` | Paste into the work agent to reproduce at work |
| `lab/00-observability-stack.yaml` | Lab only: Prometheus, kube-state-metrics, Loki, Alloy, Grafana with a dashboard and two alert rules |
| `lab/10-incident-scenario.yaml` | Lab only: `checkout-demo` with a crash loop, an OOM kill and a user-facing symptom |
| `lab/20-grafana-mcp.yaml` | Grafana MCP server: read-only flags, host allowlist, hardened pod |
| `lab/25-remotemcpserver.v1alpha2.yaml` / `.v1alpha3.yaml` | kagent `RemoteMCPServer` for 0.x (work) / 1.x (lab) |
| `lab/30-agent.v1alpha2.yaml` / `.v1alpha3.yaml` | The showcase agent for 0.x (work) / 1.x (lab) |
| `lab/dashboards/` | `k8s-pod-crash-evidence.json` (same as `observability/grafana/dashboards/`) |
| `scripts/lab-up.sh` | Build the lab on a cluster that already runs kagent |
| `scripts/mcp_capture.py` + `scripts/mcp-calls.json` | Call every tool directly (no model) and save the responses |
| `scripts/prove-token-readonly.sh` | Prove the Viewer token cannot write |
| `scripts/ask_agent.py` + `scripts/run-showcase.sh` | Ask the agent each prompt over A2A and save receipts |
| `prompts/showcase-prompts.json` | The prompts the runner uses |
| `evidence/` | Everything captured on 15 Dec 2026 |

## Rebuild the lab

Use a disposable cluster and Grafana instance. The capture includes a dashboard write attempt, and the token probe attempts three writes.

```bash
scripts/lab-up.sh --context {{KUBE_CONTEXT}} --api v1alpha2   # kagent 0.x; v1alpha3 for 1.x
# wait ~5 minutes for restarts and OOM kills to pile up
kubectl -n kagent port-forward svc/kagent-grafana-mcp 18000:8000 &
python3 scripts/mcp_capture.py --url http://127.0.0.1:18000/mcp --calls scripts/mcp-calls.json --out evidence/mcp
scripts/prove-token-readonly.sh --context {{KUBE_CONTEXT}}
kubectl -n kagent port-forward svc/kagent-controller 8083:8083 &
scripts/run-showcase.sh --protocol 0x --base http://127.0.0.1:8083/api/a2a/kagent
```

Set `modelConfig` in `lab/30-agent.*.yaml` to a ModelConfig that exists on your cluster first.
Remove the lab with `kubectl delete ns checkout-demo grafana-mcp-lab` and
`kubectl delete -f lab/30-agent.<api>.yaml -f lab/25-remotemcpserver.<api>.yaml -f lab/20-grafana-mcp.yaml`
plus `kubectl -n kagent delete secret kagent-grafana-mcp-token`, and the three
`grafana-mcp-lab-*` ClusterRoles and ClusterRoleBindings.

Lab-only caveat: the lab Grafana and Prometheus keep no persistent volume. After a node or
VM restart, rerun `scripts/lab-up.sh` (Grafana lost the service account, so MCP calls return
401) and delete the Prometheus pod (on 15 Dec it stopped ingesting after the restart).
