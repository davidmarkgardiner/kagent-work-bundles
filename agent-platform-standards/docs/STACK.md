# The UK8S agent stack

| Layer | Platform contract |
| --- | --- |
| 0 · Kubernetes | Pinned kind for proof. Install Gateway API, Istio, and the platform prerequisites for the selected release. |
| 1 · Stack | The `uk8s-agent-stack` Helm release packages agentgateway, kagent and Substrate with an OpenAI-compatible model route and readiness hooks. The provider key comes from an existing Secret. |
| 2 · Catalog | Git defines reviewed skills, tool servers and model profiles. Render the catalog before enabling its SecureAgent admission policy. Deploy the listed tool workloads on the same cluster. |
| 3 · SecureAgent | The owner requests named catalog entries and provides purpose text. The platform controls tool grants, routing, model limits, runtime policy and the post-create test. |

```mermaid
flowchart TD
    K["0 · Kubernetes, Gateway API, Istio"] --> S["1 · Helm stack and readiness"]
    S --> C["2 · Reviewed catalog"]
    C --> A["3 · SecureAgent"]
    U["Application client"] -->|"HTTPS and application JWT"| I["Istio ingress"]
    I -->|"Verified HTTPS, original JWT"| G["agentgateway · agent audience and caller"]
    G --> A
    A --> W["Substrate WorkerPool"]
    W -->|"Actor JWT over verified TLS"| G
    G -->|"Mesh mTLS"| T["Catalog MCP servers"]
    W -->|"Verified TLS"| M["Stack model gateway"]
    M -->|"Verified TLS"| P["Model provider"]
```

## One script

```bash
# The model key is read from the MODEL_API_KEY environment variable only (never a file or an argument).
STACK_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' STACK_MODEL_NAMESPACES=uk8s-overseer-health \
  bash scripts/stack/up.sh --cluster '<NEW_KIND_CLUSTER>'          # Layer 1: cluster, prerequisites, release, helm test
# CATALOG_SKILLS=0: the chart path publishes no skills registry yet (STACK-11), so the agent is requested without skills.
STACK_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' CATALOG_SKILLS=0 bash scripts/stack/catalog-up.sh --cluster '<NEW_KIND_CLUSTER>'
                                                                   # Layers 2 and 3: catalog, an agent, its self-test
bash scripts/stack/frontdoor-probe.sh --cluster '<NEW_KIND_CLUSTER>' --kill-switch           # prints the plan only
bash scripts/stack/frontdoor-probe.sh --cluster '<NEW_KIND_CLUSTER>' --kill-switch --apply   # runs it
```

