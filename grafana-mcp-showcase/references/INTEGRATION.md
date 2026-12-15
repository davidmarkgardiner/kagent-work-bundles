# Integration notes for the copied bundle

## Kubernetes MCP context boundary

Bind the Agent to the workplace's approved Kubernetes MCP route. The fleet profile uses `pods_list_in_namespace`, `pods_get`, `pods_log`, and `events_list`. Limit the server and gateway to those tools for this caller. Grant only the required read verbs to the MCP identity. Use the server's approved authentication and credential provider. Verify that an explicit authorized context is required by the route and that missing or unmapped aliases cannot select a default cluster. An Agent prompt does not enforce cluster authorization.

If the workplace already has an approved `RemoteMCPServer` object with a different name, use that object's name in a copy of the Agent manifest. If the approved route needs a new binding, start from the bundled Grafana `lab/25-remotemcpserver.*.yaml` matching the installed kagent API. Set the name to `kubernetes-mcp-readonly`, set the URL to the approved Kubernetes MCP endpoint, and use the receiving environment's approved authentication configuration. Keep private values out of the shareable folder.

## Direct Kubernetes reads

After confirming the route, tool schema and authorized context, copy `scripts/kubernetes-calls.json` into `evidence-work/` and replace its placeholders. Choose a pod with previous logs for the previous-container call. Use the approved port-forward or authenticated local route. The helper's `--host-header ''` uses the endpoint's normal HTTP Host header.

```bash
python3 scripts/mcp_capture.py --url http://127.0.0.1:18081/mcp \
  --host-header '' --calls evidence-work/kubernetes-calls.json \
  --out evidence-work/kubernetes
```

The direct capture helps diagnose the MCP route. Capture a separate A2A receipt to establish that the Agent used both servers in one investigation.

## Alert intake

The sample alert in `prompts/fleet-triage-alert.json` shows the manual payload. For automated delivery, the approved receiver validates the sender, selects each firing alert, and deduplicates by fingerprint and start time. The workflow attaches its trusted cluster mapping, known datasource UIDs and scope before submitting the Agent request. Keep route configuration and work credentials in the receiving environment. Verify receipt and completion separately. The manual investigation and evidence collection work independently of an automated receiver.
