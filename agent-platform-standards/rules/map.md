# Agent map rules

The map rules, checked by `tools/agent-map/agent_map.py` and the `agent-map` check in `tools/check_bundle.py`. None is
shown on the work cluster. The generator is described in [`tools/agent-map/README.md`](../tools/agent-map/README.md).

## MAP-001: Agent references resolve

- **MUST:** Every `template.ref`, `modelConfig`, `tools[].mcp.server` and `tools[].subAgent.templateRef` of an Agent or AgentTemplate MUST name an object committed in the GitOps path, in the reference's `namespace` when set and otherwise the referring object's, and every Agent MUST have a model route.
- **Why:** kagent needs the referenced objects to exist. "no model route" is the bundle's requirement, so that the map can show the route.
- **Check:** `tools/agent-map/agent_map.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** S3: kagent v1.0.1, https://github.com/kagent-dev/kagent/tree/v1.0.1, tag commit `558e3d761d8e`, checked 2026-11-27 (`docs/architecture/configuration-and-compilation.md` line 460: "The referenced ModelConfig and Harness must already exist."; `docs/architecture/cross-namespace-references.md`: "Inline templates use the Agent namespace"). S1: the `kagent-crds` v1.0.1 schemas in `schemas/kagent-v1.0.1.json`, same tag commit, checked 2026-11-27.
- **Specialist:** kagent, Substrate and agentgateway

## MAP-002: Skills are committed in the GitOps path

- **MUST:** Every skill reference MUST have a relative `source.path` without `..` under which `SKILL.md` is committed in the GitOps path, with a front-matter `name` equal to the reference name, and a template MUST NOT use `plugins`.
- **Why:** kagent refuses a skill source without `SKILL.md` and installs the skill under the reference name. Committing the skill in the GitOps path is the bundle convention that lets an offline build prove it exists; no upstream source asks for it.
- **Check:** `tools/agent-map/agent_map.py`
- **Status:** work-unverified
- **Source:** S2: kagent v1.0.1 skill loading, https://github.com/kagent-dev/kagent/blob/v1.0.1/go/core/pkg/agentplugins/materialize.go, tag commit `558e3d761d8e`, checked 2026-11-27 (lines 131, 135, 158 and 341-344: `SKILL.md is required`). S4: Agent Skills specification, https://agentskills.io/specification, `agentskills/agentskills` commit `83021e2be457`, checked 2026-11-27. S1: the pinned schema `schemas/kagent-v1.0.1.json`, tag commit `558e3d761d8e`, checked 2026-11-27.
- **Specialist:** kagent, Substrate and agentgateway; GitOps and naming

## MAP-003: Granted tools are declared by their server

- **MUST:** Every RemoteMCPServer MUST carry the annotation `agent-map/tools`, a comma-separated list of unique tool names, and every tool granted from a server MUST be in its list.
- **Why:** No upstream field declares tool names in Git, so the annotation is the bundle convention. M4 compares it with the live `status.discoveredTools`.
- **Check:** `tools/agent-map/agent_map.py`
- **Status:** work-unverified
- **Source:** S1: kagent v1.0.1, https://github.com/kagent-dev/kagent/tree/v1.0.1, tag commit `558e3d761d8e`, checked 2026-11-27 (`status.discoveredTools` is live only). S5: Kubernetes "Annotations", https://kubernetes.io/docs/concepts/overview/working-with-objects/annotations/, v1.37 documentation, `kubernetes/website` commit `b3f516481a`, checked 2026-11-27 (paraphrase: annotations attach arbitrary non-identifying metadata). S6: MCP specification 2026-07-28 "Tool Names", https://modelcontextprotocol.io/specification/2026-07-28/server/tools, `modelcontextprotocol/modelcontextprotocol` commit `2bbace557bbf`, checked 2026-11-27.
- **Specialist:** kagent, Substrate and agentgateway

## MAP-004: The committed map matches the committed manifests

- **MUST:** The committed `docs/agent-map/agent-map.json` and `docs/agent-map/index.html` MUST equal, byte for byte, the generator's output for `examples/gitops/`.
- **Why:** The map shows only what is committed, never what someone remembers.
- **Check:** the `agent-map` check in `tools/check_bundle.py`
- **Status:** work-unverified
- **Source:** S7: OpenGitOps Principles v1.0.0, https://opengitops.dev/, `open-gitops/documents` `PRINCIPLES.md`, commit `747050b51302`, tag `v1.0.0`, checked 2026-11-27 ("A system managed by GitOps must have its desired state expressed declaratively.").
- **Specialist:** GitOps and naming

## MAP-005: The map page is static, escaped, and uses the deck palette in light and dark

- **MUST:** The map page MUST be static, with no script, image or external resource, a strict CSP meta and every manifest and SKILL.md value HTML-escaped. It MUST use only the deck palette tokens, in light and in dark, with at least 4.5:1 contrast for text and 3:1 for accent marks, and the committed screenshots MUST belong to the committed page.
- **Why:** Manifest text is untrusted input to a page people open, and the map has to be readable in both schemes. The S9 light scheme is not used because it is purple and cream, not the decks' red, white and black.
- **Check:** `tests/test_agent_map_page.py` and the `agent-map` check in `tools/check_bundle.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** S10: WCAG 2.2 SC 1.4.3 and 1.4.11, https://www.w3.org/TR/WCAG22/, `w3c/wcag` commit `2766fae25fc8`, checked 2026-11-27. S11: Media Queries Level 5, https://www.w3.org/TR/mediaqueries-5/#prefers-color-scheme, `w3c/csswg-drafts` commit `b59a950b901c`, Working Draft, checked 2026-11-27. S12: CSP Level 3, https://www.w3.org/TR/CSP3/, `w3c/webappsec-csp` commit `e3461f7cc529`, Editor's Draft, checked 2026-11-27. S8: the red decks' tokens, https://example.org/source-bundles, commit `7a0401b6d676` (`kagent-a2a-eval-pipeline/presentation/launch-deck.html`, `helper-crew-deck.html`), checked 2026-11-27. S9: the MkDocs night scheme, same repository and commit (`agent-platform-mkdocs/custom_theme/assets/fieldnotes.css`), checked 2026-11-27.
- **Specialist:** Documentation and visual design; Kubernetes security and encryption

