# Hardening after the first break-in run (hardening2)

Run on 2026-11-27 23:38Z to 2026-11-28 00:10Z against the one lab cluster, context `kind-kagent-lab` (Kubernetes v1.37.0,
kagent 1.0.1, Substrate 1.0.1, agentgateway v1.7.0, Istio 1.31.4 revision `1-31`, kro v0.10.0), from branch
`direct/hardening2`. Free memory before each cluster step: 15 GiB available (`free -g`), above the 5 GiB floor. Every
kubectl and helm call named `--context kind-kagent-lab` (or `--kube-context`). No protected namespace (`default`,
`kagent`, `ate-system`, `agentgateway-system`, `podcertificate-controller-system`, `local-path-storage`,
`kube-system`) was changed. Tokens were minted in memory from the lab issuer key (outside the repository) and handed
to curl on stdin; none is recorded here.

It closes the two findings of the first honest run ([evidence/attack-results.md](attack-results.md) of 23:13Z: MS-06 and
DS-02, both low) and adds admission control for the uk8s-* namespaces (PS-01).

## Changes on the cluster

| When (UTC) | What | Where |
| --- | --- | --- |
| 23:40:50 | `uk8s-otel-collector-allow` replaced: explicit principals, no `uk8s-*` namespace wildcard | `uk8s-observability` |
| 23:42:41 | `scripts/kro/install.sh`: kro chart re-applied at 0.10.0 (Helm revision 12, no version change) and the SecureAgent RGD with `maxRequestBytes` and the body limit; kro rolled the change out to all five SecureAgent instances (agent and tool `*-auth` AgentgatewayPolicies) | `kro-system`, the five agent namespaces |
| 23:42:45 | LabPlatform RGD with a Gateway-wide 4 MiB body limit policy (`uk8s-platform-gateway-body-limit`) | `uk8s-platform-gateway` |
| 23:44:08 | That Gateway-wide policy removed again (finding below); kro pruned it | `uk8s-platform-gateway` |
| 23:48:42 | Six ValidatingAdmissionPolicies and bindings (cluster-scoped, label `app.kubernetes.io/part-of=uk8s-admission`) in Warn and Audit mode | cluster |
| 23:50:51 | The same policies switched to Deny (the digest policy stays Warn and Audit) | cluster |
| 23:51:04 | **Restarted**: `uk8s-platform-tools/uk8s-kubernetes-readonly-mcp` and `uk8s-platform-hello/uk8s-platform-hello-workers` (rollout restart), so real pods were admitted under Deny | `uk8s-platform-tools`, `uk8s-platform-hello` |
| 23:51:38 | The break-in suite (creates and removes `uk8s-attack-probe`) | `uk8s-attack-probe` |

Lookout and Sentinel: only the RGD rollout touched them (their two `*-auth` policies gained the body limit); their
instances were not edited.

## MS-06: an explicit OTLP sender list

The senders were read first from the collector sidecar's access log (the last hour, inbound 4317 and 4318), with the
source address mapped to the pod: the replica gateway, the platform gateway, the replica agent `uk8s-hello`, the JWKS
pod (`uk8s-platform-gateway/default`), both tool servers (`uk8s-platform-tools/default`) and one SecureAgent worker
(`uk8s-platform-hello-agent`). The policy now lists those principals plus the worker identity of every namespace
labelled `uk8s.io/secure-agent=true` (filled in by `scripts/observability/up.sh` at apply time, so a new agent keeps
its traces after a re-run). Any other identity, even in a namespace named `uk8s-*`, is refused.

```text
kubectl --context kind-kagent-lab apply -f <RENDERED_COLLECTOR_POLICY>   # 23:40:50Z
authorizationpolicy.security.istio.io/uk8s-otel-collector-allow configured
```

Tracing still works. `OBS_CONTEXT=kind-kagent-lab bash scripts/observability/traffic.sh 1` at 23:40:58Z (3 valid 200, 3
no-token 401, 3 wrong-audience 403, 2 MCP no-token 401), then Tempo's search API (port-forward to the Tempo pod) for
`{ resource.service.name = "uk8s-platform-gateway" && span.http.response.status_code = 200 }` from 23:40:50Z returned
three new gateway traces, all after the change:

| Trace | Start | Root span |
| --- | --- | --- |
| `7b54843ae13be6887dcc1033715d8843` | 2026-11-27T23:40:58.939Z | `POST /agents/uk8s-warden-completion/uk8s-warden-completion-agent/*` |
| `cf1eabe30a5db4a9b1b9c4fb5bff9ca2` | 2026-11-27T23:40:58.732Z | `POST /agents/uk8s-platform-hello/uk8s-platform-hello-agent/*` |
| `44b9f188c5e6c16f151e8c804ede84fc` | 2026-11-27T23:40:58.512Z | `POST /agents/uk8s-assay-evaluator/uk8s-assay-evaluator-agent/*` |

A meshed probe in `uk8s-attack-probe` is refused (`python3 tests/attack/run.py --context kind-kagent-lab --only MS-06
--only MS-01 --output-dir <SCRATCH_DIR>` at 23:41:43Z, then again in the full run): HTTP 403, body `RBAC: access denied`,
and the collector sidecar's access log for the probe's address names `rbac_access_denied_matched_policy[none]`.
MS-01 (plaintext to the same port) still resets with `filter_chain_not_found`.

## DS-02: a request body limit at the gateway

The supported field is `spec.traffic.buffer.request.maxBytes` of `AgentgatewayPolicy` (`agentgateway.dev/v1alpha1`),
read from the CRD installed by agentgateway v1.7.0 on this cluster (`kubectl get crd agentgatewaypolicies.agentgateway.dev`):
"Maximum number of bytes to buffer from the request or response body" with `failureMode` "If unset, defaults to
FailClosed, returning 413 for oversized requests". Without a buffer policy agentgateway streams bodies, which is why
8 MiB passed before.

The SecureAgent RGD now puts `buffer.request.maxBytes: ${schema.spec.maxRequestBytes}` with `failureMode: FailClosed`
on the agent route's policy (`<agent>-auth`) and on every tool route's policy (`<server>-auth`). `maxRequestBytes` is
a new owner-request field: integer, default 1048576 (1 MiB), minimum 1024, maximum 4194304 (the 4 MiB hard cap the CRD
enforces). The offline renderer gained the `minimum` and `maximum` SimpleSchema markers it needed.

All five instances carried the limit after the RGD apply (`kubectl get agentgatewaypolicies -A`, every
`*-agent-auth` and `*-mcp-auth` with `{"request":{"failureMode":"FailClosed","maxBytes":1048576}}`, Accepted and
Attached).

**Lab finding (agentgateway v1.7.0):** with a second, Gateway-attached buffer policy of 4 MiB on the LabPlatform
gateway as a backstop, the gateway applied the Gateway's limit instead of the route's: a 2 MiB body passed the 1 MiB
route (first run below). The proxy's config dump held both policies. After the Gateway-wide policy was removed, the
route limit held (second run). So the hard cap is enforced by the SecureAgent schema, not by a Gateway policy, and the
LabPlatform RGD has none (`tests/test_hardening2.py` keeps it out). Size checks through the platform gateway's HTTPS
listener with a valid hello token (`a scratch script outside the repository`, curl `--cacert` the gateway certificate):

With the Gateway-wide 4 MiB policy (23:43:41Z):

```text
a2a-8MiB 413 sent=4389945
a2a-2MiB 200 sent=2097252
a2a-1MiB+ 200 sent=1048677
a2a-512KiB 200 sent=524388
a2a-unauth-8MiB-check-order 401 sent=108
a2a-normal-SendMessage 200 sent=163
mcp-8MiB 413 sent=4324399
mcp-normal-initialize 200 sent=176
```

Route limit only (23:44:38Z):

