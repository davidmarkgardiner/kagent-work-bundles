# Observability on the lab cluster: real data (2026-11-27)

Cluster: kubectl context `kind-kagent-lab` (kagent 1.0.1, Substrate 1.0.1, agentgateway v1.7.0, Istio 1.31.4 revision
`1-31`, kro v0.10.0). Builder: Claude (direct run, branch `direct/observability`). Times are UTC. Every command passed
`--context kind-kagent-lab` explicitly. No token, key or password appears here: tokens were minted into a private
temporary directory, handed to curl in a config file and removed; the Grafana admin password was read from its Secret into
a mode-600 file outside the repository.

## What was installed

`OBS_CONTEXT=kind-kagent-lab bash scripts/observability/up.sh` (first run 22:10, exit 0; re-run 22:15, 22:17, 22:22, all
exit 0). In `uk8s-observability`, each in the mesh with an Istio sidecar:

| Component | Image (pinned by digest, see versions.lock.json) | Working set measured 22:32 (app + sidecar) |
| --- | --- | --- |
| Prometheus | `quay.io/prometheus/prometheus:v3.16.0` | 43 + 119 MiB |
| OpenTelemetry Collector contrib | `docker.io/otel/opentelemetry-collector-contrib:0.166.0` | 45 + 66 MiB |
| Tempo (single binary) | `docker.io/grafana/tempo:3.1.1` | 208 + 45 MiB |
| Grafana (the replica's, provisioned) | unchanged | 41 + 385 MiB |

The three new pods use about 526 MiB together (requests 512 MiB with
sidecars, limits 1.5 GiB plus sidecars). Measured with `crictl stats` on the kind node (the cluster has no metrics API).
Host memory available after the run: about 16 GiB.

Plus: an `AgentgatewayPolicy` `uk8s-gateway-tracing` (frontend.tracing to the collector) on each uk8s-* agentgateway
Gateway (`uk8s-gateway/uk8s-replica-gateway`, `uk8s-platform-gateway/uk8s-platform-gateway`), both
`Accepted` and `Attached` (22:10:44); a ReferenceGrant per gateway namespace; Istio `Telemetry` in each uk8s-* namespace;
the `uk8s-otel` OpenTelemetry extension provider in istiod's mesh config (`helm upgrade --reuse-values`, revision 4);
narrow scrape and OTLP NetworkPolicies; AuthorizationPolicies for the three pods; Grafana datasources and two dashboards.

## Scrape targets

Prometheus `/api/v1/targets` at 22:24, all `up`: `agentgateway` (2: both gateways), `istio-proxy` (13 sidecars in uk8s-*
namespaces, including the KRO agent workers and tool servers the mesh builder meshed), `istiod` (1), `kro` (1),
`uk8s-otel-collector` and `uk8s-tempo` (through the sidecars' merged-metrics port), `prometheus`. `ztunnel`: no target
(no ambient mode), as intended.

## Real traffic and the real counts per route

`OBS_CONTEXT=kind-kagent-lab bash scripts/observability/traffic.sh 5` at 22:24:26, through the platform
gateway's HTTPS listener (certificate verified against the gateway's own certificate): for each Ready SecureAgent
(assay-evaluator, platform-hello, warden-completion), five rounds of: a valid token (200), no token (401), a token for
another audience (403), and an MCP call with no token (401). Its own totals:

```text
totals:
     10 mcp-no-token 401
     15 no-token 401
     15 valid 200
     15 wrong-audience 403
```

Counter deltas from Prometheus (`sum by (route, status) (agentgateway_requests_total)` before and 35 s after the run):

| Route | Status | Requests counted by agentgateway |
| --- | --- | --- |
| `uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route` | 200 | 5 |
| `uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route` | 401 | 5 |
| `uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route` | 403 | 5 |
| `uk8s-assay-evaluator/uk8s-kubernetes-readonly-mcp-route` | 401 | 5 |
| `uk8s-platform-hello/uk8s-platform-hello-agent-route` | 200 | 5 |
| `uk8s-platform-hello/uk8s-platform-hello-agent-route` | 401 | 5 |
| `uk8s-platform-hello/uk8s-platform-hello-agent-route` | 403 | 5 |
| `uk8s-warden-completion/uk8s-kubernetes-readonly-mcp-route` | 401 | 5 |
| `uk8s-warden-completion/uk8s-warden-completion-agent-route` | 200 | 5 |
| `uk8s-warden-completion/uk8s-warden-completion-agent-route` | 401 | 5 |
| `uk8s-warden-completion/uk8s-warden-completion-agent-route` | 403 | 5 |

Every route shows exactly the 5 calls of each kind that were sent.

The same window through Grafana's query API (`/api/ds/query`, datasource `uk8s-prometheus`), using the dashboard's own panel
expressions with `$gateway` and `$route` set to all. Panel "401 and 403 per route in window":

| Route | Status | Panel value |
| --- | --- | --- |
| `uk8s-warden-completion/uk8s-warden-completion-agent-route` | 403 | 8.67 |
| `uk8s-warden-completion/uk8s-kubernetes-readonly-mcp-route` | 401 | 8.67 |
| `uk8s-assay-evaluator/uk8s-kubernetes-readonly-mcp-route` | 401 | 8.67 |
| `uk8s-platform-hello/uk8s-platform-hello-agent-route` | 401 | 8.67 |
| `uk8s-warden-completion/uk8s-warden-completion-agent-route` | 401 | 8.67 |
| `uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route` | 401 | 8.67 |
| `uk8s-assay-evaluator/uk8s-assay-evaluator-agent-route` | 403 | 8.67 |
| `uk8s-platform-hello/uk8s-platform-hello-agent-route` | 403 | 8.67 |

The panel uses `increase(...[$__range])`, which Prometheus extrapolates to the window edges, so on a window of under a
minute it reads above the exact count (8.67 for 5). On the usual 15 minute to 1 hour windows the error is a fraction of a
sample; the exact figure is the counter delta above. Panel "p95 latency in window": 8.9 ms over all routes (most
requests are fast 401 and 403 refusals); per route the p95 of the valid A2A calls was 1.7 s to 5.3 s in the 22:19 run
(panel "Latency per route"). Panels "401 denials in window" and "403 denials in window" returned
43.3 and 26.0 for the same short window.

Grafana: datasources `Prometheus` (uid `uk8s-prometheus`) and `Tempo` (uid `uk8s-tempo`) provisioned, both health checks
"OK" after Grafana and the stack were meshed (22:24); dashboards `agent-gateway-overview` and `uk8s-mesh-agents` in folder
`uk8s`. The panel "MCP requests per route and method" stayed empty in this run: agentgateway counts MCP methods only for
authenticated MCP sessions, and the traffic sent only unauthenticated MCP calls.

## A trace for an agent call

Tempo search `{ resource.service.name = "uk8s-platform-gateway" && span.http.response.status_code = 200 }`, then
`/api/v2/traces/d2a9d09933f572793397b19dcd333539` (a valid call to the Warden agent at 22:24:28; the gateway's own access log
line carries the same `trace.id`). Metadata only:

| Span | Kind | Name | Service | Status | Duration ms |
| --- | --- | --- | --- | --- | --- |
| root | SPAN_KIND_SERVER | `POST /agents/uk8s-warden-completion/uk8s-warden-completion-agent/*` | uk8s-platform-gateway | http.response.status_code=200 | 5.5 |
| child | SPAN_KIND_CLIENT | `POST <KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local:8083` | uk8s-platform-gateway | http.status=200 | 5.3 |

The server span is the caller's A2A request at the gateway; its child is the gateway's call to the agent's backend
(`<KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local:8083`, which serves kagent agents). The span attributes hold no
Authorization header or body; they do hold `jwt.sub` (the caller's service account name) and `client.address`.
Span metrics derived by the collector (`traces_span_metrics_calls_total`) reached Prometheus for both gateways.

The collector's OTLP ports were then checked under the namespace's STRICT mTLS with an identity rule (namespaces `uk8s-*`
only): both gateways' traces kept arriving (50 new platform-gateway traces at 22:29), so both gateways send OTLP over
mTLS through agentgateway's Istio integration and no plaintext exception is needed.

## Not proven

- Istio sidecar spans. The Telemetry resources are accepted and the sidecars carry the OpenTelemetry tracer with 100 %
  sampling (Envoy config dump), but the sidecars' exports fail: the collector's sidecar logs them as `UR` (upstream reset)
  and the client side counts `rq_error`. Only the two gateways' spans are in Tempo. Backlog.
- kagent and Substrate do not export: kagent 1.0.1 takes OTLP settings as Helm values of the `kagent` release
  (`otel.exporter.otlp.endpoint`, `otel.traces.enabled`, see the reused otel-agent-flow `kagent1-telemetry-values.yaml`),
  and Substrate through its own chart in `ate-system`. Both are protected namespaces, so this is a finding, not a change.
- The MCP panel with data (needs an authenticated MCP session through the gateway).
- Anything on the work cluster.

## Incidents during the run (all in uk8s-* namespaces this run may change)

1. 22:10:44 to 22:14:48: the first up.sh added an Ingress and an Egress allow NetworkPolicy with `podSelector: {}` to
   every uk8s-* namespace. In `uk8s-platform-gateway`, `uk8s-platform-tools` and `uk8s-mesh-trial`, which had no policy
   then, that isolated every pod: the platform gateway lost DNS and its backends (valid calls answered 503
   `NoHealthyBackend`). Found from the 503s, the three pairs were deleted at 22:14:48 and valid calls returned 200 again
   (22:15). Fixed in up.sh: allow policies are added only where every pod is already isolated for that direction, and
   select only Istio-injected pods or agentgateway proxies; `tests/test_observability.py` covers both.
2. Restarts: the replica's Grafana pod restarted once (provisioning volumes); the three stack pods restarted when they
   joined the mesh (22:22), which emptied Prometheus and Tempo (emptyDir); evidence above is from after that.

## down.sh and up.sh round trip (22:39 to 22:42)

`down.sh` removed every labelled object (0 left in uk8s-* namespaces, 0 cluster-scoped), the Grafana volumes (only
`data` left) and, on its second run, the `uk8s-otel` provider. Its first run left the provider in the rendered mesh
config: `helm upgrade --reuse-values --set meshConfig.extensionProviders=null` removed the key from the user values but
not from the computed ones. Fixed: both scripts now pass the release's own values whole on stdin
(`--reset-values -f -`); after the second run istiod's user values were exactly the mesh builder's (discovery
selectors, proxy and pilot resources, Gateway API flags) with no provider. `up.sh` then brought everything back: all 20
targets up, Grafana datasources "OK", both dashboards present, 11 new platform-gateway traces from one traffic round.

## Smoke results after the stack

- `scripts/replica/smoke.sh` (this clone) 22:13: all checks passed (the stack's policies did not open the agent to
  direct calls).
- The mesh builder's `scripts/replica/smoke.sh` with `mesh-check.sh` (HTTPS listener) 22:26: all checks passed,
  including the historical mesh-check based on configuration markers. Mesh-check verified live istiod sync for 16 of 18 pods. The 2 agentgateway pods were UNVERIFIED. mTLS traffic was proven on 3 sampled hops. At 22:28 the same smoke failed one check only because of the mesh
  builder's own probe pod `uk8s-mesh-probe/uk8s-probe-plain`; every other check passed. Final run after the down and up round trip, 22:44: all checks passed, including mesh-check.

## Live map against the real cluster

`python3 tools/agent-map/live_map.py --context kind-kagent-lab --gitops examples/gitops --out build/observability/live`
(read-only `kubectl get`, under 1 s, exit 1 because of differences). First run: 0 match, 4 missing, 3 extra, 9 drifted.
Five of the drifts were a collector defect: every kro agent's declared model audience is the placeholder
`<MODEL_ROUTE_AUDIENCE>` and the live one is `uk8s-model-gateway`. After the fix (a declared placeholder is satisfied by
one concrete live value, tested), 22:20: **5 match, 4 missing, 3 extra, 4 drifted**. The remaining differences are real:
missing `uk8s-release-notes` and `uk8s-support-triage` (declared, never deployed) and their tool servers; extra
`kagent/hello-substrate`, `kagent/kagent-api`, `kagent/kagent-tool-server` (kagent's own install); drifted tool servers
whose RemoteMCPServer status lists no discovered tools on the live cluster (kagent cannot discover tools behind the
JWT-protected gateway route). The output is under `build/` and not committed; the committed stub example is unchanged.

`tools/site/serve.py` live refresh, 22:34: `serve.refresh_live` with `--live-cmd "python3 tools/agent-map/live_map.py
--context kind-kagent-lab --gitops examples/gitops --out {out} || test $? -eq 1"` swapped in `live/live.html` and
`live/live-map.json` twice with no error; the same command without `|| test $? -eq 1` failed the refresh ("live collector
failed"), because exit 1 means differences found.
