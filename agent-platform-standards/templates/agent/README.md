# Secure-by-default agent template

A starting set of manifests for one agent, using the example domain `uk8s-support-triage`. It is for an engineer or agent
creating a new agent. The set is 8 YAML files holding 11 documents. It is never applied to a cluster from this repository.

## Use it

1. Copy this directory.
2. Rename `uk8s-support-triage` everywhere, keeping the `uk8s-` prefix (`uk8s-<purpose>` or `uk8s-<team>-<purpose>`) and
   following [the naming convention](../../naming/CONVENTION.md), approved by David on 27 Nov 2026.
3. Also rename the tool server `uk8s-support-tickets-mcp` (its object and the Agent's reference to it), and rewrite
   `description`, `systemPrompt` and the tool names for the new job. Renaming `uk8s-support-triage` does not change them.
4. Replace each placeholder in your GitOps repository, never in this one.
5. List in `tools` only the MCP tools the agent's job needs.
6. From this repository's root, run these, where `<dir>` is your copy:

   ```bash
   python3 tools/check_schema.py <dir>
   python3 tools/check_naming.py <dir>/*.yaml
   python3 tools/check_manifests.py <dir>
   bash factory/checks.sh
   ```

   The first three check your copy. The fourth checks this repository.

## Placeholders

| Placeholder | Stands for | Rule |
| --- | --- | --- |
| `<ASM_REVISION>` | The AKS Istio add-on revision that injects the sidecar | [MSH-005](../../rules/istio.md#msh-005-revision-label-on-the-add-on), [MSH-006](../../rules/istio.md#msh-006-supported-add-on-revision-and-matching-replica) |
| `<WORKER_IMAGE>` | The Substrate worker image | none |
| `<SNAPSHOT_LOCATION>` | Where actor snapshots are stored; the CRD pattern allows no whitespace | none |
| `<MODEL_NAME>` | The model name sent to the model route | none |
| `<MODEL_GATEWAY_URL>` | Base URL of the gateway route to the model | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway) |
| `<MODEL_ROUTE_AUDIENCE>` | JWT audience specific to the model route | [SEC-007](../../rules/security.md#sec-007-one-identity-per-agent), [SEC-008](../../rules/security.md#sec-008-callers-authenticated-at-the-gateway) |
| `<TOOL_GATEWAY_URL>` | URL of the gateway route to the tool server | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway) |
| `<TOOL_ROUTE_AUDIENCE>` | JWT audience specific to the tool route | [SEC-007](../../rules/security.md#sec-007-one-identity-per-agent), [SEC-008](../../rules/security.md#sec-008-callers-authenticated-at-the-gateway) |
| `<GATEWAY_NAMESPACE>` | Namespace of the gateway | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway) |
| `<SUBSTRATE_NAMESPACE>` | Namespace of Substrate, including its egress gateway | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway) |
| `<TRUST_DOMAIN>` | The mesh trust domain | [MSH-003](../../rules/istio.md#msh-003-callers-named-by-workload-identity) |
| `<GATEWAY_SERVICE_ACCOUNT>` | ServiceAccount the gateway runs as | [MSH-003](../../rules/istio.md#msh-003-callers-named-by-workload-identity) |

## What each document does

| File | Kind | Name | Purpose | Rules |
| --- | --- | --- | --- | --- |
| `namespace.yaml` | Namespace | `uk8s-support-triage` | Holds the agent set; enforces restricted Pod Security and joins the mesh by revision and the `uk8s.io/mesh` discovery label | [SEC-010](../../rules/security.md#sec-010-restricted-pod-security), [MSH-004](../../rules/istio.md#msh-004-sidecar-data-plane), [MSH-005](../../rules/istio.md#msh-005-revision-label-on-the-add-on), [MSH-011](../../rules/istio.md#msh-011-every-agent-namespace-is-discovered-by-the-mesh-and-every-pod-in-it-has-a-data-plane), [NAM-007](../../naming/CONVENTION.md#nam-007-namespaces), [MAN-002](../../rules/manifests.md#man-002-required-metadata-and-labels) |
| `workerpool.yaml` | WorkerPool | `uk8s-support-triage-workers` | One gVisor worker for the agent | [MAN-001](../../rules/manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas), [MAN-003](../../rules/manifests.md#man-003-an-agent-set-is-complete-and-its-references-resolve) |
| `harness.yaml` | Harness | `uk8s-support-triage-harness` | Runs the agent on the WorkerPool and sets the snapshot location | [SEC-004](../../rules/security.md#sec-004-no-credentials-in-the-sandbox) (no `env`), [MAN-001](../../rules/manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas), [MAN-003](../../rules/manifests.md#man-003-an-agent-set-is-complete-and-its-references-resolve) |
| `modelconfig.yaml` | ModelConfig | `uk8s-support-triage-model` | Reaches the model through a gateway route with a per-actor JWT | [SEC-004](../../rules/security.md#sec-004-no-credentials-in-the-sandbox), [SEC-005](../../rules/security.md#sec-005-the-gateway-holds-the-provider-key) (`actorJwt`, no key), [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway), [SEC-007](../../rules/security.md#sec-007-one-identity-per-agent), [MAN-001](../../rules/manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas) |
| `remotemcpserver.yaml` | RemoteMCPServer | `uk8s-support-tickets-mcp` | Reaches the ticket tools through a gateway route with a per-actor JWT | [SEC-004](../../rules/security.md#sec-004-no-credentials-in-the-sandbox), [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway), [SEC-007](../../rules/security.md#sec-007-one-identity-per-agent), [NAM-005](../../naming/CONVENTION.md#nam-005-tool-server-names), [MAN-001](../../rules/manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas) |
| `agent.yaml` | Agent | `uk8s-support-triage-agent` | One prompt, one model and two tools granted by name | [SEC-002](../../rules/security.md#sec-002-tools-granted-by-name), [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway) (no `egressPolicyRefs`), [NAM-003](../../naming/CONVENTION.md#nam-003-agent-names), [NAM-006](../../naming/CONVENTION.md#nam-006-mcp-tool-names-in-grants), [MAN-001](../../rules/manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas), [MAN-003](../../rules/manifests.md#man-003-an-agent-set-is-complete-and-its-references-resolve) |
| `networkpolicy.yaml` | NetworkPolicy | `uk8s-default-deny` | Denies all ingress and egress for every pod in the namespace | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway), [MSH-007](../../rules/istio.md#msh-007-mesh-egress-settings-are-not-an-egress-boundary) |
| `networkpolicy.yaml` | NetworkPolicy | `uk8s-allow-gateway-and-dns` | Opens the gateway, Substrate and cluster DNS paths | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway), [MSH-007](../../rules/istio.md#msh-007-mesh-egress-settings-are-not-an-egress-boundary) |
| `istio.yaml` | PeerAuthentication | `uk8s-default` | Sets STRICT mutual TLS with no selector; see the scope note below | [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls) |
| `istio.yaml` | AuthorizationPolicy | `uk8s-allow-nothing` | Denies every request that no other policy allows | [MSH-002](../../rules/istio.md#msh-002-default-deny-authorization) |
| `istio.yaml` | AuthorizationPolicy | `uk8s-allow-gateway` | Allows the gateway's exact principal | [MSH-003](../../rules/istio.md#msh-003-callers-named-by-workload-identity), [ENC-008](../../rules/encryption.md#enc-008-gateway-to-in-cluster-backends-over-strict-mesh-mtls) |

Limit of `uk8s-allow-gateway-and-dns` under [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway): `<SUBSTRATE_NAMESPACE>` is allowed as the home of Substrate's egress
gateway `atenet-egress`, but the selectors admit every pod in that namespace (and in `<GATEWAY_NAMESPACE>`), not only the
gateway pods, which is wider than "only the gateway". The policy does nothing without a CNI that enforces NetworkPolicy.

Scope of `uk8s-default` under [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls): in Istio 1.31.4, sidecar
PeerAuthentication selection uses selector, namespace and creation timestamp, not a required object name; the name is used
for logging, not selection. An absent or empty selector is evaluated by namespace. Outside the mesh root namespace a
selector-less policy is namespace-wide; the root namespace has separate mesh-wide treatment. When several namespace-wide
policies apply, the oldest by creation timestamp is selected, so `uk8s-default` is not guaranteed to be the effective one
if an older namespace-wide policy exists. Sources:
[PeerAuthentication API](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L135-L141),
[sidecar policy applier](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L369-L407),
[API selector and namespace scope](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L141-L146) and
[sidecar namespace and timestamp selection](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L406-L420)
(checked 2026-11-27, specialist Istio and mesh, work-unverified). This is source-confirmed selection only: runtime
behaviour, actual workload mTLS and work-cluster results are unverified, and nothing is claimed for ambient mode.
`tools/check_manifests.py` does not read the name, so its pass does not confirm runtime behaviour.

## Control labels

| Control | Rule | Status |
| --- | --- | --- |
| Least-privilege tool grants | [SEC-002](../../rules/security.md#sec-002-tools-granted-by-name) | upstream-recommended, lab-proven, work-unverified |
| No credentials in the sandbox | [SEC-004](../../rules/security.md#sec-004-no-credentials-in-the-sandbox), [SEC-005](../../rules/security.md#sec-005-the-gateway-holds-the-provider-key) | upstream-recommended, lab-proven, work-unverified |
| Egress only through the gateway | [SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway) | upstream-recommended, lab-proven, work-unverified |
| Identity per agent | [SEC-007](../../rules/security.md#sec-007-one-identity-per-agent) | upstream-recommended, work-unverified |
| Restricted Pod Security | [SEC-010](../../rules/security.md#sec-010-restricted-pod-security) | upstream-recommended, work-unverified |
| STRICT mTLS | [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls) | upstream-recommended, lab-proven, work-unverified |
| Default-deny authorization | [MSH-002](../../rules/istio.md#msh-002-default-deny-authorization) | upstream-recommended, work-unverified |
| Callers named by identity | [MSH-003](../../rules/istio.md#msh-003-callers-named-by-workload-identity) | upstream-recommended, work-unverified |
| Sidecar data plane | [MSH-004](../../rules/istio.md#msh-004-sidecar-data-plane) | upstream-recommended, lab-proven, work-unverified |

This template as a whole has not run on any cluster: it is neither lab-proven nor shown on the work cluster.
`lab-proven` refers to the rule's `Lab evidence`, at the versions named there, and not to these manifests.

## Unknowns

1. UNKNOWN: whether Substrate worker pods are admitted under `pod-security.kubernetes.io/enforce: restricted`.
   [SEC-010](../../rules/security.md#sec-010-restricted-pod-security) allows a recorded exception, and no lab applied the label. Closed by applying the template on the replica
   (M4) and reading the admission result.
2. UNKNOWN: which egress worker pods need beyond the gateway, the Substrate namespace and cluster DNS (for example the
   snapshot store, the Substrate control plane or, if a sidecar is injected, the Istio control plane), and whether cluster
   DNS pods carry `k8s-app: kube-dns` in `kube-system`. The kagent 1.0.1 lab did not establish NetworkPolicy enforcement
   ([SEC-006](../../rules/security.md#sec-006-egress-only-through-the-gateway)). Closed by a replica run with an enforcing CNI.
3. UNKNOWN: whether worker pods get, or tolerate, an Istio sidecar under gVisor, and whether an injected pod is admitted
   under `restricted` (this depends on how traffic redirection is set up, for example an init container that needs added
   capabilities versus the Istio CNI plugin). [MSH-008](../../rules/istio.md#msh-008-workloads-outside-the-mesh-are-listed) never assumes Substrate workers are in the mesh, so the
   `uk8s-allow-gateway` policy protects only mesh workloads in the namespace. Closed by reading the pods' containers, the
   admission result and mTLS telemetry on the replica.
4. UNKNOWN: whether the gateway enforces this agent's tool list and route JWTs ([SEC-003](../../rules/security.md#sec-003-the-gateway-enforces-the-tool-list), [SEC-008](../../rules/security.md#sec-008-callers-authenticated-at-the-gateway)). These are
   gateway-side and outside the template. Closed by the gateway's `AgentgatewayPolicy` review.
5. UNKNOWN: whether the harness enforces the partial `tools` selection. kagent says a harness that cannot "may expose the
   whole server and report a warning" ([SEC-002](../../rules/security.md#sec-002-tools-granted-by-name) source), so [SEC-003](../../rules/security.md#sec-003-the-gateway-enforces-the-tool-list) at the gateway is the control. Closed by
   the harness's warning or a gateway refusal test.

## Design choices and sources

The same rows are in [the design decisions](../../docs/DECISIONS.md).

| Choice | Reason | Source (URL) | Version or commit | Checked | Status | Specialist |
| --- | --- | --- | --- | --- | --- | --- |
| `Agent`, not `SandboxAgent` | kagent v1.0.1 has no SandboxAgent CRD (`schemas/kagent-v1.0.1.json`), and the Agent runs in a Substrate actor through its Harness; `docs/architecture/sandboxes.md`: "`Agent` pairs an `AgentTemplate` and `Harness`" | https://github.com/kagent-dev/kagent/blob/v1.0.1/docs/architecture/sandboxes.md | tag `v1.0.1`, commit `558e3d761d8e` | 2026-11-27 | upstream-recommended, work-unverified | kagent, Substrate and agentgateway |
| Inline template, not a separate `AgentTemplate` | One Agent owns one prompt and one grant; a shared AgentTemplate is a later choice for reuse and cannot select egress policies: "AgentTemplate owns reusable behavior, and Harness owns how it runs. Neither selects egress policies." | https://github.com/kagent-dev/kagent/blob/v1.0.1/docs/architecture/egress-policies.md | tag `v1.0.1`, commit `558e3d761d8e` | 2026-11-27 | upstream-recommended, work-unverified | kagent, Substrate and agentgateway |
| No `EgressPolicy` and no `egressPolicyRefs` | Model and MCP access is inferred from the ModelConfig and RemoteMCPServer, which both point at gateway routes: "No references means no additional access." | https://github.com/kagent-dev/kagent/blob/v1.0.1/docs/architecture/egress-policies.md | tag `v1.0.1`, commit `558e3d761d8e` | 2026-11-27 | upstream-recommended, work-unverified | kagent, Substrate and agentgateway |
| `actorJwt` with a route-specific audience, not an API key or `tokenPassthrough` | The ModelConfig CRD makes `actorJwt`, `apiKeySecret` and `tokenPassthrough` mutually exclusive (RemoteMCPServer: `actorJwt` and `tokenPassthrough`); "the egress gateway can mint per-actor JWTs on demand"; `expirationSeconds: 900` is the CRD default, bounds 300 to 3600 (`schemas/kagent-v1.0.1.json`); rests on SEC-004, SEC-005 and SEC-007 | https://github.com/agent-substrate/substrate/blob/v1.0.1/README.md, https://github.com/kagent-dev/kagent/tree/v1.0.1 | Substrate tag `v1.0.1`, commit `20778a6dbb01`; kagent commit `558e3d761d8e` | 2026-11-27 | upstream-recommended, work-unverified | kagent, Substrate and agentgateway |
| A WorkerPool in the agent namespace with `gvisor` and `configRef: gvisor-default` | The controller resolves `workerPoolRef` in the Agent namespace; "The standard configurations are `gvisor-default` and `microvm`."; `gvisor` is the default `sandboxClass` in the Substrate SandboxConfig CRD (`schemas/substrate-v1.0.1.json`) | https://github.com/kagent-dev/kagent/blob/v1.0.1/docs/architecture/configuration-and-compilation.md, https://github.com/agent-substrate/substrate/tree/v1.0.1/manifests/ate-install/generated | kagent commit `558e3d761d8e`; Substrate commit `20778a6dbb01` | 2026-11-27 | upstream-recommended, work-unverified | kagent, Substrate and agentgateway |
| NetworkPolicy: egress only to `<GATEWAY_NAMESPACE>`, `<SUBSTRATE_NAMESPACE>` and cluster DNS on port 53; ingress only from `<GATEWAY_NAMESPACE>` | Substrate's `atenet-egress` is the egress gateway that injects credentials and restricts actor traffic; rests on SEC-004, SEC-006 and MSH-007 | https://github.com/agent-substrate/substrate/blob/v1.0.1/README.md, https://kubernetes.io/docs/concepts/services-networking/network-policies/, https://istio.io/latest/docs/ops/best-practices/security/ | Substrate commit `20778a6dbb01`; `kubernetes/website` commit `61712ddb6196`; `istio/istio.io` commit `95dc19050591` | 2026-11-27 | upstream-recommended, work-unverified | Kubernetes security and encryption |
| Sidecar mode with `istio.io/rev: <ASM_REVISION>` and no `istio-injection` label | The add-on does not support ambient mode and needs the revision label; rests on MSH-004 and MSH-005 | https://learn.microsoft.com/en-us/azure/aks/istio-about, https://learn.microsoft.com/en-us/azure/aks/istio-deploy-addon | pages updated 2026-11-20 and 2026-09-09 | 2026-11-27 | upstream-recommended, work-unverified | Istio and mesh |

## Specialists

Review a change to this template from these four perspectives:

- kagent, Substrate and agentgateway: Agent, Harness, ModelConfig, RemoteMCPServer, WorkerPool, actor identity and egress.
- Istio and mesh: PeerAuthentication, AuthorizationPolicy and the revision label.
- Kubernetes security and encryption: Pod Security, NetworkPolicy and no credentials.
- GitOps and naming: layout, labels and names.
