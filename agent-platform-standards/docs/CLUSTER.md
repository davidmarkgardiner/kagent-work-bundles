# The one cluster: rebuild, prove, destroy

There is one cluster. Everything that builds it is in this repository, every version comes from
[versions.lock.json](../versions.lock.json), and one command rebuilds it from nothing and proves it:
[cluster/rebuild.sh](../cluster/rebuild.sh). [cluster/destroy.sh](../cluster/destroy.sh) deletes one named cluster.

Status in one line: each layer below was proven on the real kind cluster by an earlier builder; **the whole rebuild
from nothing was run once for real on 28 Nov 2026 (see "Run record" at the end of this page and evidence/cluster-rebuild-proof.md): it built and passed the smoke and the KRO proof, with two open defects in the proof script. A second proof the same morning (10:00 to 10:55 UTC: cold start on a lab VM, completed on the factory host with warm caches) built from nothing unattended with 0 smoke and 0 break-in FAIL and was idempotent, after seven fixes; a full cold-cache run of the fixed bundle is still open.** Offline, the
step order, idempotence, the one-cluster guard, the proof-build guard, explicit contexts and key handling are proven
by [tests/test_cluster_rebuild.py](../tests/test_cluster_rebuild.py) with stubbed tools.

The first real proof build exposed missing observability and stale local forwards. The fixes have offline coverage and
still need a successful clean-cluster proof. [The rebuild tests](../tests/test_cluster_rebuild.py) exercise step order,
idempotence, the one-cluster guard, the proof-build guard, explicit contexts and key handling with stubbed tools.

## One install path (since 28 Nov 2026, STACK-10)

