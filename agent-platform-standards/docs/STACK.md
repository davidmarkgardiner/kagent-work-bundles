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

## One install path

```bash
# The model key is read from the MODEL_API_KEY environment variable only (never a file or an argument).
CLUSTER_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' bash cluster/rebuild.sh --prove-as '<NEW_KIND_CLUSTER>'
# = preflight, stack (scripts/stack/up.sh), catalog (catalog-up.sh settings listener kro admission skills catalog),
#   agents (every catalog/examples request with its self-test), kagent-fence (STACK-15 proof), frontdoor (a task per
#   agent and the kill switch), controller-mtls (STACK-16 proof), [f3-stopgap: optional, lab only], observability,
#   smoke, attack, connectivity
```

The same layers by hand:

```bash
STACK_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' STACK_MODEL_NAMESPACES='<AGENT_NAMESPACES>' \
  bash scripts/stack/up.sh --cluster '<NEW_KIND_CLUSTER>'          # Layer 1: cluster, prerequisites, release, helm test
STACK_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' CATALOG_REQUEST=all bash scripts/stack/catalog-up.sh --cluster '<NEW_KIND_CLUSTER>'
                                                                   # Layers 2 and 3: skills registry, catalog, agents, self-tests
bash scripts/stack/frontdoor-probe.sh --cluster '<NEW_KIND_CLUSTER>' --kill-switch           # prints the plan only
bash scripts/stack/frontdoor-probe.sh --cluster '<NEW_KIND_CLUSTER>' --kill-switch --apply   # runs it
bash scripts/stack/frontdoor-probe.sh --cluster '<NEW_KIND_CLUSTER>' --agent uk8s-guard-findings --task '<TASK>' --apply
```

