# Secure agents through kro

Specialists for this file: kagent, Substrate and agentgateway; Kubernetes security and encryption; Istio and mesh;
GitOps and naming; Upstream researcher.

An agent team writes one small owner request. kro turns it into a complete, secure agent that follows every rule in this
bundle. Rules: [rules/kro.md](../rules/kro.md). How to write a request: the
[`secure-agent-via-kro` skill](../skills/secure-agent-via-kro/SKILL.md). Where the design came from:
[PROVENANCE.md](PROVENANCE.md).

**Mesh and TLS, 2026-11-28.** Mesh-check verified live istiod sync for 16 of 18 pods. The 2 agentgateway pods were UNVERIFIED. mTLS traffic was proven on 3 sampled hops. The tested routes attach to the Gateway’s HTTPS listener only. [evidence/mesh-tls.md](../evidence/mesh-tls.md).

**Status: lab-proven on 2026-11-27** for the SecureAgent RGD on the factory's kind cluster (kro v0.10.0, kagent
1.0.1, Substrate v1.0.1, agentgateway v1.7.0): [evidence/kro-prove.md](../evidence/kro-prove.md). hello, Assay and Warden
run end to end; since 2026-11-28 so do Lookout and Sentinel (skills from a digest-pinned OCI image) and the two new
members Overseer and Guard: all seven pass every check ([evidence/team-complete.md](../evidence/team-complete.md)).
The ClassicSecureAgent RGD is unproven: kagent 1.0.1 does not serve its `kagent.dev/v1alpha2` API. Every control is
`work-unverified` on the work cluster.

## Two RGDs

| File | Kind | For |
| --- | --- | --- |
| [`rgd/uk8s-secure-agent.yaml`](../rgd/uk8s-secure-agent.yaml) | `SecureAgent` | kagent 1.x on Agent Substrate (Harness and WorkerPool) |
| [`rgd/uk8s-secure-agent-09.yaml`](../rgd/uk8s-secure-agent-09.yaml) | `ClassicSecureAgent` | kagent 0.9 style: a long-running Deployment, no Substrate |

Both are cluster-scoped kro APIs in group `kro.run`, version `v1alpha1`. kagent 1.0.1 has no `SandboxAgent` kind
(its CRDs are Agent, AgentTemplate, EgressPolicy, Harness, ModelConfig, ModelProviderConfig, RemoteMCPServer and
SandboxTemplate: `helm template oci://ghcr.io/kagent-dev/kagent/helm/kagent-crds --version 1.0.1`, chart digest
`sha256:6fda1c3d10eb`, checked 2026-11-27), so the sandbox is the Substrate WorkerPool with gVisor, as in
[templates/secure-1.0](../templates/secure-1.0/README.md).

## The owner request

```yaml
apiVersion: kro.run/v1alpha1
kind: SecureAgent
metadata:
  name: uk8s-lookout-review          # uk8s-<team>-<purpose>
spec:
  team: lookout
  purpose: review
  description: Reads one merge request and leaves one advisory note.
  ownerContact: lookout-maintainers@<EMAIL_DOMAIN>
  systemPrompt: |
    You are an advisory security reviewer for one merge request.
  model: general                     # an approved model-gateway alias: general or reasoning
  skills:                            # SecureAgent only; committed under skills/ in the GitOps repository
    - name: uk8s-merge-request-review
      path: skills/uk8s-merge-request-review
  tools:                             # required; [] grants nothing
    - server: uk8s-gitlab-review-mcp
      tools: [lookout_get_mr, lookout_get_mr_diff, lookout_post_note]
  callers:
    - system:serviceaccount:uk8s-lookout-ci:uk8s-lookout-job
```

