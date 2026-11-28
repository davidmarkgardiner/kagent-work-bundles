# Observability backend for the lab cluster

`scripts/observability/` gives the lab cluster (`kind-kagent-lab`) a real observability backend in `uk8s-observability`, next
to the replica's Grafana, so the gateway dashboard and the live map run on real data. Lab-proven on 2026-11-27
([evidence/observability.md](../evidence/observability.md)); work-unverified.

## What it adds

| Piece | What | Why |
| --- | --- | --- |
| Prometheus v3.16.0 | One Deployment, static configuration, no operator, emptyDir storage (2 days, 400 MB) | Scrapes agentgateway, the Istio sidecars, ztunnel (when present), istiod and kro; receives OTLP metrics (`--web.enable-otlp-receiver`) |
| OpenTelemetry Collector contrib 0.166.0 | OTLP in on 4317 and 4318; traces to Tempo, metrics and span metrics to Prometheus | One place every producer exports to; drops credential and body attributes |
| Tempo 3.1.1 | Single binary (`-target=all`), local storage on an emptyDir | Trace store for Grafana; traces are lost when the pod restarts |
| `AgentgatewayPolicy` `uk8s-gateway-tracing` | `frontend.tracing` on each agentgateway Gateway in a uk8s-* namespace, 100 % sampling, `service.name` = gateway name | agentgateway v1.7.0 exports traces only when a Gateway-scoped policy asks |
| `ReferenceGrant` per gateway namespace | Lets that policy reference the collector Service | Cross-namespace backendRef |
| Istio `Telemetry` `uk8s-observability` | In each uk8s-* namespace: Envoy access logs and tracing to the `uk8s-otel` provider (access logs only in uk8s-observability) | Limited to uk8s-*: never in the root namespace, so never mesh-wide |
| `uk8s-otel` extension provider | Added to istiod's mesh config with `helm upgrade --reuse-values` | The provider the Telemetry resources name |
| NetworkPolicies | In uk8s-observability the flows the stack needs; in other uk8s-* namespaces a scrape allow and an OTLP allow, each selecting only Istio-injected pods (`security.istio.io/tlsMode: istio`) or agentgateway proxies | See "NetworkPolicy rule" below |
| AuthorizationPolicies | Prometheus from Grafana and the collector; Tempo from the collector (OTLP) and Grafana (query); the collector's OTLP ports only from the listed senders: both gateways, the replica agent, the lab JWKS and tool-server sidecars, and the worker identity of each namespace labelled `uk8s.io/secure-agent=true` (filled in by `up.sh`; MS-06, [evidence/hardening2.md](../evidence/hardening2.md)) | The namespace's `uk8s-allow-nothing` and STRICT mTLS stay; every hop is mTLS |
| Grafana provisioning | Datasources `Prometheus` (uid `uk8s-prometheus`, default) and `Tempo` (uid `uk8s-tempo`), a file provider, and the dashboards [agent-gateway.json](../dashboards/grafana/agent-gateway.json) and [mesh-agents.json](../dashboards/grafana/mesh-agents.json) in folder `uk8s` | Three volumes patched into the replica's Grafana Deployment |

Every object carries `app.kubernetes.io/part-of=uk8s-observability-stack`; `down.sh` removes exactly those, in uk8s-*
namespaces only, plus the two cluster-scoped Prometheus RBAC objects, the Grafana volumes and the mesh provider.

## Run it

```bash
OBS_CONTEXT=kind-kagent-lab bash scripts/observability/up.sh        # idempotent; needs 5 GiB free
OBS_CONTEXT=kind-kagent-lab bash scripts/observability/traffic.sh 5 # real traffic: valid, no token, wrong audience
OBS_CONTEXT=kind-kagent-lab bash scripts/observability/down.sh      # removes only what up.sh added
kubectl --context kind-kagent-lab -n uk8s-observability port-forward svc/uk8s-grafana 3000:3000
```

The scripts refuse a context that is not `kind-*`, refuse to start with less than 5 GiB available, and never touch a
protected namespace (`default`, `kagent`, `ate-system`, `agentgateway-system`, `podcertificate-controller-system`,
`local-path-storage`, `kube-system`). Pods they restart: the replica's Grafana (once, for the provisioning volumes).