`up.sh` creates the kind cluster and scripts every chart prerequisite: Gateway API, Istio (istiod trusts the cluster CA
for in-cluster `jwksUri` through `jwksResolverExtraRootCA`), the Substrate signer pools and CAs, the JWT authority pool,
PostgreSQL with certificate logins and its roles, RustFS credentials, the gateway certificate for the model host and
the tools host, the model key Secret (from `MODEL_API_KEY` on a pipe), ate-api authentication and a short-lived readiness
token from the API server. It then installs the release and runs `helm test`. The readiness and self-test tokens are
API server service-account tokens; the gateway fetches the API server keys through a backend that trusts the cluster
CA, and the Substrate IdP keys through a backend that trusts its service-DNS CA. Substrate actor tokens name a session
(`actor/<namespace>/<session>`), so the gateway admits an agent by its namespace. `catalog-up.sh` adds the app listener
(certificate and private DNS name), kro, worker admission, the skills registry (`scripts/kro/skills.sh`: the reviewed
skills OCI image at a fixed Service IP, digest-pinned; the catalog is refused if its skill references differ), the
catalog and the agents requested by names (`CATALOG_REQUEST=all` for every example), and waits for each
`status.selfTest=Passed`; its `frontdoor` step installs the Istio ingress and the front door. Evidence:
[stack green](../evidence/stack-proof.md#stack-green-the-chart-path-from-one-script-the-catalog-self-test-migration-and-tracing-28-nov-2026-afternoon).

`cluster/rebuild.sh` builds every new cluster through this chart path (STACK-10). Its legacy steps (the kagent CLI
install, the lab platform gateway and issuer, the legacy graph) remain only for the existing workbench cluster
`kagent-lab`, which they built and which the chart scripts refuse to touch (`REBUILD_PATH=legacy`, chosen
automatically for that name). The break-in suite (`tests/attack`), the connectivity matrix (`tests/connectivity`) and the function proof
(`tests/function`) select a profile from the settings they are given (`tests/suite_profile.py`; `SUITE_PROFILE=lab|chart`
forces one): on the chart path (`GATEWAY_NAME=uk8s-stack-app`, the catalog settings `catalog-up.sh` writes) caller
tokens are TokenRequests for the caller's own service account (no private key anywhere), forgeries are built from such a
token or from the API server's public JWKS, the front door is the HTTPS app listener with its CA from
`uk8s-stack-checks/uk8s-stack-app-ca`, and cells that need an agent (actor) token, which only Substrate's IdP signs for a
sandbox, are SKIPPED with that reason; the agents' own tool calls are proven by the function proof. The workbench
`kagent-lab` keeps the lab profile (lab issuer key, platform gateway). Evidence:
[chart-path suites](../evidence/stack-proof.md#chart-path-suites-catalog-tool-permissions-and-the-gitlab-entry-28-nov-2026-evening).

**Catalog tool permissions (STACK-13).** The catalog Kubernetes tool server reads a namespace only through a RoleBinding
there. `catalog-up.sh` step `bindings` (run by `cluster/rebuild.sh` after the agents) binds the read-only ClusterRole
template `uk8s-k8s-reader` (pods, logs, events, services, configmaps, deployments, replicasets; get, list, watch; no
secrets) in exactly the namespaces of SecureAgents granted a catalog entry this server serves, and removes it from any
other agent namespace. Run it again after requesting a new agent. `scripts/stack/bindings-check.sh --cluster NAME` checks
the result with SubjectAccessReviews only.

**GitLab entry and per-server tool hosts (STACK-14).** `catalog/tools.json` entry `gitlab-readonly` is the reviewed
read-only GitLab server (`uk8s-gitlab-reader-mcp`, evidence/gitlab-tool.md) with Lookout's four read tools. It declares
`requiresSettings: gitlab`: `up.sh` readiness-tests it only when `STACK_GITLAB_SETTINGS` configures GitLab, `catalog-up.sh`
step `gitlab` deploys it only then (token Secret over stdin, never printed), and step `agent` drops a grant on it, with a
`SKIP` line, when the server is not deployed. So a fresh stack without a GitLab token still passes `helm test` and Lookout
still passes its self-test. An agent with two tool entries calls each on its own host,
`<server>.uk8s-<ENV>.<suffix>:<port>` (kagent holds one actor credential per URL host and refuses two servers on one): the
app listener serves those names on its `https-tools` listener (`*.<app host>`, same port and certificate, which carries
the wildcard name), the tool route declares the per-server host beside the literal one and CoreDNS resolves each catalog
server's host on proof clusters. Assay stays toolless: it is the real-tools negative control.

**Secret-name settings.** Keys that hold the name of a Kubernetes Secret end in `_SECRET_NAME`
(`APP_GATEWAY_TLS_SECRET_NAME`, `PUBLIC_AGENT_TLS_SECRET_NAME`, `AGENT_LISTENER_CA_SECRET_NAME`,
`GITLAB_TOKEN_SECRET_NAME`). The old `*_SECRET` spellings are still read, with a deprecation note on stderr, until the
next release. To move a legacy-graph cluster's agents to the catalog graph without deleting the CRD, run
`scripts/catalog/migrate.sh` with a catalog request per agent (`scripts/catalog/legacy-fixture.sh` builds that starting
point on a chart cluster for the proof): every legacy instance is suspended, the graph changes in place, mapped agents are rewritten
and resume with their worker pods untouched, unmapped agents stay suspended and keep serving. kro v0.10 keeps the
schema it compiled against, so the script restarts the kro controller (kro-system only) after the CRD changes. Without `--apply` it only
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
| `skills` | `catalog-up.sh` step `skills` publishes the reviewed digest-pinned skills artifact (`scripts/kro/skills.sh`) and checks every catalog skill entry resolves to it (STACK-11). |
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

## Live proof of the one path (28 Nov 2026, late afternoon)

`cluster/rebuild.sh --prove-as` built a new cluster from nothing through the chart path: `helm test` passed, the skills
registry published the catalog's digest, all seven example agents were requested by catalog names and passed their
self-tests 25 to 94 s later (Lookout, Overseer and Sentinel with their skills), each completed a task through the front
door and the kill switch went 403 and back. The smoke passed (`helm test`, seven `ACTIVE/Passed`, admission 57/57). On
another chart-built cluster the seven legacy agents migrated to the catalog graph with the CRD and every worker pod
untouched and passed their self-tests within 17 s. At the time of that run the break-in suite and the connectivity matrix
refused on the chart path (no lab issuer key); historical: since STACK-12 they run there, see
[chart-path suites](../evidence/stack-proof.md#chart-path-suites-catalog-tool-permissions-and-the-gitlab-entry-28-nov-2026-evening)
and [chart-path hardening](../evidence/stack-proof.md#chart-path-hardening-offline-checks-and-incomplete-live-proof-28-nov-2026-night).
[One path](../evidence/stack-proof.md#one-path-skills-on-the-chart-path-every-example-agent-from-the-catalog-28-nov-2026-late-afternoon)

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
The self-test of an agent with tools requires the explicitly granted read-only Kubernetes probe tool; a toolless agent takes the model-only self-test. On the chart path the catalog tool server can read only the challenge ConfigMaps in each agent namespace (the chart grants nothing else): an agent that needs other Kubernetes data needs the [role-binding procedure](REAL-TOOLS.md), which the chart path does not script yet.

## Front door and per-agent operations

Use the two templates under [templates/stack](../templates/stack) with the same application hostname used by the
SecureAgent route. Provision a dedicated ingress workload selected by the template's `app` label. Istio requires
a verified JWT from the application issuer and forwards the original token. The agentgateway policy checks the
agent-specific audience and subject. The VirtualService exposes only `/agents/`. The app listener's Service is
ClusterIP. The Istio DestinationRule checks its certificate chain and application-host SAN. Agents use the internal
gateway directly for tool traffic and present their actor identity. Supply a validated TLS trust chain and narrowly
scoped network access for Substrate's egress. The mesh protects the gateway-to-tool hop. The kagent controller hop is
mutual TLS by default ([Hardening](#hardening)): the controller's sidecar admits /agents/* only from the two gateways'
mesh identities. It stays PERMISSIVE on 8083 for Substrate's runtime callbacks and the UI, so STRICT controller mTLS and
a separate Substrate bootstrap path remain [production-readiness work](PRODUCTION-READINESS.md).

## Hardening

The chart path enables the kagent fence and controller mTLS by default (STACK-15, STACK-16). The F3 path rule is an optional lab step. Both defaults are proven live on a fresh chart-built cluster (29 Nov 2026): the fence drops a token-less, mesh-less pod at the controller, UI and PostgreSQL with matched positive controls, and the controller's sidecar refuses plaintext /agents/* with 403 while counting mutual TLS from the app listener. The suites rerun on a fresh chart-built cluster later that morning closed the rest: `helm test` green with the GitLab entry, the GitLab live check 10 of 10 (Lookout reads one merge request through the gateway; write and ungranted GitLab tools refused by the gateway's MCP authorization after a matched control), the F3 sandbox calls refused with 403 (`refused-403-no-egress-error`), consistent with the controller sidecar policy, component not attributed, the kagent-UI cells passing on `kagent-fence-dropped` after a matched control, and the connectivity matrix with no FAIL (176/0/26/5 of 207), break-in suite 26/0/3/18 and function proof 11/11. [Live proof](../evidence/stack-proof.md#chart-path-hardening-live-proof-29-nov-2026-early-morning), [suites rerun](../evidence/stack-proof.md#chart-path-suites-rerun-hardening-and-gitlab-live-29-nov-2026-morning)

| Control | Default | Where | Turn off |
| --- | --- | --- | --- |
| kagent fence (STACK-15): every kagent pod of the release isolated; the controller admitted only from the stack gateway, the app listener, Substrate's egress and kagent's own pods (UI, controller); the UI from nothing in the cluster (`kubectl port-forward` still works); kagent-tools only from the controller. PostgreSQL is Substrate's, in `ate-system`, admitted only from `ate-api-server` (Substrate's policy) and the kagent controller (`uk8s-stack-kagent-postgres`) | on | release values `hardening.kagentFence` (`templates/kagent-hardening.tpl`, `controller-network.tpl`) | `KAGENT_FENCE=0` (rebuild) or `STACK_KAGENT_FENCE=0` (up.sh) |
| App listener to controller mutual TLS (STACK-16): an Istio sidecar on the controller only (pod label `istio.io/rev`, inbound 8083, no outbound capture), every agent route and the readiness route on the controller Service with a ReferenceGrant, AuthorizationPolicy `kagent/uk8s-a2a-gateway-only` refusing /agents/* to every caller but the app listener's and the stack gateway's identities. The controller sidecar policy is designed to return HTTP 403 for plaintext /agents/* requests, including an agent sandbox's A2A call through Substrate's egress (F3) | on | release values `hardening.controllerMtls` and `kagent.controller.podLabels`/`podAnnotations` (`scripts/stack/values.py`), catalog graph `CONTROLLER_MTLS=true` (`catalog-up.sh` reads it from the release) | `CONTROLLER_MTLS=0` / `STACK_CONTROLLER_MTLS=0` |
| F3 egress path rule: Substrate's egress admits only `POST /kagent.runtime.v1.*` on the controller port | **off, lab only** | `cluster/rebuild.sh` step `f3-stopgap` (records the live ConfigMap as its before state, then `scripts/f3-stopgap/apply.sh`) | undo: `F3_BEFORE=<state>/f3-before-configmap.json scripts/f3-stopgap/rollback.sh <context>`; a helm upgrade of the release also restores it |

`cluster/rebuild.sh` steps `kagent-fence` (after the agents) and `controller-mtls` (after the front door, whose
tasks are the traffic it counts) prove them live: `scripts/kagent-fence/prove.py --profile chart` (drops from a pod
with no token and no mesh identity, a matched positive control, the UI through port-forward and the UI's own call to
the controller) and `scripts/stack/controller_mtls_check.py` (sidecar, policy, routes on the Service, plaintext
/agents/* 403 with /health answered, mutual TLS from the app listener counted). The fence is ingress only and changes
the kagent namespace, which the platform stack owns at work: that owner's approval is needed before it is used there.
The F3 rule edits a Substrate-owned object and is never part of a work install. With GitLab settings, `catalog-up.sh`
step `gitlab` deploys only the reviewed image digest of `gitlab-readonly` (load that image on a proof host; do not
rebuild it), never adds an egress policy to the app listener, and gives the release's readiness backend the server's
bearer, and admits the release's readiness gateway beside the app listener (its identity, its pods and its Host:
defect C9); `scripts/stack/gitlab_live_check.py` is the live GitLab check (Lookout reads one merge request; raw calls
from its sandbox, which holds no actor token, are refused 401; write and ungranted tools are refused by the gateway's
MCP authorization on the entry, with the release probe identity, after a matched control). Evidence:
[chart-path hardening](../evidence/stack-proof.md#chart-path-hardening-offline-checks-and-incomplete-live-proof-28-nov-2026-night).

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
