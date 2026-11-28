# Provenance of reused work

Work taken from the private `kagent-work-bundles` repository, read only through `gh api` on 2026-11-27 (repository head
`43e0c62a358d`). Only public-safe facts were taken: no hostnames, tenant values, credentials or raw receipts. Each lab
result stays a lab result and is never claimed for the work cluster.

| Bundle folder | Commit read | What was taken | What changed and why |
| --- | --- | --- | --- |
| `kyverno-runtime-permissions-lab` (`LAB-RESULTS.md`) | `dfd2c603a3c3` | Substrate worker capability and `hostPath` requests failed Restricted-style checks in Audit mode (Kyverno 1.17.1, Kubernetes 1.35) | Cited in SEC-010 `Lab evidence` as support for the worker exception; still `not proven`, because no lab applied the namespace label and the versions predate the pins. Porting its admission policies is in BACKLOG |
| `dice-gateway-auth-otel` (`VALIDATION.md`, `AGENT-GATEWAY-POLICIES-README.md`) | `6794c184ef3b` | agentgateway 1.7.0 policy areas (`traffic`, `backend.mcp.authorization`, prompt guards, rate limits); traced gateway, runtime and MCP spans with span events dropped for privacy | SEC-016 cites the receipt as `not proven` (no complete decision log on the pinned kagent and Substrate); SEC-015 and SEC-016 take the policy areas but cite upstream agentgateway docs for every claim |
| `byo-operator-security-review` (`GITLAB-TICKET.md`) | `8e145f31ceed` (already cited at `7a0401b6d676`) | Wildcard justification and bootstrap versus steady-state split | SEC-011 now requires reason, owner and expiry for an exception, forbids `cluster-admin` outright and adds the RBAC good-practice escalation paths from upstream |
| `agent-security-lab` (`evidence/2026-11-25-home-lab.md`) | `7a0401b6d676` (already cited) | The kagent 1.0.1 controller ran with its default authentication | SEC-017 `Lab evidence` (not proven); SEC-009 now cites kagent upstream for the default |
| `policy-governance-safety` (`CHECKLIST.md`) | `35f70ced0c50` | Read-only agents audited for delete, exec, apply, patch and create tools | Informs SEC-014 (high-impact tools in their own approval binding); rule text cites OWASP and kagent, not the checklist |

Older pins seen in these bundles (kagent 1.0.0-alpha17, Substrate 0.6.0-alpha3, agentgateway 1.5.0, Kubernetes 1.35) were
compared with upstream on 2026-11-27: the newest stable releases are kagent v1.0.1, Substrate v1.0.1, agentgateway v1.7.0,
Istio 1.32.0 (replica stays on 1.31.4 to match asm-1-31) and Gateway API v1.7.0, which match `versions.lock.json`. The
lab evidence lines keep the older versions they actually ran.

Source: private work bundles maintained by the platform owner (read-only access), commit
`43e0c62a358d`, read 2026-11-27. Nothing private was copied: no host names, identifiers, credentials, evidence files or
work names.
Citations under `https://example.org/source-bundles` use a placeholder host and retain the source revision and path.

## S10: live map and gateway dashboard

| Bundle folder | What was taken | What changed and why |
| --- | --- | --- |
| `dice-gateway-auth-otel` (`grafana-dashboard.json`, `dashboard.py`) | The dashboard pattern: datasource chosen by a dashboard variable, never a fixed id; a gateway 401 and 403 denial count; a p95 latency from a histogram with `histogram_quantile`; window totals with `increase(...[$__range]) or vector(0)` so a quiet gateway shows 0 rather than "No data" | Its queries use OTel span metrics (`dice_calls_total`, `dice_duration_milliseconds_bucket`) from a spanmetrics collector, and it shows one demo flow. Here the queries use agentgateway v1.7.0's own metrics (`agentgateway_requests_total`, `agentgateway_request_duration_seconds`, `agentgateway_mcp_requests_total`), so no collector is needed, and break everything down per agent and per route. `schemaVersion` moved from 39 to 42, the latest in Grafana v13.3.2. Its Tempo and Loki panels and demo text were left out: they belong to that demo. Names follow the `uk8s-` convention. |
| `dice-gateway-auth-otel` (`VALIDATION.md`) | The reading of the denial codes: in that home-lab run (2026-11-12), missing, invalid, wrong-audience, swapped and expired tokens gave 401 and a wrong subject gave 403. That is why the dashboard keeps 401 and 403 apart and counts 401 by route as well as by agent. | Used as a design input only. It is a different stack and a lab result, so it proves nothing about this dashboard, which stays work-unverified. Its note that the browser render was not run is carried over in spirit: here the dashboard was rendered in a local Grafana, with no data. |
| `agentgateway-1-7-upgrade` | The target version, agentgateway v1.7.0 | Checked against upstream on 2026-11-27: v1.7.0 is still the latest stable release, so the metrics are cited from that tag. |

