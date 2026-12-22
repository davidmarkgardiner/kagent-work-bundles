# Verify and roll back

Run each check at the exact intended endpoint. A syntactically valid resource, an accepted route, an HTTP success, a submitted A2A task and a completed report are different outcomes.

## Acceptance checks

| Gate | Record it as passed when |
| --- | --- |
| Supply chain | The registry returns the expected destination digest, the architecture is correct, the workload's effective image is private, and pull verification succeeds. |
| Admission and routing | Server dry-run succeeds, Gateway is Programmed, both HTTPRoutes are Accepted and ResolvedRefs, and attached policies report their installed-version success conditions. |
| Authentication and scope | No credential, wrong credential and the other route's credential fail. Other hosts and paths do not route. Valid caller can reach only the fixed agent on the intended private path. Validate TLS and the internal service boundary from authorized and unauthorized namespaces. |
| Grafana firing delivery | Prometheus shows the scoped measure, Grafana rule becomes firing, the expected contact point sends one webhook, and gateway logs show `/lgtm` and the same A2A task ID. A2A completes after its asynchronous acknowledgement. |
| MCP Events | The publisher catalogs the event, picks push and sends a detector-backed record. The subscriber reports one match after the duplicate and out-of-scope feed. A2A completes. |
| Evidence integrity | A2A history records actual separate MCP calls. The report cites the relevant live object/events/logs and names the fixture's missing variable. Validate evaluator outcome separately if required by the existing agent contract. |
| Shutdown | Grafana rule is paused, fixture is stopped, and ordinary notifications and unrelated routes remain healthy. |

## A2A read-back

Use the distinct A2A credential for the `/sentinel` read-back path. Keep the receipt private because a report can contain workload evidence. Treat HTTP 200 with an `error` object as a JSON-RPC failure. Set the exact task ID from the gateway or publisher log.

```bash
EVENT_BASE='https://<internal-host>'
TASK_ID='<task-id-from-approved-log>'
jq -nc --arg id "$TASK_ID" \
  '{jsonrpc:"2.0",id:"read-pilot",method:"GetTask",params:{id:$id,historyLength:20}}' |
curl --fail-with-body -sS --max-time 20 \
  -H "Authorization: Bearer $SENTINEL_A2A_KEY" -H 'A2A-Version: 1.0' \
  -H 'Content-Type: application/json' --data-binary @- "$EVENT_BASE/sentinel" > "$OUT/task.private.json"
jq -e '(.error == null) and ((.result.task // .result).status.state == "TASK_STATE_COMPLETED")' \
  "$OUT/task.private.json"
```

During the first authentication check, send malformed JSON with no key, wrong key and the cross-route key to both routes. This exercises the gate without sending a valid model invocation. Ensure failed-auth requests do not reach the agent. Use one approved concrete finding for the valid terminal run.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Connection refused after gateway-to-agent route selection | Controller EndpointSlice, controller readiness, namespace and exact pod selectors in NetworkPolicy. Check Grafana and subscriber can reach their HTTPS name and the private gateway through the approved ingress. |
| Wrong route returns 404 | Istio host/SNI, VirtualService attachment, HTTPRoute listener, exact path and service FQDN. |
| Valid sender denied | Correct Secret in the target route namespace, correct client key and header, policy status, and no proxy replacing or stripping the sender credential before agentgateway. |
| Grafana marks alert as no data | Prometheus datasource UID, label scope and an actual `kube_deployment_status_replicas_available` series. Check scrape freshness. |
| Grafana times out | Inspect whether `returnImmediately` is supported by the live A2A handler. Prefer an approved asynchronous adapter if the handler cannot return a durable task within the contact-point timeout. |
| A2A returns `KAGENT_SEND_NOT_ACCEPTED` | Check the runtime, worker registrations and model/tool readiness. Retry only an explicit not-accepted request with the same message ID. An accepted task with a lost reply needs read-back and correlation, not a blind retry. |
| A2A completes without evidence | Examine the tool history, credentials, DNS and egress. Check RBAC and exact tool allowlists. A model's summary alone is insufficient. |

## Pause and teardown

1. Pause the pilot Grafana rule using the provisioning identity and verify read-back. Stop the fixture or set replicas to zero. Let an already-submitted task finish or follow your approved cancellation path.
2. Remove only the pilot alert rule, its dedicated contact point and folder if decommissioning. Keep unrelated Grafana rules and policies.
3. Revert the approved GitOps changes. For a manual sandbox teardown, delete only the corresponding manifest-owned objects and the three named Secrets plus the finding/CA ConfigMaps if created by this pilot. Delete the cross-namespace ReferenceGrant and the optional named controller NetworkPolicy in the controller namespace. Remove the dedicated gateway; preserve the shared controller and Sentinel agent.
4. Recheck that the pilot routes are absent and the original platform routes and evidence MCP are healthy.

This pilot does not provide persistent event dedupe across restarts. Before attaching a live alert feed, add a durable event/task ledger, dedupe by source plus event ID (or Grafana fingerprint plus start time), persist task IDs, handle retries and gaps, and surface terminal outcomes. Keep incident mutation and paging behind the relevant approvals.