## MAP-006: The live map is read-only and marks every difference

- **MUST:** The live map collector MUST read the cluster only with `kubectl get` on a context named on its command line, and MUST mark every agent and tool server that is missing, extra or drifted (model route, tool grants, JWT audiences, discovered tools) against the declared map.
- **Why:** The declared map shows what Git asks for and only the cluster shows what runs. A collector that only gets and lists can run under a read-only role, and naming the context stops it reading whichever cluster happens to be current. Live mode ran read-only against the lab cluster `kind-kagent-lab` on 2026-11-27 (evidence/observability.md: 5 match, 4 missing, 3 extra, 4 drifted, each difference real after a placeholder fix); never against the work cluster.
- **Check:** `tools/agent-map/live_map.py`, tested by `tests/test_live_map.py` and `tests/test_observability.py` (a declared `<PLACEHOLDER>` matches one concrete live value)
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** L1: kubectl get reference, https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/, v1.37 documentation, checked 2026-11-27; kubectl v1.37.3 `staging/src/k8s.io/kubectl/pkg/cmd/util/helpers.go` lines 198-204 ("the server doesn't have a resource type"), https://github.com/kubernetes/kubernetes/blob/v1.37.3/staging/src/k8s.io/kubectl/pkg/cmd/util/helpers.go, tag commit `f81a9c5f9591`, checked 2026-11-27. L2: Kubernetes "Role Based Access Control Good Practices", https://kubernetes.io/docs/concepts/security/rbac-good-practices/, v1.37 documentation, checked 2026-11-27 ("Least privilege"). L3: OpenGitOps Principles v1.0.0, https://opengitops.dev/, tag `v1.0.0`, commit `747050b51302`, checked 2026-11-27 ("Continuously Reconciled"). S1: kagent v1.0.1, https://github.com/kagent-dev/kagent/tree/v1.0.1, tag commit `558e3d761d8e`, checked 2026-11-27 (`status.discoveredTools`, `actorJwt.audiences` on ModelConfig and RemoteMCPServer, no SandboxAgent kind).
- **Specialist:** kagent, Substrate and agentgateway; Kubernetes security and encryption