| `otel-agent-flow` (`ui/index.html`, `ui/app.js`, `ui/style.css`, `DEMO-SCENARIOS.md`, `FRONT-SHEET.md`, `DESIGN.md`) | The connection-graph ideas: a left-to-right SVG of component boxes with a title and a sub-line; nodes that are focusable buttons opened with Enter or Space; edges with an arrow and a hover title; a solid line for what is observed, a dashed one for what has no evidence; moving dashes along an edge for recent traffic, switched off for reduced motion; a legend; a side panel with the selected item's evidence; and the rule that a fixture never pretends to be live ("Fixture mode can only say Fixture replay passed", "A selected scenario never fabricates a span"). | Its map is a fixed set of component roles fed by OTel spans in a served app. Here the nodes and edges are generated from the GitOps files and the live map (each agent, route, JWT policy, skill, tool server, single tool, model route, mesh boundary and KRO lineage), so nothing is hand-placed. It is one static page with a hashed inline script and no server, so it runs offline, in CI and inside MkDocs. Purple became the red, white and black tokens in light and dark. Edge kinds, drift and traffic each have a pattern, shape or text as well as a colour, and traffic dots run on top of the solid line instead of turning it dashed, so traffic is never mistaken for "unverified". Its Substrate, actor and recovery panels belong to that demo and were left out. |

The live map collector has no predecessor: a code search of the bundles for `discoveredTools`, `kubectl get agents` and
`agentgateway_requests_total` found nothing on 2026-11-27. It is new work built on this bundle's own agent map.
Specialist for this file: Agent-friendly repository.

What this bundle took from earlier delivered work, what changed and why. The source is the private repository
maintained by the platform owner, read only through the GitHub API at commit `43e0c62a358d` on 2026-11-27. No
private value (address, host, key, kubeconfig, tenant or account) was copied.

## Replica (scripts/replica)

| Bundle folder | What was taken | What changed and why |
| --- | --- | --- |
| `agent-security-lab` (`scenarios/gateway-istio-native.yaml`, `scenarios/agent-gateway-route.yaml`) | The agentgateway `AgentgatewayParameters.spec.istio.enabled` pattern with `sidecar.istio.io/inject: "false"` on the proxy pod, so the gateway joins the mesh natively | Built independently here first, when the injected sidecar crash-looped on ports 15020 and 15021, then confirmed against the lab. Added an explicit `caAddress` for the revisioned istiod, a ClusterIP Service, `uk8s-` names, and a Gateway that accepts routes only from `uk8s-agents` |
| `agent-security-lab` (`mesh-check.sh`, `gateway-mtls-check.sh`) | The mTLS proof: the destination sidecar's `istio_requests_total` with `connection_security_policy="mutual_tls"` and the exact source and destination principals must rise for the call; plaintext from outside the mesh must be reset under STRICT | Read through `pilot-agent request` instead of a port-forward; added a meshed caller that is not the gateway (403 from the default-deny policy) and a separate NetworkPolicy layer check, so each control is shown on its own |
| `agent-security-lab` (`agent-gateway-setup.sh`, `agent-gateway-check.sh`) | Wait for the AgentgatewayPolicy's `status.ancestors` conditions `Accepted` and `Attached` at the current generation; pass the bearer token to `curl` in a config file so it never appears in a process list | The lab used Kubernetes service-account tokens and a self-signed TLS listener in `kagent`. The replica has its own RSA test issuer (in-cluster Secret, inline JWKS), a route-audience and subject authorization rule, and stays out of `kagent` |
| `agent-security-lab` (`versions.env`, README) | Istio 1.31.4 and agentgateway v1.7.0 as the lab-exercised pair | Rechecked upstream on 2026-11-27: Istio 1.32.0 is out, but agentgateway 1.7.x supports Istio 1.23 to 1.31, so 1.31.4 stays (see [versions.lock.json](../versions.lock.json)). The lab pinned Substrate 1.0.0 and Gateway API 1.6.0; this cluster runs Substrate v1.0.1 and Gateway API v1.7.0 CRDs, recorded as outside agentgateway's published matrix |
| `agent-security-lab` (README boundaries) | The lab's open points: kind NetworkPolicy enforcement not established, controller reachable around the gateway | NetworkPolicy enforcement is now shown on this kind cluster by `smoke.sh`. The controller point still holds and is in [BACKLOG.md](../BACKLOG.md) |
| `agent-traffic-encryption-review` | The hop-by-hop framing: caller to gateway, gateway to agent, agent outbound | The smoke records which hops are protected here: caller to gateway is HTTP over a port-forward (no TLS front door), gateway to agent is Istio mTLS with the gateway's SPIFFE identity |
| `dice-gateway-auth-otel` (`grafana-dashboard.json`, `VALIDATION.md`) | Read; not taken yet | Grafana is deployed without data sources. Wiring OTel traces and that dashboard is in [BACKLOG.md](../BACKLOG.md) |

The earlier factory attempt in `agent-platform-standards-cluster` (branch `factory/agent-platform-standards-s8-fix1-base`)
was read: its deterministic model fixture idea led to the model-free `uk8s-hello`; its separate-cluster bootstrap was not
used, because the replica must live on the existing cluster.