| Field | Rule | Refused |
| --- | --- | --- |
| `metadata.name` | `^uk8s-...`, at most 38 characters | no prefix, a namespace (the API is cluster-scoped) |
| `team`, `purpose` | lower case, 12 and 20 characters; immutable | capitals, `--` |
| `tools` | required; per server at least one tool, each once; at most 8 servers, 50 tools each | missing list, `[]` per server, `*`, globs, duplicates, a server not named `uk8s-<purpose>-mcp` (KRO-001, KRO-002) |
| `callers` | required; 1 to 16 subjects | missing, wildcard, quotes (KRO-002, KRO-003) |
| `audience` | not an owner choice: derived as `api://uk8s-<team>-<purpose>-agent`; the field remains only because kro v0.10.0 cannot drop a live CRD property, and admission refuses any other value | another agent's audience, a second agent with the same team and purpose (KRO-003, `policies/kro/uk8s-secure-agent-identity.yaml`) |
| `podSecurity` | defaults to `restricted`, the only value | `privileged`, `baseline`, any pod or security field (KRO-004) |
| `model` | `general` or `reasoning` | any other model |
| `maxRequestBytes` | integer, default 1048576 (1 MiB), 1024 to 4194304 (4 MiB cap); the largest request body the gateway accepts on this agent's route and tool routes (`spec.traffic.buffer.request.maxBytes`, FailClosed, 413) | above the cap, below 1024, a string (DS-02, [evidence/hardening2.md](../evidence/hardening2.md)) |
| anything else | | an unknown field (strict field validation) |

The bad requests that must be refused are `BAD_REQUESTS` in [`tests/test_kro.py`](../tests/test_kro.py).

## What one request creates

Every name derives from `team` and `purpose` (base `uk8s-<team>-<purpose>`); every object is in the base namespace.

| Resource | Name | Both RGDs |
| --- | --- | --- |
| Namespace with the Istio revision label and `uk8s.io/mesh: enabled` (what istiod discovers); Pod Security `audit` and `warn` `restricted`; `enforce` `restricted` (0.9) or `privileged` with the `substrate-worker` exception (1.x, below) | base | yes |
| ServiceAccount, no token automount | `<base>-agent` | yes |
| ModelConfig to the model gateway | `<base>-model` | 1.x: actor JWT for `<MODEL_ROUTE_AUDIENCE>`; 0.9: a scoped gateway Secret `<base>-model-gateway` |
| WorkerPool (gVisor) and Harness | `<base>-workers`, `<base>-harness` | 1.x only |
| Agent | `<base>-agent` | 1.x: `api.kagent.dev/v1alpha3` inline template; 0.9: `kagent.dev/v1alpha2` Declarative Deployment, non-root, no privilege escalation, all capabilities dropped |
| Per grant: RemoteMCPServer with the `agent-map/tools` annotation | `<server>` | yes |
| Per grant: AgentgatewayBackend (`FailClosed`), HTTPRoute, Strict JWT policy, MCP authorization | `<server>`, `<server>-route`, `<server>-auth`, `<server>-tools` | yes (KRO-006) |
| Agent HTTPRoute to the kagent A2A endpoint (1.x: through a static AgentgatewayBackend `<base>-agent` to `/agents/<ns>/<agent>/`) and its Strict JWT policy with an authorization rule binding the audience and callers | `<base>-agent-route`, `<base>-agent-auth` | yes (KRO-003) |
| PeerAuthentication STRICT, AuthorizationPolicy allow-nothing and allow-gateway | `uk8s-default`, `uk8s-allow-nothing`, `uk8s-allow-gateway` | yes; 0.9 adds `uk8s-allow-controller` |
| NetworkPolicy default deny, and allow gateway and DNS | `uk8s-default-deny`, `uk8s-allow-gateway-and-dns` | yes |

Each per-agent RemoteMCPServer declares only the granted tools in its `agent-map/tools` annotation, so the map
shows every rendered grant as complete; the server's full tool list lives with the tool platform.

Readiness: the Agent waits for its `Accepted`, `ResolvedRefs` (1.x) and `Ready` conditions at the current
generation; each route for `Accepted` and `ResolvedRefs`; each gateway policy for `Accepted`. The instance status
reports the namespace, agent and route names. kro marks the instance `Ready` only when all of them are.

