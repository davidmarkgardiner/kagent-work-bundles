# KRO rules

The rules for installing agents through kro: the [SecureAgent and ClassicSecureAgent RGDs](../rgd/), the owner request,
and the offline renderer [`tools/kro/render.py`](../tools/kro/README.md). Use the
[`secure-agent-via-kro` skill](../skills/secure-agent-via-kro/SKILL.md); the design is in [docs/KRO.md](../docs/KRO.md).
KRO-001, KRO-002, KRO-003 and KRO-006 were shown on the lab cluster on 2026-11-27, and KRO-003's derived audience, duplicate refusal and full caller-by-route matrix on 2026-11-28 ([evidence/kro-prove.md](../evidence/kro-prove.md)); KRO-004 holds for the owner schema, but a SecureAgent namespace enforces `privileged` under the recorded Substrate worker exception ([docs/KRO.md](../docs/KRO.md)); since 2026-11-28 the uk8s ValidatingAdmissionPolicies admit only the worker shape there ([evidence/hardening2.md](../evidence/hardening2.md)). Every rule is `work-unverified`.

## KRO-001: Owner requests carry an explicit tool grant list

- **MUST:** A SecureAgent or ClassicSecureAgent owner request MUST set `spec.tools`; each grant MUST name one tool server (`uk8s-<purpose>-mcp`) once and list at least one tool, each at most once. `tools: []` grants nothing, and the RGD MUST refuse a request without the field.
- **Why:** An omitted list hides intent, and an empty per-server list can mean every tool. The generated CRD refuses both before kro sees the request.
- **Check:** `tools/kro/render.py` (the generated schema) and `tests/test_kro.py` bad requests
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** kro v0.10.0 "Schema Definition", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/rgd/02-schema.md (checked 2026-11-27): "Invalid instances are rejected immediately" and "Required fields are enforced by Kubernetes itself"; kro v0.10.0 SimpleSchema, https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/api/specifications/simple-schema.md (checked 2026-11-27): the `required`, `enum`, `pattern`, `minItems`, `listType` and `listMapKey` markers; kagent v1.0.1 CRDs, https://github.com/kagent-dev/kagent/tree/v1.0.1 (tag commit `558e3d761d8e`, checked 2026-11-27, pinned in `schemas/kagent-v1.0.1.json`): `tools[].mcp.tools` has no minimum length and at most 50 items; kagent-work-bundles `secure-kro-native-owner-form/README.md`, https://example.org/source-bundles/tree/43e0c62a358d/secure-kro-native-owner-form (commit `43e0c62a358d`, checked 2026-11-27): "Empty MCP operation lists are rejected because native kagent can interpret them as all operations".
- **Specialist:** kagent, Substrate and agentgateway

## KRO-002: No wildcard tools or callers

- **MUST:** Every granted tool name MUST match `^[A-Za-z0-9_.-]{1,128}$` and every caller subject `^[A-Za-z0-9][A-Za-z0-9:._@/-]{0,252}$`, so `*`, globs, quotes and spaces MUST be refused.
- **Why:** MCP tool names never contain `*`, so a wildcard can only be an attempt to widen the grant. The same patterns keep owner values out of the CEL policy text (KRO-006).
- **Check:** `tools/kro/render.py` and `tests/test_kro.py` bad requests
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** MCP specification 2026-07-28 "Tool Names", https://modelcontextprotocol.io/specification/2026-07-28/server/tools (checked 2026-11-27): tool names use only "A-Z, a-z", "0-9", underscore, hyphen and dot; kro v0.10.0 SimpleSchema, https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/api/specifications/simple-schema.md (checked 2026-11-27): the `required`, `enum`, `pattern`, `minItems`, `listType` and `listMapKey` markers.
- **Specialist:** kagent, Substrate and agentgateway

## KRO-003: Each agent has its own audience and caller allow-list

- **MUST:** The route audience MUST NOT be an owner choice: each RGD MUST derive it as `api://uk8s-<team>-<purpose>-agent` (the 1.x SecureAgent binds it in the route policy's `authorization` rule, `jwt.aud == <audience> && jwt.sub in [callers]`, after `jwtAuthentication` `mode: Strict`; the 0.9 ClassicSecureAgent puts it in the Strict provider's `audiences` and authorizes `jwt.sub in [callers]`). Uniqueness MUST be enforced where every instance is visible, the API server: the `uk8s-secure-agent-identity` ValidatingAdmissionPolicy (Deny) MUST require `metadata.name == uk8s-<team>-<purpose>` and refuse any `spec.audience` other than the derived value (the deprecated field exists only because kro v0.10.0 cannot remove a live CRD property). An owner request MUST set at least one `spec.callers` subject.
- **Why:** kro renders each instance alone and cannot compare instances, so a free audience field could be copied from another agent. Deriving it from the cluster-unique name makes a token minted for one agent refused by every other agent route, and only named callers reach the agent (SEC-008).
- **Check:** `tools/kro/render.py` (the offline twin of the identity policy) and `tests/test_kro.py`; on a cluster, `scripts/kro/prove.sh` dry-runs the duplicate and other-audience refusals and runs the full caller-by-route matrix
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** agentgateway v1.7.0 policy types, https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go and https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/rbac.go (tag `v1.7.0`, checked 2026-11-27): route-targeted `jwtAuthentication` with `mode: Strict`, provider `audiences`, and CEL `authorization` rules; kro v0.10.0 "Schema Definition", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/rgd/02-schema.md (checked 2026-11-27): "Invalid instances are rejected immediately" and "Required fields are enforced by Kubernetes itself".
- **Specialist:** kagent, Substrate and agentgateway

