# UK8S agent stack chart

Stage the chart from trusted local chart archives. The source chart declares exact dependencies and
does not carry archive copies. The staging command accepts OCI chart blobs (`.chart`) or chart
archives (`.tgz`). It does not run a registry command.

```bash
python3 charts/uk8s-agent-stack/prepare.py --archives '<HELM_ARCHIVE_DIRECTORY>' '<NEW_CHART_DIRECTORY>'
python3 tools/catalog/render.py helm-values > '<PRIVATE_CATALOG_VALUES>'
helm template substrate '<NEW_CHART_DIRECTORY>' -n ate-system --include-crds \
  -f '<PRIVATE_STACK_VALUES>' -f '<PRIVATE_CATALOG_VALUES>'
```

The version pins come from `versions.lock.json`. The staging input contains charts `agentgateway` and
`agentgateway-crds` at `v1.7.0`, plus `kagent`, `kagent-crds`, `substrate`, `substrate-crds`,
`substrate-atelet`, and `substrate-podcert` at `1.0.1`. See `Chart.yaml` for OCI repositories.
Templated upstream CRDs are staged as Helm `crds/` so their registration precedes the release's custom
resources. This leaves upgrades of CRD schemas an explicit operator operation. The staged Substrate
charts scope the atelet helper names to avoid Helm's global template collision, read RustFS
credentials from an existing Secret, and optionally mount a destination TLS CA bundle for actor
egress. Staging packages the same A2A challenge probe used for catalog agent self-tests.

## Prerequisites

`scripts/stack/up.sh` scripts every prerequisite below on a fresh kind cluster and then runs the hooks (see
[docs/STACK.md](../../docs/STACK.md#one-install-path)). JWKS served with a private CA (the API server, the Substrate IdP) are
fetched through `gateway.probeJwksBackend` and `gateway.actorJwksBackend` (host, port, path and a CA ConfigMap).
Substrate actor tokens name a session (`actor/<namespace>/<session>`): `gateway.readinessActorNamespace` and
`gateway.modelActorNamespaces` admit agents by namespace. MCP routes use `gateway.toolsHost`, a second listener,
because kagent injects one actor credential per destination host.

Use release name `substrate` and namespace `ate-system` for upstream DNS conventions. Prepare
`kagent`, `uk8s-stack-proof`, and every catalog tool namespace before installation. Label `kagent`
with `ate.dev/api-access=true`. Kubernetes must serve Gateway API and the Substrate certificate APIs
with their required feature gates. Install Istio and enforce the controller and proxy NetworkPolicies
with the cluster's CNI. The gateway's Istio CA and Substrate's own CA are separately scoped.

Prepare PostgreSQL, the schema owners, read/write roles, and four DB connection string Secrets from
the pinned upstream installation procedures. The default settings use projected DB client
certificates. Prepare the pinned upstream signer pools, actor identity CA and egress interception CA.
The one Helm release includes the signer controller, so place its pool Secrets in `ate-system`.
Keep the private signer keys out of Helm values. See
[Substrate v1.0.1 chart setup](https://github.com/agent-substrate/substrate/tree/v1.0.1/charts/substrate),
[Pod certificate setup](https://github.com/agent-substrate/substrate/tree/v1.0.1/charts/substrate-podcert)
and [kagent v1.0.1 chart](https://github.com/kagent-dev/kagent/tree/v1.0.1/helm/kagent).

| Namespace | Default Secret or value | Keys |
| --- | --- | --- |
| `ate-system` | `substrate-postgres-owner`, `substrate-postgres-readwrite` | `ownerConnectionString`, `readWriteConnectionString` respectively |
| `kagent` | `kagent-postgres-owner`, `kagent-postgres-readwrite` | `ownerConnectionString`, `readWriteConnectionString` respectively |
| `ate-system` | `service-dns-ca-pool`, `pod-identity-ca-pool`, `postgres-ca-pool`, `actor-id-ca-pool` | `pool` |
| `ate-system` | `actor-id-ca-certs`, `egress-mitm-ca-pool` | `ca.crt` for actor identity and `tls.crt` plus `tls.key` for interception |
| `ate-system` | `rustfs-credentials` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` |
| `ate-system` | `model.existingSecret` | `Authorization` with provider bearer scheme |
| `ate-system` | `gateway.existingTlsSecret` | `tls.crt`, `tls.key` matching the configured model gateway hostname |
| `ate-system` | `substrate.atenetEgress.upstreamCaSecret` | `ca.crt` with roots for all allowed HTTPS actor destinations when the default public trust store is insufficient |
| `kagent` | `readiness.existingCredentialsSecret` | `ca.crt` with the stack gateway CA and `app-token` with a short-lived readiness bearer JWT |

Provide the private runtime values with `helm ... -f '<PRIVATE_STACK_VALUES>'`. Set
`model.provider` to `OpenAI` and provide the OpenAI-compatible `model.name`, `model.upstreamHost`,
upstream port/prefix if needed, `model.gatewayHost`, and a Secret reference. The gateway host must
resolve to the stack Gateway and match its certificate SAN. Set `gateway.istioCaAddress`,
`gateway.actorIssuer`, `gateway.actorJwksUrl` or `gateway.actorJwksBackend`, `gateway.readinessActorNamespace`,
`gateway.probeIssuer`, `gateway.probeJwksUrl` or `gateway.probeJwksBackend`, and `gateway.probeSubject`. The probe
token uses `gateway.probeAudience`. Additional model callers are listed by namespace in
`gateway.modelActorNamespaces` and use `gateway.modelAudience`. Pass the digest-pinned
`readiness.image` and the readiness credentials Secret name. Use the generated catalog tool values on
every install or upgrade.

Install the reviewed catalog tool Deployments and Services using the stack proof instructions. The
catalog endpoints must carry the matching Service label and MCP app protocol. Give the stack and app
proxies the tool workloads' mesh and NetworkPolicy access. The A2A challenge reader gets ConfigMap
get/list only in its dedicated `uk8s-stack-proof` namespace. Keep that namespace reserved for proof data.
The initial catalog supports read-only tools. Each readiness route allows the proof identity the
entry's explicit read-only tool names and allows only the test actor and challenge tool on its actor
path.

## Run the hooks

```bash
helm --kube-context '<PROOF_CONTEXT>' upgrade --install substrate '<NEW_CHART_DIRECTORY>' -n ate-system \
  -f '<PRIVATE_STACK_VALUES>' -f '<PRIVATE_CATALOG_VALUES>' --wait --timeout 15m
helm --kube-context '<PROOF_CONTEXT>' test substrate -n ate-system --logs --timeout 10m
```

The three Jobs prove model completion through the stack gateway, the current rollout and MCP tool
inventory of every catalog Deployment, and a completed A2A task with a fresh random value read by
the agent's actual MCP call. The nonce exists in the dedicated ConfigMap and is excluded from the
prompt. The Jobs use certificate verification and log pass/fail without response contents. Run one
`helm test` invocation per release at a time so challenge writers do not race. For additional tools,
allow one more five-minute interval per catalog entry. Successful Helm installation establishes the
release objects. Readiness requires successful test Jobs. Use the absolute probe context and capture
the live evidence described in [STACK-PROOF.md](../../docs/STACK-PROOF.md).

Offline tests run with `python3 tests/test_stack_chart.py`. Set
`STACK_HELM_ARCHIVES` to enable the cached-artifact render test as well.
