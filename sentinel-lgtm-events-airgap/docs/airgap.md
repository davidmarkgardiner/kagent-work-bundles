# Air-gap import

**If your baseline exists, the Grafana route adds zero new application images.** The dedicated gateway pod uses your already approved agentgateway data-plane image. The optional MCP Events Job adds **one final custom image**. Its Node image is a connected build input and is only imported separately if your offline build process needs it. The disposable fault fixture is optional.

## Exact inputs and ownership

Download [the image inventory TSV](files/deploy/images.tsv). It identifies lab references and pins where known. An observed lab tag is an identification aid. Approve and resolve your workplace digests in the connected zone.

| Component | What to check |
| --- | --- |
| Gateway | Gateway API, installed agentgateway chart/controller and matching data plane. For a new install collect both agentgateway Helm chart packages, dependencies, CRDs and image overrides at the approved release. The official lab data plane and controller digest pair is in the TSV. |
| kagent | Reuse the allowed A2A 1.0 endpoint and existing agent with read-only evidence MCP. If installing, render the exact kagent chart and inventory controller, harness/worker, init hooks, tools and storage images. The lab preview release is a reference only. |
| Substrate | Required if the approved kagent runtime uses it. Mirror the release-matched ATE charts, worker variants, node agent, object store plugin, router/egress, IdP/credential-provider, PostgreSQL/object store, setup jobs, gVisor assets, chart values and tool binaries. Use the [existing Substrate air-gap guide](https://github.com/davidmarkgardiner/kagent-work-bundles/tree/main/ate-system-aks-airgap) for the exact approved release. Capture runtime-selected actors that do not appear in Helm renders. |
| LGTM | Existing Grafana, a Prometheus-compatible source, and `kube_deployment_status_replicas_available` from kube-state-metrics. Loki, Tempo, Mimir and Alloy are conditional on your existing topology and evidence needs. The direct alert only uses Grafana, the Prometheus query and its notification engine. |
| Evidence | The lab agent used kagent Kubernetes tools. Import a Grafana MCP image only if adding that separate evidence capability. Approve an explicit read-tool allowlist and tenant credentials. Confirm the internal tool endpoint, network policy, CA and namespace permissions. |
| Inference | A reachable approved internal model route with tool-call support and usable quota. For self-hosted inference inventory the model weights, tokenizer, registry images and GPU/runtime dependencies. A public inference service requires approved connectivity and is unavailable in a fully disconnected zone. |
| Istio/TLS | Existing private ingress, certificate with the right SAN, CA trust, cluster DNS and a working backend route. If adding Istio, inventory the exact setup's proxy, CNI, init and revision-specific images. |
| Documentation and tools | Source folder, generated MkDocs site if desired, and approved `kubectl`, `helm`, `curl`, `jq`, Python, and private registry transfer tooling. Use an internal package mirror or a wheelhouse for MkDocs. |

Capture the current workloads into a private file with [the read-only inventory helper](files/deploy/inventory.sh) and explicit contexts.

```bash
KUBE_CONTEXT='<approved-context>' bash docs/files/deploy/inventory.sh \
  '<gateway-namespace>' '<agent-namespace>' '<observability-namespace>' > workload-images.tsv
```

For missing components, run `helm dependency build` in the connected zone against the approved pinned chart and lock, then `helm template ... --include-crds` with the **actual** values. Review workload, init, sidecar and image-volume references, hooks, generated worker images and any image substitutions at admission. Compare runtime image IDs and actual pull sources during verification. Check architecture with `kubectl get nodes -L kubernetes.io/arch` on the authorized context.

## Transfer and verify

1. On the connected host, resolve each approved tag into its immutable digest. Record the index digest and the architecture-specific manifest if applicable. Scan and capture the required signatures/SBOMs using your normal import process. Transfer only the approved OCI images, chart archives, runtime assets and documentation.
2. Preserve digest and media type across hops where the registries allow it. An all-platform copy and a single-platform copy have different intended pins. Inspect source and destination before use.
3. Mirror into your approved private registry, record the destination digest, and point rendered values and workload images at it. Confirm that the node identity can pull and that private registry name resolution and trust work. Check any runtime-specific registry credential provider separately.

Example connected-to-approved-registry import for an already approved digest:

```bash
skopeo copy --all --preserve-digests \
  'docker://<source-image>@sha256:<approved-index-digest>' \
  'docker://<internal-registry>/<approved-path>:<approved-tag>'
skopeo inspect --raw 'docker://<internal-registry>/<approved-path>:<approved-tag>' | sha256sum
```

If networks have no common registry connectivity, use your approved OCI archive or staging registry transfer and re-verify the **destination**. Take the same approach for Helm charts and gVisor binaries. A registry tag matching on both sides proves neither identity nor availability for the target architecture.

## Optional bridge image

Build outside the gap using the [Dockerfile](files/bridge/Dockerfile), pinned [package manifest](files/bridge/package.json) and [lockfile](files/bridge/package-lock.json). The image copies the publisher and subscriber and runs one non-root Job. No external npm pull takes place when the Pod starts.

```bash
docker buildx build --platform linux/amd64 \
  --build-arg NODE_BASE='docker.io/library/node@sha256:16d364eebf6b62da439dc993d9b80940c78b0ca38438452f011ab9a25c752644' \
  -t '<connected-staging-registry>/sentinel-events-publisher:<approved-tag>' \
  --push docs/files/bridge
```

Verify the resulting image digest, then transfer it and put its **internal** digest reference in `EVENT_IMAGE`. For ARM nodes choose an ARM manifest and rebuild. Prefer the prebuilt image. If policy requires building inside the gap, bring the locked npm tarballs via an approved internal package mirror or offline npm cache and pre-stage the base image in the offline builder.

For MkDocs, prepare a wheelhouse for the intended Python/OS platform with `python -m pip download -r requirements.txt -d wheelhouse`. Install using `python -m pip install --no-index --find-links wheelhouse -r requirements.txt` inside the gap. Alternatively transfer the strict-built static site.
