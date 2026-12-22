# Deploy and configure

Start with the existing shared platform and one dedicated non-production workload. Use the [air-gap intake list](airgap.md) for components that are absent. Stage configuration before enabling anything that can wake the agent.

## 1. Discover the existing target

Use the exact authorized context for each command. Start in the bundle root, where `mkdocs.yml` lives.

```bash
CTX='<approved-nonproduction-context>'
kubectl --context "$CTX" get gatewayclass,gateway,httproute -A
kubectl --context "$CTX" explain agentgatewaypolicy.spec.traffic.apiKeyAuthentication
kubectl --context "$CTX" explain agentgatewayparameters.spec.image
kubectl --context "$CTX" api-resources --api-group=api.kagent.dev
kubectl --context "$CTX" -n '<agent-namespace>' get agent.api.kagent.dev '<existing-sentinel-agent>'
kubectl --context "$CTX" -n '<controller-namespace>' get svc '<approved-a2a-service>'
```

Check the real agent card on the approved endpoint, the model route and the tool allowlist. The templates call A2A 1.0 `SendMessage` on `/agents/<namespace>/<name>`. Some older kagent controllers use `message/send` at a different path. An adapter or version-specific route is required for those versions. Follow the installed agent's approved facade when one is in place.

## 2. Render private configuration

Copy [values.example.json](files/deploy/values.example.json) outside the source tree. Set the event and controller namespaces, A2A target, approved agentgateway image reference pieces, deployment, Grafana Prometheus UID, and the internal TLS hostname if applicable. Create the approved event namespace using your usual GitOps path before server dry-run. In an existing namespace check there are no objects using the bundle names.

```bash
VALUES='/path/to/private/values.json'
OUT='/path/to/private/rendered-sentinel'
python3 docs/files/deploy/render.py "$VALUES" "$OUT" --istio --publisher
```

Omit `--publisher` for the Grafana-only pilot. Omit `--istio` if an approved private HTTPS ingress already routes both paths to the dedicated service. The renderer creates a new output directory. It validates named parameters and rejects placeholders. Add `--controller-network-policy` only if the exact controller labels match **and** an existing ingress isolation policy already selects those same pods. Adding a NetworkPolicy to a previously unisolated set can affect its other callers.

| Output | Purpose |
| --- | --- |
| `gateway.yaml` | ClusterIP gateway, two route-scoped API key policies, reference to the A2A service and Grafana→A2A conversion |
| `istio.yaml` | Optional VirtualService. Add the internal host and certificate to your existing private Istio Gateway before attaching this route |
| `controller-access.yaml` | Optional narrow exception for the dedicated gateway pod on the controller port |
| `grafana-rule.json` | Paused Grafana rule for an explicitly scoped deployment and fixed contact point |
| `publisher-job.yaml` | Optional one-shot Events publisher/subscriber and dispatch. The image includes its SDK and dependencies |
| `fixture.yaml` | Optional deliberately broken Deployment. Use `--fixture` and provide the imported BusyBox digest |

The Istio route matches the two paths and preserves the original request body and credential. It disables transport retries. Restrict access to the private gateway service using your existing namespace/mesh policies. The sample assumes Istio terminates HTTPS on the private host. The generated gateway listener is internal HTTP. Require your approved mesh mTLS or backend TLS policy where traffic crosses that trust boundary, and verify the packet path before using non-test data. Keep the controller reachable only from sanctioned paths.

## 3. Create separate ingress credentials and stage the gateway

Use the secret manager to create independent keys. Write each raw value, with no newline, to a restricted file solely for these commands or use your established secret-sync mechanism. The `client` entry contains a raw API key for the selected installed version, and access to the Secret remains private. The optional bridge sender can receive the same raw value from its separate client Secret. Rotate both on a known pilot schedule.

```bash
EVENT_NS='<event-namespace>'
kubectl --context "$CTX" -n "$EVENT_NS" create secret generic sentinel-events-lgtm-key \
  --from-file=client='/path/to/private/lgtm-key'
kubectl --context "$CTX" -n "$EVENT_NS" create secret generic sentinel-events-a2a-key \
  --from-file=client='/path/to/private/a2a-key'

kubectl --context "$CTX" apply --dry-run=server -f "$OUT/gateway.yaml"
test ! -f "$OUT/istio.yaml" || kubectl --context "$CTX" apply --dry-run=server -f "$OUT/istio.yaml"
test ! -f "$OUT/controller-access.yaml" || \
  kubectl --context "$CTX" apply --dry-run=server -f "$OUT/controller-access.yaml"
```

Promote the reviewed YAML through the approved GitOps path, or use the following for a permitted sandbox apply. Never use the secrets or generated config from the Proxmox run.

```bash
kubectl --context "$CTX" apply -f "$OUT/gateway.yaml"
test ! -f "$OUT/controller-access.yaml" || kubectl --context "$CTX" apply -f "$OUT/controller-access.yaml"
test ! -f "$OUT/istio.yaml" || kubectl --context "$CTX" apply -f "$OUT/istio.yaml"
kubectl --context "$CTX" -n "$EVENT_NS" wait --for=condition=Programmed gateway/sentinel-events --timeout=120s
kubectl --context "$CTX" -n "$EVENT_NS" get httproute,agentgatewaypolicy,svc
```