What M4 reused from the platform owner’s private work bundles at commit
`43e0c62a358d` (2026-11-27), checked 2026-11-27. No private value was copied; every environment value here is a
placeholder. Specialist: Upstream researcher; GitOps and naming.

| Bundle folder | What was taken | What changed, and why |
| --- | --- | --- |
| `secure-kro-native-owner-form` | The idea: one owner YAML, a kro `SecureAgent`, becomes native kagent resources on Substrate. The kagent field shapes for MCP grants (`mcp.server.kind: RemoteMCPServer`, `tools` by name), the refusal of an empty per-server tool list ("native kagent can interpret them as all operations"), immutable intent fields, and Agent `readyWhen` on conditions at the current `observedGeneration`. | kagent 1.0.0-alpha17 to 1.0.1 and kro 0.9.4 to 0.10.0 (upstream newest stable, [docs/KRO.md](KRO.md)). The fixed one-agent catalog, written as long CEL `validation` strings, became pattern, enum and `listType` markers, so any team can ask for any granted tool and the offline renderer can reproduce the check. Names follow `uk8s-<team>-<purpose>`. The RGD now creates the per-agent namespace, route, JWT policy, tool authorization, mesh and network policies that the lab left to a shared platform baseline. The front door, approval record and Golden verification Job were not taken (BACKLOG.md). |
| `secure-kro-standalone-agentgateway` | The no-Substrate Deployment shape for the older estate; one HTTPRoute and one `AgentgatewayPolicy` per instance with `jwtAuthentication` `mode: Strict` and an authorization rule `jwt.sub in [...]` built from JSON; `readyWhen` on route `parents` and policy `ancestors`; `automountServiceAccountToken: false`; a cluster-scoped request API; checking resource ids against kro's reserved words. | Each agent gets its own audience instead of one shared gateway audience (KRO-003). Authorization uses `action: Allow`, as in this bundle's templates and SEC-003, instead of `Require`. The reserved-word list was re-read from kro v0.10.0 `pkg/graph/validation.go`, which added `graphengine`. The route lives in the agent namespace. The facade, approval ConfigMap and Golden Job were not taken. The Deployment is the kagent 0.9 Declarative Agent from `templates/secure-0.9`, not a custom runtime image. |
| `secure-byo-agent-composition` | The split between what the owner request creates and what the platform must already provide (Gateway, policies, credentials), used for the prerequisites in [docs/KRO.md](KRO.md). | Nothing copied: its renderer, HostedAgent controller and Kyverno policies are outside M4. |
| `agentgateway-1-7-upgrade` | Confirmation that the v1.7.0 policy fields the RGDs use (`jwtAuthentication`, `authorization`) keep the existing strict JWT contract, and that tag `v1.7.0` resolves to commit `26f5aebe99a3`. | None: the pin already matched `versions.lock.json`. The MCP backend fields were read from upstream `agentgateway_backend_types.go` at `v1.7.0`. |
| `kagent-a2a-eval-pipeline` | The agent team: Assay (tests an agent before it ships), Warden (signs off a finished run), Lookout (one advisory merge request note, its seven read-only GitLab tools) and the Sentinel investigator's six read-only Kubernetes tools, for the examples. | Renamed to `uk8s-` platform names; the tool servers became `uk8s-gitlab-review-mcp` and `uk8s-kubernetes-readonly-mcp`. Assay and Warden got only read-only Kubernetes tools; their real pipelines are not modelled. |
| `byo-sentinel-whisky` | Sentinel as a team member with a read-only investigator. | Only the name and role; no content copied. |
| `secure-kro-classic-kagent`, `agent-platform-four-crds` | Listed in the reuse map; read only for orientation. | Not used: their demos, four-CRD operator and Skill or KnowledgeBase CRDs are outside M4. |

Lab claims in those bundles (for example the native Golden run of 4 November 2026 on kro 0.9.4) are not carried over:
nothing in M4 has run on a cluster.

## Review gate (tools/review, skills/review-agent-pr)

Read only from a local checkout of `kagent-work-bundles` at commit `f39700b1c152`, folder
`kagent-a2a-eval-pipeline/lookout`, on 2026-11-27. Nothing private was copied.

| File read | What was taken | What changed and why |
| --- | --- | --- |
| `lookout_review.py` | Send the reviewer agent a pointer only (project, change number, head commit) over A2A, never the diff; the prompt says the change's own text is untrusted data; advisory exit 0 unless `--strict`; keep a run record, not the raw receipt | `tools/review/ask_reviewer.py` adds the gate's verdict and rule IDs to the pointer so the reviewer starts from the deterministic findings, skips cleanly when no endpoint is set, refuses a non-https endpoint, and needs no kagent-specific client (one plain A2A `message/send`). Lookout's check that a note was actually posted is not carried over: here the reviewer writes `review.md`, and the gate, not the reviewer, decides the merge. |
| `ci/lookout.gitlab-ci.yml` | Merge request pipelines only, skip Draft and WIP titles, one review per merge request with `resource_group`, `allow_failure: true`, `interruptible`, a 10 minute timeout, a short-lived run-record artifact | The `agent-review-advisory` job in `.gitlab-ci.yml` keeps all of these, and runs only when `REVIEW_AGENT_URL` is set and after the blocking `agent-review` job. Lookout had no deterministic gate in front of it; that gate is new here. |
| `README.md`, `DESIGN.md` | The reviewer is advisory and a human reviews after it | Kept as REV-007: the reviewing agent never approves a failing gate and never claims a control is proven when it is only upstream-recommended. |
## Lab proof (2026-11-27)

