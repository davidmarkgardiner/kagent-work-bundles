# TEST drift and alignment

Run from the bundle root with Python 3.11 or later. The default mode is offline and reads a
directory of rendered Kubernetes manifests plus a separately approved audit matrix. Pass the
rendered agent estate for one dedicated scope, including its Gateway, mesh-root
PeerAuthentication and namespace ingress policies. Use this runnable synthetic example:

```bash
python3 -B tools/drift/drift.py tests/fixtures/drift/gitops \
  --matrix tests/fixtures/drift/matrix.json --out build/drift-example
```

Use a fresh output directory outside the manifests. The command writes `drift.json` and
`drift.md`. Exit 0 means the checks completed with no configured gaps in scope. Exit 1 means one
or more gaps. Exit 2 means invalid inputs, an incomplete audit or an output error. An incomplete
audit can still include findings from inputs read before the error. Inspect its result before
using any findings as a complete inventory. Reports omit object names, manifest paths and values,
and kubectl diagnostics. The file number follows the scanner's sorted traversal and the line
identifies the relevant GitOps document or name. Object IDs use the first 16 hexadecimal
characters of SHA-256 over the Python JSON encoding (default separators, ASCII escaping) of
`[apiGroup, kind, namespace, name]`, where the core API group and a cluster-scoped namespace are
empty strings. These IDs let both reports refer to an object without printing its identity.

## Inputs

- Supply concrete, rendered YAML in the bundle's [supported subset](../../docs/FACTORY.md#naming-check)
  or individually named JSON resources. Multi-document YAML works. Supply explicit namespaces.
  Render Helm or Kustomize first using the existing GitOps pipeline. Keep the matrix and
  kubeconfig outside the scanned manifests. The fixture uses synthetic object names and placeholders.
- In the [matrix example](../../tests/fixtures/drift/matrix.json), `mesh_root` is the Istio mesh root
  namespace. `namespaces` enumerates dedicated agent and serving namespaces. Include the controller
  namespace when it serves the agents. `gateway` identifies the approved Gateway, pod label selector
  and Istio service-account principal. The gateway and mesh root belong in separate namespaces outside
  the audited workload namespaces. These are scope inputs supplied by the operator.
- Each `grants` row approves an agent and its same-namespace RemoteMCPServer, an MCP backend,
  a gateway JWT subject and a nonempty list of tool names. An absent agent/server pair means no
  tools are approved for that pair. Use an empty `grants` list for a tool-free estate. The scope
  uses the matrix independently of the manifests. Update the matrix only through grant review.
- The collector supports the kagent `api.kagent.dev/v1alpha3` Agent and AgentTemplate shape.
  The route checks support HTTPRoute Service backends, including cross-namespace references to
  audited Services and request mirrors. Scope includes HTTPRoutes in the audited namespaces as
  well as routes anywhere that reference those backends. The tool flags other discovered route
  types in that scope for review. Open-source Istio sidecar policy is the reference model.

## Controls and evidence

All results from this tool are **work-unverified**, including settings checked against stub
kubectl output. The labels below describe the recommendations behind the checks. The upstream
release review was performed 2026-11-27. Versions describe the sources, and the bundle's pins
remain in [versions.lock.json](../../versions.lock.json).

