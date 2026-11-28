# Production readiness: the AKS go/no-go list

Each item below needs a protected namespace, a credential or a decision that belongs to David, so the scan-fixes run
(2026-11-28) recorded it here instead of changing it. AKS promotion is **no-go** until every item is either done with
its proof attached or explicitly accepted by David as a risk. Lab proofs of what *was* fixed are in
[evidence/scan-fixes.md](../evidence/scan-fixes.md); the backlog rows named here carry owners.

| # | Item | Why it blocks | Exact change | Test that proves it once approved | Owner | Backlog |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Controller ingress on 8083 STRICT | The A2A backend is the shared kagent controller in protected `kagent`, reached over plain HTTP from the gateway. **Lab, 2026-11-28 (http-hops, optional step, David's approval): the gateway-to-controller hop is now Istio mTLS with the gateway identity (counted by a sidecar on the controller only, inbound 8083) and plaintext on `/agents/uk8s-*` is refused (`403 RBAC: access denied`, AuthorizationPolicy `uk8s-a2a-gateway-only`); 8083 stays PERMISSIVE for the off-mesh Substrate runtime callbacks and the UI ([evidence](../evidence/http-hops.md#hop-a-gateway-to-kagent-controller)).** **The lab fence closed the tested F1/F2 paths on 2026-11-28. P3 still had 20 INCONCLUSIVE cells.** The fence allows ingress on 8083 from the platform gateway, Substrate `atenet-egress`, the kagent UI and the controller. It also fences kagent-tools and Postgres ([evidence](../evidence/kagent-fence.md)). Still open: the hop is plain HTTP, the controller does not authenticate callers, and agents reach other agents through `atenet-egress` (F3, which a NetworkPolicy cannot separate from the runtime callbacks). At work the fence is a change to a namespace the platform stack owns (rebuild step `kagent-fence`, off by default) (Sol 2, P3). | Mesh the kagent controller (revision label on `kagent`, sidecar), PeerAuthentication STRICT on port 8083, AuthorizationPolicy allowing only `cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway` to 8083 with paths `/agents/<ns>/<agent>/*`; replace the static AgentgatewayBackend with a Service backendRef plus a scoped ReferenceGrant in `kagent`; move Substrate bootstrap to its own authenticated listener. | MS-05 (plaintext to 8083 reset), BP-04 (direct controller access from the probe namespace dropped with a CNI decision), and the controller's denial for a gateway-authenticated request to another agent's path. | David | P1-01 |
| 2 | JWKS over HTTPS | Every JWT decision rests on keys the off-mesh agentgateway controller fetches over HTTP from a PERMISSIVE port (Sol 3). **Lab, 2026-11-28 (http-hops): served over TLS from the lab CA on 8443, fetched through `jwks.remote.backendRef` to a TLS backend trusting only that CA; PERMISSIVE exception and source-free rule removed; wrong CA refused by the controller ([evidence](../evidence/http-hops.md#hop-b-jwks-over-https)). Open: the work issuer endpoint, stale-key window and outage behaviour.** | Serve `/jwks.json` over HTTPS with a certificate from the platform CA, set `jwks.remote.url` to https and the controller's CA trust, then remove `uk8s-jwks-controller-fetch` (PERMISSIVE) and the source-free `uk8s-jwks-allow-keys` rule; set a measured maximum stale-key window. | Wrong-CA and wrong-name JWKS endpoints refused by the controller; AT-07 retired-key replay refused after rotation inside the window; a JWKS outage fails closed. | David | P1-02 |
| 3 | Native MCP egress trust CA | The agents' own outbound tool calls fail at `atenet-egress` with UnknownIssuer before any JWT check, so native tool authorization (AZ-04) is unproven (Sol 5). | Either a gateway serving certificate from a CA `ate-system` already trusts, or add the platform CA to Substrate egress trust (protected `ate-system`); add the gateway Service DNS to route hostnames and certificate SANs; NetworkPolicy allowing only `atenet-egress` to 8443. | AZ-04: an agent's own out-of-grant call refused at the gateway (400, authorization denied for tool) with an in-grant call admitted and recorded with that agent's `x-uk8s-agent-subject` (scripts/kro/canary.py, run through the agent instead of the harness). | David | P1-03 |
| 4 | Impersonate and token-mint RBAC | Worker provenance trusts replicaset-controller, deployment-controller, ate-controller and kro; anyone who can impersonate them or mint their tokens bypasses it. VAPs cannot guard their own bindings (Kimi 10, GLM 10). | ClusterRole audit: remove `impersonate` and `serviceaccounts/token` create from every non-break-glass subject; restrict write on ValidatingAdmissionPolicy(Binding), RGDs, the SecureAgent CRD and `uk8s-platform-policy` ConfigMaps to the GitOps service account. | `scripts/admission/who-can-impersonate.py` reports only break-glass; `kubectl auth can-i --as` matrix denies impersonate, token create and policy writes for every agent and team identity (SC-02 extended). | David | P1-05 |
| 5 | Shared hostPath and the privileged worker exception | The gVisor worker runs privileged with a hostPath in every agent namespace (enforce=privileged). | A Restricted-compatible worker, or one shared worker namespace with cross-namespace WorkerPool refs; record owner, expiry and trusted nodes for the exception meanwhile. | PS-01 with `enforce=restricted` on agent namespaces and all seven agents still Ready. | David | P1-05 |
| 6 | Grant-matrix writes only from GitOps | uk8s-grant-matrix (lab-proven) refuses grants outside the matrix, but in the lab cluster-admin may still edit the ConfigMap it reads (Sol 1). | RBAC: only the GitOps service account may write `uk8s-platform-policy/uk8s-grant-matrix` and SecureAgents; the ConfigMap is generated in CI by `tools/kro/grant_matrix.py` from the reviewed `examples/grant-matrix.json` (REV-005 separate approval). | `kubectl auth can-i update configmap/uk8s-grant-matrix -n uk8s-platform-policy --as <team identity>` = no; GM-01 still PASS. | David | P1-07 |
| 7 | Model route authentication | The shared model route in protected `agentgateway-system` (ai-gateway) has no route-level JWT policy and uses one provider credential for every agent (Sol 7, P4). Not touched by this run. | See [Model route](#model-route-authentication) below. | A sandbox identity without the model audience gets 401/403 on the model route; each agent's token counts against its own budget (429 over it). | David | P1-20 |
| 8 | Sender binding for callers | Caller and actor JWTs are bearer tokens: anyone holding one can replay it until expiry. Lifetimes are now five minutes (lab-proven), which bounds but does not stop replay (Sol 6, Kimi 6). | Bind external caller tokens to the client (mTLS-bound tokens, RFC 8705, or DPoP, RFC 9449) at the edge, or accept callers only from meshed workloads with a matching SPIFFE principal in an AuthorizationPolicy on the gateway. agentgateway v1.7.0 has no DPoP or certificate-bound token check today. | A valid unexpired token replayed from an unbound workload is refused (the P2 test Sol asks for). | David | P1-08 |
| 9 | Global rate limits and model budgets | The per-subject limit (lab-proven, 429 with reason RateLimit) is local to each gateway replica; with two replicas a subject gets up to twice the limit (Sol 8). | agentgateway `rateLimit (global)` with a rate-limit service (descriptors `jwt.sub`), plus token budgets on the model route per agent. | A burst from one subject across both replicas is limited to the configured total (429), and a model token budget answers 429. | factory | P1-09 |
| 10 | Production CIDRs and egress proxy for tools | The tool egress policy (lab-proven) uses kind CIDRs and is L3/L4 only: it does not stop DNS rebinding to public addresses or redirects. | Fill the AKS pod and Service CIDRs in `policies/network/uk8s-tool-egress.yaml`; route tool egress through an egress proxy with a host allow-list (GitLab host only for the GitLab MCP). | The probe pods of `scan_fixes_proof.py egress` on AKS: metadata, pod, Service and API server blocked, the allowed host reached, any other host refused by the proxy. | factory | P1-11 |
| 11 | Per-server gateway hosts for agent tool calls | kagent 1.0.1 injects the actor JWT per URL host and refuses an Agent with two tool servers on one host (RT-01 lab finding, evidence/rt01.md), so each RemoteMCPServer URL is `https://<server>.uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>/mcp/...`; the tool routes declare only the approved literal host (NAM-011), so an agent's own call on that URL would not match its route. | Approve a NAM-011 amendment allowing `<server>.uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>` on tool routes (and in the gateway certificate SANs), then add it to the RGD's tool HTTPRoute hostnames; together with item 3. | The agent's own call to `uk8s-k8s-reader-mcp` (scripts/kro/actor-tool-call.sh) returns real data with its actor JWT, and a call to an ungranted tool is refused. | David | RT-01, RT-02 |
| 12 | kagent Postgres authentication (F5) | `kagent-postgresql` (a development PostgreSQL from `kagent install`) runs with `POSTGRES_HOST_AUTH_METHOD=trust` and holds both kagent's and Substrate's API server data; before kagent-fence any pod could connect. The fence now admits only the controller and `ate-system/ate-api-server` ([evidence](../evidence/kagent-fence.md#f5-kagents-postgres-was-open-to-every-pod-with-trust-authentication)). | A managed or chart Postgres with password or certificate authentication and TLS for kagent and Substrate (separate roles, as `substrate_readwrite`/`substrate_owner` already are); keep the fence. | A connection without credentials is refused by Postgres itself (not only by the NetworkPolicy); kagent and Substrate still work (function proof 7 tasks). **Lab 2026-11-28 (lab-hardening2): proven. TCP was already TLS plus client certificates bound to the two clients' service accounts. Plaintext, no-certificate (all four users), superuser and forged-certificate attempts from inside the fence were refused by Postgres (7/7). The socket rule went from trust to peer; function proof 7 tasks, real-tools, KRO and the matrix unchanged ([evidence](../evidence/lab-hardening2.md#p1-21-kagent-postgres-authentication)). For AKS: keep the certificate binding on a managed Postgres.** | David | P1-21 |

## Remaining connectivity FAILs (2026-11-28)

The latest full matrix (2026-11-28T16:55:52Z to 17:03:50Z, kagent-fence, the F3 stopgap and http-hops applied) has
**11 FAIL of 428**: the agents' own tool calls (10) and `P5-egress-to-model` ([http-hops](../evidence/http-hops.md)).
Earlier: 12 FAIL of 428 at 15:48Z (F3 stopgap), 19 FAIL of 397 at 12:27Z with kagent-fence applied, 37 FAIL before the
fence (10:47:06Z to 10:53:40Z) ([evidence/connectivity-matrix.md](../evidence/connectivity-matrix.md),
[kagent-fence](../evidence/kagent-fence.md)); every one needs David and maps to a row above. The F3 row below kept its
cell list for the record: none of those cells FAIL since the stopgap ([f3-stopgap](../evidence/f3-stopgap.md)).
The 34 cells admitted in the 09:30 to 09:34 window (temporary OR rule, BACKLOG P1-19) all refuse now (403).

| Finding | Cells | What the matrix saw | Row above | Backlog |
| --- | --- | --- | --- | --- |
| F1 controller 8083 open to any pod | **0** (was 18, P3): IC-app-{mesh,plain}-controller-a2a-* (14), -controller-api (2), -kagent-ui (2) now dropped by kagent-fence (INCONCLUSIVE by rule, attributed by the fence proof's positive control) | was HTTP 200 with no token | 1 | P1-01 |
| F2 kagent-tools open | **0** (was 2, P1/P2): IC-app-{mesh,plain}-kagent-tools dropped by kagent-fence | was an MCP session on `kagent/kagent-tools` | 1 | P1-17 |
| F3 agent to agent through the controller | 6 (P4): AC-assay-a2a-guard, AC-lookout-a2a-overseer, AC-overseer-a2a-hello, AC-hello-a2a-sentinel, AC-sentinel-a2a-warden, AC-warden-a2a-assay | Substrate egress admits the sandbox's call to the controller, which answers 200; same egress pod and port as the runtime callbacks, so no NetworkPolicy can separate them ([kagent-fence, F3](../evidence/kagent-fence.md#f3-why-a-networkpolicy-cannot-close-it)), and Substrate 1.0.1's egress rules match only hostname and port ([F3 egress](#f3-what-substrate-101-egress-can-express)). **Lab: closed by the off-by-default stopgap since 15:37Z** (0 FAIL; 5 refused `egress-path-denied`, 2 agents declined) ([stopgap](#f3-lab-only-stopgap-and-the-upstream-fixes)); work needs the upstream fix | 1 and 3 | P1-18 |
| Plain-HTTP hops | **1** (was 3, P5): P5-egress-to-model. P5-gateway-to-controller and P5-controller-to-jwks PASS since http-hops (2026-11-28, 377 PASS / 11 FAIL of 428) | model route `http://` on :80; an HTTPS model route needs an ai-gateway listener (David) and Substrate egress trust for a private CA (upstream [kagent-dev/substrate#100](https://github.com/kagent-dev/substrate/issues/100)) ([http-hops](../evidence/http-hops.md)) | 7 (1 and 2 lab-closed) | P1-20 (P1-01, P1-02 lab-closed) |
| Agents' own tool calls | 10 (P6): AC-{assay,lookout,overseer,sentinel,warden}-gateway-own-tool (403 `egress-denied`), FN-{assay,lookout,overseer,sentinel,warden}-own-tool-call | The sandbox's call to its granted tool never reaches the gateway | 3 and 11 | P1-03, RT-02 |

## F3: what Substrate 1.0.1 egress can express

Checked 2026-11-28 (f3-egress-path), read only. Nothing on the cluster was changed. The source was read at the pinned
tags: Substrate `v1.0.1` (commit `20778a6d`), agentgateway `v1.7.0` (commit `26f5aebe`), kagent `v1.0.1`
(commit `558e3d76`).

| Question | Answer | Upstream reference |
| --- | --- | --- |
| Where is the decision made? | `atenet-egress` (agentgateway) fetches the actor's `EgressPolicy` from the Substrate API on every request (`substrateEgress` route policy) and picks one rule | agentgateway `crates/agentgateway/src/http/substrate/README.md`, `egress.rs` `matching_rule` |
| What can a rule match? | Protocol (`http`, `https`, `tls_passthrough`), hostname patterns, ports. **No path, no method, no header match.** | Substrate `api/ateapi/v1/ateapi.proto`: `EgressRule`, `HttpRule`, `HttpsRule`, `TlsPassthroughRule`, `Ports` |
| What can a rule do? | Only `replace_headers` (inject a credential or an actor JWT). Effects never authorize. | `HttpRuleEffects`, `CredentialHeader` |
| How is the matching coded? | `matching_destination_rule(policy, hostname, port, phase)`; the request path is never read | agentgateway `egress.rs` |
| Who writes the controller rule? | kagent writes one `http` rule per origin; the controller origin (port 8083) gets the rule plus an actor JWT with audience `kagent-runtime`. The golden (bootstrap) policy is the same rule with the bootstrap audience | kagent `go/core/internal/substrate/policy.go` `ActorEgressPolicy`, `bootstrapEgressPolicy` |
| Is there a Kubernetes object to edit? | No. The policy is a Substrate API resource (one `default` per actor) that kagent writes. kagent's `EgressPolicy` CRD only **adds** origins, "including all its paths". None exists on the lab | kagent CRD `egresspolicies.api.kagent.dev` |

So Substrate 1.0.1 cannot allow the controller for `/kagent.runtime.v1.*` and refuse `/agents/*`. The approved
egress change in `ate-system` was not made.

**Feature needed (upstream):**

1. Substrate `HttpRule` and `HttpsRule`: an optional `repeated HttpRequestMatch requests` (`path` exact or prefix,
   optional `methods`). When set, a request to the rule's hostname and port must match one entry, or it is refused
   with 403 `actor egress policy denied` and a log reason that names the path. This needs admission validation and a
   functional test like the existing ones in `cmd/ateapi/internal/controlapi/functionaltest/egress_policy_test.go`.
2. agentgateway `substrateEgress`: check `requests` in `matching_rule` after the rule is chosen. The request is
   already available there.
3. kagent `ActorEgressPolicy`: for the runtime origin, emit `requests: [{path prefix "/kagent.runtime.v1.", methods
   [POST]}]`. For the golden policy, emit only `/kagent.runtime.v1.BootstrapService/`.

Paths the runtime uses (lab egress log, 3 h): `/kagent.runtime.v1.TaskStoreService/` `UpdateTask` 3,471, `GetTask` 48,
`SettleTask` 48 and `CreateTask` 47, plus `BootstrapService/GetBootstrapConfig` at actor start (kagent-fence caller
map). The only other path was `/agents/<ns>/<agent>/` 9 times (F3, 200).

Alternatives with the same result: kagent serves the runtime API on its own port (then a NetworkPolicy and the golden
policy name only that port), or kagent refuses `/agents/*` unless the caller is the gateway (SEC-017). The lab-only
stopgap below (a path rule in the egress gateway's own route config) was tried later the same day with David's approval.

## F3: lab-only stopgap and the upstream fixes

Applied on the lab 2026-11-28T15:37:48Z, held ([evidence/f3-stopgap.md](../evidence/f3-stopgap.md)). One agentgateway
`authorization` rule (`require`, fails closed) in Substrate's egress gateway config (`atenet-egress-agentgateway-config`
in `ate-system`, hot-reloaded, no restart): a request to CONNECT port 8083 must be `POST /kagent.runtime.v1.*` with no
`..` or `%`. Result: the five F3 cells that ran are refused `403 egress-path-denied` (two agents declined the probe),
`/api/agents` and `/health` from a sandbox 403, function proof 7 tasks completed, real tool proof exit 0, every runtime
call 200. Rebuild step `f3-stopgap`, **off by default**; undo `scripts/f3-stopgap/rollback.sh`.

| | Lab stopgap (this repo) | Upstream fix |
| --- | --- | --- |
| Where | Substrate's egress gateway config, edited outside Substrate's API (a Helm-owned ConfigMap) | Substrate `HttpRule`/`HttpsRule` request match and agentgateway `substrateEgress` checking it ([kagent-dev/substrate#196](https://github.com/kagent-dev/substrate/issues/196)); kagent separating the runtime API from A2A on the controller (its own port, or a path match for the runtime origin) ([kagent-dev/kagent#3823](https://github.com/kagent-dev/kagent/issues/3823)) |
| Scope | Every actor, every destination on port 8083 | Per actor policy, per origin, written by kagent |
| Survives | Until a `helm upgrade` of `substrate` restores the chart's ConfigMap (re-apply needed; `apply.sh` refuses a drifted object) | Upgrades: part of the product API, admission-validated |
| Decision in logs | `authorization failed` on `default/route0` (matrix `egress-path-denied`) | `actor egress policy denied` with the path (proposed) |
| Use at work | **No.** It edits a vendor-owned object in a protected namespace; at work only the upstream fix or controller-side caller authentication (SEC-017) | Yes, once released and pinned |

Remove the stopgap (`scripts/f3-stopgap/rollback.sh`) when the pinned Substrate and kagent carry the upstream fix, and
re-run the connectivity matrix to see the `AC-*-a2a-*` cells refused with Substrate's own decision.

## Model route authentication

Owner: David (protected namespace `agentgateway-system`, shared provider credential). This run did not change it.

What is needed, exactly:

1. An AgentgatewayPolicy on the ai-gateway model HTTPRoute with `jwtAuthentication` (issuer `<AGENT_JWT_ISSUER>`,
   JWKS over HTTPS, item 2) and `authorization` with ONE expression (agentgateway v1.7.0 ORs the entries of an Allow
   rule's `matchExpressions`, evidence/scan-fixes.md):
   `jwt.aud == "<MODEL_ROUTE_AUDIENCE>" && jwt.sub.startsWith("<AGENT_SUBJECT_PREFIX>uk8s-")`.
2. `rateLimit` (`local`) (and later `global`) with `key: jwt.sub` and a `tokens` limit per agent, so one agent cannot
   spend another's budget.
3. HTTPS from the agents to the model route (MODEL_GATEWAY_URL is `http://` in the lab; Substrate 1.0.1 egress re-originates
   TLS trusting only the image's public bundle, so a private-CA model listener also needs kagent-dev/substrate#100 or a
   locally patched chart, [http-hops](../evidence/http-hops.md#hop-c-substrate-egress-to-the-model-route-not-secured)) and from the gateway to the
   provider with a verified CA.
4. Proof: a token for another audience gets 403, no token 401, an agent over its token budget 429; every SecureAgent's
   ModelConfig already mints actor JWTs with audience `<MODEL_ROUTE_AUDIENCE>` and, since this run, a 300 s lifetime.

## How to use this list

Before AKS: for each row, attach the named test's output to evidence, or a written risk acceptance from David.
Rows 1, 2, 3 and 4 are hard blockers (they break P2, P3, P5 or the admission story); rows 5 to 11 can be accepted
with a dated owner and expiry.
