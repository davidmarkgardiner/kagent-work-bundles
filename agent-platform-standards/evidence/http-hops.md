# http-hops: closing the plain-HTTP hops on the lab (live, lab cluster)

Lab evidence only (`<KRO_CONTEXT>`: kagent 1.0.1, Substrate 1.0.1, agentgateway v1.7.0, Istio 1.31.4 revision `1-31`,
kro v0.10.0); every control stays **work-unverified** on the work cluster. Approval: David, 28 Nov, "make it as secure as
you can but obviously without messing with the functionality", covering reversible changes in the lab's protected
namespaces with recorded before-state, rollback and a function proof. **Optional lab step, off by default**
(`scripts/http-hops`, rebuild step `http-hops`).

**Result, 2026-11-28 (direct run, Opus builder):** two of the three plain-HTTP hops are closed and held; the third needs an
upstream Substrate change and the owner's approval for an HTTPS listener on the shared model gateway.

| Hop | Before | After | Cell |
| --- | --- | --- | --- |
| (a) platform gateway to kagent controller :8083 (every agent route's A2A backend) | plain HTTP; controller outside the mesh | **Istio mutual TLS** with the gateway's identity (`spiffe://cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway`), counted by the controller's own sidecar; **plaintext A2A refused** (`403 RBAC: access denied`) | `P5-gateway-to-controller` FAIL to **PASS** |
| (b) agentgateway controller to the JWKS key server | plain HTTP on a PERMISSIVE port (`uk8s-jwks-controller-fetch`), source-free GET rule | **HTTPS (TLS 1.2+) verified against the lab CA only**, name checked; PERMISSIVE exception and source-free rule removed; a wrong-CA endpoint refused by the controller | `P5-controller-to-jwks` FAIL to **PASS** |
| (c) Substrate egress to the model route (`agentgateway-system/ai-gateway`) | plain HTTP on :80 | **unchanged: not secured** (see [hop c](#hop-c-substrate-egress-to-the-model-route-not-secured)) | `P5-egress-to-model` FAIL (unchanged) |

## Before and after

| | Before (15:48Z, f3-stopgap run) | After (this run) |
| --- | --- | --- |
| Connectivity matrix (`tests/connectivity/run.py`) | 364 PASS, **12 FAIL**, 50 INCONCLUSIVE, 2 SKIPPED of 428 | 16:55:52Z to 17:03:50Z: **377 PASS, 11 FAIL**, 38 INCONCLUSIVE, 2 SKIPPED of 428; P5 **70/1/1/0** (was 3 FAIL) ([connectivity-matrix.md](connectivity-matrix.md)). The 11 FAILs: the agents' own tool calls (10, P1-03) and `P5-egress-to-model` |
| Function proof (`tests/function/run.py`) | 7 PASS, 5 FAIL (5 = own tool calls, P1-03) | after jwks 16:45Z and after both 16:49Z: **7 PASS, 5 FAIL**, the same; all seven tasks `TASK_STATE_COMPLETED` through the front door ([after jwks](http-hops/function-after-jwks.txt), [function-proof.json](function-proof.json)) |
| Real tool proof incl. GitLab (`scripts/real-tools/prove.sh`) | exit 0 | 16:53:13Z: **exit 0**, failures=0, `prove-gitlab.sh` exit 0 ([output](http-hops/real-tools-after.txt)) |
| kro prove (`scripts/kro/prove.sh`, hello) | (JWKS check read the plain-HTTP sidecar counter) | 17:05Z: JWKS check **PASS** "fetched by the agentgateway controller over verified HTTPS"; NetworkPolicy to the JWKS endpoint still drops both probe pods; 1 FAIL unrelated to this run (below) ([output](http-hops/kro-prove-after.txt)) |
| Substrate runtime callbacks through egress to the controller | all 200 | 16:47:30Z to 16:53:58Z: 580 `/kagent.runtime.v1.*` calls, **all 200** (UpdateTask 544, CreateTask, GetTask, SettleTask 12 each); the controller's sidecar counted them as plaintext gRPC 200 (PERMISSIVE for non-A2A paths) |
| F3 stopgap (`ate-system/atenet-egress-agentgateway-config`) | held | **held, untouched** (both rule copies present) |

The kro prove FAIL: "second agent with the same team and purpose" was refused (correctly), but by
`uk8s-grant-matrix` ("not in the grant matrix") before `uk8s-secure-agent-identity` could; the check expects the
identity policy's message. Admission policies were not touched by this run; the check needs a grant-matrix row for its
test name or to accept either refusal (not changed here: not this run's script).

## Hop (a): gateway to kagent controller

Options checked against the pinned versions: kagent 1.0.1 has no TLS setting for the controller's 8083 listener
(`--config=/etc/kagent/controller.yaml`, one `http` port), so agentgateway backend TLS to an HTTPS listener is not
available; ambient needs istio-cni and ztunnel on the node (not installed; the node was left alone); **sidecar
enrolment of the controller alone** is the least invasive option and keeps the other kagent pods untouched.

What changed (apply: `scripts/http-hops/apply.sh <context> a2a`):

| Where | Change |
| --- | --- |
| namespace `kagent` (protected) | label `uk8s.io/mesh=enabled` (istiod discovery; the uk8s admission policies exclude `kagent` by name, so none applies) |
| `kagent/kagent-controller` Deployment (protected, Helm-owned) | pod template label `istio.io/rev=1-31` (the revision's object selector injects this pod only), annotations `traffic.sidecar.istio.io/includeInboundPorts: "8083"`, `includeOutboundIPRanges: ""` (no outbound capture: the controller's calls to Postgres, Substrate and the API server are unchanged), `holdApplicationUntilProxyStarts`. **Restarted once** (new pod 16:47:31Z, 0 restarts since) |
| `kagent/uk8s-a2a-gateway-only` AuthorizationPolicy (new) | DENY `/agents/uk8s-*` unless the source principal is the platform gateway ([a2a-authorization.yaml](../scripts/http-hops/a2a-authorization.yaml)) |
| `kagent` ReferenceGrants `uk8s-a2a-<agent namespace>` (new, 7, kro-owned) | each admits only HTTPRoutes of one agent namespace to Service `kagent-controller` |
| SecureAgent RGD (ours) | `agentRoute` backend is now Service `kagent/kagent-controller:8083` (was the static AgentgatewayBackend): agentgateway's Istio integration originates mesh mTLS only to a Service it can see, not to a static host (the same finding as the tool hop, [mesh-tls](mesh-tls.md)); node `a2aGrant` added |

The sidecar stays PERMISSIVE on 8083 (no PeerAuthentication in `kagent`, none mesh-wide): Substrate's egress gateway
(runtime gRPC callbacks) and the kagent UI are outside the mesh and share that port. The AuthorizationPolicy makes the
**A2A path itself mutual-TLS-only**.

Proof (live):

- The controller's sidecar (read through the API server's pod proxy, port 15090; no exec in `kagent`):
  `istio_tcp_connections_opened_total{reporter="destination",source_principal="spiffe://cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway",connection_security_policy="mutual_tls"}`
  rose during the function proof (20,239 bytes on one pooled connection at 16:50Z); the matrix run counted 2 to 3
  connections across its front-door phase. agentgateway's mesh mTLS arrives as TCP at the sidecar (no Istio HTTP
  ALPN), so the A2A requests are counted as mTLS connections, not as HTTP requests.
- Plaintext negative: `GET /agents/uk8s-platform-hello/uk8s-platform-hello-agent/.well-known/agent-card.json` straight
  to the pod's 8083 through the API server's pod proxy (outside the mesh): **`403 RBAC: access denied`** from the
  sidecar; positive control on the same path outside the rule (`/api/version`): answered. In the matrix:
  `P5-gateway-to-controller` PASS with the note "controller sidecar mutual_tls requests from the gateway principal:
  2 -> 3; plaintext A2A to 8083 (agent assay): 403 RBAC: access denied; AuthorizationPolicy uk8s-a2a-gateway-only DENY".
- All seven agents completed their task through the front door before and after; gateway log lines show the agent
  routes now resolve to the controller pod endpoint (`endpoint=<IP>:8083`) with `http.status=200`.

Still open on this hop: the controller does not authenticate callers itself (SEC-017); non-A2A paths on 8083 (Substrate
runtime API, `/api`) are plaintext from off-mesh callers. Fully STRICT on 8083 needs the runtime API on its own
listener: kagent-dev/kagent#3823 (existing, open). A `helm upgrade` of kagent drops the pod-template change (the
sidecar goes; the routes still work over plain HTTP); re-run `apply.sh <context> a2a` after one.

## Hop (b): JWKS over HTTPS

agentgateway v1.7.0's controller fetches remote JWKS itself (outside the mesh) and pushes the keys to the proxies. Its
`jwks.remote.backendRef` plus an AgentgatewayBackend with `policies.tls.caCertificateRefs` is the supported way to
trust a private CA (also used on the stack chart path, STACK-07).

What changed (apply: `scripts/http-hops/apply.sh <context> jwks`), only in `uk8s-*` namespaces:

| Where | Change |
| --- | --- |
| `uk8s-platform-gateway` | Secret `uk8s-platform-jwks-tls` (serving certificate from the lab CA for the JWKS Service names, `scripts/replica/tls.sh`; key only in the Secret); ConfigMap `uk8s-lab-ca` (the lab CA's public certificate) |
| LabPlatform RGD (ours) | the JWKS container serves TLS 1.2+ on 8443 only (Python `ssl`, certificate from the Secret); 8443 is outside the sidecar's inbound capture (TLS ends in the container); Service port 8443 `https`; NetworkPolicy admits only the agentgateway controller, now on 8443; `jwksPeerException` (PERMISSIVE 8080) and `jwksAllowKeys` (source-free GET rule) **removed**; new AgentgatewayBackend `uk8s-platform-jwks` (static host, TLS, CA `uk8s-lab-ca`, SNI the Service name). JWKS pods restarted once (16:44Z) |
| SecureAgent RGD (ours) | all 16 remote JWKS references use `backendRef: uk8s-platform-gateway/uk8s-platform-jwks`, `jwksPath: /jwks.json`; node `jwksGrant`: one ReferenceGrant per agent namespace in `uk8s-platform-gateway` (from that namespace's AgentgatewayPolicies to that backend only) |

Proof (live):

- Controller log: `fetching jwks` `https://uk8s-platform-jwks.uk8s-platform-gateway.svc.cluster.local:8443/jwks.json`
  at 16:44:09Z, answered (the JWKS container logged `GET /jwks.json` 200 at 16:44:09Z), and every 5 minutes since with
  no error; the matrix cell reads "16 remote JWKS references, all through a TLS backend that verifies the lab CA; last
  controller fetch https://...:8443/jwks.json, no error".
- **Wrong CA refused:** `scripts/http-hops/jwks-negative.sh` (16:52Z) pointed a policy with no live target at the same
  endpoint through a backend trusting a throwaway CA: the controller logged `x509: certificate signed by unknown
  authority` on every retry, PASS; the objects were removed by name after.
- **Wrong name refused:** during the rollout one fetch reached a pod still on the old template, whose sidecar answered
  with its Istio certificate (SPIFFE URI only): `x509: certificate is not valid for any names, but wanted to match
  uk8s-platform-jwks.uk8s-platform-gateway.svc.cluster.local`. The controller verifies the URL's host name; whether it
  also honours `verifySubjectAltNames` was not shown (a backend expecting another name produced no separate fetch).
- No front-door call failed: function proof 7 tasks after the change, every agent route and tool route kept its 401/403
  decisions in the matrix (P1 and P2: 0 FAIL).

Not proven here: a measured stale-key window and a JWKS outage failing closed (AT-07, P1-08).

## Hop (c): Substrate egress to the model route (not secured)

The agents' model calls leave the gVisor sandbox through Substrate's egress gateway (`ate-system/atenet-egress`) to
the shared model route (`MODEL_GATEWAY_URL`, the ai-gateway Service on port 80, plain HTTP). Closing it needs all three of:

1. **An HTTPS listener for the model route** on `agentgateway-system/ai-gateway` (or a separate model gateway with its
   own copy of the provider credential). The build rules protect ai-gateway and its listeners; David's approval is
   needed for that specific change. Not done.
2. **Substrate egress must trust that listener's CA.** atenet-egress terminates the actor's TLS and re-originates it
   with `backendTLS.root: /etc/ssl/certs/ca-certificates.crt`, hard-coded in the Substrate 1.0.1 chart; a private CA
   fails with `UnknownIssuer` (seen in [team-complete](team-complete.md#3-the-agents-own-outbound-tool-call-not-possible-in-this-lab-and-why)),
   and pointing the root at the private CA would drop the public roots. The stack chart works around it by patching the
   pinned chart locally (`charts/uk8s-agent-stack/prepare.py`, `atenetEgress.upstreamCaSecret`), which on this lab
   would mean a Substrate `helm upgrade` (which also resets the F3 stopgap) and an egress restart. **Upstream:**
   [kagent-dev/substrate#100](https://github.com/kagent-dev/substrate/issues/100) "Egress gateway: trust extra CAs for
   upstream TLS without replacing the public roots" (open; found by the duplicate search, so no new issue was filed).
3. The ModelConfig base URL in the SecureAgent RGD moved to `https://` (kagent then writes the actor's egress rule for
   the https origin), plus JWT authentication and per-agent budgets on the route (P1-20).

## Rollback

Before-state: the kagent controller's pod-template labels and annotations and the `kagent` namespace labels in
[http-hops/before-kagent-controller.json](http-hops/before-kagent-controller.json); the two live RGDs before the change
are kept **outside the repository** (they carry private lab settings) in
`~/.local/state/agent-platform-standards/http-hops/` (`$HTTP_HOPS_STATE`):

| File | sha256 | Nodes |
| --- | --- | --- |
| `before-rgd-uk8s-lab-platform.json` | `451e1f9feb1804d48a2f45cbf104133818a692c1328cc7ba1c0382befe248009` | 25, including `jwksPeerException`, `jwksAllowKeys` |
| `before-rgd-uk8s-secure-agent.json` | `aa0be30f5e0d39efa4eeb230bf407af4a60ab0de693475c37b8ad98f27694f1b` | 19 |

Undo one hop: `scripts/http-hops/rollback.sh kind-kagent-lab jwks` (RGDs back, JWKS pods restart; the Secret and the
public CA ConfigMap stay) or `... a2a` (AuthorizationPolicy removed, routes back to the static backend, the five
pod-template keys removed by JSON patch, namespace label removed; **restarts kagent-controller once**). Each keeps the
other hop if it is applied. Server-side dry runs of every rollback write passed at 17:05Z. Not needed; not run.
`scripts/kro/install.sh` and `scripts/kro/lab.sh` keep the step when it is live (`render.py keep`), so a routine
re-install cannot leave the policies pointing at a removed backend.

## Cluster state at the end

Both hops **applied and held**. Changed in protected namespaces (approved, reversible): `kagent` namespace label, the
controller's pod template (restarted once), AuthorizationPolicy `uk8s-a2a-gateway-only`, 7 ReferenceGrants. Not
changed: `agentgateway-system` (ai-gateway generation 1), `ate-system` (F3 stopgap intact), `default`,
`podcertificate-controller-system`, `local-path-storage`, `kube-system`, the node. Restarted in our namespaces: the two
JWKS pods (16:44Z). Registry claim on `the lab cluster` released at the end.