`cluster/rebuild.sh` builds every new cluster through the Helm chart path: steps `preflight stack catalog agents
frontdoor observability smoke attack connectivity`. `stack` runs `scripts/stack/up.sh` (kind, Gateway API, Istio, the
chart prerequisites, the `uk8s-agent-stack` release and its `helm test`), `catalog` runs `scripts/stack/catalog-up.sh`
steps `settings listener kro admission skills catalog`, `agents` requests every `catalog/examples` agent by catalog
names and waits for each `status.selfTest=Passed`, `frontdoor` installs the Istio front door and sends one task per
agent through it (`scripts/stack/agent-tasks.json`) plus the kill switch, `smoke` re-runs `helm test`, checks every
agent `ACTIVE/Passed` and runs the admission fixtures. Evidence:
[one path](../evidence/stack-proof.md#one-path-skills-on-the-chart-path-every-example-agent-from-the-catalog-28-nov-2026-late-afternoon).

The step table below describes the **legacy steps**, kept only for the existing workbench cluster `kagent-lab` (built
by them; the chart scripts refuse it). `REBUILD_PATH=legacy` is chosen automatically for that name and can be set to
reproduce a legacy build elsewhere; `REBUILD_PATH=chart` is refused for `kagent-lab`.

## Prerequisites

- Linux host with Docker (29 or later is fine; see the DNS trap), and the tools `kind`, `kubectl`, `helm`, `jq`,
  `python3`, `openssl`, `curl`, `free`. kind `v0.33.0` is the pinned tool version (versions.lock.json `kind`).
- Free memory: at least `MIN_AVAILABLE_GIB` (default 8) for the one cluster; **at least 12 GiB** for a proof build
  beside a live cluster. Preflight refuses below that and changes nothing.
- A private settings file at `~/.config/agent-platform-standards/cluster-settings.env` or the path in `CLUSTER_SETTINGS`.
  Copy [cluster/settings.example.env](../cluster/settings.example.env), or print a copy bound to your named proof cluster
  with [cluster/proof-settings.sh](../cluster/proof-settings.sh). The scripts read KEY=VALUE lines as data.
- Set `MODEL_API_KEY` in the environment. Rebuild removes it before invoking other tools. Only the Kubernetes Secret
  apply receives it on stdin and the kagent installer receives it as `OPENAI_API_KEY` in its environment.

### Settings for a proof build

| Keys | Value |
| --- | --- |
| `MODEL_HOST`, `MODEL_PORT`, `MODEL_PATH_PREFIX`, `MODEL_NAME` | OpenAI-compatible HTTPS provider host, port (default 443), upstream path prefix and provider model ID. |
| `MODEL_GATEWAY_HOST` | Required in the private settings file. Set to the model gateway Service and namespace as `<service>.<namespace>`. Rebuild appends `.svc.cluster.local` to form the hostname. |
| `MODEL_ROUTE_PREFIX`, `MODEL_GATEWAY_URL`, `MODEL_ROUTE_AUDIENCE` | The client path prefix (default `/model`), the rebuild-generated in-cluster URL ending in `/v1`, and the actor audience for the model gateway. |
| `NODE_DNS_SERVERS` | Space-separated resolvers reachable by the kind nodes that return NXDOMAIN for unknown names. |
| `MIN_AVAILABLE_GIB` | Preflight floor for a normal build. Proof builds use a fixed 12 GiB floor. |
| `KRO_CONTEXT`, `ENV`, `GATEWAY_DNS_SUFFIX`, `EMAIL_DOMAIN` | Context `kind-NAME`, lab environment label, reserved DNS suffix for the test gateway certificate and owner email domain. |
| `GATEWAY_NAME`, `GATEWAY_NAMESPACE`, `GATEWAY_SERVICE_ACCOUNT`, `GATEWAY_POD_LABEL`, `TOOL_NAMESPACE` | Names and labels created by the LabPlatform. Keep the shipped values for the proof topology. |
| `TRUST_DOMAIN`, `ASM_REVISION` | Istio trust domain and replica injection revision. Keep the shipped values for the pinned replica. |
| `JWT_ISSUER`, `AGENT_JWT_ISSUER`, `JWKS_URL`, `AGENT_JWKS_URL`, `AGENT_SUBJECT_PREFIX` | Both lab token types use the LabPlatform signing key and served JWKS. The issuer strings identify the lab signer. The JWKS URLs fetch its public key in the target cluster. |
| `KAGENT_NAMESPACE`, `KAGENT_CONTROLLER_SERVICE`, `KAGENT_CONTROLLER_SERVICE_ACCOUNT`, `CONTROLLER_POD_LABEL` | Names and labels of the pinned kagent chart. The last two are used only by the classic RGD. |
| `SUBSTRATE_NAMESPACE`, `SUBSTRATE_GATEWAY_POD_LABEL`, `SUBSTRATE_EGRESS_POD_LABEL` | Namespace and labels of the pinned Substrate deployment. |
| `SNAPSHOT_LOCATION`, `WORKER_IMAGE` | Fill in a snapshot location supported by the proof cluster's Substrate. Leave the worker placeholder to use its pinned gVisor worker image. |
| `SKILLS_REGISTRY_IP`, `SKILLS_OCI_REF` | Choose a free RFC1918 IPv4 address in the target cluster's Kubernetes Service CIDR. Leave the ref placeholder. Rebuild calculates the digest from the checked-out skills and fills the ref using this IP. Keep the IP stable for the lifetime of the Service. |

Fill the model host, path and name, DNS servers, snapshot location and registry IP before running. The named helper prints
only the example settings with `KRO_CONTEXT=kind-NAME`. It uses no environment credentials. For a normal build,
rebuild fills an unset or placeholder context. An explicit context must match the target. An optional existing
`KRO_SETTINGS` file can supply kro overrides if its context matches. Rebuild derives the model URL from the main
route prefix and the team email domain from the main settings.

The successful skills step records both skills keys in the generated mode-600 `kro-settings.env` under
`${XDG_STATE_HOME:-~/.local/state}/agent-platform-standards/cluster/NAME/`. The per-cluster issuer key and
break-in reports also live under that directory. `KRO_LAB_KEY` can explicitly select an existing lab key outside the
checkout. Standalone scripts can read the saved file using `KRO_SETTINGS`.

## One command

```bash
export MODEL_API_KEY=...                     # typed or loaded by you; never put it in a file in this repository
cluster/rebuild.sh                           # builds kind cluster kagent-lab from nothing, then proves it
cluster/rebuild.sh --cluster kagent-lab      # repair or re-run on the existing cluster (it must be named)
cluster/rebuild.sh --cluster kagent-lab --from replica   # resume from a step
cluster/rebuild.sh --cluster kagent-lab --only smoke     # run one step (preflight always runs first)
FORCE=1 cluster/rebuild.sh --cluster kagent-lab          # ignore the "already done" markers
```

Install steps use checksums of their inputs in ConfigMap `cluster-rebuild-state` (namespace `cluster-rebuild`).
The skills step skips deployment when its checksum matches, the Service has the configured IP and its Deployment has
rolled out. A repeat build still runs readiness checks and proofs. Exit 0 means built and proven, exit 1 means a step
failed, exit 2 means invalid usage, and exit 3 means the break-in suite returned inconclusive evidence.

## What each step does and proves

| Step | What it does | What it proves | Status |
| --- | --- | --- | --- |
| `preflight` | Tools, Docker reachable, settings complete, key present, the pinned node image in the lock, **one cluster only**, free memory, and for an existing cluster that `kind-<CLUSTER>` really reaches it (same API server and CA as `kind get kubeconfig`) | Nothing is touched unless the host and the target are right | Offline-tested |
| `cluster` | `kind create cluster` with the pinned `kindest/node` image by digest and [cluster/kind-config.yaml](../cluster/kind-config.yaml) (Substrate's pod-certificate feature gates); restores your current context; writes the configured resolvers into each node of this cluster only when they differ, then restarts CoreDNS when needed and waits for rollout | The cluster answers `/readyz`; in-cluster DNS works | Lab-proven (lab `up.sh`, 26 Nov 2026) |
| `gateway-api` | Server-side apply of the Gateway API `standard-install.yaml` at the pin | Gateway and HTTPRoute CRDs are Established | Lab-proven at v1.7.0 CRDs (the cluster the replica ran on) |
| `agentgateway` | `agentgateway-crds` and `agentgateway` Helm releases at the pin, each skipped when deployed at it | Releases deployed at the pin and the GatewayClass is Accepted | Lab-proven (v1.7.0) |
| `model-route` | The key Secret from stdin, then a ClusterIP Gateway `ai-gateway`, AgentgatewayBackend `model` and HTTPRoute `model` ([manifests/model-route.yaml.tmpl](../cluster/manifests/model-route.yaml.tmpl)) | Gateway Programmed, backend Accepted, HTTPRoute Accepted and ResolvedRefs | Lab-proven with the lab's provider-specific names; the generic names here are UNTESTED |
| `substrate` | The pinned kagent CLI (sha256 from the lock) runs `kagent install`, which installs Substrate, `substrate-atelet`, `substrate-podcert`, a development PostgreSQL and then kagent, with [values/kagent.yaml](../cluster/values/kagent.yaml) pointing kagent at the gateway. Skipped when the four releases are at the pins and the inputs are unchanged | Releases at the pins | Lab-proven (kagent 1.0.1, Substrate 1.0.1) |
| `kagent` | Checks the kagent and Substrate releases are at the pins, applies the `hello-substrate` Agent on the `kagent-default` Harness | The Agent is Ready (a Substrate gVisor worker runs it) | Lab-proven |
| `replica` | `REPLICA_CONTEXT=kind-<CLUSTER> scripts/replica/up.sh`: Istio 1.31, the `uk8s-*` namespaces, the JWT gateway, strict mTLS, Grafana | See [scripts/replica/README.md](../scripts/replica/README.md) | Lab-proven, 13 of 13 smoke checks ([evidence/replica-smoke.md](../evidence/replica-smoke.md)) |
| `observability` | `OBS_CONTEXT=kind-<CLUSTER> scripts/observability/up.sh` after replica creates the mesh-labelled namespace, installs the Istio revision and applies Grafana | Prometheus, the OTel collector, Tempo and Grafana roll out, and the collector sender AuthorizationPolicy is applied | Standalone stack lab-proven ([observability guide](OBSERVABILITY.md)). Rebuild integration exercised offline |
| `kro` | `scripts/kro/install.sh` (kro and the SecureAgent RGD); refuses if its `KRO_VERSION` differs from the lock | The RGD is Ready | Installer lab-proven on 27 Nov 2026 ([evidence/kro-prove.md](../evidence/kro-prove.md)) |
| `platform` | `scripts/kro/lab.sh`: the LabPlatform RGD and instance (shared gateway, JWKS, stub tool servers) | LabPlatform Ready | Script lab-proven ([evidence/kro-prove.md](../evidence/kro-prove.md)) |
| `skills` | `scripts/kro/skills.sh` builds the OCI image from the checked-out bundle, deploys the in-cluster registry and records its IP and digest reference in private state | Deployment rolled out with a mesh sidecar and the published reference matches the RGD | Script lab-proven ([evidence/team-complete.md](../evidence/team-complete.md)). Rebuild integration exercised offline |
| `admission` | `scripts/admission/up.sh --mode deny` installs the six policies and bindings before creating agents | API server finishes checking the policy expressions | Applied and checked on the lab cluster on 2026-11-28 ([evidence/hardening2.md](../evidence/hardening2.md)); the step itself is offline-tested |
| `agents` | Server-side apply of each owner request in [examples/gitops/secure-agents/](../examples/gitops/secure-agents/hello.yaml) (hello, Assay, Warden, Lookout, Sentinel, Overseer, Guard), then waits for each SecureAgent | kro renders them into native kagent resources | Lab-proven for all seven on 2026-11-28 with the skills image from `scripts/kro/skills.sh` ([evidence/team-complete.md](../evidence/team-complete.md)) |
| `kagent-fence` (optional, **off by default**) | Only with `KAGENT_FENCE=1`, `--only kagent-fence` or `--from kagent-fence`: applies [policies/network/kagent-fence.yaml](../policies/network/kagent-fence.yaml) (four additive ingress NetworkPolicies in `kagent`), then `scripts/kagent-fence/prove.py --phase after` | Any pod without an approved role is dropped at the controller, UI, kagent-tools and Postgres (with a matched positive control), UI port-forward works, kagent pods stay Ready. See [kagent-fence](#kagent-fence-optional-a-change-to-the-kagent-namespace) | Lab-proven 2026-11-28 ([evidence/kagent-fence.md](../evidence/kagent-fence.md)) |
| `f3-stopgap` (optional, **off by default**, lab only) | Only with `F3_STOPGAP=1`, `--only f3-stopgap` or `--from f3-stopgap` (runs after `smoke`): `scripts/f3-stopgap/apply.sh` adds one agentgateway authorization rule to Substrate's egress gateway config (`ate-system/atenet-egress-agentgateway-config`), refusing unless the live object is exactly the recorded Substrate 1.0.1 state; atenet-egress hot-reloads it | Agent sandboxes reach the kagent controller only for `POST /kagent.runtime.v1.*`; A2A, `/api` and `/health` from a sandbox 403 (F3). Prove with `tests/function/run.py` and `tests/connectivity/run.py`. Undo `scripts/f3-stopgap/rollback.sh kind-<CLUSTER>`. Never at work: it edits a vendor-owned object ([PRODUCTION-READINESS](PRODUCTION-READINESS.md#f3-lab-only-stopgap-and-the-upstream-fixes)) | Lab-proven 2026-11-28 ([evidence/f3-stopgap.md](../evidence/f3-stopgap.md)) |
| `lab-hardening2` (optional, **off by default**, lab only) | Only with `LAB_HARDENING2=pg,tools` (either or both), `--only lab-hardening2` or `--from lab-hardening2` (runs after `http-hops`): `scripts/lab-hardening2/pg-auth-apply.sh` turns the last `trust` rule of `kagent-postgresql` (the in-pod socket) into `peer` for `postgres` only (TCP keeps TLS plus client certificates; reload, no restart), and `kagent-tools-apply.sh` binds `kagent/kagent-tools` to the read-only `uk8s-kagent-tools-least` ClusterRole (no Secrets, impersonate, exec or writes) and empties the chart's cluster-admin role. Before-state per cluster under `HARDEN2_BEFORE`. Proof and rollback: [evidence/lab-hardening2.md](../evidence/lab-hardening2.md). |
| `http-hops` (optional, **off by default**, lab only) | Only with `HTTP_HOPS=jwks,a2a` (either or both), `--only http-hops` or `--from http-hops` (runs after `f3-stopgap`): `scripts/http-hops/apply.sh` per hop. `jwks`: the lab JWKS endpoint serves TLS from the lab CA on 8443 and every SecureAgent policy fetches it through `uk8s-platform-gateway/uk8s-platform-jwks` (TLS backend trusting only the lab CA; one ReferenceGrant per agent); the PERMISSIVE port exception is gone. `a2a`: the kagent controller gets an Istio sidecar (inbound 8083 only, no outbound capture), the agent routes target the controller Service (one ReferenceGrant per agent in `kagent`), and `kagent/uk8s-a2a-gateway-only` refuses plaintext on `/agents/uk8s-*`. **Restarts kagent-controller once** | Gateway to controller over Istio mTLS (gateway identity counted by the controller's sidecar), plaintext A2A 403; JWKS fetched over verified HTTPS, wrong CA refused (`scripts/http-hops/jwks-negative.sh`). Prove with `tests/function/run.py`, `scripts/real-tools/prove.sh`, `scripts/kro/prove.sh` and `tests/connectivity/run.py`. Undo `scripts/http-hops/rollback.sh kind-<CLUSTER> <jwks|a2a>`. `install.sh` and `lab.sh` keep the step when it is live (`render.py keep`). At work the a2a hop changes a namespace the platform does not own | Lab-proven 2026-11-28 ([evidence/http-hops.md](../evidence/http-hops.md)) |
| `smoke` | [cluster/smoke.sh](../cluster/smoke.sh) (releases at pins, the hello agent completes over A2A, the gateway token count rises), `scripts/replica/smoke.sh`, all seven SecureAgent examples through `scripts/kro/prove.sh`, and server-side admission fixture checks after their namespaces exist | The whole stack works end to end | Base smoke ported from the lab smoke. Port-forward recovery exercised offline |
| `attack` | Runs `tests/attack/run.sh` with the named context, generated kro settings, per-cluster signing key and private output directory | The break-in cases fail | [tests/attack/run.sh](../tests/attack/run.sh) runs [the suite](ATTACK-TESTS.md); run directly on the lab cluster on 2026-11-27. The first rebuild proof skipped the collector cases |

## kagent-fence (optional): a change to the kagent namespace

**At work, `kagent` is a namespace the platform stack owns, not this project.** The step is off by default and must be
asked for (`KAGENT_FENCE=1 cluster/rebuild.sh --cluster kagent-lab --only kagent-fence`); on a work cluster it needs
the namespace owner's approval first. It only adds ingress NetworkPolicies (`uk8s-kagent-fence-default-deny`,
`uk8s-kagent-fence-controller`, `uk8s-kagent-fence-tools`, `uk8s-kagent-fence-postgresql`); nothing in `kagent` is changed or
restarted, and Substrate's own `substrate-kagent-default` is left alone. Callers admitted, from the live caller map
in [evidence/kagent-fence.md](../evidence/kagent-fence.md): controller 8083 from the platform gateway pods, Substrate
`atenet-egress` (the agents' runtime callbacks) and kagent's UI and controller; kagent-tools 8084 from the controller;
Postgres 5432 from the controller and Substrate's `ate-api-server` (Substrate keeps its data in kagent's Postgres);
the UI from nothing in the cluster (`kubectl port-forward` still works). If a pod or a gateway is renamed, the policy's
selectors must follow, or the gateway loses its backend: re-run `python3 tests/function/run.py` after any rename.
Undo, exactly these four by name: `scripts/kagent-fence/rollback.sh kind-<CLUSTER>`.

## One cluster only, and the proof build

By default the script refuses to start if any other kind cluster exists ("ONE CLUSTER ONLY"), and refuses to touch an
existing cluster of the same name unless you name it (`--cluster NAME` or `CLUSTER=NAME`).

To prove a rebuild without deleting the live cluster, build a second, named proof cluster beside it:

```bash
cluster/proof-settings.sh kagent-proof
# Save the printed template at the path below and fill the site-specific settings.
proof_settings="$HOME/.config/agent-platform-standards/kagent-proof.env"
CLUSTER_SETTINGS="$proof_settings" cluster/rebuild.sh --prove-as kagent-proof
```

A proof build needs at least 12 GiB free, allows at most one other running kind cluster (the live one; stopped kind clusters are reported and never touched), creates only the named
cluster, marks it as a proof cluster, and refuses to build into an existing cluster that it did not create. Every
`kubectl` and `helm` call in [cluster/](../cluster/rebuild.sh), [scripts/replica/](../scripts/replica/README.md) and
[scripts/kro/](../scripts/kro/install.sh) names `--context`/`--kube-context kind-<CLUSTER>` explicitly, with no
fallback to the current context; the only context-free calls are `kubectl config current-context` and
`use-context`, used to put your current context back after `kind create`. Two tests hold this: a static scan of every
script, and the strict stubs, which fail any call without a context or with another cluster's context.

Proof procedure:

1. `cluster/rebuild.sh --prove-as kagent-proof`, from nothing, and keep its full output.
2. Confirm that `observability` finishes between `replica` and `kro`. Check the three backend deployments and the
   collector AuthorizationPolicy in `uk8s-observability` on the named proof context.
3. Review `smoke` and the private `attack` report. Verify that MS-01 and MS-06 ran and record their outcomes,
   along with the date, commit and versions, in "Run record" below.
4. The cluster owner decides:
   - **Promote** the proof cluster as the one cluster: delete the old ones by name
     (`cluster/destroy.sh --cluster <old> --yes`, once per old cluster), then use `--cluster kagent-proof` (or rebuild
     under the usual name later). Point anything that used the old context at `kind-kagent-proof`.
   - **Or delete the proof cluster**: `cluster/destroy.sh --cluster kagent-proof --yes`.

The shell proofs bind forwards to 127.0.0.1. Their configured ports are preferences. An occupied port falls back to
an OS-assigned port, and the script reports the listener with `ss` when available and permitted. The EXIT trap stops
the kubectl processes started by that script.

| Script | Port preference |
| --- | --- |
| Base smoke | `SMOKE_PORTS`, defaults to `18083 18084` |
| Replica smoke | `REPLICA_SMOKE_PORT`, defaults to 18080 for HTTPS and the next port for HTTP |
| kro proof | `PROVE_PORT`, defaults to 18190 for HTTPS and the next port for HTTP |
| kro actor tool proof | `ACTOR_PORT`, defaults to 18290 |
| Observability traffic | `OBS_TRAFFIC_PORT`, defaults to 18290 |

A replica repair invalidates the observability marker because it can replace Grafana provisioning and Istio
values. After a replica-only repair, run `--only observability` on the same named cluster to restore them.

## Destroy and rebuild

```bash
cluster/destroy.sh --cluster kagent-lab --yes      # deletes only kind cluster kagent-lab
cluster/rebuild.sh                                 # then rebuild from nothing
```

`destroy.sh` has no default name, refuses without `--yes`, does nothing if the cluster does not exist, and refuses if
the kubeconfig entry `kind-NAME` does not reach that cluster (kind removes kubeconfig entries by name, so after a
context swap it would remove the wrong one). It never lists, stops or deletes anything else.

## How to verify

- Offline: `bash factory/checks.sh` (includes `tests/test_cluster_rebuild.py`).
- On the cluster: `cluster/rebuild.sh --cluster <name> --only smoke` and `--only attack`.
- Idempotence on the cluster: capture `helm --kube-context kind-<name> list -A -o json` and the generations of the
  gateway objects, run `cluster/rebuild.sh --cluster <name>` again, capture again and diff: they must be identical.

## Clean-cluster audit

| Defect | Rebuild behaviour |
| --- | --- |
| The default kro source file was missing, unresolved settings could reach the installer, and proof children could inherit the live context and issuer key. | Build private target-specific settings from the documented template, reject an explicit mismatch before creating the cluster, and use one issuer key per cluster by default. |
| Lookout and Sentinel need the digest reference in the RGD before the registry is deployed. | Compute the reference offline before kro install. Deploy after LabPlatform and save the address and ref after deployment succeeds. A skills-only repair also reconciles the RGD. |
| Editing registry code could leave the running Python process unchanged. | A code checksum in the pod template triggers rollout independently of the OCI content digest. |
| Admission fixtures referenced the skills namespace and a SecureAgent namespace that did not exist at the admission step. Policy type-checking could also time out without failing. | Apply policies before agents. Fail if type-checking times out. Run fixture checks at smoke once the target namespaces exist. |
| Carried model, gateway and mesh values could point at the previous installation. | Derive the model URL from the proof route, use cluster-local Service DNS for JWKS, pass the configured Istio revision to LabPlatform, and require a Service IP chosen for the target cluster. |
| Cluster and node enumeration errors could be treated as an empty result. CoreDNS could still be starting when its resolver contents already matched. Gateway and route reconciliation could race later steps. The model Gateway would inherit the controller Service type without an explicit override. | Fail closed on cluster or node enumeration errors, wait for CoreDNS, require established Gateway API CRDs, an accepted GatewayClass, resolved route status, and a programmed platform Gateway. Use a ClusterIP for the in-cluster model Gateway. |
| The agent step could proceed after a timeout, and smoke covered only five agents. | Fail the step when the team misses the readiness deadline. Discover all SecureAgent owner requests for the KRO proof wait for each smoke port forward with a deadline, and bound replica HTTP requests. |
| Secret `stringData` is write-only under server-side apply. Caller tracing or a separately exported OpenAI key could expose credentials. | Send the Secret through stdin with its value in `data`. Disable tracing before capturing the key and scrub provider keys from the environment inherited by other tools. |
| The break-in wrapper fell back to the default settings and key and wrote reports into the checkout. Its inconclusive status looked like a failed break-in proof. | Pass the named context and proof inputs explicitly. Store reports in private cluster state and preserve exit 3. |

The next clean proof should record results for the generic model route and chart-generated resource names. Gateway API v1.7.0
remains outside agentgateway 1.7.x's published matrix. The lab's documented actor-originated tool-call gap also
remains open. The local proof signs test tokens with the lab issuer. See [BACKLOG.md](../BACKLOG.md) and
[evidence/team-complete.md](../evidence/team-complete.md).

## Known traps (from the kagent lab)

- **Docker 29 node DNS.** kind nodes get an unreachable embedded resolver, so image pulls and CoreDNS fail. The
  `cluster` step writes `NODE_DNS_SERVERS` into each node of this cluster and restarts CoreDNS.
- **A LAN resolver that answers `::` for unknown names.** In-cluster lookups then return `::` (on the pre-1.0 lab it
  broke Substrate's init). Use resolvers that answer NXDOMAIN; never the LAN resolver.
- **kind changes your current context.** The script puts it back after `kind create`; it never relies on it.
- **Context swaps.** A swapped kubeconfig (context `kind-A` pointing at cluster B) is refused by preflight and destroy.
- **pre-1.0 kagent cannot be upgraded in place.** `kagent-crds` 1.x drops the `kagent.dev/v1alpha2` objects, the
  Substrate CRDs drop `v1alpha1`, and the Valkey state does not migrate to PostgreSQL: rebuild instead.
- **`default-model-config` is rendered by the kagent chart.** Change the model in the settings (rendered into
  `values/kagent.yaml`), not by applying a ModelConfig.
- **A2A on kagent 1.x.** Agents are at `/agents/<namespace>/<name>/` on the controller (port 8083), A2A v1: header
  `A2A-Version: 1.0`, method `SendMessage`, role `ROLE_USER`, a new `messageId` per call and no invented
  `contextId`.
- **The gateway metric.** Count `agentgateway_gen_ai_client_token_usage_count` for the model: the request-duration
  count also counts failed calls.
- **The classic kro RGD** needs the kagent 0.9 `kagent.dev/v1alpha2` API; on kagent 1.x the kro installer skips it.
- **kind-config is read only at creation.** A change to `cluster/kind-config.yaml` needs a rebuild.

## Naming

The base-layer objects use the namespaces and names fixed by the upstream charts and the lab (`kagent`,
`agentgateway-system`, `ai-gateway`, `kagent-default`, `default-model-config`). They are kept as `.yaml.tmpl` files,
outside the bundle's manifest checks, because the `uk8s-` naming rules apply to platform and agent objects, not to
upstream defaults. Everything the replica and kro layers create follows the `uk8s-` convention.

## Pins, and where they differ from the lab

All versions come from [versions.lock.json](../versions.lock.json), read by `cluster/lib/helpers.py pin`. Nothing in
`cluster/` hard-codes a version (a test checks this).

| Component | Lock | Lab (`versions.env`, 26 Nov 2026) | Note |
| --- | --- | --- | --- |
| kagent (and its CLI sha256) | v1.0.1 | 1.0.1 | Same; CLI checksum carried over (`cli_sha256_linux_amd64`) |
| Substrate | v1.0.1 | 1.0.1 | Same |
| agentgateway | v1.7.0 | v1.7.0 | Same |
| Gateway API | **v1.7.0** | **v1.5.0** | Differs: the lock follows upstream's newest stable; the cluster the replica ran on already had v1.7.0 CRDs. agentgateway 1.7.x lists Gateway API 1.4 to 1.6, recorded in BACKLOG.md |
| kindest/node | v1.37.0 by digest | same image and digest | Same; from kind v0.33.0's release notes |
| Istio (replica) | 1.31.4 | not in the base lab | From the replica |
| kro | v0.10.0 | not in the base lab | `scripts/kro/install.sh` still hard-codes it; `rebuild.sh` refuses a mismatch with the lock |

Sources: https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0 (node image and digest),
https://github.com/kagent-dev/kagent/releases/tag/v1.0.1 (CLI and charts),
https://github.com/agent-substrate/substrate/releases/tag/v1.0.1,
https://github.com/agentgateway/agentgateway/releases/tag/v1.7.0,
https://github.com/kubernetes-sigs/gateway-api/releases/tag/v1.7.0, and the kind config from upstream kagent
`scripts/kind/kind-config.yaml`.

## Run record

**28 Nov 2026, 01:27 to 01:39 UTC, commit 7861bcd, host 15 GiB free, proof build beside the live cluster.** First build from nothing took about five minutes (cached images); in chronological order: the base and replica smoke passed and the KRO proof failed at its first gateway call (stale local port-forwards held its fixed ports); after those forwards were stopped by hand, the smoke step re-run passed (187 PASS, 0 FAIL); the break-in suite gave PASS 18, FAIL 0, INCONCLUSIVE 2 (BP-01, BP-05, observed as timeouts only, no decision names NetworkPolicy), SKIPPED 10, an incomplete run; a second full run reported every setup step "already applied" and changed nothing, and its KRO proof failed again on a port held by the previous run's own forward. Open at the time of this run (01:39 UTC): the proof script used fixed local ports and left its own port-forward behind (a re-run failed until it was stopped), and the rebuild had no observability step (MS-01 and MS-06 skipped without the collector). Since then (dated): the observability step was added between replica and kro at 01:44 UTC (commit 2d508fa) and the port defects were fixed the same morning, both with offline coverage only; no rebuild has run with them yet. The break-in result of this run was incomplete (12 of 30 without a verdict), so it does not show that no attack would succeed. Full record: [evidence/cluster-rebuild-proof.md](../evidence/cluster-rebuild-proof.md).

**28 Nov 2026, 10:00 to 10:55 UTC, base 74035c6, fixes up to 3f7b9d0, REAL_TOOLS=1.** Cold image caches on lab VM 203 (15 GiB free): six runs, each resumed from the failing step, reached smoke. They exposed seven defects, all fixed with offline tests (evidence/cluster-rebuild-proof.md). The work then moved to the factory host at David's request. **Warm caches there, so not a cold-cache run.** First build from nothing at 23048ec, beside the live cluster with 15 GiB free: 638 s, every step passed, smoke 305 PASS 0 FAIL (admission fixtures 57 of 57), break-in PASS 20, FAIL 0, INCONCLUSIVE 3, SKIPPED 8, exit 3 (MS-01 and MS-06 PASS). Second full run at 3f7b9d0: every setup step "already applied", smoke and break-in unchanged. The `helm list -A` diff and the generation diff of 167 objects were identical. The proof cluster was destroyed afterwards. Still open: a full unattended cold-cache run with the fixed bundle.

Record each further run here: date (UTC), commit, command, host free memory, the output of every step, the smoke and attack results, and the idempotence diff.

The first real proof build (01:27 to 01:39 UTC) reported two defects. The observability stack was not a rebuild step
at that time, so MS-01 and MS-06 skipped; `cluster/rebuild.sh` has had the `observability` step since 01:44 UTC
(commit 2d508fa). A stale kubectl forward also blocked the kro proof's local gateway ports. Both fixes were exercised
offline only. A successful clean-cluster run remains pending (this build may not create a second kind cluster, so it
was not re-run here).

For the next run, record the UTC date, commit, command, host free memory, step output, smoke and attack results,
and idempotence diff.