## MAP-007: The gateway dashboard uses upstream metric names and a datasource variable

- **MUST:** The Grafana dashboard MUST query only metric names and labels that agentgateway v1.7.0 publishes and a real gateway exposes, MUST select its Prometheus datasource through a variable, and MUST show requests, 401 and 403 denials and latency per route (one route per agent and per agent tool server).
- **Why:** A renamed or invented metric or label gives an empty panel that looks like no traffic: the first version grouped by an `agent` label no lab gateway had, and its per-agent panels were empty. A datasource variable keeps environment identifiers out of the file. Lab-proven on `kind-kagent-lab` on 2026-11-27 with real 401 and 403 counts per route, latency and traces (evidence/observability.md); never on the work cluster.
- **Check:** `tests/test_dashboard.py` (labels checked against the names scraped from the lab gateways, `tests/fixtures/observability/`); Reviewer: kagent, Substrate and agentgateway
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** D1: agentgateway v1.7.0 `schema/metrics.md` and `crates/agentgateway/src/telemetry/metrics.rs`, https://github.com/agentgateway/agentgateway/blob/v1.7.0/schema/metrics.md, tag commit `26f5aebe99a3`, checked 2026-11-27. D2: Grafana v13.3.2 `apps/dashboard/pkg/migration/schemaversion/migrations.go` (`LATEST_VERSION = 42`), https://github.com/grafana/grafana/blob/v13.3.2/apps/dashboard/pkg/migration/schemaversion/migrations.go, tag commit `b8e90ef2a99c`, checked 2026-11-27. D3: Grafana "Add variables" (data source variable), https://grafana.com/docs/grafana/latest/dashboards/variables/add-template-variables/, checked 2026-11-27. D4: Prometheus `histogram_quantile`, https://prometheus.io/docs/prometheus/latest/querying/functions/#histogram_quantile, v3.16.0 documentation, checked 2026-11-27. D5: the frontend metrics attributes of an AgentgatewayPolicy, https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/pkg/agentgateway/plugins/testdata/frontendpolicy/metrics.yaml, same tag commit, checked 2026-11-27.
- **Specialist:** kagent, Substrate and agentgateway; Documentation and visual design

## MAP-008: The connection graph is self-contained, fails on a dangling reference and never relies on colour alone

- **MUST:** The connection graph MUST be one self-contained page with no external resource and only its own hashed inline script, MUST refuse to render when a reference in the GitOps files dangles (MAP-001 to MAP-003, or a policy that targets a missing HTTPRoute), MUST label declared, live and sample data as such, and MUST show every edge kind, drift state and traffic mark by shape, pattern or text as well as colour, with every node and edge reachable by keyboard.
- **Why:** The graph is opened from a docs site and in CI, so it cannot fetch anything. A picture of connections that do not exist is worse than none. Readers who cannot tell red from black still need to see a denied grant.
- **Check:** `tools/agent-map/graph.py`, tested by `tests/test_agent_map_graph.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** G1: CSP Level 3 hash sources, https://www.w3.org/TR/CSP3/#grammardef-hash-source, `w3c/webappsec-csp` commit `e3461f7cc529`, Editor's Draft, checked 2026-11-27. G2: WCAG 2.2 SC 1.4.1 Use of Color, 2.1.1 Keyboard and 2.3.3 Animation from Interactions, https://www.w3.org/TR/WCAG22/, `w3c/wcag` commit `2766fae25fc8`, checked 2026-11-27. G3: Media Queries Level 5 `prefers-reduced-motion`, https://www.w3.org/TR/mediaqueries-5/#prefers-reduced-motion, `w3c/csswg-drafts` commit `b59a950b901c`, checked 2026-11-27. G4: kro v0.10.0 instance labels (`kro.run/instance-kind`, `instance-namespace`, `instance-name`), https://github.com/kubernetes-sigs/kro/blob/v0.10.0/pkg/metadata/labels.go, tag commit `3bc58f0e76d9`, checked 2026-11-27. G5: agentgateway v1.7.0 `AgentgatewayPolicy` `traffic.jwtAuthentication`, https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go, tag commit `26f5aebe99a3`, checked 2026-11-27.
- **Specialist:** Documentation and visual design; kagent, Substrate and agentgateway; Istio and mesh