## KRO-004: Restricted Pod Security only

- **MUST:** The owner schema MUST offer no pod, container or privilege field, MUST accept only `podSecurity: restricted`, and MUST refuse unknown fields; the RGD MUST label the agent namespace `pod-security.kubernetes.io/enforce`, `audit` and `warn` with that level.
- **Why:** A request for privileged pods is refused at the API, and Pod Security admission refuses privileged pods in the namespace (SEC-010).
- **Check:** `tools/kro/render.py` and `tests/test_kro.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** Kubernetes "Pod Security Admission", https://kubernetes.io/docs/concepts/security/pod-security-admission/ (Kubernetes v1.37 documentation, `kubernetes/website` commit `61712ddb6196`, checked 2026-11-27): the `pod-security.kubernetes.io/enforce`, `audit` and `warn` labels and the `restricted` level; Kubernetes "Field validation", https://kubernetes.io/docs/reference/using-api/api-concepts/#field-validation (v1.37 documentation, commit `61712ddb6196`, checked 2026-11-27): `Strict` fails a request with unknown fields, and kubectl defaults to it; kro v0.10.0 SimpleSchema, https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/api/specifications/simple-schema.md (checked 2026-11-27): the `required`, `enum`, `pattern`, `minItems`, `listType` and `listMapKey` markers.
- **Specialist:** Kubernetes security and encryption

## KRO-005: Rendered resources pass the bundle checks

- **MUST:** Every resource the RGDs generate MUST be named `uk8s-<team>-<purpose>` or a per-namespace platform name (`uk8s-default`, `uk8s-allow-nothing`), and each rendered example set MUST pass the naming, schema and manifest checks, including STRICT PeerAuthentication, a default-deny AuthorizationPolicy with explicit ALLOW rules and default-deny NetworkPolicy.
- **Why:** One owner YAML must produce what the hand-written secure templates produce, under the same rules.
- **Check:** the `kro` check in `tools/check_bundle.py`
- **Status:** work-unverified
- **Source:** kro v0.10.0, https://github.com/kubernetes-sigs/kro/releases/tag/v0.10.0 (tag commit `3bc58f0e76d9`, released 2026-11-10, checked 2026-11-27); the naming convention in `naming/CONVENTION.md` and the manifest rules in `rules/manifests.md`, checked 2026-11-27.
- **Specialist:** GitOps and naming

## KRO-006: The gateway enforces each grant

- **MUST:** For every grant the RGD MUST generate one AgentgatewayBackend (`FailClosed`), one route with a Strict JWT policy for that agent and server, and one MCP authorization Allow policy `jwt.sub == "<agent subject>" && mcp.tool.name in [granted tools]`, with the tool list written by `json.marshal`.
- **Why:** The agent spec lists the tools, and the gateway enforces the same list again for that agent only (SEC-002, SEC-003).
- **Check:** `tools/kro/render.py` and `tests/test_kro.py`
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** agentgateway v1.7.0 policy types, https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go and https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/rbac.go (tag `v1.7.0`, checked 2026-11-27): route-targeted `jwtAuthentication` with `mode: Strict`, provider `audiences`, and CEL `authorization` rules; agentgateway v1.7.0 backend types, https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_backend_types.go (tag `v1.7.0`, checked 2026-11-27): MCP `targets`, `failureMode: FailClosed`; kro v0.10.0 "Collections", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/reconciliation/03-collections.md (checked 2026-11-27): one resource per `forEach` element, and an empty list creates none; kro v0.10.0 "CEL Libraries", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/expressions/02-cel-libraries.md (checked 2026-11-27): `json.marshal(dyn)` serializes a value to a JSON string.
- **Specialist:** kagent, Substrate and agentgateway

## KRO-007: Owner requests in Git render cleanly

- **MUST:** Every owner request committed under `examples/`, and every one in a mapped GitOps path, MUST be accepted by its RGD and render offline; a rejected request is a finding.
- **Why:** A request the API server would refuse fails in review, not at reconcile time, and the map shows only agents that would install.
- **Check:** the `kro` check in `tools/check_bundle.py` and `tools/agent-map/agent_map.py`
- **Status:** work-unverified
- **Source:** kro v0.10.0 "Schema Definition", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/rgd/02-schema.md (checked 2026-11-27): "Invalid instances are rejected immediately" and "Required fields are enforced by Kubernetes itself"; OpenGitOps Principles v1.0.0, https://opengitops.dev/ (commit `747050b51302`, checked 2026-11-27).
- **Specialist:** GitOps and naming

## KRO-008: The RGDs stay inside the renderable subset on a pinned kro

- **MUST:** The RGDs MUST target kro v0.10.0 and use only the SimpleSchema markers, CEL constructs, `forEach`, `includeWhen` and `readyWhen` forms that `tools/kro/render.py` implements, referencing only earlier resources; anything else MUST fail the check.
- **Why:** The offline renderer is a reimplementation, so it fails closed where it cannot be faithful, and the pin keeps it matched to one kro release.
- **Check:** the `kro` check in `tools/check_bundle.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** kro v0.10.0, https://github.com/kubernetes-sigs/kro/releases/tag/v0.10.0 (tag commit `3bc58f0e76d9`, released 2026-11-10, checked 2026-11-27); kro v0.10.0 "Collections", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/reconciliation/03-collections.md (checked 2026-11-27): one resource per `forEach` element, and an empty list creates none; kro v0.10.0 "Readiness", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/reconciliation/02-readiness.md (checked 2026-11-27): `readyWhen` "can only reference the resource itself".
- **Specialist:** Upstream researcher