| Reused | From | Changed |
| --- | --- | --- |
| RS256 test issuer `scripts/kro/lab/jwt.py` | `scripts/replica/jwt.py` of the cluster-replica work (commit `c50c748`) | Copied unchanged apart from the docstring. |
| Smoke technique: port-forward to the gateway, tokens in private temporary files, one PASS or FAIL line per check, a before/after snapshot of protected namespaces | `scripts/replica/smoke.sh` and `evidence/replica-smoke.md` | Probes moved to `scripts/kro/lab/probe.py` for A2A v1 and MCP; snapshot by uid in `scripts/kro/lab/snapshot.sh`. |
| Audience bound in the authorization rule so another audience is 403 (SEC-008) | the replica's `uk8s-hello-auth` policy | Generated per SecureAgent from `spec.audience` and `spec.callers`. |
| Gateway on the existing agentgateway class | the replica's `gateway.yaml` | Created by a kro LabPlatform instance, outside the mesh (the replica's istiod discovers only its own namespaces). |
| A2A v1 call shape (`SendMessage`, `A2A-Version: 1.0`, `/agents/<ns>/<agent>/`) | the earlier kagent-lab smoke script | Used for the agent route rewrite and probe.py. |

Lab-proven means shown on the factory's kind cluster on that date ([evidence/kro-prove.md](../evidence/kro-prove.md));
nothing here is a claim about the work cluster.


## Cluster rebuild (cluster/, docs/CLUSTER.md)

Built offline on 2026-11-27. The base-lab logic was read from the private kagent lab scripts (factory project
`kagent-lab`, its kind lab folder, files `up.sh`, `agw.sh`, `smoke.sh`, `scripts/agentgateway.sh`,
`scripts/kagent-cli.sh`, `values/kagent.yaml`, `manifests/gateway.yaml`, `kind-config.yaml`, `versions.env`,
`README.md`, as of 26 Nov 2026). Nothing private was copied: no host names, addresses, key names, secrets paths,
provider endpoints or model names. Every environment value is a `<PLACEHOLDER>` in `cluster/settings.example.env`.
Work bundles were read from the local read-only reference copy `~/factory/reference/kagent-public`
(`SOURCE.txt`: commit `e53b448b`, branch `feat/postgres-mcp-token-budget`, copied 2026-11-27T22:02:19Z from the
MacBook; the copy can include uncommitted Mac-only work, none of which was used here).

| Source | What was taken | What changed and why |
| --- | --- | --- |
| kagent lab `up.sh` | Create the kind cluster with the pinned node image and the kind config, put the user's current context back, the Docker 29 node DNS fix and CoreDNS restart, the key piped through `jq -Rs` into a Secret, the pinned kagent CLI given a one-context temporary kubeconfig and the key only in its environment, skip the install when the four releases are at the pins and an inputs checksum matches, the hello Agent | Steps became named functions with `--from`/`--only`; the key comes from `MODEL_API_KEY` instead of a secrets file and is removed from the script's environment at once; the DNS fix writes only when the node's file differs and restarts CoreDNS only then (the lab rewrote and restarted every run); resolvers come from settings, not hard-coded public addresses; the inputs-checksum idea is generalised to a marker per step; the pre-1.0 refusal is documented as a trap rather than coded, because a rebuild starts from nothing |
| kagent lab `scripts/agentgateway.sh` | Gateway API CRDs at the pin, then the `agentgateway-crds` and `agentgateway` releases, each skipped when deployed at the pin | Versions from versions.lock.json; Gateway API v1.7.0 instead of the lab's v1.5.0 (docs/CLUSTER.md, "Pins") |
| kagent lab `scripts/kagent-cli.sh` | Download the CLI next to its destination, verify the sha256 before it is ever run, `KAGENT_CLI` as an unverified override with a notice | The checksum moved into versions.lock.json (`kagent.cli_sha256_linux_amd64`) |
| kagent lab `manifests/gateway.yaml`, `values/kagent.yaml` | The model path: Gateway `ai-gateway`, an AgentgatewayBackend with TLS and the key Secret, an HTTPRoute, and kagent's base URL pointing at the gateway with `apiFormat: chatCompletions` | Provider-specific names, host, path and model became placeholders and generic names (`model`, `model-api-key`, `/model`); UNTESTED under these names |
| kagent lab `smoke.sh` | Releases at the pins before the agent is called, A2A v1 to `/agents/kagent/hello-substrate/`, the token-usage count must rise | Model name from settings; the request body built with `jq`; one PASS line per check |
| kagent lab `README.md` | The known traps | Rewritten without host or network details in docs/CLUSTER.md, "Known traps" |
| kagent lab `kind-config.yaml` (itself from upstream kagent `scripts/kind/kind-config.yaml`) | The feature gates and runtime config Substrate needs | Unchanged apart from an unquoted key the bundle's YAML reader accepts |
| reference copy, `work-agent-bundles/agent-security-lab` (`lab.sh`) | `verify_target`: the kubeconfig entry must reach the same API server and CA as `kind get kubeconfig`; refuse to replace an existing cluster; destroy only after an explicit flag for that exact cluster; `K`/`H` arrays with an explicit context | Applied to every build and to `destroy.sh`, with `--context` on each call (its `kind get kubeconfig` pipe had none); its `--apply`-per-step style became one idempotent command with markers |
| reference copy, `work-agent-bundles/agent-substrate` (`scripts/install-substrate.sh`, `teardown.sh`) | Read for orientation only | Not used: it creates and deletes clusters without a one-cluster guard |
| `scripts/replica` (this repository) | Called as the `replica` step with `REPLICA_CONTEXT=kind-<CLUSTER>`; its smoke test in the `smoke` step | Not changed; already takes the context explicitly |
| `scripts/kro` (this repository, and the kro proof work in progress) | `install.sh` as the `kro` step, `lab.sh` as the `platform` step when present, `prove.sh` with the five agents in the `smoke` step, the lab settings file as the template for a per-cluster kro settings file | Not changed; `rebuild.sh` refuses when `install.sh`'s kro version differs from the lock |
## Attack control evidence

