# Live stack proof on a fresh cluster (28 Nov 2026)

Builder: direct run `stack-live` (branch `direct/stack-live`). Cluster: kind `uk8s-stack-proof`, created for this
proof beside the mac-side builder's `agent-tls` on Proxmox lab VM 202 (that cluster and its containers were never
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
| 8. Break-in suite and connectivity matrix | **Break-in incomplete; connectivity has failures** | Break-in (`tests/attack/run.sh` via rebuild): **PASS 36, FAIL 0, INCONCLUSIVE 3 (BP-01, BP-05, DS-02), SKIPPED 8 (AT-07, AZ-04, BP-04, MS-04, MS-05, SC-01, EG-01, DS-01)**, identical to the lab cluster. Connectivity (`tests/connectivity/run.py`, after D12): **341 PASS, 39 FAIL, 15 INCONCLUSIVE, 2 SKIPPED of 397** (lab cluster earlier today: 336/37/22/2). The FAILs are the known findings that need David (kagent controller reachable directly F1, plaintext egress to the model route and JWKS, the agents' own tool calls not at the gateway). |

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
   anything (raised at runtime on VM 202). `tests/test_cluster_rebuild.py`.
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
Nothing on `kind-kagent-lab` or `agent-tls` was touched.
