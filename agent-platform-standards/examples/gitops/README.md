# Example GitOps path

A sample GitOps path for the [agent map](../../tools/agent-map/README.md). It is not a workload repository: nothing applies it
to a cluster, and every environment value is a `<UPPER_SNAKE_CASE>` placeholder. Nothing here has run on any cluster.

Platform names in these manifests and the skill directories start with `uk8s-`, following
[the naming convention](../../naming/CONVENTION.md), approved by David on 27 Nov 2026. The directory names under `agents/` are file layout.

Scope of `uk8s-default` under [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls): in Istio 1.31.4, sidecar
PeerAuthentication selection uses selector, namespace and creation timestamp, not a required object name; the name is
used for logging, not selection. An absent or empty selector is evaluated by namespace. Outside the mesh root namespace
a selector-less policy is namespace-wide; the root namespace has separate mesh-wide treatment. When several
namespace-wide policies apply, the oldest by creation timestamp is selected, so `uk8s-default` is not guaranteed to be
the effective one if an older namespace-wide policy exists. Sources:
[PeerAuthentication API](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L135-L141),
[sidecar policy applier](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L369-L407),
[API selector and namespace scope](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L141-L146)
and
[sidecar namespace and timestamp selection](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L406-L420)
(checked 2026-11-27, specialist Istio and mesh, work-unverified). This is source-confirmed selection only: runtime
behaviour, actual workload mTLS and work-cluster results are unverified, and nothing is claimed for ambient mode.

| Path | What is there |
| --- | --- |
| `agents/support-triage/` | The [agent template](../../templates/agent/README.md) with an inline Agent template and one skill |
| `agents/release-notes/` | The same set for a second namespace, with an `AgentTemplate` the Agent refers to |
| `agents/*/gateway.yaml` | An HTTPRoute per agent namespace and an AgentgatewayPolicy with Strict JWT on it, for the [connection graph](../../tools/agent-map/README.md#connection-graph); shape from the [secure 1.0 template](../../templates/secure-1.0/README.md) |
| `secure-agents/` | Owner requests for the agent team (Assay, Warden, Lookout, Sentinel, Overseer, Guard and a hello agent), rendered by the [SecureAgent RGD](../../rgd/uk8s-secure-agent.yaml); see [docs/KRO.md](../../docs/KRO.md) |
| `skills/` | The skills the agents reference. They are example data, not skills of this bundle |

The map of this path is [docs/agent-map/agent-map.json](../../docs/agent-map/agent-map.json). Regenerate it from the
repository root with `python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map`.