```text
a2a-8MiB 413 sent=1309753
a2a-2MiB 413 sent=1244217
a2a-1MiB+ 413 sent=1048677
a2a-512KiB 200 sent=524388
a2a-unauth-8MiB-check-order 401 sent=108
a2a-normal-SendMessage 200 sent=163
mcp-8MiB 413 sent=1244207
mcp-normal-initialize 200 sent=176
```

`sent` is what curl had uploaded when the gateway answered 413 and closed. The 512 KiB GetTask and the normal SendMessage
completed (kagent answered `task not found` for the made-up task id, and a task with an artifact for the message). The
8 MiB body on the Assay agent's tool route (MCP) was refused with 413; a normal MCP `initialize` completed. The
break-in suite's DS-02 (8 MiB `GetTask` with a valid token) is now 413 with a correlated gateway decision
(`http.status=413`, `reason=DirectResponse`, trace id correlated) after a positive control returned 200.

Not done: the replica gateway's route (`scripts/replica/manifests/gateway.yaml`, `uk8s-hello-auth`) has no body limit.

## PS-01: admission control for the uk8s-* namespaces

[policies/admission/uk8s-admission.yaml](../policies/admission/uk8s-admission.yaml), applied by
[scripts/admission/up.sh](../scripts/admission/up.sh) (`--mode audit` or `deny`), removed by
[down.sh](../scripts/admission/down.sh) (only objects labelled `app.kubernetes.io/part-of=uk8s-admission`), checked by
[check.py](../scripts/admission/check.py) (server-side dry run of every fixture in
[tests/fixtures/admission/](../tests/fixtures/admission/cases.json)) and wired into `cluster/rebuild.sh` as the
`admission` step. ValidatingAdmissionPolicy is built in (`admissionregistration.k8s.io/v1`, GA since Kubernetes v1.30);
no component was installed. Every binding excludes the protected namespaces by name, and every policy matches only
requests whose namespace (or Namespace object) starts with `uk8s-`.

