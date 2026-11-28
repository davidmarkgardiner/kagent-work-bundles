# Agent Platform Standards bundle

This is one repository of rules, skills, templates and checks for agents built on kagent and Agent Substrate with an
Istio mesh, plus an offline map of those agents (JSON and a static page).

## Where things live

| Path | What is there |
| --- | --- |
| [AGENTS.md](AGENTS.md) | The first file an agent reads |
| [BUNDLE.md](BUNDLE.md) | This file: the bundle entry, load order and working rules |
| [rules/README.md](rules/README.md) | Rule format, ID scheme, status labels and the rule index |
| [skills/](skills/) | One directory per skill, each with a `SKILL.md` |
| [rules/istio.md](rules/istio.md) | Istio mesh: the MSH rules and the [`istio-mesh` skill](skills/istio-mesh/SKILL.md) |
| [rules/security.md](rules/security.md) | Security: the SEC rules and the [`securing-an-agent` skill](skills/securing-an-agent/SKILL.md) |
| [rules/encryption.md](rules/encryption.md) | Encryption: the ENC rules and the [`encryption-review` skill](skills/encryption-review/SKILL.md) |
| [rules/manifests.md](rules/manifests.md) | Manifests: the MAN rules |
| [schemas/](schemas/README.md) | Pinned CRD schemas for kagent and Agent Substrate, with their provenance |
| [naming/README.md](naming/README.md) | Naming: [the convention](naming/CONVENTION.md), approved by David on 27 Nov 2026, and the [`naming` skill](skills/naming/SKILL.md) |
| [templates/README.md](templates/README.md) | The [secure-by-default agent template](templates/agent/README.md) |
| [skills/production-readiness/SKILL.md](skills/production-readiness/SKILL.md) | Offline production-readiness comparison and scan |
| [tools/drift/](tools/drift/README.md) | TEST drift comparison, [alignment audit](skills/audit-alignment/SKILL.md) and [gap analysis](skills/gap-analysis/SKILL.md) |
| [skills/production-readiness/SKILL.md](skills/production-readiness/SKILL.md) | Offline production-readiness comparison, close, review and promotion planning |
| [tools/README.md](tools/README.md) | The bundle, naming, schema and agent-set manifest checks |
| [rules/map.md](rules/map.md) | Agent map: the MAP rules, checked by the generator and the `agent-map` check |
| [tools/agent-map/](tools/agent-map/README.md) | The agent map generator, page renderer and screenshot tool |
| [tools/agent-map/live_map.py](tools/agent-map/README.md#live-map) | The live map collector and page (MAP-006); run read-only against the lab cluster on 2026-11-27 |
| [docs/agent-map/live/](docs/agent-map/live/README.md) | The live map of the example from stubbed kubectl output, with deliberate differences |
| [tools/agent-map/graph.py](tools/agent-map/README.md#connection-graph) | The interactive connection graph, declared and live (MAP-008) |
| [docs/agent-map/graph/](docs/agent-map/graph/README.md) | The connection graph of the example, with deliberate live differences |
| [dashboards/](dashboards/README.md) | The Grafana OSS dashboards for agents and the gateway (MAP-007) and for the mesh and agents |
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) | The lab observability backend: [scripts/observability/](scripts/observability/up.sh) (`up.sh`, `down.sh`, `traffic.sh`) adds Prometheus, an OTel collector and Tempo; [evidence/observability.md](evidence/observability.md) holds the real data |
| [docs/PROVENANCE.md](docs/PROVENANCE.md) | What was reused from the earlier work bundles, and what changed |
| [rules/kro.md](rules/kro.md) | Secure agents through kro: the KRO rules and the [`secure-agent-via-kro` skill](skills/secure-agent-via-kro/SKILL.md) |
| [rgd/](rgd/uk8s-secure-agent.yaml) | The SecureAgent (kagent 1.x) and [ClassicSecureAgent](rgd/uk8s-secure-agent-09.yaml) (kagent 0.9) RGDs |
| [tools/kro/](tools/kro/README.md) | The offline renderer of owner requests and its CEL subset |
| [rules/review.md](rules/review.md) | Reviewing agent changes: the REV rules and the [`review-agent-pr` skill](skills/review-agent-pr/SKILL.md) |
| [docs/REVIEW-GATE.md](docs/REVIEW-GATE.md) | The [review gate](scripts/review-agent-change.sh) for agent changes, its CI jobs, hooks and worked example |
| [examples/grant-matrix.json](examples/grant-matrix.json) | The approved tool grant matrix the review gate compares agents with |
| [docs/KRO.md](docs/KRO.md) | The design, the kro version, the platform prerequisites and how to prove it on a cluster |
| [docs/REAL-TOOLS.md](docs/REAL-TOOLS.md) | The real tool servers for the agents: the read-only Kubernetes MCP server behind the gateway ([scripts/real-tools/](scripts/real-tools/install.sh) `install.sh`, `prove.sh`; [evidence/real-tools.md](evidence/real-tools.md)) and the GitLab server that waits for David's settings |
| [docs/PROVENANCE.md](docs/PROVENANCE.md) | What the kro work reused from the work bundles, and what changed |
| [scripts/kro/](scripts/kro/install.sh) | UNTESTED install and [prove](scripts/kro/prove.sh) scripts for a lab cluster |
| [examples/gitops/](examples/gitops/README.md) | A sample GitOps path for the map, not a workload repository |
| [docs/agent-map/](docs/agent-map/README.md) | The committed map of the example (JSON, page, screenshots), kept current by the `agent-map` check |
| [mkdocs.yml](mkdocs.yml) | Docs site settings (MkDocs Material, strict); the nav is generated |
| [docs-site/](docs-site/index.md) | The hand-written pages of the docs site and its [palette](docs-site/stylesheets/palette.css) |
| [tools/site/](tools/site/README.md) | The docs site build: generated pages, the embedded map and a strict MkDocs build |
| [tools/site/screenshot_site.py](tools/site/screenshot_site.py) | Light and dark screenshots of the built docs site |
| [docs/screenshots/](docs/screenshots/README.md) | The committed screenshots of the docs site |
| `.github/workflows/docs.yml` | GitHub CI: rebuilds the map and the site on merge, build only |
| `.gitlab-ci.yml` | GitLab CI: the same commands, build only |
| [requirements-docs.txt](requirements-docs.txt) | The hash-locked packages the docs site build installs |
| [docs/](docs/) | Longer documents |
| [docs/EXPORT.md](docs/EXPORT.md) | How to package and verify the public handoff |
| [docs/FACTORY.md](docs/FACTORY.md) | How to run the checks and what each one does |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Design choices with reasons and sources |
| [docs/CONNECTIVITY.md](docs/CONNECTIVITY.md) | Live connectivity matrix (P1 to P6) and function proof: how to re-run and read it |
| [docs/RESEARCH.md](docs/RESEARCH.md) | The upstream research sweep: sources, the rule gap table and the review findings |
| [docs/PROVENANCE.md](docs/PROVENANCE.md) | What was reused from the lab bundles and what changed |
| [scripts/replica/README.md](scripts/replica/README.md) | The replica added to an existing kind cluster: `up.sh`, `smoke.sh`, `down.sh` |
| [evidence/replica-smoke.md](evidence/replica-smoke.md) | The replica smoke on the real cluster: commands, outputs, dates |
| [evidence/mesh-tls.md](evidence/mesh-tls.md) | Mesh-check verified live istiod sync for 16 of 18 pods. The 2 agentgateway pods were UNVERIFIED. mTLS traffic was proven on 3 sampled hops. |
| [scripts/replica/mesh-check.sh](scripts/replica/mesh-check.sh) | Fails when any pod in a uk8s-* namespace has no mesh data plane (MSH-011) |
| [docs/PROVENANCE.md](docs/PROVENANCE.md) | What was reused from earlier delivered work, and what changed |
| [policies/admission/](policies/admission/uk8s-admission.yaml) | ValidatingAdmissionPolicies for the uk8s-* namespaces: the exact Substrate worker exception, no privileged pods or hostPath elsewhere, no weakening Istio policy; [scripts/admission/](scripts/admission/up.sh) applies, checks and removes them |
| [evidence/team-complete.md](evidence/team-complete.md) | The seven-agent team on the real cluster: skills from an OCI image ([scripts/kro/skills.sh](scripts/kro/skills.sh)), Overseer and Guard, and why the agent's own tool call does not work there yet ([scripts/kro/actor-tool-call.sh](scripts/kro/actor-tool-call.sh)) |
| [evidence/hardening2.md](evidence/hardening2.md) | The fixes for the first break-in run (MS-06, DS-02) and the admission policies (PS-01), on the real cluster |
| [versions.lock.json](versions.lock.json) | Pinned component versions |
| [docs/STACK.md](docs/STACK.md) | The four-layer stack, catalog, SecureAgent path and proof-cluster procedure |
| [docs/CLUSTER.md](docs/CLUSTER.md) | The one cluster: [rebuild.sh](cluster/rebuild.sh) rebuilds it from nothing and proves it, [destroy.sh](cluster/destroy.sh) deletes one named cluster |

## Load order

1. [AGENTS.md](AGENTS.md).
2. This file, `BUNDLE.md`.
3. [rules/README.md](rules/README.md).
4. The rule files it lists.
5. The skill under [skills/](skills/) whose trigger matches the job.

## Running the checks

From the repository root:

```bash
bash scripts/verify.sh
```

It runs the unit tests and then the bundle checker. In the exported folder, use `./verify-bundle.sh`. See [docs/FACTORY.md](docs/FACTORY.md).

## Placeholders

Write every environment value as a `<UPPER_SNAKE_CASE>` placeholder, for example `<CLUSTER_NAME>` or `<ACR_NAME>`.

## Working rules for an agent editing the bundle

1. Cite a source with URL, version or commit, and check date for every rule.
2. Run `bash scripts/verify.sh` before committing.
3. Never add environment values; use `<UPPER_SNAKE_CASE>` placeholders.
4. List every new rule in [rules/README.md](rules/README.md) and give it a status label and a specialist.
5. Record a design choice in [docs/DECISIONS.md](docs/DECISIONS.md).
6. Never claim that something works on the work cluster when it has not been shown there.

## Format source

The entry file follows AGENTS.md, https://agents.md/ (repository `agentsmd/agents.md` commit `d001185d792e`, checked
2026-11-26): "a simple, open format for guiding coding agents", "a README for agents". It defines no required fields.

Version-specific readiness references and applicability inventories are in [kagent 0.9](profiles/kagent-0.9/README.md)
and [kagent 1.0](profiles/kagent-1.0/README.md); both are static, work-unverified TEST-mode examples.