The only workload this step creates is the gateway data plane. The two routes use separate Secret-backed API keys and the fixed agent endpoint. Confirm missing/wrong/cross-route keys fail before enabling Grafana. If your workplace standard is JWT or workload mTLS, substitute the approved route-scoped policy and validate identities, audience, expiry and key reachability inside the gap. [Agentgateway API key reference](https://agentgateway.dev/docs/kubernetes/latest/documentation/security/apikey/)

## 4. Configure Grafana and fire one alert

Use a dedicated synthetic workload. With `--fixture` the renderer provides a ready-to-review Deployment using the imported BusyBox digest and the chosen namespace and name. Apply it only in an approved sandbox after server dry-run. Use the real datasource to confirm a numeric `0` is returned for `kube_deployment_status_replicas_available` for that deployment. This pilot deliberately treats missing data as OK, so confirm the scrape independently. Review other alert rules that might also match the fixture before running it.

The [setup script](files/deploy/configure-grafana.sh) creates only a dedicated folder, contact point and paused rule. Set `GRAFANA_URL`, `GRAFANA_USER`, `GRAFANA_PASSWORD`, `LAB_EVENT_TOKEN` (the LGTM key), `EVENT_WEBHOOK_URL=https://<internal-host>/lgtm`, and `GRAFANA_RULE_PATH=$OUT/grafana-rule.json` in a private environment via your secret provider. The helper assumes Grafana org 1 and a provisioning identity allowed in that org. Adjust the rendered rule and identity for a different org.

```bash
bash docs/files/deploy/configure-grafana.sh
```

In Grafana, validate the contact point belongs to the pilot rule and then enable only `sentinel-event-pilot-whisky`, using your Grafana provisioning workflow. The API-created rule may require API-based pause/unpause. To use the provisioning API, GET `/api/v1/provisioning/alert-rules/sentinel-event-pilot-whisky`, set `isPaused` to `false`, then PUT the full JSON to the same path with the provisioning identity. Enable no shared default notification route. The contact point suppresses resolved notifications.

Watch Grafana transition to firing and agentgateway return a task ID. Retrieve the terminal task separately. A blocking delivery exceeded Grafana's webhook timeout in the Proxmox lab. The template requests A2A `returnImmediately` and logs only receipt fields. [Grafana webhook reference](https://grafana.com/docs/grafana/latest/alerting/configure-notifications/manage-contact-points/integrations/webhook-notifier/) · [A2A specification](https://a2a-protocol.org/v1.0.0/specification/)

## 5. Run one MCP Events publisher job

This optional pilot uses the provided SDK publisher and subscriber in the same Pod over stdio. The detector can be the provided [Sentinel check](files/bridge/sentinel_check.py) or an approved existing check with the same report shape. The Job consumes a single prepared report, filters by cluster, tests a duplicate, and submits one A2A request. The Job has no Kubernetes service-account token. The investigator's existing read-only tool identity performs cluster reads.

```bash
FIXTURE_NS='<pilot-workload-namespace>'
kubectl --context "$CTX" -n "$FIXTURE_NS" get pods -l app=whisky-event-fixture -o json > "$OUT/pods.private.json"
python3 docs/files/bridge/sentinel_check.py --pods "$OUT/pods.private.json" \
  --cluster sentinel-lab --out "$OUT/report.private.json"
```

The detector uses exit code **1** to signal a finding. Inspect the report for exactly the intended namespace, resource and `restarting` or `crashloop` result. The publisher limits the payload to the configured lab scope. Use a private volume instead of a ConfigMap for any sensitive evidence and update the Job mount accordingly. This example stores only the lab report.

```bash
kubectl --context "$CTX" -n "$EVENT_NS" create secret generic sentinel-events-bridge-client \
  --from-file=client='/path/to/private/a2a-key'
kubectl --context "$CTX" -n "$EVENT_NS" create configmap sentinel-events-finding \
  --from-file=report.json="$OUT/report.private.json"
kubectl --context "$CTX" -n "$EVENT_NS" create configmap sentinel-events-ca \
  --from-file=ca.crt='/path/to/approved/internal-root-ca.pem'
kubectl --context "$CTX" create --dry-run=server -f "$OUT/publisher-job.yaml"
JOB=$(kubectl --context "$CTX" create -f "$OUT/publisher-job.yaml" -o name)
kubectl --context "$CTX" -n "$EVENT_NS" logs "$JOB" --all-containers=true
```

If the job is still starting, wait for the Pod and re-read logs. Confirm `matches: 1` and `TASK_STATE_COMPLETED`. Use the stored A2A receipt or a task read-back to verify tool calls. For a future application-side HTTP Events service, negotiate `io.modelcontextprotocol/events`, discover its catalog, select a supported mode, and add identity, cursor persistence and deduplication for that subscription. This bundle proves the stdio publisher pilot and provides a direct Grafana integration.