Run `up.sh` after `scripts/replica/up.sh`: re-applying the replica's `grafana.yaml` can remove the provisioning volumes,
and running `up.sh` again puts them back. The cluster rebuild runs `observability` between `replica` and `kro`.
The initial installation covers resources present at that step. Run `FORCE=1 cluster/rebuild.sh --cluster <name> --only observability`
after new agent namespaces or gateways are created if they need the generated telemetry resources or collector sender entries.

`traffic.sh` reads the Ready SecureAgents, their issuer, audience, caller and host from the cluster, mints tokens from the
lab issuer key (`$KRO_LAB_KEY`, outside the repository) with `scripts/kro/lab/jwt.py`, and calls the platform gateway's
HTTPS listener (verified against the gateway certificate), or HTTP when the Gateway has no HTTPS listener. Valid calls
reach real agents and therefore the model behind them: keep rounds small. `OBS_TRAFFIC_PORT` sets the preferred
loopback port (default 18290). If occupied, kubectl binds an OS-assigned port. The script stops its forward on exit.

## Scraping

| Job | Selected by | Endpoint |
| --- | --- | --- |
| `agentgateway` | Pod label `gateway.networking.k8s.io/gateway-class-name=agentgateway`, namespace `uk8s-.*` | 15020 `/metrics` |
| `istio-proxy` | Container `istio-proxy` with port `http-envoy-prom`, namespace `uk8s-.*` | 15090 `/stats/prometheus` |
| `ztunnel` | `app=ztunnel` in istio-system (no target without ambient mode) | 15020 `/metrics` |
| `istiod` | `app=istiod` in istio-system | 15014 `/metrics` |
| `kro` | `app.kubernetes.io/name=kro` in kro-system | 8078 `/metrics` |
| `uk8s-otel-collector`, `uk8s-tempo` | Their `prometheus.io` annotations, which Istio rewrites to the sidecar's merged-metrics port | 15020 `/stats/prometheus` |

Selection is by label, so gateways and sidecars that come and go (the mesh builder was meshing these namespaces during the
run) are picked up or dropped without a change. Prometheus's own outbound traffic bypasses its sidecar
(`traffic.sidecar.istio.io/includeOutboundIPRanges: ""`), so it can reach off-mesh targets and the merged-metrics ports,
which Istio leaves outside mTLS; inbound to Prometheus is mTLS only. Scraping is read-only: Prometheus's ClusterRole has
`get`, `list` and `watch` on pods, services, endpoints, endpoint slices and namespaces, and nothing in `kagent` or
`agentgateway-system` is scraped or changed.

## The NetworkPolicy rule

A NetworkPolicy isolates every pod it selects, for each direction it lists. The first version of `up.sh` added an allow
policy with `podSelector: {}` to every uk8s-* namespace; in the namespaces that had no policy yet that turned on
default-deny for every pod and cut the platform gateway's DNS and backends for four minutes (evidence, "Incidents").
`up.sh` now adds the scrape allow only where every pod is already isolated for ingress, and the OTLP allow only where every
pod is already isolated for egress (a policy with an empty podSelector of that type), and each allow selects only
Istio-injected pods or agentgateway proxies. In a namespace that is not isolated nothing is needed: traffic is already open.
A namespace that becomes isolated later needs `up.sh` again. The sender-side OTLP egress belongs in the owning
template (for example the LabPlatform RGD) in the long run; see BACKLOG.md.

## Dashboard fixes found on real data

The dashboard's per-agent panels filtered and grouped on an `agent` label. No gateway on the cluster has one (the label
needs a metrics-attribute policy that was never applied, and a 401 has no verified caller to name anyway), so those panels
were empty. They now break down by `route` (`<namespace>/<route name>`, one route per agent and one per agent tool
server), the variable `agent` became `route`, the MCP panel groups by `route` and `method`, and two panels were added:
"401 and 403 per route in window" (a table of `increase` over the dashboard range) and "p95 latency in window". The
label names are checked against the names Prometheus really scraped
([fixture](../tests/fixtures/observability/agentgateway-v1.7.0-labels.json), test `test_every_label_exists_on_the_real_metric`).
`gateway` and `route` values are namespaced (`uk8s-platform-gateway/uk8s-platform-gateway`).

[mesh-agents.json](../dashboards/grafana/mesh-agents.json) adds: scrape targets up by job; Istio requests by destination
and code and by connection security (`mutual_tls` or `none`); gateway span rates from the collector's span metrics; proxies
connected to istiod; kro reconciles; recent gateway traces from Tempo (TraceQL).