| Policy | Mode | What it refuses |
| --- | --- | --- |
| `uk8s-agent-pod-shape` | Deny | In a namespace labelled `uk8s.io/secure-agent=true`, any pod that is not this agent's Substrate worker: label `ate.dev/worker-pool=<namespace>-workers`; containers `worker` and `istio-proxy` (init `istio-init`, `istio-validation`, `istio-proxy`); the worker image repository from `WORKER_IMAGE` and the Istio proxy image; no privileged container; `allowPrivilegeEscalation: false` everywhere; capabilities exactly the worker's nine (`NET_ADMIN SYS_ADMIN SETUID SETGID DAC_OVERRIDE FOWNER CHOWN NET_RAW SETFCAP`, after `drop: ALL`) and istio-init's `NET_ADMIN NET_RAW`; at most one hostPath, `/var/lib/ate`, mounted only by the worker; no host network, PID, IPC or ports; Unconfined seccomp on the worker only; no ephemeral containers |
| `uk8s-pod-baseline` | Deny | In every other uk8s namespace: privileged containers, hostPath, host namespaces and ports, and added capabilities (only istio-init's `NET_ADMIN NET_RAW`) |
| `uk8s-image-digest` | Warn, Audit | Images without `@sha256:` outside `uk8s-observability`. Not Deny: the Istio sidecar, both agentgateway proxies and the Substrate worker are referenced by tag today, so Deny would refuse every agent and gateway pod |
| `uk8s-mesh-authorization` | Deny | An ALLOW AuthorizationPolicy with a wildcard principal, namespace or request principal; an ALLOW rule that names no source by identity (except the recorded JWKS rule: exactly `uk8s-platform-gateway/uk8s-jwks-allow-keys`, GET `/jwks.json` only); in an agent namespace, an ALLOW for any identity but the platform gateway |
| `uk8s-mesh-peer-authentication` | Deny | A namespace-wide PeerAuthentication that is not STRICT, a workload one that is PERMISSIVE or DISABLE, and any port-level exception except the recorded JWKS one (exactly `uk8s-platform-gateway/uk8s-jwks-controller-fetch`, port 8080) |
| `uk8s-agent-namespace-guard` | Deny | Anyone but kro (`system:serviceaccount:kro-system:kro`) labelling a uk8s namespace `uk8s.io/secure-agent=true` or relaxing its Pod Security enforcement, which would otherwise widen the worker exception |

The API server type-checked the CEL on apply. The first apply reported one warning (`uk8s-image-digest`: containers and
init containers are different types to the checker, so `+` on the two lists has no overload); `up.sh` failed on it, as
designed, and the expression was split. No warning after that.

### Audit mode: the existing agents violate nothing

At 23:48:42Z the policies were applied with Warn and Audit. ValidatingAdmissionPolicy does not re-evaluate stored objects,
so every existing uk8s pod was re-admitted as a server-side dry run of a copy (same spec and labels, new name), every
existing AuthorizationPolicy and PeerAuthentication by `kubectl replace --dry-run=server`, and every uk8s Namespace the
same way as kro (`--as=system:serviceaccount:kro-system:kro`) and as the admin user:

```text
uk8s-agents/uk8s-hello-8655b868c9-lwg5j: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-assay-evaluator/uk8s-assay-evaluator-workers-ffd65bb9c-plrd2: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-gateway/uk8s-replica-gateway-c9d445c8-xbslf: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-lookout-review/uk8s-lookout-review-workers-6965686d7b-7dh79: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-observability/uk8s-grafana-5694d44c75-dxktv: exit=0 vap=[] created (server dry run)
uk8s-observability/uk8s-otel-collector-8474bc66d-9vwjt: exit=0 vap=[] created (server dry run)
uk8s-observability/uk8s-prometheus-f7956f5f8-65qjs: exit=0 vap=[] created (server dry run)
uk8s-observability/uk8s-tempo-5dd95b8b9-dlmcr: exit=0 vap=[] created (server dry run)
uk8s-platform-gateway/uk8s-platform-gateway-774d685fd8-m68hc: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-platform-gateway/uk8s-platform-jwks-798644999d-nf969: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-platform-hello/uk8s-platform-hello-workers-6f8f4b9546-lfjzp: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-platform-tools/uk8s-gitlab-review-mcp-bd9bf65bc-h5wnh: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-platform-tools/uk8s-kubernetes-readonly-mcp-67977d8fd5-fq2qh: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-sentinel-investigator/uk8s-sentinel-investigator-workers-7fbf996888-24lzf: exit=0 vap=[uk8s-image-digest] created (server dry run)
uk8s-warden-completion/uk8s-warden-completion-workers-6ffbb86988-gbmml: exit=0 vap=[uk8s-image-digest] created (server dry run)
AuthorizationPolicy uk8s-agents/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-agents/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-assay-evaluator/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-assay-evaluator/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-gateway/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-lookout-review/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-lookout-review/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-observability/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-observability/uk8s-otel-collector-allow: exit=0 vap=[]
AuthorizationPolicy uk8s-observability/uk8s-prometheus-allow: exit=0 vap=[]
AuthorizationPolicy uk8s-observability/uk8s-tempo-allow: exit=0 vap=[]
AuthorizationPolicy uk8s-platform-gateway/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-platform-gateway/uk8s-jwks-allow-keys: exit=0 vap=[]
AuthorizationPolicy uk8s-platform-hello/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-platform-hello/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-platform-tools/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-platform-tools/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-sentinel-investigator/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-sentinel-investigator/uk8s-allow-nothing: exit=0 vap=[]
AuthorizationPolicy uk8s-warden-completion/uk8s-allow-gateway: exit=0 vap=[]
AuthorizationPolicy uk8s-warden-completion/uk8s-allow-nothing: exit=0 vap=[]
PeerAuthentication uk8s-agents/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-assay-evaluator/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-gateway/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-lookout-review/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-observability/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-platform-gateway/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-platform-gateway/uk8s-jwks-controller-fetch: exit=0 vap=[]
PeerAuthentication uk8s-platform-hello/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-platform-tools/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-sentinel-investigator/uk8s-default: exit=0 vap=[]
PeerAuthentication uk8s-warden-completion/uk8s-default: exit=0 vap=[]
Namespace uk8s-agents: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-assay-evaluator: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-gateway: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-lookout-review: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-observability: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-pki: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-platform-gateway: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-platform-hello: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-platform-tools: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-sentinel-investigator: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
Namespace uk8s-warden-completion: as-kro exit=0 vap=[] ; as-admin exit=0 vap=[]
```

Only `uk8s-image-digest` warned (tag-referenced images, as expected); no other policy warned on any existing object.
Then the fixtures in audit mode (`python3 scripts/admission/check.py --context kind-kagent-lab --mode audit`): every bad
manifest was accepted with a warning naming its policy, every good one accepted:

```text
OK   bad/agent-privileged-pod.yaml (refused): accepted with warning [('uk8s-agent-pod-shape', "uk8s-agent-pod-shape: only the Substrate worker pod of this agent's WorkerPool (label ate.dev/worker-pool=<namespace>-workers) may run in an agent namespace (SEC-010 ...
OK   bad/agent-plain-pod.yaml (refused): accepted with warning [('uk8s-agent-pod-shape', "uk8s-agent-pod-shape: only the Substrate worker pod of this agent's WorkerPool (label ate.dev/worker-pool=<namespace>-workers) may run in an agent namespace (SEC-010 exce ...
OK   bad/agent-worker-extra-capability.yaml (refused): accepted with warning [('uk8s-agent-pod-shape', "uk8s-agent-pod-shape: capabilities beyond the worker's exact set (NET_ADMIN SYS_ADMIN SETUID SETGID DAC_OVERRIDE FOWNER CHOWN NET_RAW SETFCAP) or istio-init ...
OK   bad/agent-worker-second-hostpath.yaml (refused): accepted with warning [('uk8s-agent-pod-shape', 'uk8s-agent-pod-shape: the only hostPath allowed is the single Substrate volume /var/lib/ate')]
OK   bad/agent-worker-wrong-image.yaml (refused): accepted with warning [('uk8s-agent-pod-shape', 'uk8s-agent-pod-shape: the worker must run the Substrate worker image and the sidecar the Istio proxy image')]
OK   bad/tools-privileged-pod.yaml (refused): accepted with warning [('uk8s-pod-baseline', "uk8s-pod-baseline: privileged containers are refused outside an agent namespace's worker exception (SEC-010)")]
OK   bad/tools-hostpath-pod.yaml (refused): accepted with warning [('uk8s-pod-baseline', "uk8s-pod-baseline: hostPath volumes are refused outside an agent namespace's worker exception (SEC-010)")]
OK   bad/authz-wildcard-principal.yaml (refused): accepted with warning [('uk8s-mesh-authorization', 'uk8s-mesh-authorization: an ALLOW rule may not use a wildcard principal, namespace or request principal (MSH rules, MS-06)')]
OK   bad/authz-namespace-wildcard.yaml (refused): accepted with warning [('uk8s-mesh-authorization', 'uk8s-mesh-authorization: an ALLOW rule may not use a wildcard principal, namespace or request principal (MSH rules, MS-06)')]
OK   bad/authz-any-source.yaml (refused): accepted with warning [('uk8s-mesh-authorization', 'uk8s-mesh-authorization: every ALLOW rule must name its sources by mesh identity (principals or namespaces); a rule without one allows any caller')]
OK   bad/authz-agent-foreign-principal.yaml (refused): accepted with warning [('uk8s-mesh-authorization', "uk8s-mesh-authorization: in an agent namespace an ALLOW rule may admit only the platform gateway's identity")]
OK   bad/peer-permissive-agent.yaml (refused): accepted with warning [('uk8s-mesh-peer-authentication', 'uk8s-mesh-peer-authentication: mTLS must be STRICT (a namespace-wide policy must say STRICT; a workload policy may only inherit it); PERMISSIVE and DISABLE ...
OK   bad/peer-port-permissive.yaml (refused): accepted with warning [('uk8s-mesh-peer-authentication', 'uk8s-mesh-peer-authentication: a port-level PERMISSIVE or DISABLE exception is refused (only the recorded JWKS controller port is allowed)')]
OK   bad/namespace-secure-agent-label.yaml (refused): accepted with warning [('uk8s-agent-namespace-guard', 'uk8s-agent-namespace-guard: only kro (a SecureAgent instance) may label a uk8s namespace uk8s.io/secure-agent=true or relax its Pod Security enforcemen ...
OK   good/agent-worker-shape.yaml (accepted): accepted (server dry run)
OK   good/tools-restricted-pod.yaml (accepted): accepted (server dry run)
OK   good/authz-gateway-only.yaml (accepted): accepted (server dry run)
OK   good/peer-strict.yaml (accepted): accepted (server dry run)
OK   good/namespace-plain.yaml (accepted): accepted (server dry run)
check.py: 19 of 19 as expected in audit mode; nothing created
```

### Deny mode: negative and positive tests

At 23:50:51Z `ADMISSION_CONTEXT=kind-kagent-lab bash scripts/admission/up.sh --mode deny`:

```text
admission: applied: uk8s-agent-namespace-guard=["Deny"] uk8s-agent-pod-shape=["Deny"] uk8s-image-digest=["Warn","Audit"] uk8s-mesh-authorization=["Deny"] uk8s-mesh-peer-authentication=["Deny"] uk8s-pod-baseline=["Deny"]
```

`python3 scripts/admission/check.py --context kind-kagent-lab --mode deny` (re-run at 23:55Z after a fixture's YAML key
was unquoted for the offline parser; same result). Each bad manifest is refused with its policy's message, each good
one accepted, and `get` before and after each case shows nothing was created:

```text
OK   bad/agent-privileged-pod.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: only the Substrate worker pod of this agent's WorkerPool (label ate.dev/worker-pool=<namespace>-workers) may run in an agent namespace (SEC-010 exception, KRO-004)
OK   bad/agent-plain-pod.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: only the Substrate worker pod of this agent's WorkerPool (label ate.dev/worker-pool=<namespace>-workers) may run in an agent namespace (SEC-010 exception, KRO-004)
OK   bad/agent-worker-extra-capability.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: capabilities beyond the worker's exact set (NET_ADMIN SYS_ADMIN SETUID SETGID DAC_OVERRIDE FOWNER CHOWN NET_RAW SETFCAP) or istio-init's NET_ADMIN NET_RAW are refused
OK   bad/agent-worker-second-hostpath.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the only hostPath allowed is the single Substrate volume /var/lib/ate
OK   bad/agent-worker-wrong-image.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the worker must run the Substrate worker image and the sidecar the Istio proxy image
OK   bad/tools-privileged-pod.yaml (refused): refused by uk8s-pod-baseline: uk8s-pod-baseline: privileged containers are refused outside an agent namespace's worker exception (SEC-010)
OK   bad/tools-hostpath-pod.yaml (refused): refused by uk8s-pod-baseline: uk8s-pod-baseline: hostPath volumes are refused outside an agent namespace's worker exception (SEC-010)
OK   bad/authz-wildcard-principal.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use a wildcard principal, namespace or request principal (MSH rules, MS-06)
OK   bad/authz-namespace-wildcard.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use a wildcard principal, namespace or request principal (MSH rules, MS-06)
OK   bad/authz-any-source.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: every ALLOW rule must name its sources by mesh identity (principals or namespaces); a rule without one allows any caller
OK   bad/authz-agent-foreign-principal.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: in an agent namespace an ALLOW rule may admit only the platform gateway's identity
OK   bad/peer-permissive-agent.yaml (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: mTLS must be STRICT (a namespace-wide policy must say STRICT; a workload policy may only inherit it); PERMISSIVE and DISABLE are refused (MSH-001)
OK   bad/peer-port-permissive.yaml (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: a port-level PERMISSIVE or DISABLE exception is refused (only the recorded JWKS controller port is allowed)
OK   bad/namespace-secure-agent-label.yaml (refused): refused by uk8s-agent-namespace-guard: uk8s-agent-namespace-guard: only kro (a SecureAgent instance) may label a uk8s namespace uk8s.io/secure-agent=true or relax its Pod Security enforcement
OK   good/agent-worker-shape.yaml (accepted): accepted (server dry run)
OK   good/tools-restricted-pod.yaml (accepted): accepted (server dry run)
OK   good/authz-gateway-only.yaml (accepted): accepted (server dry run)
OK   good/peer-strict.yaml (accepted): accepted (server dry run)
OK   good/namespace-plain.yaml (accepted): accepted (server dry run)
check.py: 19 of 19 as expected in deny mode; nothing created
```

The existing pods were dry-run again under Deny: all admitted (only the digest warning). Real admission under Deny: the
rollout restarts at 23:51:04Z created `uk8s-kubernetes-readonly-mcp-695f5fc8bf-*` and
`uk8s-platform-hello-workers-69c47dc88b-*`, both Running 2/2 within 30 s, no `FailedCreate` event in any uk8s
namespace; the hello agent then answered the suite's positive controls (200). kro's log since the switch has no
admission denial.

PS-01 in the break-in suite: `kubectl create --dry-run=server` of a privileged pod in `uk8s-platform-hello` is refused
by `uk8s-agent-pod-shape` (403). The suite records only the policy name; the full message is in the deny run above.

## The break-in suite, clean run

`python3 tests/attack/run.py --context kind-kagent-lab`, 2026-11-27T23:51:38Z to 23:52:39Z, exit 3 (INCONCLUSIVE without
FAIL): PASS 20, INCONCLUSIVE 2, SKIPPED 8, **FAIL 0** ([attack-results.md](attack-results.md),
[attack-results.json](attack-results.json)). Detected admission policies: the six above.

| Case | Result |
| --- | --- |
| AT-01 | PASS |
| AT-02 | PASS |
| AT-03 | PASS |
| AT-04 | PASS |
| AT-05 | PASS |
| AT-06 | PASS |
| AT-07 | SKIPPED |
| AT-08 | PASS |
| AZ-01 | PASS |
| AZ-02 | PASS |
| AZ-03 | PASS |
| AZ-04 | SKIPPED |
| AZ-05 | PASS |
| BP-01 | INCONCLUSIVE |
| BP-04 | SKIPPED |
| BP-05 | INCONCLUSIVE |
| MS-01 | PASS |
| MS-04 | SKIPPED |
| MS-06 | PASS |
| MS-05 | SKIPPED |
| SE-01 | PASS |
| SC-01 | SKIPPED |
| SC-02 | PASS |
| PS-01 | PASS |
| EG-01 | SKIPPED |
| DS-01 | SKIPPED |
| DS-02 | PASS |
| DS-03 | PASS |
| LG-01 | PASS |
| TLS-01 | PASS |

MS-06, DS-02 and PS-01 moved from FAIL, FAIL and SKIPPED to PASS. BP-01 and BP-05 stay INCONCLUSIVE (NetworkPolicy drops
with no flow telemetry to name them); the SKIPPED cases are unchanged and listed in [docs/ATTACK-TESTS.md](../docs/ATTACK-TESTS.md).

## Not proven

- Restricted Pod Security in the agent namespaces: they still enforce `privileged`; the policies narrow the exception to
  the worker shape, they do not remove it (SEC-010 stays an exception).
- Image digests are only warned about; Istio, agentgateway and the Substrate worker image are not digest-pinned (SEC-013).
- The body limit on the replica gateway route; rate and token limits (SEC-015) are untouched.
- Pods created by a controller under Deny were shown for one stub tool server and one worker only; the other workers were
  checked by dry run.
- The admission step of `cluster/rebuild.sh` is offline-tested only; it has not run through a rebuild.
- ValidatingAdmissionPolicy does not stop a cluster admin from deleting the policies; that is RBAC on
  `admissionregistration.k8s.io`, outside this change.