`up.sh` creates the kind cluster and scripts every chart prerequisite: Gateway API, Istio (istiod trusts the cluster CA
for in-cluster `jwksUri` through `jwksResolverExtraRootCA`), the Substrate signer pools and CAs, the JWT authority pool,
PostgreSQL with certificate logins and its roles, RustFS credentials, the gateway certificate for the model host and
the tools host, the model key Secret (from `MODEL_API_KEY` on a pipe), ate-api authentication and a short-lived readiness
token from the API server. It then installs the release and runs `helm test`. The readiness and self-test tokens are
API server service-account tokens; the gateway fetches the API server keys through a backend that trusts the cluster
CA, and the Substrate IdP keys through a backend that trusts its service-DNS CA. Substrate actor tokens name a session
(`actor/<namespace>/<session>`), so the gateway admits an agent by its namespace. `catalog-up.sh` adds the app listener
(certificate and private DNS name), kro, worker admission, the catalog and one agent requested by names, and waits for
`status.selfTest=Passed`; its `frontdoor` step installs the Istio ingress and the front door. Evidence:
[stack green](../evidence/stack-proof.md#stack-green-the-chart-path-from-one-script-the-catalog-self-test-migration-and-tracing-28-nov-2026-afternoon).

`cluster/rebuild.sh` is still the lab path, with its own smoke, break-in and connectivity proofs against the legacy
platform; it does not call the chart yet (decision and reasons in the evidence, BACKLOG STACK-10). To move a
rebuild-path cluster's agents to the catalog graph without deleting the CRD, run `scripts/catalog/migrate.sh` with a
catalog request per agent: every legacy instance is suspended, the graph changes in place, mapped agents are rewritten
and resume with their worker pods untouched, unmapped agents stay suspended and keep serving. Without `--apply` it only
prints that plan. `migrate.sh` and `frontdoor-probe.sh` refuse any target that is not a disposable kind cluster on the
same machine (`scripts/stack/guard.sh`: kind's own API server and CA, loopback or the node container, nodes of that
cluster only, never `kind-kagent-lab`). The guard reads the ConfigMap `uk8s-stack-system/uk8s-stack-owner`
using the target context and requires `data.createdBy` to equal `scripts/stack/up.sh`. The creation script writes
this marker immediately after creating the kind cluster.

Create a readable private file at `${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/protected-contexts.txt`
with one protected context per line. If there are no contexts to list, create an empty file. Set
`KIND_TARGET_PROTECTED` to use a different file. The guard refuses a missing or unreadable file and any
context listed in it.

[Proof cluster procedure](STACK-PROOF.md) has the commands and acceptance criteria. This is a fresh-cluster
delivery path. Use the existing [rebuild procedure](CLUSTER.md) for the current lab installation and its
previous proofs. The two paths share the same upstream versions. Helm ownership and the catalog-based RGD
need an explicit migration before any existing installation adopts this path.

## Rebuild coverage

| Existing `cluster/rebuild.sh` step | Fresh stack procedure |
| --- | --- |
| `preflight`, `cluster` | Keep the named kind proof-cluster guard, pinned node image and DNS setup. |
| `gateway-api` | Install the pinned Gateway API CRDs before Helm. |
| `agentgateway` | Chart dependency and staged CRDs. |
| `model-route` | Chart model configuration and gateway route. Provision the existing model key Secret separately. |
| `substrate`, `kagent` | Chart dependencies and staged CRDs. Prepare platform infrastructure for upstream charts. The release creates its own test agent. |
| `replica` | Install the pinned Istio control plane and a dedicated ingress before applying the front door. The legacy sample app and replica gateway are separate fixtures. |
| `observability` | Apply the existing observability bundle after the gateways exist. |
| `admission`, `kro`, `platform` | Keep worker admission protections and install kro. Install the catalog-based SecureAgent graph and policies. Supply the platform JWT and mesh settings. |
| `skills` | Publish and make the reviewed pinned source reachable before selecting it. |
| `agents`, `tools` | Apply owner requests and deploy catalog tool backends. The fresh-stack MCP server reuses the read-only Kubernetes tool manifests. |
| `smoke`, `attack` | Run the Helm tests, the SecureAgent self-test and the positive and negative live proof controls. The legacy rebuild retains its own smoke and regression suites. |

## Live proof on a fresh cluster (28 Nov 2026)

[Stack proof evidence](../evidence/stack-proof.md). On a new kind cluster on a lab VM, `cluster/rebuild.sh --prove-as`
brought Layer 1 up from nothing in one script (seven SecureAgents ACTIVE in about 12 minutes, smoke all PASS, break-in
36 PASS 0 FAIL, connectivity 341 of 397 PASS with the known findings). On that stack the catalog installed, its
admission refused every unknown or ungranted selection, an agent built from catalog names was running 9 seconds after
the request, the front door refused a missing token and a bad signature at Istio and a wrong audience at agentgateway
and admitted the right token. Disabling the agent scaled its workers to zero and the tested ingress returned
403. Re-enabling restored its worker and the same ingress request returned HTTP 200.

That morning the umbrella release was only staged and the catalog self-test was refused at the gateway. Both are green
since the afternoon run (next section).

## Live proof of the chart path (28 Nov 2026, afternoon)

`scripts/stack/up.sh` built Layer 1 from no cluster in 7 min 45 s and `helm test` passed all three hooks. An agent
requested from the catalog by name passed its own self-test 25 to 31 seconds after the request: it called the model over
HTTPS through the stack gateway and its granted tool through the app listener with its Substrate actor token. The front
door refused a missing token and a changed signature at Istio (keys fetched by istiod, not inline) and another agent's
audience at agentgateway, and served the right token; the kill switch took the workers to zero and the route to 403
and back. `scripts/catalog/migrate.sh` moved a legacy agent to the catalog graph with the CRD and its worker pod
untouched; on that rebuild-path cluster the migrated agent stayed `IN_PROGRESS` (its self-test needs the chart path's
HTTPS model route and app listener), so the migration is proven for the resources, not for a passing self-test. The
platform gateway now sends per-agent traces to Tempo.

## Catalog changes and agent requests

Edit the three JSON files in [catalog](../catalog). A skill entry identifies its source and content path. An OCI
source uses a digest. A GitLab source uses a full commit. Record review evidence for each entry. A tool entry names
the deployed server and namespace, pins its image, lists its MCP tools, specifies whether it is read-only and
declares its egress class. A model entry selects the provider, model, reviewed gateway route and request limits.
Synchronize catalog grants with [the grant matrix](../examples/grant-matrix.json). Deploy the server and confirm
its MCP tool names before enabling a grant. Catalog and graph writes belong to the platform deployment identity.

An owner supplies only the skill names, selected tool names under named entries, a named model config and purpose
text. Existing naming and identity fields identify the owner and derive the generated resources. The purpose text
is passed to the agent as its contribution to the system prompt. Treat changes to the catalog and its generated
admission and graph artifacts as one platform rollout.

```bash
python3 -B tools/catalog/render.py request catalog/examples/overseer-health.json \
  --settings '<PRIVATE_CATALOG_SETTINGS>' > '<RENDERED_REQUEST>'
kubectl --context '<PROOF_CONTEXT>' apply -f '<RENDERED_REQUEST>'
kubectl --context '<PROOF_CONTEXT>' wait --for=condition=Ready secureagent/uk8s-overseer-health --timeout=10m
```

The starter catalog selects a digest-pinned OCI skill. Add GitLab provenance once a reviewer supplies the
repository, full commit and published digest. Additional model profiles need their own reviewed gateway routes.
The readiness challenge currently requires one explicitly granted read-only Kubernetes tool.

## Front door and per-agent operations

Use the two templates under [templates/stack](../templates/stack) with the same application hostname used by the
SecureAgent route. Provision a dedicated ingress workload selected by the template's `app` label. Istio requires
a verified JWT from the application issuer and forwards the original token. The agentgateway policy checks the
agent-specific audience and subject. The VirtualService exposes only `/agents/`. The app listener's Service is
ClusterIP. The Istio DestinationRule checks its certificate chain and application-host SAN. Agents use the internal
gateway directly for tool traffic and present their actor identity. Supply a validated TLS trust chain and narrowly
scoped network access for Substrate's egress. The mesh protects the gateway-to-tool hop. The kagent controller hop currently uses
the internal 8083 HTTP service with trusted-proxy authentication and caller-scoped NetworkPolicy.
Strict controller mTLS and a separate Substrate bootstrap path remain [production-readiness work](PRODUCTION-READINESS.md).

Disable one agent by setting `spec.enabled: false` on its SecureAgent. Observe both the route's enforced denial and
the Substrate WorkerPool reaching zero. Include an in-flight task in the live test to establish what the runtime
does with work that started before the switch. Re-enabling an agent must re-establish its routing and runtime
readiness.

Use the namespaced A2A and per-tool HTTPRoute names as the correlation keys. In [the observability stack](OBSERVABILITY.md),
capture gateway request counts, latency, 401/403 and MCP methods by route. Collect gateway OTLP traces and authorization
decision logs with route, verified subject where available, task or trace ID, decision and status. Keep bearer tokens,
prompts, credentials and tool result content out of the logs. Measure the time from the owner request to a fresh
successful self-test, including the first worker allocation.

The renderer uses ConfigMaps for the catalog inventory and a flattened, revision-bound admission index.
Kubernetes admission CEL can inspect string keys in a named ConfigMap parameter. The compiled graph uses
literal catalog maps because the legacy RGD has no arbitrary object lookup keyed by each requested entry.
A single Git render supplies both. Test each revision on a fresh proof context. To replace the revision on
an installed stack, pause owner submissions and run `scripts/catalog/install.sh --replace-empty-catalog`
with zero SecureAgents. An installation with running agents needs a separate migration. See [the catalog contract](../catalog/README.md) for the installer, fixtures and update boundary.