| Rules | Configuration checked | Recommendation and specialist |
| --- | --- | --- |
| SEC-008 | Approved agentgateway parent and one direct whole-route policy with Strict JWT, issuer, route-specific audience, a JWKS source and exact subject Allow expressions. Inherited or selector-based traffic policy requires review. | Upstream-recommended. kagent, Substrate and agentgateway. [Agentgateway JWT](https://agentgateway.dev/docs/kubernetes/latest/documentation/security/jwt/about/) and [policy types](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go), v1.7.0. [Gateway API attachment and mirroring](https://github.com/kubernetes-sigs/gateway-api/tree/v1.7.0/apis/v1), v1.7.0. |
| MSH-001 | One selectorless mesh-root STRICT policy and no weaker namespace, workload or port mode in scope. Each potentially weaker override is reported conservatively. | Upstream-recommended. Istio and mesh. [PeerAuthentication](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto) and [sidecar policy selection](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go), 1.31.4 bundle pin. |
| SEC-009 | Services are internal and select pods. No Ingress or host-port exposure is declared for the scope. A namespace-wide ingress NetworkPolicy admits only the approved gateway namespace **and** pod labels. Additive ingress rules and mesh ALLOW rules cannot widen the approved caller. The matrix models gateway-only access. Platform caller exceptions require specialist review. | Upstream-recommended boundary mechanisms, work-unverified profile. Istio and mesh, Kubernetes security and encryption. [Kubernetes NetworkPolicy union and selectors](https://kubernetes.io/docs/concepts/services-networking/network-policies/) and [Service types](https://kubernetes.io/docs/concepts/services-networking/service/), v1.37. [Istio AuthorizationPolicy](https://github.com/istio/api/blob/1.31.4/security/v1beta1/authorization_policy.proto), 1.31.4. |
| SEC-002, SEC-003 | Resolve inline and referenced AgentTemplate grants, including sub-agents and compare per-agent, per-server tool sets exactly. Require a single whole-backend MCP Allow policy with exact subject/tool pairs for each approved backend and flag inline precedence or an unapproved backend. The bounded CEL forms are `jwt.sub == "…" && mcp.tool.name == "…"` and `jwt.sub == "…" && mcp.tool.name in ["…"]`. | Upstream-recommended. kagent, Substrate and agentgateway. [kagent template and MCP grant types](https://github.com/kagent-dev/kagent/blob/v1.0.1/go/api/v1alpha3/agenttemplate_types.go), v1.0.1. [Agentgateway MCP tool access](https://agentgateway.dev/docs/kubernetes/latest/documentation/mcp/tool-access/) and [backend policy precedence](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_backend_types.go), v1.7.0. |
| NAM-001 through NAM-011 | Reuse the repository naming checker for manifest names and references. David approved the naming convention on 27 Nov 2026. | Work-unverified. GitOps and naming. [Kubernetes names](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/), v1.37. [Gateway API types](https://github.com/kubernetes-sigs/gateway-api/tree/v1.7.0/apis/v1), v1.7.0. See the [convention](../../naming/CONVENTION.md) for local choices and per-rule provenance. |
| SEC-001 | Check GitOps for Secret data, recognizable credential patterns and common literal credential fields. Covered examples include credential env variables, authorization headers and inline gateway keys. | Upstream-recommended. Kubernetes security and encryption. [Kubernetes Secret guidance](https://kubernetes.io/docs/concepts/security/secrets-good-practices/), v1.37. [Agentgateway backend auth](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go), v1.7.0. |
| MSH-011 | Live mode only: a running or pending pod in an audited namespace without a mesh data plane (an `istio-proxy` sidecar or native sidecar, ambient redirection, or agentgateway's Istio integration via `CA_ADDRESS` to istiod). The same test as `scripts/replica/mesh-check.sh`. | Shown on the lab with mesh-check on 2026-11-27 ([evidence](../../evidence/mesh-tls.md)), not yet lab-proven by the rule's standard; the drift live mode itself runs on stubbed kubectl only. Istio and mesh. [Istio sidecar injection](https://istio.io/latest/docs/setup/additional-setup/sidecar-injection/), release-1.32. |
| DRF-001 | Match managed declarations by group, kind, namespace and name. Report missing and unexpected objects, changed specs and changed Git-declared labels. Ignore server status, extra labels and controller-owned workloads absent from Git. Normalize common Gateway API, Service, AuthorizationPolicy and NetworkPolicy defaults. Other server defaults can surface as drift for review. | Work-unverified. GitOps and naming. [Kubernetes API object structure](https://kubernetes.io/docs/concepts/overview/working-with-objects/), v1.37. [Gateway API defaulting](https://github.com/kubernetes-sigs/gateway-api/tree/v1.7.0/apis/v1), v1.7.0. |

### Live TEST mode (cluster-untested)

Use this mode only when the approved TEST lab is available and the task authorizes the read. Use a
dedicated TEST-only kubeconfig containing the approved context, with read-only discovery and list
permissions. Confirm its target independently before running. The flags select a context in that
file. They cannot validate the operator's authorization or the server's identity as the approved lab.

```bash
python3 -B tools/drift/drift.py '<RENDERED_GITOPS_DIR>' \
  --matrix '<APPROVED_MATRIX_JSON>' --out '<FRESH_REPORT_DIR>' \
  --live-test --kubeconfig '<TEST_KUBECONFIG>' --test-context '<TEST_CONTEXT>'
```

The collector uses bounded `kubectl api-resources` and `kubectl get -o json` requests with the
explicit config and context. It lists watched resources across namespaces to find cross-namespace
routes and competing policies. Discovery, authorization, parsing and incomplete list failures fail
the audit. It issues no writes, traffic probes or Secret requests. A list comparison captures
API declarations at collection time. It cannot establish controller acceptance, actual CNI
enforcement, pod sidecar or waypoint capture, middleware behavior, out-of-scope proxy aliases,
custom policy engines, credential formats the scanner cannot recognize, or server-to-backend JWT
identity. The matrix's MCP server-to-backend binding is an input to review. Cluster collection and
data-plane verification both remain untested. [kubectl discovery](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_api-resources/),
[kubectl get](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/) and
[Kubernetes API list semantics](https://kubernetes.io/docs/reference/using-api/api-concepts/) were
checked 2026-11-27 against v1.37.

### Upstream release review

Release listings checked 2026-11-27. Stable by highest released version, excluding prereleases:

- [kagent](https://github.com/kagent-dev/kagent/releases) v1.0.1. v0.10.7 is on the older release line.
- [Agent Substrate](https://api.github.com/repos/agent-substrate/substrate/releases/latest) v1.0.1.
- [Agentgateway](https://github.com/agentgateway/agentgateway/releases) v1.7.0.
- [Gateway API](https://github.com/kubernetes-sigs/gateway-api/releases) v1.7.0.
- [Istio](https://github.com/istio/istio/releases) 1.32.0. The audit uses 1.31.4 as its sidecar reference to follow the bundle pin.
- [Kubernetes](https://github.com/kubernetes/kubernetes/releases) v1.37.3. The audit uses v1.37 API semantics.

Specialist for the version check: Upstream researcher.