The offline inventory uses this clone's replica and kro receipts and the earlier
`agent-security-lab` scenario summaries above. The STRICT transport case follows the
destination-sidecar and positive-control pattern recorded there. The route, audience
and MCP scope follow the kro receipt and the SecureAgent owner requests in this clone.

The local reuse map identifies `secure-byo-demo-showcase` and
`secure-agent-technical-demos`. This pass used the reuse map for orientation and
the documented `secure-byo-agent-composition` controller boundary evidence already
cited in SEC-009. The underlying secure demo files were unavailable offline.
The local GLM case proposal informed the inventory and was filtered against this
clone's receipts. No raw scenario files or new lab evidence were imported.

## Attack runner

| Source | What was taken | What changed and why |
| --- | --- | --- |
| `scripts/replica/smoke.sh` (this repository) | The probe pod's Python check (http status, reset, timeout), the plaintext and meshed probe pods, the destination sidecar stats read with `pilot-agent request GET stats` | Probes live in their own `uk8s-attack-probe` namespace that the runner creates and deletes; the network path is never opened, so mesh cases skip when no NetworkPolicy admits the probe; counters use `rbac.denied` and TLS counters instead of `istio_requests_total` |
| `scripts/kro/prove.sh`, `scripts/kro/lab/probe.py`, `scripts/kro/lab/jwt.py` (this repository) | Settings file keys, the port-forward to the gateway, the A2A v1 `SendMessage` body and `A2A-Version` header, the MCP initialize, initialized and `tools/call` sequence, the RS256 kid and signing with `openssl dgst`, the server-side dry runs of a SecureAgent without tools and with a wildcard tool | Tokens are minted in memory and handed to curl on stdin instead of files; the dry runs use a renamed request with the unmodified request as the positive control |
| The local GLM case proposal (`glm-redteam-cases.md`, 30 cases) | `alg: none`, tampered payload and HS256 key-confusion forgeries, the retired-key replay, the oversized body and the requirement that a refusal be shown by a log line, not only a status | Added as AT-06 and AT-08; the tampered payload became AT-05's invalid-signature method; the oversized body is a JSON-RPC `GetTask` so no model call is made |
| `evidence/mesh-tls.md`, `scripts/replica/tls.sh`, `scripts/replica/tls-checks.sh`, `scripts/kro/lab/mesh-probes.yaml` (this repository, mesh and TLS hardening) | The HTTPS listener on 8443 with the lab CA from `tls.sh ca-cert` and `--resolve` to the port-forward, the 301-only HTTP listener, the replica labels (`app.kubernetes.io/name`), the hop table (plain-HTTP hops to the kagent controller and the JWKS fetch, the worker's atunnel ports outside capture) | The runner verifies TLS with `--cacert` for every gateway call; it does not open NetworkPolicy paths as `mesh-probes.yaml` does, so it uses the access log of whichever meshed target the probe namespace can already reach |
| The gateway's own access log on the lab cluster, read on 2026-11-27 | The `http.status`, `reason=JwtAuth` and `reason=Authorization` fields with `error` text and `trace.id` | Used as the decision source; only selected fields are kept in reports |
## Observability (scripts/observability, 2026-11-27)

Read only. Local reference copy `~/factory/reference/kagent-public` (`SOURCE.txt`: commit `e53b448b`, branch
`feat/postgres-mcp-token-budget`, copied 2026-11-27T22:02:19Z from the MacBook; its README says it includes uncommitted
Mac-only work, so these folders may not match any pushed commit). No hostnames, tenant values or credentials were taken.

| Bundle folder | Source | What was taken | What changed and why |
| --- | --- | --- | --- |
| `dice-gateway-auth-otel` (`grafana-dashboard.json`, `VALIDATION.md`) | Not in the local reference copy; reused as already recorded above (read through `gh api` at `6794c184ef3b`), not re-read | The Grafana and OTel pattern: a datasource chosen by a variable, window totals with `increase(...[$__range]) or vector(0)`, p95 with `histogram_quantile`, 401 and 403 kept apart, an OTel collector that feeds Tempo and derives span metrics for Prometheus | Here the collector, Prometheus and Tempo are pinned to the newest releases (v3.16.0, 0.166.0, 3.1.1) and run in the mesh with identity-based AuthorizationPolicies; the dashboards break down by real gateway `route`, not demo span names |
| `secure-byo-agentgateway-jwt-otel-amendment` (`OTEL-INTEGRATION.md`) | Local reference copy, folder `work-agent-bundles/secure-byo-agentgateway-jwt-otel-amendment` | Gateway telemetry through a Gateway-scoped `frontend.tracing` policy with a ReferenceGrant to the collector Service; metadata-only traces (no headers, tokens, bodies); verify traces and metrics separately; "creating a first partial Ingress or Egress policy can isolate traffic that previously worked" | Applied to agentgateway v1.7.0 on the lab (the amendment read v1.5.0). The isolation warning is exactly what the first up.sh got wrong for four minutes (evidence/observability.md, "Incidents"); up.sh now follows it and a test guards it |
| `otel-agent-flow` (`kagent1-telemetry-values.yaml`, `NATIVE-KAGENT-OTEL.md`) | Local reference copy, folder `work-agent-bundles/otel-agent-flow` | The kagent 1.x Helm values for OTLP export (`otel.exporter.otlp.endpoint`, traces and logs on, message content and raw API bodies off) | Not applied: the `kagent` release is in a protected namespace. Recorded as a finding in docs/OBSERVABILITY.md and BACKLOG.md |
## Mesh and gateway TLS (2026-11-27)

Source of the reused work: the local reference copy `~/factory/reference/kagent-public` (read only), whose
`SOURCE.txt` records commit `e53b448b` on branch `feat/postgres-mcp-token-budget`, copied 2026-11-27T22:02:19Z from the
MacBook; the folders below are committed work bundles, not the Mac-only agents.

| Reused | From | Changed |
| --- | --- | --- |
| Lab certificate for the caller-to-gateway hop, checked with an unrelated CA failing | `work-agent-bundles/agent-security-lab` (`agent-gateway-setup.sh`, `README.md`: a seven-day self-signed lab certificate in a private directory) | A lab CA kept only as the in-cluster Secret `uk8s-pki/uk8s-lab-ca` signs 90-day serving certificates; no key file outlives `scripts/replica/tls.sh`; the checks add name mismatch, TLS version, plain HTTP refused and an HTTP listener that only redirects (`scripts/replica/tls-checks.sh`). |
| "Substrate workers are not assumed to be in the mesh"; the egress gateway sidecar failed readiness with address-in-use | `work-agent-bundles/agent-security-lab/evidence/2026-11-25-home-lab.md` | Tested instead of assumed: the worker (not the egress gateway, which is in a protected namespace) runs with a sidecar once Pod Security and istiod discovery allow it; the atunnel ports stay outside capture and are listed (MSH-008). |
| agentgateway's own Istio integration (`istio.enabled`, `caAddress`) so the gateway proxy originates mTLS | the replica's `gateway.yaml` (cluster-replica work) | Also on the KRO lab platform gateway; MCP targets now select Services, because a static host target got plaintext. |
| Destination sidecar counters as the proof of an mTLS hop | `scripts/replica/smoke.sh` (`istio_requests_total{connection_security_policy="mutual_tls"}`) | Extended to `istio_tcp_connections_opened_total` for the MCP port, whose `appProtocol` Istio treats as TCP. |
| Mesh-every-hop gap list | `~/factory/state/scotty/gap-review-2026-11-27.md` and the reuse map's UPDATE section (`agent-security-lab`, `kagent-agentgateway-tenant-isolation`, `secure-byo-agentgateway-jwt-otel-amendment`) | The tenant-isolation and JWT/OTel bundles were read for the gateway and JWT pattern; nothing was copied from them. |

New in this bundle: label-based istiod discovery (`uk8s.io/mesh=enabled`), `scripts/replica/mesh-check.sh` and its
stubbed test, the MSH-011 manifest rule and drift live check, and the JWKS port exception for agentgateway's controller.
Evidence: [evidence/mesh-tls.md](../evidence/mesh-tls.md). Nothing here is a claim about the work cluster.

## Hardening2: admission and the break-in findings (2026-11-28)

Read only, from the local reference copy `~/factory/reference/kagent-public` (`SOURCE.txt`: commit `e53b448b`,
copied 2026-11-27T22:02:19Z). Nothing was copied verbatim.

| Reused | From | Changed |
| --- | --- | --- |
| A bad policy fixture beside the healthy one, and recovery proven by a real admission answer rather than by reading the policy | `work-agent-bundles/kyverno-application-specialist` (`README.md`, `fixtures/`) | ValidatingAdmissionPolicy instead of Kyverno (no new component); every bad and good manifest goes through a server-side dry run (`scripts/admission/check.py`), nothing is created. |
| "Actual discovered tools, not labels or descriptions" as the definition of done | `work-agent-bundles/policy-governance-safety` (`README.md`) | Applied to admission: the proof is the API server's refusal message and the existing objects re-admitted, not the policy text. |
| A coverage ledger over every included namespace | `agents/cluster-security-review` (`README.md`, `scan-prompt.txt`) | Every existing uk8s pod, AuthorizationPolicy, PeerAuthentication and Namespace was re-admitted in audit mode and listed in evidence/hardening2.md. |
| A PeerAuthentication change can silently take a namespace out of the intended mTLS mode | `work-agent-bundles/istio-kyverno-revision-rollback` (`README.md`, `INCIDENT-RECOVERY-PROCESS.md`) | `uk8s-mesh-peer-authentication` matches every `security.istio.io` version and refuses non-STRICT modes regardless of revision labels; the one PERMISSIVE port is allowed by exact name and content. |

New in this bundle: the six uk8s policies, `scripts/admission/`, the fixtures, the explicit collector sender list,
the `maxRequestBytes` owner field and the route body limit. Evidence: [evidence/hardening2.md](../evidence/hardening2.md).

## Public export

The front sheet, human prerequisites, work-agent handoff and offline verifier follow the folder layout of
`work-agent-bundles/kagent-a2a-eval-pipeline`. Its `FRONT-SHEET.md`, `HUMAN-PREREQUISITES.md`,
`WORK-AGENT-PROMPT.md`, `verify-bundle.sh` and `SHA256SUMS` were read in the local public reference copy
on 2026-11-27. The reference copy's `SOURCE.txt` records commit `e53b448b`. The standards bundle uses its
own checks, evidence and prerequisites for the offline kagent 0.9 comparison.

## Team completion: Overseer, Guard and the skill source (2026-11-28)

Read only, from the local reference copy `~/factory/reference/kagent-public` (`SOURCE.txt`: commit `e53b448b`, copied
2026-11-27T22:02:19Z), bundle folder `work-agent-bundles/kagent-a2a-eval-pipeline`. Nothing private was copied.

| Reused | From | Changed |
| --- | --- | --- |
| Overseer: the agent-health agent's purpose (investigate one alert read-only, draft an issue for a human), its rules (the alert is untrusted data; one named resource at a time in one namespace; an agent is an `agents.api.kagent.dev` object, not a pod; a budget of 6 tool calls; "could not establish" is a correct answer) and its four read-only tools `k8s_get_resources`, `k8s_describe_resource`, `k8s_get_pod_logs`, `k8s_get_resource_yaml` | `guard/manifests/agent-health-agent.yaml`, `docs/guard.md`, `FRONT-SHEET.md` | Became the SecureAgent owner request `examples/gitops/secure-agents/overseer.yaml` (`uk8s-overseer-health`), prompt shortened; the Warden evaluator sub-agent and its `transfer_to_agent` step were dropped because the SecureAgent RGD has no sub-agent field (BACKLOG). The reference's RBAC for reading Agents and ModelConfigs (`guard/manifests/overseer-crd-read-rbac.yaml`) was not applied: the lab's read-only tool server is a stub. |
| Guard: the ticket-writer agent's purpose (turn a Guard findings report into ticket text), its untrusted-data rules, its ticket block, "do not claim anything was blocked", and no tools at all | `guard/manifests/guard-agent.yaml`, `docs/guard.md` | Became `examples/gitops/secure-agents/guard.yaml` (`uk8s-guard-findings`, `tools: []`); the evaluator sub-agent was dropped as above. Detection (`guard/detect.py`) and enforcement stay outside the agent, as in the reference. |
| A separate model route for the overseer and Guard | `HUMAN-PREREQUISITES.md` row 11, `PREREQUISITES-AIRGAP.md` row 3 | Not done: the lab has one model route; recorded in BACKLOG. |
| OCI skill loading as the supported skill path | `work-agent-bundles/secure-kro-native-owner-form/README.md` ("The live Golden Job loaded both native OCI skills") | Proven again on kagent 1.0.1 with Substrate: atelet pulls the digest-pinned image outside the sandbox and the runtime reads `source.path` from the mounted artifact. The image is built here, reproducibly, by `scripts/kro/lab/skills_oci.py` and served read-only in the mesh (`scripts/kro/skills.sh`); nothing was copied from the reference's content builder. |

Evidence: [evidence/team-complete.md](../evidence/team-complete.md).

## Assurance baseline (2026-11-28)

[ASSURANCE.md](ASSURANCE.md) was compiled offline from the rule text and committed primary
receipts. The November 27 read-only gap review was a historical snapshot. The evidence basis
for later results is the [mesh/TLS receipt](../evidence/mesh-tls.md), [admission and gateway
hardening](../evidence/hardening2.md), [observability receipt](../evidence/observability.md),
[seven-agent re-run](../evidence/team-complete.md), and the 28 November 02:40 UTC [attack JSON](../evidence/attack-results.json)
and [rendered report](../evidence/attack-results.md). The original [replica smoke](../evidence/replica-smoke.md)
and [Kro proof](../evidence/kro-prove.md) establish the earlier topology and outcomes. The
[design decisions](DECISIONS.md) and direct-run records give implementation context. Rule
citations to older external labs are identified as such. This review did not retrieve them
or run cluster probes.

The [David summary](SUMMARY-FOR-DAVID.md) and [prioritized backlog](../BACKLOG.md) carry
the decision and proof gaps. The offline assurance checker uses the same definition parser
as the bundle checker. It can enforce coverage and status consistency. Reviewers still
verify transport boundaries, scope and evidentiary sufficiency.

## Proof-honesty fixes (2026-11-28)

Nothing new was reused from the work bundles for the final-review proof fixes. The derived audience and the
`uk8s-secure-agent-identity` policy follow the existing pattern of the uk8s admission policies
(`policies/admission/uk8s-admission.yaml`: Kubernetes ValidatingAdmissionPolicy, Deny binding). The plaintext-to-TLS
check reads the first bytes of the reply as a TLS record (RFC 8446 section 6, alert level and description); the MCP
refusal is agentgateway v1.7.0's observed answer (HTTP 400, JSON-RPC -32602 "unknown resource"), recorded in
[evidence/kro-prove.md](../evidence/kro-prove.md).

## Admission review fix: worker provenance and mesh baseline (2026-11-28)

No code was copied. The policies extend this repository's own `policies/admission/uk8s-admission.yaml`
(hardening2). Sources read: Kubernetes ValidatingAdmissionPolicy reference (v1.37, `request.userInfo`,
`oldObject` on DELETE, `namespaceSelector` semantics), https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/,
checked 2026-11-28; Istio AuthorizationPolicy and PeerAuthentication references (root namespace semantics, source
fields), https://istio.io/latest/docs/reference/config/security/authorization-policy/, checked 2026-11-27. The
controller identities, owner chain, worker arguments and image digest were read from the lab cluster (read only)
and are recorded in [evidence/review-fix-admission.md](../evidence/review-fix-admission.md).

## GitLab tool server (2026-11-28)

Read-only lookups of the official GitLab documentation and the candidate projects on 2026-11-28; nothing private was copied.

| Option | Finding | Decision |
| --- | --- | --- |
| GitLab's official MCP server (`https://<host>/api/v4/mcp`, generally available in GitLab 19.5, Free tier since 19.2) | Accepts only OAuth or a **fine-grained** personal access token with the MCP tool resource; legacy personal, project and group access tokens are rejected even with `api`. No read-only mode or tool restriction is documented (toolsets chosen by a request header, each tool checks the user's permissions). It is a remote endpoint on gitlab.com, so it cannot run behind the platform's mesh, STRICT mTLS and default-deny like the other tool servers. | Not used: the token David provided is a legacy personal access token, and the endpoint has no server-side read-only guarantee. Revisit when a fine-grained `read_api`-equivalent token exists and the platform can front a remote MCP endpoint (BACKLOG RT-06). |
| `@zereight/mcp-gitlab` (open source, MIT, the GitLab MCP server most used with MCP clients; npm, source on GitHub) | Version 3.0.0 has a strict `GITLAB_PERMISSION_MODE=readonly` (write tools are not registered), toolset selection (`GITLAB_TOOLSETS`), a deny pattern, streamable HTTP that refuses to start with server-side credentials unless a bearer is required (`STREAMABLE_HTTP_AUTH_TOKEN`), and a DNS-rebinding host check. Its container image is published only under a personal Docker Hub account (`zereight050/gitlab-mcp`), not a verified publisher or ghcr.io. | **Chosen**, built locally rather than pulled: `scripts/real-tools/gitlab-image` installs version 3.0.0 from the npm registry with `npm ci --ignore-scripts` against a committed `package-lock.json` that pins the server (sha512 `JD5G/k1Z…`, the value the registry publishes, checked again by `build.sh`) and all 149 dependencies by version and sha512 integrity, on the official `node:22.21.1-alpine3.23` image pinned by digest, run as UID 65532. The image is loaded into the kind node and referenced by its index digest; it is never pushed. 3.0.0 is the release the project itself recommends pinning; 3.1.0 was two days old. |

What changed from the server's defaults and why: read-only permission mode; the `core` toolset only and `discover_tools`
denied (no runtime expansion); version check off (no egress to the npm registry, which the egress policy would refuse
anyway); bearer from a Secret that only the gateway also holds; allowed Host names set to the gateway's public name and
the Service names (agentgateway forwards the client's Host; lab finding). The Lookout grant row's four tool names were
checked against the live `tools/list` and match. Evidence: [evidence/gitlab-tool.md](../evidence/gitlab-tool.md).
