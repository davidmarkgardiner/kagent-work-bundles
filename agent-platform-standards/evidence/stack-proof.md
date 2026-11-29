# Live stack proof on a fresh cluster (28 Nov 2026)

Builder: direct run `stack-live` (branch `direct/stack-live`). Cluster: kind `uk8s-stack-proof`, created for this
proof beside another builder's cluster (alias `lab-b`) on a lab VM (that cluster and its containers were never
touched), claimed in the lab registry, **destroyed at 12:27 UTC** with `cluster/destroy.sh`. Versions from
`versions.lock.json`: kind node v1.37.0, Gateway API, agentgateway v1.7.0, kagent 1.0.1, Substrate v1.0.1, Istio
1.31.4 (revision 1-31), kro v0.10.0. The model key went only over ssh stdin into the rebuild process environment; no
key, token or certificate is in this report, the logs or the repo. Short-lived lab JWTs were minted from the proof
cluster's own issuer key and the VM's private working files were removed after the run.

The script brought up the base stack from an empty kind cluster in 16 minutes through the agents step.
Smoke passed after fixes. Break-in was incomplete (36 PASS, 0 FAIL, 3 INCONCLUSIVE, 8 SKIPPED).
Connectivity recorded 341 PASS, 39 FAIL, 15 INCONCLUSIVE and 2 SKIPPED. The run demonstrated front-door
authorization, catalog admission, catalog worker startup, and the kill switch's worker scale-down and
ingress refusal. The umbrella Helm install and tests, catalog self-test and native outbound tool call
still need a successful run.

## Results by step