## Producers

| Producer | Exports | How |
| --- | --- | --- |
| agentgateway v1.7.0 (both uk8s gateways) | Traces (OTLP gRPC, mTLS through agentgateway's Istio integration); metrics by scrape | `AgentgatewayPolicy.spec.frontend.tracing` (CRD on the cluster, `kubectl explain agentgatewaypolicy.spec.frontend.tracing`) |
| Istio sidecars | Access logs (Envoy, stdout); metrics by scrape; traces configured but not arriving (backlog) | `Telemetry` + `uk8s-otel` provider |
| kagent 1.0.1 controller and agents | Not exporting: a finding | Needs Helm values on the `kagent` release (`otel.exporter.otlp.endpoint`, traces on, message content capture off), a protected namespace |
| Substrate workers | Not exporting: a finding | Its own chart values in `ate-system`, a protected namespace |
| The ai-gateway in agentgateway-system | Not scraped, not traced | Protected namespace |

## The live map, live

`tools/agent-map/live_map.py` reads the cluster with `kubectl get` only. Against the real cluster:

```bash
python3 tools/agent-map/live_map.py --context kind-kagent-lab --gitops examples/gitops --out build/observability/live
```

Write real output under `build/` (ignored by Git); the committed example in `docs/agent-map/live/` stays the stub one.
[tools/site/serve.py](../tools/site/serve.py) re-runs a collector every few seconds and swaps the site's `live/` folder
when the output changes, and every open browser tab reloads:

```bash
python3 tools/site/serve.py --repo . --port 8088 \
  --live-cmd "python3 tools/agent-map/live_map.py --context kind-kagent-lab --gitops examples/gitops --out {out}" \
  --live-every 5
# then http://127.0.0.1:8088/live/live.html
```

`--gitops` is required by the collector; the example command in REALTIME.md leaves it out. Exit code 1 (differences
found) is the normal state of a live cluster, and `serve.py` treats any non-zero exit as a failed refresh: wrap it as
`--live-cmd "python3 tools/agent-map/live_map.py ... --out {out} || test \$? -eq 1"` so a run with differences still
publishes. One run takes under a second on the lab, so 5 seconds is comfortable. Checked
2026-11-27 by calling `serve.refresh_live` with this command against the cluster: the first and second refresh swapped in
`live/live.html` and `live/live-map.json` with no error, and without the wrapper the refresh failed with "live collector
failed". Each run stamps a new `collectedAt`, so open tabs reload on every refresh.

## Memory

Measured 2026-11-27 22:32 with `crictl stats`: Prometheus 119 MiB, collector 66 MiB, Tempo 208 MiB, and 43 to 45 MiB per
sidecar: about 526 MiB for the three new pods. Requests 512 MiB including sidecars; limits 768, 256 and 512 MiB plus the
sidecars, well inside the 5 GiB budget.

## Sources (checked 2026-11-27)

- Prometheus v3.16.0 release, https://github.com/prometheus/prometheus/releases/tag/v3.16.0; OTLP receiver flag
  `--web.enable-otlp-receiver`, https://prometheus.io/docs/guides/opentelemetry/.
- OpenTelemetry Collector releases v0.166.0, https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0
  (the collector warns that `spanmetrics` is now an alias of `span_metrics`; kept for this pin).
- Tempo v3.1.1, https://github.com/grafana/tempo/releases/tag/v3.1.1; single binary configuration from
  `example/docker-compose/single-binary/tempo.yaml` at the same tag.
- agentgateway v1.7.0 `AgentgatewayPolicy` CRD on the cluster (`spec.frontend.tracing`: `backendRef`, `protocol`,
  `randomSampling`, `resources`), and https://github.com/agentgateway/agentgateway/releases/tag/v1.7.0.
- Istio 1.31 Telemetry API and extension providers, https://istio.io/latest/docs/tasks/observability/telemetry/ and
  https://istio.io/latest/docs/reference/config/istio.mesh.v1alpha1/#MeshConfig-ExtensionProvider; merged Prometheus
  metrics, https://istio.io/latest/docs/ops/integrations/prometheus/.
- Kubernetes NetworkPolicy isolation, https://kubernetes.io/docs/concepts/services-networking/network-policies/#the-two-sorts-of-pod-isolation.