## Platform settings and prerequisites

`<UPPER_SNAKE_CASE>` values in the RGDs are platform settings, filled in by `scripts/kro/install.sh` from a private
settings file: the Gateway, its namespace, service account and pod label, the JWT issuers and JWKS URLs, the trust domain,
the Istio revision, the kagent namespace, controller Service and service account, the tool namespace, the model gateway
URL and audience, the worker image and snapshot location, the digest-pinned skills image (`SKILLS_OCI_REF`), and
`<AGENT_SUBJECT_PREFIX>`, the prefix of the JWT subject the gateway sees for an agent. The platform must also provide:
a Gateway that admits routes from agent namespaces on an HTTPS listener named `https` (plain HTTP only redirecting),
an istiod that discovers namespaces labelled `uk8s.io/mesh=enabled`, tool Services labelled
`app.kubernetes.io/name: <server>` with a port whose `appProtocol` is `agentgateway.dev/mcp` (the MCP backends select
them, so agentgateway's Istio integration originates mTLS), a ReferenceGrant in the kagent namespace for the agent routes, the
tool Services in the tool namespace, and the 0.9 token Secrets `<server>-token` and `<base>-model-gateway`.

## kro version: v0.10.0

Pinned in [versions.lock.json](../versions.lock.json). The lab bundles used v0.9.4 (2026-09-04). v0.10.0
(2026-11-10, [release](https://github.com/kubernetes-sigs/kro/releases/tag/v0.10.0),
[changes](https://github.com/kubernetes-sigs/kro/compare/v0.9.4...v0.10.0)) is the newest stable release. What
changed that matters here:

- `metadata.validation.name` constrains instance names (#1447, #1500). The RGDs use it for the `uk8s-` prefix, so
  they need v0.10.0.
- CRD schema changes fail closed (#1430), and schema-only duplicate identities are refused before adoption (#1428).
- New resource kinds work without restarting kro (#1424): kagent, Substrate and agentgateway CRDs can arrive after kro.
- Conditional children are kept while their inputs are unready (#1426); per-resource deletion policy (#1445);
  long instance names are encoded (#1392).
- The RGD engine moved onto the Graph engine (KREP-024, #1355). It is a large change, 17 days old on 2026-11-27, and
  no lab has run these RGDs on it. The v0.9.4 lab results do not transfer; `scripts/kro/prove.sh` must run first.

Fallback: on v0.9.4, remove `schema.metadata.validation` from both RGDs; the name prefix is then a convention only,
still checked offline by the naming check.

## Proving it on a cluster

1. Write the settings file (see the header of `scripts/kro/install.sh`), with `KRO_CONTEXT` naming the lab context.
2. `bash scripts/kro/install.sh`: kro v0.10.0 into `kro-system` with Helm, then both RGDs, then waits for them.
3. Lab only: `bash scripts/kro/lab.sh` (Gateway, JWKS endpoint and stub tool servers through one kro instance).
4. `bash scripts/kro/prove.sh [example ...]`: admission refusals, Ready, generated resources, A2A completion with a valid
   token, 401 without one, 403 for another audience or caller, per-grant MCP allow and refuse, cross-agent 403.
5. `bash scripts/kro/down.sh <instance>` removes one instance and everything kro generated for it; `--project` removes
   this project's instances, RGDs, generated CRDs and identity policy and keeps kro; `--uninstall-kro
   --confirm-disposable <cluster>` also removes kro, only on a kind cluster marked disposable (kube-system ConfigMap
   `uk8s-disposable-cluster`); the old `--all` is refused.

Not yet verified anywhere: kro's own type checking of these templates against the installed child CRDs; the actor JWT
subject format the gateway sees for a Substrate agent; agentgateway's handling of several Allow policies on one target;
the kagent controller port and A2A path behind the agent route; and every runtime behaviour.

## Lab results

2026-11-27, kind cluster, details and full output in [evidence/kro-prove.md](../evidence/kro-prove.md):

- `install.sh`, `lab.sh`, `prove.sh` and `down.sh` run for real. `prove.sh hello assay warden lookout sentinel`:
  102 checks pass, 6 fail (Lookout and Sentinel not Ready). `down.sh uk8s-warden-completion` removed only that instance's
  namespace; every object in the protected namespaces was unchanged (270 objects, diff exit 0).
- kagent 1.0.1 reconciles Agents in any namespace (`watchNamespaces: []`); the agent namespace must hold its own
  Harness and WorkerPool, and the WorkerPool must carry the `kagent.dev/worker-pool-name` and `-namespace` labels.
- Nine defects found by the real controllers, all fixed with a test each (`LabFindings` in tests/test_kro.py).

2026-11-28, [evidence/team-complete.md](../evidence/team-complete.md): `prove.sh` with all seven owner requests (hello,
Assay, Warden, Lookout, Sentinel, Overseer, Guard): 164 checks pass, 0 fail.

- **Skills come from OCI, not Git.** kagent 1.0.1 clones a Git skill inside the gVisor sandbox during the golden build,
  whose egress policy allows only the kagent controller, so a Git source can never be fetched there (an EgressPolicy does
  not reach the golden build). An `oci` skill is pulled by Substrate's atelet and mounted at
  `/run/kagent/artifacts/<id>/`. The RGD renders every skill as `{oci: <SKILLS_OCI_REF>, path: <skill path>}`; the lab
  serves that image read-only from `uk8s-platform-skills` (`scripts/kro/skills.sh`).
- **The agent's own tool call is not possible in this lab yet**: the tool host does not resolve in the sandbox, and once
  it does, Substrate's egress gateway refuses the lab CA (section 3 of the evidence; BACKLOG).

### Recorded gaps

- **Pod Security (SEC-010, KRO-004):** the Substrate v1.0.1 gVisor worker needs root, SYS_ADMIN, NET_ADMIN, a hostPath
  and Unconfined seccomp, and a Harness can use only a WorkerPool in its own namespace, so a SecureAgent namespace
  enforces `privileged` with the annotation `uk8s.io/pod-security-exception: substrate-worker`; audit and warn stay
  `restricted`. The owner still cannot ask for anything else, and no owner field reaches a pod. Since 2026-11-28 the
  exception is exact: ValidatingAdmissionPolicy `uk8s-agent-pod-shape` admits only this agent's worker shape (exact
  capabilities, the single hostPath `/var/lib/ate`, the worker and Istio images) in an agent namespace, and
  `uk8s-agent-namespace-guard` lets only kro set `uk8s.io/secure-agent=true` or relax enforcement
  ([policies/admission/](../policies/admission/uk8s-admission.yaml), [evidence/hardening2.md](../evidence/hardening2.md)).
- **mTLS (updated 2026-11-27, [evidence/mesh-tls.md](../evidence/mesh-tls.md)):** istiod now discovers every namespace
  labelled `uk8s.io/mesh=enabled`, which the RGD sets, and the gVisor worker runs with a sidecar (its atunnel ports
  443 and 8443 stay outside capture: Substrate's router reaches them with Substrate's own mutual TLS). The gateway to
  tool server hop is Istio mTLS. The agent path is not mTLS end to end: gateway to kagent controller is plain HTTP (the
  controller is outside the mesh), and controller to router to worker is Substrate's TLS, not Istio's.
- **Tool calls by the agent itself** do not work in the lab yet (evidence/team-complete.md section 3: unresolvable tool host,
  then `invalid peer certificate: UnknownIssuer` at Substrate's egress gateway); the gateway's per-grant enforcement is
  proven with lab-minted tokens carrying the agent subject.
- **Lab platform:** `scripts/kro/lab.sh` supplies what the work platform must provide (a Gateway admitting namespaces
  labelled `uk8s.io/secure-agent=true`, a JWKS endpoint, tool servers) through one kro `LabPlatform` instance.