| Step | Result | Evidence |
| --- | --- | --- |
| 0. Offline reconcile (catalog x RT-01) | **PASS** | `bash factory/checks.sh` exit 0 at 3b39c51: 767 tests, 1 skipped, `check_bundle: OK`. The catalog entry's namespace replaces the RGD's RT-01 CEL default (no nested CEL); an owner cannot name a namespace (live: `strict decoding error: unknown field "spec.tools[0].namespace"`). |
| 1. Stack from nothing, one script | **PASS** (after 6 fixes) | `cluster/rebuild.sh --prove-as uk8s-stack-proof`, first run 11:37:47 to 11:53:48 UTC (16 min 1 s) through `agents`, all seven SecureAgents ACTIVE about 12 min after `kind create`. Smoke then failed on defects D2 to D5 (below); after the fixes `--from tools` and `--from smoke` ran every step: tools 0 failures, smoke all suites PASS (278 PASS lines, 0 FAIL), attack exit 3 (inconclusive, see step 8). |
| 2. `helm test` of the umbrella chart | **INCONCLUSIVE (not installed)** | Staged live from the eight pinned upstream archives (`prepare.py`, pulled on the VM), `helm template` rendered 125 objects. Every chart-owned object (31: Gateway, routes, policies, backends, readiness Jobs, test Agent, RemoteMCPServer) was **accepted by a server-side dry run** against the live CRDs, except the expected missing namespace and the ModelConfig that the kagent CLI install already owns. The release itself was not installed: on one cluster it collides with the rebuild-installed kagent/Substrate/agentgateway, and its prerequisites (Postgres with client certificates, Substrate signer pools and CAs, HTTPS stack gateway certificate, readiness JWT) are not scripted anywhere (STACK-01). |
| 3. Install the catalog | **PASS** (on the rebuilt stack, after removing the legacy graph) | `scripts/catalog/install.sh`: gate passed, 3 catalog ConfigMaps, admission index, `uk8s-grant-matrix` and identity policies, catalog RGD Ready; `uk8s-grant-matrix` type checking 0 warnings. The legacy SecureAgents, RGD, its CRD and its two VAPs had to be deleted first (D7). |
| 3a. Catalog admission (server dry runs) | **PASS** | Unknown model refused (`model selection must be a reviewed catalog entry`), unknown skill (`skills must be reviewed catalog entries`), unknown tool entry and a tool outside the matrix (`every tool must exist in the reviewed catalog entry and the agent's grant matrix`), owner-chosen namespace (strict decoding); the real request accepted. |
| 4. Agent from the catalog by name | **PARTIAL: agent up, self-test FAIL** | `uk8s-overseer-health` (names only: model `general`, skill `uk8s-cluster-health-triage`, tool entry `kubernetes-readonly` with `k8s_get_resources`, purpose text) applied 12:22:39; WorkerPool 1/1 and worker pod 2/2 Running within 9 s; self-test Job created by kro in `uk8s-stack-checks`, `status.selfTest=Pending`. The Job reached the agent route but every attempt was **401** at agentgateway: the self-test issuer's JWKS (the API server's service-account JWKS over HTTPS) cannot be fetched by the agentgateway controller (`x509: certificate signed by unknown authority`, retried 20 times). The agent's task through the front door ended `TASK_STATE_FAILED`: the catalog requires an HTTPS model gateway and the rebuilt stack's model route is HTTP only (D8). |
| 5. Front door | **PASS** | Istio ingress (pinned chart, dedicated `uk8s-ingress`), `templates/stack/frontdoor.yaml.tmpl` after fix D9, to the platform gateway's HTTPS listener. Through `port-forward` with SNI and Host pinned: no token **403 at Istio** (`rbac_access_denied_matched_policy ... uk8s-stack-frontdoor-deny-unauthenticated`), token signed by an unknown key **401 at Istio** (`Jwks doesn't have key to match kid`), valid token for another audience **403 at agentgateway** (Istio log `via_upstream`, gateway log `authorization failed`), correct token **200 TASK_STATE_COMPLETED in 2 s** (hello), a valid token on a non-`/agents/` path **403 at Istio**, untrusted CA **curl exit 60**. Lab adaptation: the RequestAuthentication carried the issuer's JWKS inline, because istiod cannot reach the lab JWKS endpoint (D10). |
| 6. Kill switch | **PASS for worker scale-down and ingress refusal** | `spec.enabled=false` at 12:25:22: WorkerPool 0/0 and `status.selfTest=Disabled` within 1 s, self-test Job removed, agent and MCP route policies `matchExpressions == ["false"]`, the front-door request with the valid app token **403 authorization failed** at agentgateway (12:25:28). `enabled=true` at 12:25:28: worker Ready at 12:25:32, the same request **200** again (12:25:42; task `FAILED` for the model reason in step 4). Outbound refusal and in-flight tasks were untested. |
| 7. Per-agent observability | **PARTIAL** | Metrics: after D11, Prometheus `agentgateway_requests_total` by route showed every agent's A2A and MCP route (for example `uk8s-overseer-health/uk8s-overseer-health-agent-route` 200, 401, 403; `.../uk8s-k8s-reader-mcp-route` 200, 202, 400, 401) and `agentgateway_mcp_requests_total` by method. Logs: gateway lines carry route, `jwt.sub`, status and reason for each decision, Istio lines carry the request id. Traces: **none for the platform gateway** (only the replica gateway has a tracing policy; Tempo held `uk8s-replica-gateway` traces only). |
| 8. Break-in suite and connectivity matrix | **Break-in incomplete; connectivity has failures** | Break-in (`tests/attack/run.sh` via rebuild): **PASS 36, FAIL 0, INCONCLUSIVE 3 (BP-01, BP-05, DS-02), SKIPPED 8 (AT-07, AZ-04, BP-04, MS-04, MS-05, SC-01, EG-01, DS-01)**, identical to the lab cluster. Connectivity (`tests/connectivity/run.py`, after D12): **341 PASS, 39 FAIL, 15 INCONCLUSIVE, 2 SKIPPED of 397** (lab cluster earlier today: 336/37/22/2). The FAILs are the known findings that need the platform owner (kagent controller reachable directly F1, plaintext egress to the model route and JWKS, the agents' own tool calls not at the gateway). |

## Durations

| What | Time |
| --- | --- |
| `kind create` to all seven SecureAgents ACTIVE | about 12 min (11:37:47 start, team Ready before 11:49:30) |
| First full rebuild run up to the smoke failure | 16 min 1 s |
| Tools and smoke re-run | 4 min 18 s; smoke and attack re-run 4 min 53 s |
| Connectivity matrix | about 7 min |
| Catalog agent: request to worker Running | 9 s; disable to zero workers 1 s; re-enable to worker Ready 4 s |

## Defects found and fixed (each with a test)

1. **D1** `rebuild.sh` preflight: a second kind cluster's control plane never answered at the Ubuntu default
   `fs.inotify.max_user_instances=128`; `kind create` failed. Preflight now refuses below 512 before creating
   anything (raised at runtime on the proof VM). `tests/test_cluster_rebuild.py`.
2. **D2** The real tool servers were optional (`REAL_TOOLS=1`), but since RT-01 the example agents are granted
   `uk8s-k8s-reader-mcp`, so a default build failed the KRO proof with 503. The tools step now runs by default
   (`REAL_TOOLS=0` opts out). `tests/test_cluster_rebuild.py`, `tests/test_real_tools.py`.
3. **D3** `scripts/real-tools/install.sh` piped an empty grants list to `kubectl apply` (RT-01 moved every row to the
   RGD), which kubectl refuses. It now skips the apply. `tests/test_real_tools.py`.
4. **D4** `scripts/kro/prove.sh` positive admission control used the name `uk8s-platform-hellodry`, which the
   grant-matrix admission refuses, so ten refusal checks were unattributable. It now uses the matrix's dry-run probe
   agent. `tests/test_stack_live.py`.
5. **D5** `prove.sh` expected "ok" from a granted call made with no arguments; a real tool server answers a JSON-RPC
   tool error, which still proves the gateway admitted it (a gateway refusal is 400). It now counts both as
   reached-server; the refusal controls are unchanged. `tests/test_stack_live.py`.
6. **D6** `prove.sh` read the JWKS fetch counter from one replica (`exec deploy/...`) after the scan fixes made it
   two; the fetch had hit the other one. It now sums every replica. `tests/test_stack_live.py`.
7. **D9** `templates/stack/frontdoor.yaml.tmpl` used an ALLOW policy on `requestPrincipals: ["*"]`, which the
   platform's own mesh-authorization admission (MS-06) refuses in every `uk8s-*` namespace. It now uses DENY rules
   only (other hosts, other paths, no verified principal), with the same effect. `tests/test_stack_frontdoor.py`.
   `docs/STACK-PROOF.md` also pointed at an Istio chart repository that does not serve 1.31.4.
8. **D11** The platform gateway's NetworkPolicy admitted no scraper, so every KRO agent's route metrics were missing
   (targets down). `scripts/kro/lab/uk8s-lab-platform.yaml` now admits Prometheus on 15020. `tests/test_stack_live.py`.
9. **D12** `tests/connectivity/lab.py` could only target `kind-kagent-lab`. `CONNECTIVITY_CONTEXT` names another
   kind context (non-kind refused). `tests/test_stack_live.py`.

## Open (not fixed here, BACKLOG STACK-06 to STACK-09)

- **D7** The catalog graph cannot replace the legacy SecureAgent graph in place: the legacy RGD, CRD and two VAPs must be
  removed first (kro refuses the breaking CRD change; server-side apply conflicts on the VAPs). Fine on a fresh
  cluster built the chart way; a migration is needed for any cluster built by `rebuild.sh`.
- **D8** Layer mismatch: the catalog requires an HTTPS model gateway, an app listener reachable on the self-test origin
  and a self-test issuer JWKS the gateway can fetch; `rebuild.sh` builds an HTTP model route and the platform gateway.
  On the proof cluster the self-test origin had to name port 8443, the checks namespace had to be admitted to the
  gateway by a NetworkPolicy and the app host mapped in CoreDNS. The API server JWKS is served with the cluster CA,
  which agentgateway does not trust, so every self-test call was 401.
- **D10** istiod cannot fetch the lab application JWKS (NetworkPolicy and STRICT mesh on the JWKS endpoint). Production
  uses the application's real HTTPS issuer; the lab needs either an inline JWKS option in the template or an allowed
  fetch path.
- The agent's own outbound tool call is still not at the gateway (connectivity `FN-*-own-tool-call`, P1-03).
- The Helm umbrella was not installed or tested (STACK-01).

## Cluster changes (all on the proof cluster, now destroyed)

Created and destroyed with the cluster. Additionally, on the VM: the runtime sysctl above, a git clone of the bundle,
logs under the VM user's home (no secrets). On the proof cluster beyond the scripts: namespace `uk8s-ingress` and its
Istio gateway release, front-door objects and three NetworkPolicies in `uk8s-platform-gateway` (front door, checks
namespace, Prometheus scrape), a CoreDNS hosts entry, the legacy agents, RGD, CRD and two VAPs deleted for the catalog.
Nothing on `kind-kagent-lab` or `lab-b` was touched.

## Stack green: the chart path from one script, the catalog self-test, migration and tracing (28 Nov 2026, afternoon)

Builder: direct run `stack-green` (branch `direct/stack-green`). Proof host: a lab VM, beside another builder's
cluster, alias `lab-b` (never touched). Clusters, each claimed in the lab registry and destroyed after:
`uk8s-stack-green` (rebuild path, legacy graph, then the migration), `uk8s-stack-chart` (chart path while fixing),
`uk8s-stack-fresh` and `uk8s-stack-final` (chart path from nothing with the finished scripts). The model key went only
over ssh stdin into the script's environment and into one Secret through a pipe; readiness and front-door tokens were
minted by the API server's TokenRequest for 10 to 60 minutes and kept in private temporary files; no key, token or
private key is in this report, the logs or the repo. `kind-kagent-lab` was not touched.

In one line: **Layer 1 now installs from nothing with one script through the Helm chart and its `helm test` passes all
three hooks (model through the gateway, every catalog tool's tools/list through the gateway, the test agent's A2A task
with a real tool call); an agent requested from the catalog by name passes its own self-test 25 to 31 seconds after the
request, calling the model over HTTPS and its tool through the gateway with its Substrate actor token; Istio verifies the
application token with keys it fetches itself; a legacy agent moved to the catalog graph with the CRD and its worker
pod untouched; and the platform gateway sends per-agent traces to Tempo.**

### Results by goal

| Goal | Result | Evidence |
| --- | --- | --- |
| STACK-06: one script, chart, `helm test` | **PASS** | `scripts/stack/up.sh --cluster uk8s-stack-fresh` from no cluster: 13:34:36 to 13:42:21 UTC (**7 min 45 s**), exit 0: kind, Gateway API, Istio (rev 1-31), every prerequisite (Substrate signer pools and CAs, the JWT authority pool, PostgreSQL with client-certificate logins, RustFS credentials, gateway TLS for both gateway names, the model key Secret, ate-api authentication, the readiness token), the release `substrate` (chart `uk8s-agent-stack-0.1.0`), the catalog tool server, then `helm test`: `uk8s-stack-test-model` Succeeded (`model completion through gateway: passed`), `uk8s-stack-test-tools` Succeeded (`kubernetes-readonly: passed`: Deployment at the reviewed image digest and every reviewed tool in tools/list through the gateway), `uk8s-stack-test-agent` Succeeded (`A2A task completed with the fresh tool challenge`). Repeated on `uk8s-stack-final` with the finished scripts: 13:44:16 to 13:55:29 (11 min 13 s, VM under load from two other clusters), exit 0, all three hooks Succeeded (the agent hook rode out a kagent-controller leader-election restart); after the last lint-only edits `up.sh --from prereqs` on the same cluster passed `helm test` again. |
| STACK-07: catalog self-test | **PASS** | `scripts/stack/catalog-up.sh` (app listener with its certificate and private DNS name, kro 0.10.0, worker admission in Deny mode, the catalog and its graph, the request). `uk8s-overseer-health` requested by names only (model `general`, tool entry `kubernetes-readonly` with `k8s_get_resources`, purpose text; skills empty because no skills registry is published on the chart path, see open items) at 13:29:17, worker Ready 13:29:22, self-test Job created 13:29:25 and Complete 13:29:42, `status.selfTest=Passed`, instance `ACTIVE` and Ready (**25 s** from request). On `uk8s-stack-fresh`: request 13:42:51, Passed 13:43:22 (**31 s**). On `uk8s-stack-final`: request 13:58:35, Passed 13:59:02 (**27 s**), after the first attempt stopped at the worker gate (G16) and was resumed with `--from admission`. Gateway decision logs for that task: the agent's model calls `route=ate-system/uk8s-stack-model ... endpoint=api.z.ai:443 http.status=200 jwt.sub=actor/uk8s-overseer-health/session-...` and its own tool calls `route=uk8s-overseer-health/uk8s-k8s-reader-mcp-route ... protocol=mcp http.status=200 jwt.sub=actor/uk8s-overseer-health/session-...`, then the proof Job's A2A `route=uk8s-overseer-health/uk8s-overseer-health-agent-route ... 200`. The agent's own outbound tool call through the gateway (P1-03 on the rebuild path) is therefore proven on the chart path. |
| STACK-08: migration without deleting the CRD | **PASS for a mapped agent, with a recorded kro limit** | `scripts/catalog/migrate.sh uk8s-overseer-health=catalog/examples/overseer-health.json` on the rebuild-path cluster (seven legacy agents): all seven suspended (`kro.run/reconcile=suspended`), catalog objects and graph applied with `kro.run/allow-breaking-changes` (removed again after), the instance rewritten to its catalog request and resumed. CRD `secureagents.kro.run` UID **65f46510-... unchanged**; the agent's worker pod `uk8s-overseer-health-workers-79f68b6bcd-7p967` **UID unchanged (no restart)**; its agent route UID unchanged; the legacy-only tool route was pruned; a self-test Job started under the catalog graph. On that cluster the self-test cannot pass (no HTTPS model route or app listener on the rebuild path: STACK-07 is the chart path), so the instance stays `IN_PROGRESS`. The six unmapped agents stay suspended and keep serving with their last generated resources. kro 0.10 keeps the previous schema's fields in the updated CRD (the required list became the union of both graphs), so an unmapped legacy instance can no longer be written until it is mapped (the script reports, never forces). |
| STACK-09: front door keys and gateway traces | **PASS** | Istio: `RequestAuthentication.jwksUri` is the API server's service-account JWKS (the application issuer stand-in), fetched by istiod itself, which now trusts the cluster CA through the istiod chart's supported `jwksResolverExtraRootCA` (before: `x509: certificate signed by unknown authority`, every valid token 401). `scripts/stack/frontdoor-probe.sh --kill-switch` (0 failed on `uk8s-stack-chart` and on `uk8s-stack-final`): no token **403 at Istio**, changed signature **401 at Istio**, valid token for another agent **403 at agentgateway**, valid token on a non-agent path **403 at Istio**, valid token **200 `TASK_STATE_COMPLETED`**, untrusted CA curl **exit 60**; the original probe also accepted a refused connection or timeout (`000`) as a refusal, so the PASS rests on the review-fix rerun below, where only curl exit 60 between two listener controls passes; kill switch `enabled=false` workers 0 and the valid token **403**, re-enabled **200** and `selfTest=Passed` again. Traces: `scripts/observability/gateway-tracing.sh` (now called by `cluster/rebuild.sh` after the platform step) put a tracing policy with per-agent attributes and an OTLP egress allow on the platform gateway; Tempo trace `4cb8b71b77681bfd860ae0c2f4c8614e`, root service `uk8s-platform-gateway`, span `POST /agents/uk8s-assay-evaluator/uk8s-assay-evaluator-agent/*` with attribute `uk8s.request.path=/agents/uk8s-assay-evaluator/uk8s-assay-evaluator-agent/`. Before the fix the gateway logged `BatchSpanProcessor.ExportError ... upstream call timeout` and Tempo held no platform gateway trace. |
| Rebuild path kept green | **PASS** (same known open cells) | `cluster/rebuild.sh --prove-as uk8s-stack-green` from nothing 12:53 to 13:11 UTC (18 min 40 s): every step, smoke 321 PASS lines and 0 FAIL, `scripts/kro/prove.sh` 0 failed checks; break-in **PASS 36, FAIL 0, INCONCLUSIVE 3, SKIPPED 8** (exit 3, unchanged); connectivity matrix **341 PASS, 39 FAIL, 15 INCONCLUSIVE, 2 SKIPPED of 397** (identical to the morning proof; the FAILs are the known findings that need the platform owner). |

### Review fixes rerun (28 Nov 2026, 14:21 to 14:32 UTC)

The delta review found that the untrusted-CA check accepted any `000` result (refused or timed out) and that the
migration and the kill switch trusted a `kind-*` context name alone. `scripts/stack/guard.sh` now verifies the target
(kind's own API server and CA, loopback published by the node container or the container's address, the node's own
cluster CA, only that cluster's nodes, never `kind-kagent-lab` or a privately listed protected context);
`frontdoor-probe.sh` and `migrate.sh` write nothing without `--apply`, and the untrusted-CA check passes only on curl
exit 60 with the listener answering with the private CA before and after (`tests/test_stack_guard.py`).

Fresh cluster `uk8s-sg-fix` on the proof VM, claimed in the lab registry and destroyed at 14:32 UTC:
`scripts/stack/up.sh` from no cluster 14:21:16 to 14:30:10 (exit 0, `helm test` model, tools and agent hooks passed);
`CATALOG_SKILLS=0 scripts/stack/catalog-up.sh` exit 0, `uk8s-overseer-health` requested 14:30:44, self-test Passed
14:31:13 (**29 s**). `frontdoor-probe.sh --kill-switch` without `--apply` printed the plan and changed nothing;
the protected neighbour cluster (`lab-b`, listed in the private protected-contexts file) and an unknown cluster were
refused before any cluster call; the
CA check against a port with no listener failed on its control. `frontdoor-probe.sh --kill-switch --apply` 14:31:37 to
14:32:15, **0 failed**: no token 403, changed signature 401, other audience 403, non-agent path 403, valid token 200
`TASK_STATE_COMPLETED`, **untrusted CA: curl exit 60 with the listener answering before and after**, kill switch
workers 0 and 403, re-enabled 200 and `selfTest=Passed`. STACK-09 stays PASS on this rerun. The migration guard was
proven offline only (no legacy graph on a chart-path cluster); the migrated agent on the rebuild path stayed
`IN_PROGRESS`, as recorded under STACK-08.

### Decision: two paths, for now

`cluster/rebuild.sh` does not call the chart yet. The chart path (`scripts/stack/up.sh`, then `catalog-up.sh`) is the
target delivery and the path that passes the readiness hooks and the catalog self-test. `rebuild.sh` stays the lab
path because its later steps, its smoke, the break-in suite and the connectivity matrix are written against the legacy
platform (the lab JWT issuer, the platform gateway and the legacy SecureAgent graph), and moving those agents to the
catalog graph needs every one of them mapped to catalog entries (STACK-08). Making the chart the one path is STACK-10.

### Defects found and fixed (each with a test in `tests/test_stack_green.py` unless named)

1. **G1** The chart's prerequisites were not scripted. `scripts/stack/prereqs.py` generates the signer pools in the
   upstream wire format (localca JSON, `tls.crt`/`tls.key`), the actor CA bundle, the ES256 JWT authority pool and its
   JWKS, the gateway certificate and CA, RustFS credentials and the four certificate-login connection strings;
   `scripts/stack/postgres.yaml.tmpl` and `postgres-setup.sql` are the bundled database and its roles (the same roles and
   grants the kagent CLI install creates, read from a CLI-installed cluster).
2. **G2** `ate-api-authentication` (the API server's token issuer for Substrate) was missing: `ate-api-server` could
   not mount it. `up.sh` writes it from the cluster's discovery document.
3. **G3** The stack namespaces lacked `uk8s.io/mesh=enabled`, istiod's discovery selector, so the gateway proxy waited
   for `istio-ca-root-cert` forever.
4. **G4** The chart's JWKS providers took only a remote URL; the API server and the Substrate IdP serve their keys with
   private CAs (`x509: certificate signed by unknown authority`). New `gateway.probeJwksBackend`/`actorJwksBackend`
   fetch through an AgentgatewayBackend whose TLS policy names the CA ConfigMap (`templates/jwks-backends.tpl`). The
   Substrate IdP's keys are at `/openid/v1/jwks` (not `/.well-known/jwks.json`, 404 live).
5. **G5** The model and MCP readiness routes shared one host with different actor audiences: kagent injects one actor
   credential per host, so the test agent was `Compatible=False` ("conflicting credentials"). MCP routes now use a
   second listener and Service (`gateway.toolsHost`).
6. **G6** The gateway certificate lacked key identifiers; Python 3.13+ verifies strictly and the hooks failed
   `CertificateUnknown`. Certificates now carry subject and authority key identifiers (re-issued when missing).
7. **G7** Substrate actor tokens name a session (`actor/<atespace>/<session>`), not the agent; the atespace is the
   agent's namespace. The chart admits model and readiness actors by namespace prefix
   (`gateway.readinessActorNamespace`, `gateway.modelActorNamespaces`); the catalog graph has
   `AGENT_SUBJECT_FORM=atespace` for its tool policies.
8. **G8** `helm test --logs` failed a passing run (it looks for pods named after the hooks). `up.sh` prints each hook
   Job's own pass/fail lines instead.
9. **G9** The catalog graph fetched the self-test and application issuers' keys by plain URL. `JWKS_CA_CONFIGMAP`
   (normally `kube-root-ca.crt`) adds a per-agent backend that trusts it; `AGENT_JWKS_BACKEND` reuses the chart's IdP
   backend through a per-agent ReferenceGrant (nodes are inserted before the policies that read them).
10. **G10** A catalog agent with one tool entry was given a per-server host the literal-host route does not serve (RT-01
    needs the platform owner's approval for per-server hosts). One entry now uses the approved literal host and listener port.
11. **G11** Substrate egress trusted only the stack gateway CA; the agent's own tool call goes to the app listener.
    `catalog-up.sh` writes both CAs into the egress trust bundle.
12. **G12** The catalog graph could not replace the legacy graph without deleting the CRD (D7). `scripts/catalog/migrate.sh`
    suspends, changes the graph in place and rewrites mapped instances; the grant-matrix policy lets a legacy instance
    (no `modelConfig` yet) take its catalog form once, after which selections are immutable again.
13. **G13** No platform gateway traces (D11 follow-up): `rebuild.sh` ran observability before the platform gateway
    existed. `scripts/observability/gateway-tracing.sh` re-applies the tracing policy (now with a `uk8s.request.path`
    attribute; a `jwt.sub` attribute produced nothing in Tempo and was dropped) and the OTLP egress allow after the
    platform step.
14. **G14** istiod could not fetch an in-cluster jwksUri served with the cluster CA (D10): `up.sh` passes the cluster
    CA to istiod's `jwksResolverExtraRootCA`. No inline keys.
15. **G15** A public-safety finding in `tools/site/README.md` (a private repository name, from the agent-catalog merge)
    failed `tests/test_site.py`; replaced with a generic description.
16. **G16** The catalog installer's worker gate ran seconds after the admission policies were applied and failed once
    (the namespace guard was not yet loaded). `catalog-up.sh` now waits until `scripts/admission/gate.py` passes.
17. **G17** `scripts/stack/postgres.yaml` used flow mappings the naming parser refuses and upstream names NAM-010
    flags; it is now block YAML kept as `postgres.yaml.tmpl` like the other upstream-named manifests.

### Open (BACKLOG)

- STACK-10: make the chart path the one path (`rebuild.sh` steps, smoke, break-in and connectivity on the chart stack).
- STACK-08 remainder: the six legacy agents without a catalog mapping (stub tools, no tools, a GitLab tool) stay suspended
  until mapped or retired; kro 0.10 keeps the union schema.
- Skills on the chart path: no skills registry is published there, so the proof agent was requested without its skill
  (`CATALOG_SKILLS=0`); STACK-05 (reviewed skills from GitLab) still applies.
- The front-door issuer in this proof is the API server (TokenRequest stands in for the application handshake); a real
  application IdP needs its own CA in `jwksResolverExtraRootCA` or a public certificate.

### Cluster changes

All on the four proof clusters, each destroyed after the run (registry notes). On the proof VM: the clone under the VM user's
home, logs without secrets, one private settings file (no key). Nothing on `kind-kagent-lab` or `lab-b`.

## One path: skills on the chart path, every example agent from the catalog (28 Nov 2026, late afternoon)

Builder: direct run `stack-one-path` (branch `direct/stack-one-path`). Proof host: a lab VM, beside another builder's
cluster (alias `lab-b`, never touched). Clusters, each claimed in the lab registry and destroyed after:
`uk8s-one-path` and `uk8s-one-path-full` (first runs while fixing), `uk8s-op-migrate` (final migration proof),
`uk8s-op-final` (final full rebuild) and `uk8s-op-clean` (clean rerun with the committed scripts). The model key went
only over ssh stdin into the script's environment and into one Secret through a pipe; readiness, self-test and front-door
tokens were minted by the API server's TokenRequest for 10 minutes; no key, token or private key is in this report, the
logs or the repo. `kind-kagent-lab` was not touched.

In one line: **the skills registry is now part of the chart path and agents get their skills; every example agent has a
catalog request and was created from catalog names and also migrated from the legacy graph with its worker pod untouched,
each passing its self-test and a task through the front door; and `cluster/rebuild.sh` builds a new cluster only through
the chart path. Its smoke passes on the catalog graph; the break-in suite and the connectivity matrix still refuse to
run there (they need a lab issuer key the chart path does not have), so STACK-10 is not fully closed.**

### Results by goal

| Goal | Result | Evidence |
| --- | --- | --- |
| STACK-11: skills on the chart path | **PASS** | `scripts/stack/catalog-up.sh` step `skills` runs `scripts/kro/skills.sh` (the reviewed artifact built reproducibly from `examples/gitops/skills`, served at a fixed Service IP, digest-pinned) and refuses the catalog unless every skill entry resolves to the published reference (`sha256:c8c1df32...`, both skill entries). Agents requested by catalog names with `CATALOG_SKILLS=1` (the default): Lookout (`uk8s-merge-request-review`), Overseer and Sentinel (`uk8s-cluster-health-triage`) passed their self-tests (`uk8s-op-final`: 41 s, 53 s and 94 s after the request). The registry log shows the pinned manifest and both blobs served with 200 to the worker pull; through the front door Lookout answered "I loaded the review skill" and named the skill's workflow tools it was not granted. |
| STACK-08: every example agent from the catalog | **PASS** | `catalog/examples`: hello, Assay, Warden (model config `reasoning`), Sentinel, Overseer, Lookout, Guard. Toolless agents (hello, Guard, Assay, Lookout) take the new model-only self-test. **Direct requests** (`uk8s-op-final`, `CATALOG_REQUEST=all`): all seven requested 15:51:49, all seven `selfTest=Passed` 25 to 94 s later. **Migration** (`uk8s-op-migrate`): `scripts/catalog/legacy-fixture.sh --apply` installed the legacy graph and the seven legacy agents (all `ACTIVE`) on a chart-built cluster, then `scripts/catalog/migrate.sh --apply` with seven mappings, 15:52:33 to 15:54:10, no manual step: CRD `secureagents.kro.run` UID **aa19fea0-... unchanged**, all seven worker pod UIDs **unchanged (no worker restart)**, all seven `ACTIVE/Passed` by 15:54:27 (at most 17 s after the script ended). Each of the seven then completed a task through the front door (`frontdoor-probe.sh`, 0 failed per agent after the probe fixes O4 and O5 below) and the kill switch on hello went 403 with workers 0 and back to 200 with `selfTest=Passed` (20 s). |
| STACK-10: one install path | **PARTIAL** | `cluster/rebuild.sh` builds every cluster except the workbench through the chart path (`stack catalog agents frontdoor observability smoke attack connectivity`); the legacy steps stay only for `kagent-lab` (built by them, refused by the chart scripts; `REBUILD_PATH=legacy`). Clean rerun with the committed scripts (`uk8s-op-clean`): `cluster/rebuild.sh --prove-as` from no cluster 16:05:57 to 16:21:02 (15 min 5 s): `helm test` passed; skills published; all seven agents requested 16:16:47 and `Passed` 18 to 35 s later; front door seven agents 0 failed and the kill switch 0 failed (disabled 16:18:52 workers 0 and 403, re-enabled `Passed` 16:19:28 and 200); observability ready; smoke `helm test` passed, seven `ACTIVE/Passed`, admission fixtures **57 of 57**, 0 FAIL lines; exit 1 only because of the two refused suites. The break-in suite and the connectivity matrix **ran and refused** (exit 2: "lab issuer key not found"): both mint caller tokens from the legacy lab issuer key and target the legacy platform gateway; on the chart path the application issuer is the API server and no signing key exists. They are owned by the attack-suite work and were not edited here. Until they are ported, the chart path's break-in coverage is `frontdoor-probe.sh` per agent: no token 403 (Istio), changed signature 401 (Istio), another agent's audience 403 (agentgateway), a non-agent path 403 (Istio), untrusted CA curl exit 60, the valid token 200 with `TASK_STATE_COMPLETED`, and the kill switch 403 with workers 0 and back. |

### Numbers

| Run | What | Result |
| --- | --- | --- |
| `uk8s-one-path` (first, while fixing) | `up.sh` from no cluster | 15:05:47 to 15:15:37 (9 min 50 s), `helm test` model, tools and agent hooks passed |
| | skills, legacy fixture, migration of seven | registry published the catalog digest; seven legacy agents `ACTIVE`; migration needed one manual kro controller restart (defect O1, now scripted); then seven `ACTIVE/Passed` by 15:22:16, CRD and seven worker pod UIDs unchanged |
| | front door | seven agents 0 failed each, kill switch 0 failed (disabled 15:25:27 workers 0, re-enabled `Passed` 15:26:11) |
| `uk8s-one-path-full` (first full) | `rebuild.sh --prove-as` | stack, catalog, agents (seven `Passed` 31 to 37 s after the request), front door eight probes 0 failed, then `observability` failed (defect O2) |
| `uk8s-op-migrate` (final) | `up.sh`, catalog steps, fixture, migration | 15:39:01 to 15:51:41 (12 min 40 s, two clusters building at once), steps to `skills` 38 s, fixture 9 s, migration 1 min 37 s, seven `Passed` within 17 s, UIDs unchanged |
| | front door | first pass 8 failed (all `000`/curl 60, defect O4), rerun with the fix: six agents 0 failed, Guard 1 failed (defect O5); Guard then 503 twice while the kagent controller lost leader election under the VM's load (7 restarts, API calls timing out; not a code defect); after it recovered Guard 0 failed and the kill switch 0 failed |
| `uk8s-op-final` (final full) | `rebuild.sh --prove-as` from no cluster, 15:39:32 | stack and catalog by 15:51:49; seven agents `Passed` 25 to 94 s after the request; front door seven agents 0 failed and the kill switch 0 failed (disabled 15:57:01, re-enabled `Passed` 15:57:41); observability ready; smoke: `helm test` passed, seven `ACTIVE/Passed`, admission fixtures 50 of 65 (15 legacy-bound, defect O3); `--from smoke` after the fix: `helm test` passed, seven `ACTIVE/Passed`, **admission 57 of 57**; break-in exit 2 (refused), connectivity exit 2 (refused); `rebuild.sh` exit 1 |
| `uk8s-op-clean` (committed scripts) | `rebuild.sh --prove-as` from no cluster | 16:05:57 to 16:21:02 (15 min 5 s); stack and catalog by 16:16:47; seven `Passed` 18 to 35 s after the request; front door 8 of 8 probes 0 failed; smoke 0 FAIL (`helm test`, 7/7, admission 57/57); break-in exit 2 and connectivity exit 2 (refused, no lab issuer key) |

### Defects found and fixed (tests in `tests/test_stack_one_path.py` unless named)

1. **O1** kro v0.10 kept the SecureAgent schema it had compiled: after `migrate.sh` changed the graph in place, every
   rewritten instance failed `error getting field schema for path status.selfTest` although the CRD had the field.
   `migrate.sh` waits for the status field and restarts the kro controller (kro-system only; no worker restarts).
2. **O2** The observability bundle needs the mesh-labelled `uk8s-observability` namespace the legacy replica created;
   the chart path creates only that namespace (`OBS_GRAFANA=0`, no replica Grafana).
3. **O3** The live admission fixtures needed legacy objects (`uk8s-platform-tools`, `uk8s-agents`) and named the legacy
   gateway principal. `tests/fixtures/admission-live/chart-fixtures.yaml` creates the stand-ins on the chart path and
   `scripts/admission/check.py --gateway-identity NS/SA` sends the one gateway-only fixture with the chart gateway.
4. **O4** `frontdoor-probe.sh` forwarded a fixed local port: a second probe on the same host (another proof cluster)
   failed to bind and reached the other cluster's forward. TLS verification refused it before any token was sent. The
   port is now chosen by kubectl and the probe runs only while its own forward is alive.
5. **O5** The changed-signature token swapped the last two characters, which changed nothing when they were equal (a
   "bad signature" probe got 200). One middle signature character is now replaced, and the probe refuses an unchanged token.
6. **O6** The probe reused one A2A message id, so an agent could answer from an earlier run's conversation; the id is fresh.
7. **O7** The probe always used Overseer's caller; it now uses the agent's own first `spec.callers` service account.
8. **O8** The catalog self-test required the Kubernetes probe tool, so a toolless agent could not be in the catalog. A
   toolless agent now gets the model-only self-test (challenge in the prompt, returned upper-cased); admission still
   refuses an agent that has tools but not the probe tool.
9. **O9** `cluster/rebuild.sh` chose the legacy steps for every cluster. New clusters now use the chart path and the
   workbench keeps the legacy steps (`tests/test_cluster_rebuild.py` pins `REBUILD_PATH=legacy` for its legacy stubs).
10. **O10** The chart path's skills registry address is derived from the cluster's Service range and checked free,
    with no IP literal in the repo (public-safety scan).

### Findings and decisions (open)

- **Break-in suite and connectivity matrix on the chart path** (STACK-10 remainder): both need porting from the lab
  issuer key and platform gateway to the application issuer (TokenRequest stand-in) and the app listener.
- **Kubernetes data permissions on the chart path**: the catalog tool server can read only the challenge ConfigMaps in
  each agent namespace. The first runs showed this: Assay's pod listing and Sentinel's events failed. Agents that need
  other data need the role-binding procedure (`docs/REAL-TOOLS.md`), which the chart path does not script.
- **Assay is toolless in the catalog**: the grant matrix keeps it without a reviewed-server row on purpose, because it is
  the real-tools negative control. A first mapping that added that row was withdrawn, since it needs the platform owner's
  approval, and the final runs used the toolless mapping.
- **Lookout's GitLab tools** are not catalog entries: the stub server belongs to the legacy platform, the real reader
  is disabled until its access exists, and a second tool entry needs per-server hosts (RT-01).
- **Model config `reasoning`** uses the same reviewed route and upstream model as `general` with tighter limits; a
  different upstream model needs its own reviewed route.
- Two kind clusters building at once on one lab VM loaded the API servers enough that one kagent controller lost
  leader election repeatedly. Run proofs one at a time when timing matters.

### Cluster changes

All on the five proof clusters, each destroyed after its run (registry notes). On the proof VM: the clone, the logs
without secrets, one private settings file (no key). Nothing on `kind-kagent-lab` or `lab-b`.


## Chart-path suites, catalog tool permissions and the GitLab entry (28 Nov 2026, evening)

Builder: direct run `stack-suites` (branch `direct/stack-suites`). Proof host: a lab VM, beside another builder's
cluster (alias `lab-b`, never touched). Clusters, each claimed in the lab registry and destroyed after, one at a time:
`uk8s-suites` (first build 16:51 to 17:33 UTC while fixing; destroyed) and `uk8s-suites` again (final: `cluster/rebuild.sh
--prove-as` from no cluster, 17:32:57 to 18:04:47, then the live STACK-13 and STACK-14 checks; destroyed 18:08). The model
key went only over ssh stdin into the script's environment; caller tokens were the API server's TokenRequests (10
minutes), held in private temporary files or memory; no key, token or private key is in this report, the logs or the
repo. `kind-kagent-lab` was not touched.

In one line: **the break-in suite, the connectivity matrix and the function proof now run on the chart path with no
issuer key; the catalog Kubernetes tool reads exactly the namespaces of the agents granted it; GitLab is a reviewed
catalog entry Lookout requests, skipped cleanly on a stack without GitLab settings; and every key that names a Secret is
spelled `*_SECRET_NAME`. The suites found three real gaps on the chart path (open, STACK-15 and STACK-16), so
`cluster/rebuild.sh` exits 1 on the connectivity matrix.**

### Results by goal

| Goal | Result | Evidence |
| --- | --- | --- |
| STACK-12: suites on the chart path | **PASS** (ported and run; findings open) | `tests/suite_profile.py` selects the `chart` profile from the catalog settings (`GATEWAY_NAME=uk8s-stack-app`) and `lab` for `kagent-lab`. Final run (`rebuild.sh` steps `attack` and `connectivity`): **break-in suite 47 cases: PASS 26, FAIL 0, INCONCLUSIVE 3, SKIPPED 18** (17:46:16 to 17:57:34, exit 3); **connectivity matrix 191 cells: PASS 155, FAIL 3, INCONCLUSIVE 29, SKIPPED 4** (17:57:34 to 18:04:47, exit 1; P6 22/22 PASS); **function proof standalone: PASS 11 of 11** (seven tasks through the front door, four agents' own tool calls through the gateway, exit 0). |
| STACK-13: catalog tool permissions | **PASS** | `catalog-up.sh` step `bindings` bound `uk8s-k8s-reader` in Lookout, Overseer, Sentinel and Warden's namespaces only; `scripts/stack/bindings-check.sh` **45 of 45 PASS** (granted: list pods and events yes; every agent: secrets, create, delete, exec no; cluster-wide and kube-system no). Through the gateway (front door, then the agent's own MCP call, app listener log `tools/call` 200 with the agent's actor subject): Overseer listed its own pod, Sentinel counted 14 events in its namespace, and Overseer's call for Assay's namespace came back as the API server's `pods is forbidden` for the tool identity (the ungranted negative). |
| STACK-14: GitLab entry, Lookout, per-server hosts | **PASS without GitLab settings; live GitLab call not run** | Entry `gitlab-readonly` (reviewed, read-only, `requiresSettings: gitlab`, Lookout's four read tools, all labelled `read` in `catalog/tool-access.json`). Fresh stack without GitLab settings: `up.sh` printed the skip and `helm test` passed (model, tools, agent hooks); `catalog-up.sh` printed `SKIP gitlab` and `SKIP grant gitlab-readonly for uk8s-lookout-review`; Lookout (probe tool only) passed its self-test 38 s after the request and its own tool call through the gateway (function proof). Assay stays toolless (no grant added). Per-server hosts on the live app listener: listener `https-tools` Programmed with 4 tool routes attached, certificate SANs the app host and `*.` the app host, per-server host on its own tool route without a token **401** (the tool route answered on `listener=https-tools`), an undeclared server host **404**, an agent route on a tool host **404**, TLS verified against the app CA. Not run: an agent holding two entries calling both (needs GitLab deployed: STACK-17). |
| Rename `*_SECRET` to `*_SECRET_NAME` | **PASS** | `APP_GATEWAY_TLS_SECRET_NAME`, `PUBLIC_AGENT_TLS_SECRET_NAME`, `AGENT_LISTENER_CA_SECRET_NAME`, `GITLAB_TOKEN_SECRET_NAME` in scripts, templates, docs and tests; the old keys are read with a deprecation note for one release (`cluster/lib/helpers.py`, `scripts/real-tools/render.py`, `install.sh`, `prove-gitlab.sh`). The live listener and front door rendered from the new keys. |

### How the chart profile proves what it can

- Valid caller tokens: `kubectl create token` for the caller's own service account and the agent audience. Forged
  tokens are built from such a token (payload changed after signing, AT-05) or from the API server's public JWKS (alg
  none AT-08, HS256 keyed with the public key AT-06). AT-02 holds a TokenRequest token minted at preflight and sends it
  only after its exp plus 75 s (the case runs last). AT-04 (a valid signature over another issuer) needs the issuer's
  private key: SKIPPED with that reason.
- Agent (actor) tokens are signed only by Substrate's IdP for a sandbox: AZ-02, MC-01 to MC-07 and the matrix's
  per-agent tool-token cells are SKIPPED with that reason; the agents' own tool calls are proven instead (function
  proof, and the gateway-to-tool mTLS counter read after them: `P5-gateway-to-uk8s-k8s-reader-mcp-mtls` PASS).
- The front door is the HTTPS app listener (CA from `uk8s-stack-checks/uk8s-stack-app-ca`). It has no plain listener:
  TLS-01 passes only when plaintext to the HTTPS port draws the listener's fatal TLS alert, HTTPS answered before and after,
  and the Gateway lists HTTPS listeners only (`P5-front-plain-http` likewise, from the Gateway spec).
- AZ-03 and GM-01 send the catalog graph's form (the probe rendered from `catalog/examples/hello.json`): 422 with
  `spec.tools: Required value` and `spec.tools[0].tools[0]: Invalid value`, and four `uk8s-grant-matrix` denials.

Remaining INCONCLUSIVE, by cause: BP-05 (a NetworkPolicy drop has no decision event on kindnet), DS-02 (413 logged as
`DirectResponse`, which does not name the body limit), MS-01 (plaintext to the OTel collector got 403, not the STRICT
reset: the collector accepts plaintext and its authorization refuses it; observability work); in the matrix, NetworkPolicy
timeouts, 502/503 from the meshed probe's own sidecar towards off-mesh destinations, the two toolless agents' sandboxes
that declined the probe command (no egress line), and the tool server image without Python (`TL-*` exec).

### Findings (FAIL, open, not fixed here)

- **STACK-15** `IC-app-mesh-kagent-ui` and `IC-app-plain-kagent-ui`: the kagent UI answers 200 to any pod on the chart
  path (no ingress NetworkPolicy in `kagent`).
- **STACK-16** `P5-gateway-to-controller`: the app listener reaches the kagent controller over plain HTTP on 8083 (no
  sidecar on kagent pods on the chart path). Related: an agent sandbox's A2A call to another agent through the controller
  is refused by the controller's own authentication (401, `controller-auth-refused`, four PASS), not by Substrate's
  egress policy, because the F3 path rule exists only on the lab.

### Numbers

| Run | What | Result |
| --- | --- | --- |
| `uk8s-suites` (first) | `rebuild.sh` steps stack, catalog, agents, frontdoor | 16:51:54 to 17:05:36 (13 min 42 s); helm test 3/3; seven `Passed`; front door eight probes 0 failed |
| | suites with the first code | attack PASS 23, FAIL 0, INCONCLUSIVE 4, SKIPPED 20; function 10/10; connectivity 185 cells PASS 147, FAIL 3, INCONCLUSIVE 32, SKIPPED 3 |
| | bindings, gateway proof, per-server listener | bindings-check 45/45 (defect B1 found first); the three gateway tasks as above; release re-run with the new catalog values: helm test passed without GitLab |
| `uk8s-suites` (final) | `rebuild.sh --prove-as` from no cluster | 17:32:57 to 18:04:47 (31 min 50 s, suites included); stack and catalog by 17:41:26; seven agents `Passed` 15 to 50 s after the request; front door 8 of 8 probes 0 failed (kill switch disabled 17:44:14 workers 0, re-enabled `Passed` 17:44:45); smoke: helm test passed, seven `ACTIVE/Passed`, admission fixtures **57 of 57**; attack exit 3; connectivity exit 1 (the three findings); `rebuild.sh` exit 1 |
| | after the run | bindings-check 45/45; gateway proof as above; per-server host checks as above; function proof 11/11 |

### Defects found and fixed (tests in `tests/test_stack_suites.py` unless named)

1. **B1** `catalog-up.sh` step `bindings` removed every binding it had just applied: inside `$keep | contains(...)` the
   jq dot was `$keep` itself, so every namespace looked stale (live, first cluster). Fixed with `. as $n`.
2. **B2** `catalog-up.sh` wrote `APP_GATEWAY_TLS_SECRET` after the rename (the key followed a `\n` in a printf format,
   which the rename's word boundary missed); the template then read it only through the deprecation path.
3. **B3** The connectivity inventory read `spec.tools[].server`; catalog SecureAgents name an `entry` (KeyError on the
   chart path). The server now comes from `catalog/tools.json`.
4. **B4** `up.sh --only release` without `STACK_MODEL_NAMESPACES` narrowed the model route to the readiness agent, so
   every catalog agent's model call was refused and their self-tests failed (live). Unset now keeps the installed value.
5. **B5** On the chart path the matrix read the gateway-to-tool mTLS counter before any tool call happened (the suite
   cannot make one): it is now read after the agents' own calls (`P5-gateway-to-uk8s-k8s-reader-mcp-mtls` PASS).
6. **B6** An actor's A2A call refused by the kagent controller's authentication (401, no egress error) was unclassified;
   it is now `controller-auth-refused` (`tests/test_f3_stopgap.py`).
7. **B7** The public-safety scan read `token = ...` in the new minter and a Secret name followed by a flag as
   credentials; renamed variables, no allowlist entry.

### Cluster changes

All on the two proof clusters, both destroyed (registry notes). On the proof VM: the clone, the logs without secrets,
one private settings file (no key), three small probe scripts. Nothing on `kind-kagent-lab` or `lab-b`.


## Chart-path hardening: offline checks and incomplete live proof (28 Nov 2026, night)

Builder: direct run `chart-hardening` (branch `direct/chart-hardening`). Proof host: a lab VM (claimed in the lab
registry; the other builder's cluster on it was never touched; `kind-kagent-lab` not touched). The model key went only
over ssh stdin into the script's environment; the GitLab token only over ssh stdin into the Secret
`uk8s-tools-gitlab/<GITLAB_TOKEN_SECRET_NAME>` (never printed, never on the VM's disk outside the cluster).

In one line: **the hardening is built and tested offline and on by default on the chart path; the live proof did not
finish: the lab host powered off on its schedule (22:30 UTC) while the final fresh cluster was installing the release,
so STACK-15 and STACK-16 are Engineering-done, not Development-done, and STACK-17 is still open.**

### Results by goal

| Goal | Result | Evidence |
| --- | --- | --- |
| STACK-15 kagent fence, chart step on by default | **Engineering PASS; live PASS 29 Nov** ([live proof](#chart-path-hardening-live-proof-29-nov-2026-early-morning)) | Release values `hardening.kagentFence: true` (templates `kagent-hardening.tpl`, `controller-network.tpl`), rebuild step `kagent-fence` on by default (`prove.py --profile chart`). Pinned `helm template` with the eight archives renders the fence on by default and nothing with it off (`tests/test_chart_hardening.py`). Live **before** state on a chart-built cluster (base build with the previous code, 22:20 UTC, seven agents `Passed`): from a pod with no token and no mesh identity the kagent UI answered **200** (the STACK-15 finding), the controller (`/health`, `/api/agents`, an agent card) and PostgreSQL were already **dropped** (chart policy `uk8s-stack-controller`, Substrate's `postgres` policy), and the UI's own call to the controller **timed out**: the UI was broken on the chart path (defect C1 below). |
| STACK-16 app listener to controller mTLS, chart step on by default | **Engineering PASS; live PASS 29 Nov** ([live proof](#chart-path-hardening-live-proof-29-nov-2026-early-morning)) | Release values `hardening.controllerMtls: true`, the controller's sidecar from `kagent.controller.podLabels` / `podAnnotations` (revision from the pin, overwritten by `values.py`), AuthorizationPolicy `uk8s-a2a-gateway-only` (DENY `/agents/*` unless the app listener's or the stack gateway's principal), readiness route and catalog agent routes on the controller Service with ReferenceGrants (`CONTROLLER_MTLS=true` in the catalog settings, read from the release). Rendered and checked offline (pinned render, graph render with `check_graph`); live check `scripts/stack/controller_mtls_check.py` written and unit-tested, not run. |
| F3 path rule, optional chart step, lab only | **Engineering PASS; not run** | Rebuild step `f3-stopgap` (off unless `F3_STOPGAP=1`) records the live Substrate ConfigMap as its own before state (`F3_BEFORE`), applies and verifies the render; rollback with the same `F3_BEFORE`. With controller mTLS on, the controller sidecar policy is designed to refuse F3 with HTTP 403 (`refused-403-no-egress-error`). The chart mTLS proof, chart GitLab calls and hardened suite rerun were not run because the Proxmox host powered off. |
| STACK-17 GitLab catalog entry live | **NOT RUN** (open; 29 Nov: deployed, defects C6 to C8 fixed, live call not run) | Token Secret created over stdin and the locally built server image loaded on the final cluster; the run stopped at the release step when the host powered off. Defect C2 (below) found and fixed first. |
| Suites with the three STACK gaps gone | **NOT RUN** (also not on 29 Nov) | Last totals stay those of the chart-path suites section (break-in 26/0/3/18, matrix 155/3/29/4, function 11/11). |

### Defects found and fixed (tests in `tests/test_chart_hardening.py`)

1. **C1** On the chart path the kagent UI could not reach the controller (`uk8s-stack-controller` admitted only the two
   gateways and Substrate's egress; live: `ui-to-controller` timeout). With the fence on, the controller also admits
   the UI and itself.
2. **C2** With GitLab settings, `up.sh` put `gitlab-readonly` into the release's readiness tests before
   `catalog-up.sh` had deployed the server, so a fresh `rebuild.sh` would fail `helm test`. Now the entry is included
   only once its server exists, and `rebuild.sh` re-applies the release after the `gitlab` step so `smoke`'s
   `helm test` covers it.
3. **C3** (review) `catalog-up.sh` step `bindings` deleted RoleBindings named `uk8s-k8s-reader` cluster-wide. Now it
   labels what it creates `uk8s.io/catalog-managed=true` and removes only such bindings, with the exact name, role and single service account subject,
   in namespaces the SecureAgent graph owns (`render.py k8s-stale`).
4. **C4** (review) `bindings-check.sh` could pass with every per-agent check skipped (inventory in a process
   substitution). It now requires a readable, nonempty inventory that lists every catalog example agent.
5. **C5** (review) `prove-gitlab.sh` printed the real merge request IID and sent its write-refusal probes to the real
   merge request. It now prints only `iid-match` and the write probes name a project and IID that do not exist; the
   committed copy in [gitlab-tool.md](gitlab-tool.md) is redacted.
6. The connectivity matrix records an actor's A2A refusal (403, no egress error) as
   `refused-403-no-egress-error` instead of an unexpected `http-403`.

### Numbers

| Run | What | Result |
| --- | --- | --- |
| base (previous code) | `rebuild.sh --only` stack, catalog, agents from no cluster | 22:06 to 22:20 UTC; helm test 3/3; seven agents `Passed`; fence before-probe as above; destroyed 22:21 |
| final (this code) | `rebuild.sh --prove-as` from no cluster, GitLab settings | started 22:23:34; release step reached 22:28; the lab host powered off at 22:30 (scheduled); not finished |

Left behind: the final kind cluster's node container on the powered-off VM's disk (it holds the GitLab token Secret);
delete it when the VM next starts: `kind delete cluster --name <CLUSTER>` (noted in the lab registry). Deleted
29 Nov 02:32 when the host was woken.

## Chart-path hardening: live proof (29 Nov 2026, early morning)

Builder: direct run `chart-hardening-live` (branch `direct/chart-hardening-live`). Proof host: a lab VM (claimed in the
lab registry; the other builder's cluster on it was never touched; `kind-kagent-lab` not touched). The model key went
only over ssh stdin into the script's environment; the GitLab token only over ssh stdin into the Secret
`uk8s-tools-gitlab/<GITLAB_TOKEN_SECRET_NAME>` (never printed, never on the VM's disk outside the cluster). The private
GitLab settings file on the VM was a copy without the token. Times are UTC.

In one line: **on a fresh chart-built cluster (`cluster/rebuild.sh --prove-as`, GitLab settings set) the kagent fence
and controller mutual TLS are on by default and proven live (STACK-15, STACK-16), all seven agents pass their self-tests
and the front door; the GitLab entry exposed three defects on the chart path (C6 to C8, fixed with tests); the second
pass stopped during `helm test` when the lab host received a power-key press (03:37), so the GitLab live call, the
break-in suite, the connectivity matrix and the function proof were not run.**

### Results by goal

| Goal | Result | Evidence |
| --- | --- | --- |
| Fresh cluster, `rebuild.sh --prove-as` with `STACK_GITLAB_SETTINGS` | **PASS through `controller-mtls`**, then smoke failed (C7, C8) | Run 2 (after C6): 03:08:31 kind create, release and first `helm test` (model, tools, agent hooks) passed, catalog and `gitlab` steps done, seven agents requested 03:17:26, all `Passed` 24 to 53 s later (03:17:50 to 03:18:19), bindings, kagent-fence, front door, controller-mtls, observability ready; smoke: `helm test` failed on the GitLab tools hook (C7, C8), seven `ACTIVE/Passed`, admission fixtures **57 of 57**. |
| STACK-15 kagent fence on by default | **PASS (live)** | Release `hardening.kagentFence: true` by default; rebuild step `kagent-fence` (`scripts/kagent-fence/prove.py --profile chart`) from a probe pod with no token and no mesh identity: controller `/health`, API and agent card, the kagent UI (8080) and PostgreSQL all **dropped**; matched positive controls from the same pod with the path opened **200** (controller health, API, card, UI), re-closed **dropped**; UI through `kubectl port-forward` **200** and the UI's own call to the controller **200** (defect C1 stays fixed); controller and UI Ready. PASS in both passes (03:18 and 03:30:44). The controller is reachable only from the app listener, the stack gateway, Substrate's egress and kagent's own pods (`uk8s-stack-controller`). |
| STACK-16 controller mutual TLS on by default | **PASS (live)** | `scripts/stack/controller_mtls_check.py` (rebuild step `controller-mtls`, after the front door), both passes: controller pod Ready with its sidecar; `kagent/uk8s-a2a-gateway-only` DENY on `/agents/*` unless the app listener's or the stack gateway's principal; 8 of 8 agent routes on the controller Service; plaintext agent card on 8083 through the API server's pod proxy **403 `RBAC: access denied`**, `/health` on the same port answered (control); the controller sidecar counted **mutual_tls from the app listener identity** (7 in run 2, 8 in the second pass). |
| F3: optional step off, agent-to-agent refusal | **Step off by default: PASS; live 403 NOT RUN** | `f3-stopgap` did not run (`F3_STOPGAP` unset; the step list skipped it). The actor A2A cells that classify a 403 without an egress error (`AC-*-a2a-*`, decision `refused-403-no-egress-error`) are in the connectivity matrix, which did not run. The separate plaintext probe above shows the sidecar policy refusing the agent path. |
| STACK-17 GitLab catalog entry live | **NOT PROVEN** (deployed; three defects fixed) | Token Secret over stdin; reviewed image loaded; `catalog-up.sh` step `gitlab` deployed `uk8s-gitlab-reader-mcp` (Ready, sidecar, reviewed digest after C7); Lookout `ACTIVE/Passed` with both entries. The GitLab live check (`scripts/stack/gitlab_live_check.py`, new: Lookout reads one merge request through the gateway, counts only; sandbox and tool refusal checks) was written and unit-tested but not run. The morning rerun below showed that sandbox code without an actor token got 401 before MCP. The release probe identity demonstrated the tool refusals after a matched control against a nonexistent project. |
| Suites with the STACK gaps gone | **NOT RUN** | Break-in suite, connectivity matrix and function proof were next after smoke. Last totals stay the chart-path suites ones (break-in 26/0/3/18, matrix 155/3/29/4, function 11/11). |

### Defects found and fixed (tests in `tests/test_chart_hardening.py`)

1. **C6** `catalog-up.sh` step `gitlab` applied the GitLab render's standalone egress allow
   `uk8s-gateway-real-tools-gitlab` to the app listener. The chart-path listener has no other egress policy, so the
   allow isolated it to the GitLab namespace: every agent route answered **503 `Connect: deadline has elapsed`**
   towards the controller and all seven self-tests failed (run 1, 02:55). `render.py gitlab-stack` now leaves that
   policy out (as `k8s-stack` already did) and `catalog-up.sh` removes one left on a cluster, by name.
2. **C7** The VM's settings named a locally rebuilt GitLab image (another digest than the reviewed
   `catalog/tools.json` entry). It deployed, and the `helm test` tools hook refused it only after its deadline.
   `catalog-up.sh` now refuses a `GITLAB_MCP_IMAGE` that is not the reviewed digest before it applies anything; the
   proof copied the reviewed image to the VM (`docker save | docker load`) instead of rebuilding it.
3. **C8** The release's readiness backend for `gitlab-readonly` sent no bearer, and the server answers only the
   gateway's bearer, so the tools hook could never list its tools. The chart now adds a backend credential policy for
   entries that need one (`backendAuthSecret`, from `tools/catalog/render.py helm-values`), and `catalog-up.sh` writes
   that Secret in the release namespace over stdin, like the agents' backend credentials.

The second pass (03:29:58, `--only catalog`, the release re-applied, `--from agents`) ran with the C6 to C8 fixes:
catalog and `gitlab` done with the reviewed digest and the new backend credential policy, seven agents `Passed`
again, fence PASS, front door 8 of 8 probes 0 failed (seven agents and the kill switch), controller-mtls PASS,
observability ready; it was inside smoke's `helm test` when the lab host powered off (03:37:33, power key). So C7 and
C8 are fixed and unit-tested, not yet proven by a passing `helm test`.

### Numbers

| Run | What | Result |
| --- | --- | --- |
| run 1 | `rebuild.sh --prove-as` from no cluster, 02:37 | `helm test` passed before the GitLab step; after it all seven self-tests failed (C6); destroyed 03:08 |
| run 2 | `rebuild.sh --prove-as` from no cluster, 03:08:31 | to agents 9 min (seven `Passed` 24 to 53 s after the request); fence PASS; front door 8/8 0 failed; controller-mtls 6/6; smoke: `helm test` failed (C7, C8), 7/7 `ACTIVE/Passed`, admission 57/57; exit 1 at 03:27:25 |
| second pass | same cluster, fixed code, 03:29:58 | agents 7/7 `Passed`, fence PASS, front door 8/8 0 failed, controller-mtls 6/6 (mutual_tls 8); stopped in smoke by the host power-off |

Left behind: nothing. The proof cluster was deleted when the host was woken once for the cleanup (03:40): no node
container and no dangling volume remain on the VM, so no Secret holding the GitLab token remains there; the VM was shut
down and the host powered off again. The other builder's cluster on the VM was not touched.

## Chart-path suites rerun: hardening and GitLab live (29 Nov 2026, morning)

Builder: direct run `chart-suites-rerun` (branch `direct/chart-suites-rerun`). Proof host: a lab VM, claimed in the lab
registry; the other builder's cluster on it was never touched; `kind-kagent-lab` not touched. Cluster `uk8s-chart-rerun`,
built from nothing by `cluster/rebuild.sh --prove-as` with `STACK_GITLAB_SETTINGS` (a copy of the GitLab settings
without the token), destroyed after (no cluster, node container, dangling volume or kube context of this run remains, so
no Secret holding the GitLab token remains). The model key went only over ssh stdin into the script's environment; the
GitLab token only over ssh stdin into `uk8s-tools-gitlab/<GITLAB_TOKEN_SECRET_NAME>` once the cluster existed; the
reviewed GitLab image was copied to the VM with `docker save | docker load`, imported into the node and tagged by its
reviewed digest. Times are UTC.

In one line: **the hardened chart path is proven end to end on a fresh cluster: `helm test` green with the GitLab entry
(after defect C9), Lookout read one merge request live through the gateway and the gateway refused write and ungranted
GitLab tools after a matched control (10 of 10), the connectivity matrix has no FAIL (176 PASS, 0 FAIL, 26
INCONCLUSIVE, 5 SKIPPED of 207) with the STACK-15 and STACK-16 cells passing on specific decisions, the break-in suite
26/0/3/18 and the function proof 11/11.**

### Results by goal

| Goal | Result | Evidence |
| --- | --- | --- |
| Fresh cluster, `rebuild.sh --prove-as` with `STACK_GITLAB_SETTINGS` | **PASS** (after C9, smoke rerun from its step) | 07:58:34 start; stack, catalog, `gitlab` step (`gitlab-readonly deployed`); seven agents requested 08:10:07, all `Passed` 22 to 103 s later; bindings; `kagent-fence` PASS; front door: 8 of 8 probes served with the valid token, every refusal probe PASS, kill switch 403 then 200; `controller-mtls` 6/6 (mutual TLS from the app listener counted: 7); observability ready. First smoke: `helm test` failed on the GitLab tools hook (C9). Smoke rerun 08:28:33 after the fix: **`helm test` passed (model, tools: kubernetes-readonly and gitlab-readonly, agent)**, seven `ACTIVE/Passed`, admission fixtures **57 of 57**. |
| `helm test` with C7/C8 (and C9) | **PASS** | Tools hook: `kubernetes-readonly: passed`, `gitlab-readonly: passed` (reviewed digest, the gateway's bearer on the readiness backend, the readiness gateway admitted by the server's mesh and network policies and its Host allowed). |
| STACK-17 GitLab live (`scripts/stack/gitlab_live_check.py`) | **PASS, 10 of 10** | Server Ready with its sidecar, the reviewed pinned image, the token only by secretKeyRef; Lookout `ACTIVE/Passed` with `gitlab-readonly` and `kubernetes-readonly` on two distinct per-server hosts; Lookout, asked through the HTTPS front door by its own caller, called `get_merge_request` once: app listener `tools/call` **200** with Lookout's actor subject, reply reported the state word only; Lookout's `k8s_get_resources` **200**; raw calls from Lookout's own sandbox (bash, no actor token) **401 JwtAuth** at the gateway (7 lines); on the GitLab entry's route with the release probe identity, matched control `get_repository_tree` **200** on the session, then `create_merge_request_note`, `merge_merge_request`, `push_files` and the ungranted `list_merge_requests` each **400 `Authorization`** at the gateway (client and gateway agree; every call named a nonexistent project and iid). Counts and decisions only. |
| F3 403 from agent sandboxes | **PASS** | Connectivity matrix, actor phase: `AC-assay-a2a-guard`, `AC-lookout-a2a-overseer`, `AC-overseer-a2a-hello`, `AC-hello-a2a-sentinel`, `AC-sentinel-a2a-warden`, `AC-warden-a2a-assay` **403 `refused-403-no-egress-error`** (6 of 7; Guard's sandbox declined the probe command: INCONCLUSIVE, no egress line). `f3-stopgap` stayed off: the calls were refused with 403; consistent with the controller sidecar policy, component not attributed. |
| STACK-15 cells | **PASS** | `IC-app-mesh-kagent-ui` and `IC-app-plain-kagent-ui` **`kagent-fence-dropped`** (were FAIL 200 before the fence, then INCONCLUSIVE timeouts): the drop is attributed by a matched control (the kagent namespace opened to the probe namespace only: served 2xx; re-closed: dropped again). `kagent-fence` rebuild step PASS. |
| STACK-16 cells | **PASS** | `P5-gateway-to-controller` **PASS**; the six `AC-*-a2a-*` cells above; `controller-mtls` 6/6 (plaintext /agents/* 403 `RBAC: access denied`, /health answered). |
| Break-in suite | **26 PASS, 0 FAIL, 3 INCONCLUSIVE, 18 SKIPPED** (exit 3) | Same totals as the pre-hardening run; INCONCLUSIVE BP-05 (NetworkPolicy drop, no decision event on kindnet), MS-01 (403, not a reset), DS-02 (413 logged as `DirectResponse`); SKIPPED: actor-token and foreign-signature cases (no one holds those keys on the chart path). |
| Connectivity matrix | **176 PASS, 0 FAIL, 26 INCONCLUSIVE, 5 SKIPPED of 207** (exit 3) | First run (before the fence attribution): 170/0/32/5. By property: P1 31/0/5/5, P2 107/0/4/0, P3 25/0/17/0, P4 24/0/4/0, **P5 63/0/0/0**, **P6 22/0/0/0**; `P5-gateway-to-uk8s-gitlab-reader-mcp-mtls` and `P5-gateway-to-uk8s-k8s-reader-mcp-mtls` PASS. The three findings of the pre-hardening run (155/3/29/4) are gone. |
| Function proof | **PASS 11 of 11** | Seven tasks through the front door, four agents' own tool calls through the gateway (exit 0). |

Remaining INCONCLUSIVE in the matrix, by cause: NetworkPolicy timeouts from the probe pods to the controller API and
agent routes (`IC-app-*-controller-*`; no matched control for the controller in the matrix) and to the tool servers
(`IC-mesh-np-*`), 502/503 from the meshed probe's own sidecar towards off-mesh or fenced destinations, the toolless
agents' sandboxes that declined the probe command (no egress line), and tool server images without Python (`TL-*`).

### Defects found and fixed (tests in `tests/test_chart_hardening.py`)

1. **C9** The GitLab server admitted only the app listener (Istio `uk8s-allow-gateway` and NetworkPolicy
   `uk8s-tool-flows`), and its DNS-rebinding guard compares the whole Host header (port included) against a list without
   the readiness host and the per-server tool host, so the `helm test` tools hook got 403 from the server until its
   deadline. `render.py gitlab-stack` now takes the release's readiness gateway settings (`catalog-up.sh` writes them
   from the live Deployment) and admits that identity and its pods, and allows the readiness host and the per-server
   host with and without the app port (an unknown host is still 403).
2. **C10** `gitlab_live_check.py` read RemoteMCPServers in `kagent.dev`; the group is `api.kagent.dev`.
3. **C11** `gitlab_live_check.py` matched `mcp.tool.name`; agentgateway v1.7.0 logs `gen_ai.tool.name`, so no
   `tools/call` line matched. It now reads both; the merge request state word counts only when the reply names exactly one.
4. **C12** The live check's sandbox step assumed Substrate injects actor credentials for code in the sandbox; it does not
   (only the kagent runtime mints actor tokens, per tool audience), so the raw calls were refused 401 before MCP and the
   write refusals could not be observed there. The check now records that 401 as its own result and proves the write
   and ungranted refusals at the gateway's MCP authorization on the GitLab entry's route with the release probe identity
   (TLS verified for the tools host, matched control first).
5. **C13** The connectivity matrix could not pass the STACK-15 cells: a fence drop has no decision event, so it was
   INCONCLUSIVE. `tests/connectivity/run.py` now attributes the kagent-UI drop to the fence only after a matched control
   (chart profile only, only when the fence policy is deployed; the runner's guard admits exactly that temporary
   NetworkPolicy in `kagent`, never on the workbench).

### Cluster changes

All on the proof cluster, destroyed 09:31. On the proof VM: the clone (no repository history), the logs (no key,
token or merge request content), two private settings files without the token, and `fs.inotify.max_user_instances`
raised to 512 for the session (the preflight refused at 128 after the VM's restart). Nothing on `kind-kagent-lab` or
the other builder's cluster.
