# Work agent start prompt: Grafana MCP showcase

Ask the work agent to read this file from the bundle root, then follow the instructions below.

---

Reproduce the Grafana MCP showcase in the approved workplace environment. Work from this folder. The `evidence/` directory holds the original lab and fixture receipts.

1. Use [FLEET-TRIAGE.md](FLEET-TRIAGE.md) to inventory both MCP routes, match the kagent API and run the single-source and dual-source investigations.
2. Apply the three acceptance cases in [BENCHMARK.md](BENCHMARK.md). Capture the A2A state, tool receipts from both servers, queries and answers. Use the [results template](templates/RESULTS.md) for `evidence-work/RESULTS.md`.
3. Use the Grafana-only baseline below to demonstrate the individual tools when it adds coverage. Use [PROMPT-SHEET.md](PROMPT-SHEET.md) for prompts and the original results.
4. Update the [editable MkDocs page](mkdocs/docs/index.md) with verified results, unresolved checks, and a reference to the approved workplace evidence record. From `mkdocs/`, install `requirements.txt` in an isolated environment and run `python -m mkdocs build --strict`. Use the editable source when integrating the page into a workplace handbook.

## Safety and evidence


- Read-only. Never create, update or delete Grafana dashboards, folders, alert
  rules, silences, contact points or annotations. Never change Kubernetes
  workloads, RBAC, Secrets or CRDs outside the objects listed in step 2 of the Grafana-only baseline.
- Never print, log, commit or paste a Grafana token, kubeconfig, internal URL,
  hostname, IP or tenant ID into any file that leaves the work environment. Use
  `{{PLACEHOLDER}}` names in anything you write up.
- kagent returns run failures inside HTTP 200. Judge success by the A2A task
  state in the body (`completed`), never by the HTTP status code.
- Stop at the first failure, read the receipt, and report it. Do not loop a
  failing agent call.

## Grafana-only baseline

1. Inventory (read-only). Report: kagent version and API group
   (`kubectl get crd agents.kagent.dev -o jsonpath='{.spec.versions[*].name}'`),
   whether a Grafana MCP server already runs (`kubectl -n kagent get
   remotemcpserver,deploy,svc | grep -i grafana`), the Grafana version, and the
   datasource UIDs for Prometheus/Mimir and Loki. If a Grafana MCP server
   exists, use it and skip to step 3. Identify an approved agent that already
   uses that server. If none exists, record the agent step as blocked pending
   approval for an Agent CR.
2. If none exists and the change is approved: create a Grafana service account
   with the **Viewer** role, store its token in Secret
   `kagent/kagent-grafana-mcp-token` (key `GRAFANA_SERVICE_ACCOUNT_TOKEN`),
   then apply `lab/20-grafana-mcp.yaml` (set `GRAFANA_URL`, pin the mirrored
   image digest), `lab/25-remotemcpserver.v1alpha2.yaml` and
   `lab/30-agent.v1alpha2.yaml` (set `modelConfig` to our approved
   ModelConfig). Keep `--disable-write` and both forms of every host in
   `--allowed-hosts` (with and without `:8000`).
3. Confirm discovery: the RemoteMCPServer is `Accepted=True` and its
   `status.discoveredTools` lists the read-only tools. Compare with
   [the lab tool list](evidence/mcp-tools.txt). Confirm `--disable-write` and
   the Viewer role with the server and Grafana owners before invoking the agent.
4. Direct MCP proof (no model): port-forward the MCP Service and run
   `python3 scripts/mcp_capture.py --url http://127.0.0.1:18000/mcp --calls
   evidence-work/mcp-calls.json --out evidence-work/mcp`. Copy only the
   relevant read calls from `scripts/mcp-calls.json` into that file. Fill in
   the datasource UIDs, namespace, and dashboard UIDs. Set `--host-header`
   to the MCP Service host and port when you use a different Service name.
5. Record the Viewer role and MCP tool inventory as configuration evidence.
   Run `scripts/prove-token-readonly.sh`, the negative MCP calls, and prompt
   09 only in an approved disposable lab. The script creates a Pod and a
   ConfigMap and sends real write requests to Grafana.
6. Agent proof: port-forward `svc/kagent-controller 8083:8083` and run the
   read prompts 01–08 in `PROMPT-SHEET.md` with placeholders filled. Use
   `scripts/ask_agent.py --protocol 0x --base
   http://127.0.0.1:8083/api/a2a/kagent --agent {{APPROVED_AGENT}}
   --text "{{PROMPT_TEXT}}" --out evidence-work/agent/{{PROMPT_ID}}`.
7. Write `evidence-work/RESULTS.md`. Record the versions and the result of each
   check in steps 3–6. Mark unavailable checks as blocked. For each prompt,
   record its task state, tools called, and a two-line answer summary. Include
   any differences from the lab and open questions. Redact before anything
   leaves the work environment.

Report back: what passed, what failed with the exact error, and which prompts
gave answers an SRE would trust.
