# Roadmap

What the platform must deliver, and how far each outcome has got. Every pull or merge request is checked against this
page ([REV-008](rules/review.md#rev-008-every-change-is-checked-against-the-roadmap)): the reviewing agent reports which
items the change touches, which stages it moves, and refuses a stage marked `done` without evidence in the repository.
The detailed work behind each item is in the [backlog](BACKLOG.md).

## Stages

| Stage | Done means |
| --- | --- |
| Engineering | Built and tested offline: code, rules and unit tests in this repository, `scripts/verify.sh` passes |
| Development | Proven on a lab or disposable cluster, with dated evidence committed under `evidence/` or `docs/` |
| Production | Running on the production target with evidence, after David's approval (no production change without him) |

Each stage is one of `done`, `doing`, `next` or `n/a`. A stage may be `done` only when the Evidence column links at
least one file that exists in this repository. When a change moves a stage, it edits this table in the same change.

## Outcomes

| ID | Outcome | Engineering | Development | Production | Watches | Evidence | Backlog |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R-01 | Docs and agent catalog generated from the code on every merge: a page per agent with tools (read or write), model, scale and security | done | doing | next | `tools/site/**`, `docs-site/**`, `catalog/tool-access.json`, `mkdocs.yml` | [site README](tools/site/README.md), [real-time docs](docs/REALTIME.md), [lab refresh](evidence/observability.md#live-map-against-the-real-cluster) | P3-03 |
| R-02 | Agent map, connection graph and live drift kept current by a check | done | done | next | `tools/agent-map/**`, `tools/drift/**`, `docs/agent-map/**` | [map README](tools/agent-map/README.md), [live map](evidence/observability.md) | P3-02 |
| R-03 | Review gate on every agent change, including this roadmap check | doing | next | next | `tools/review/**`, `scripts/review-agent-change.sh`, `skills/review-agent-pr/**`, `.gitlab-ci.yml`, `.github/workflows/**` | [review gate](docs/REVIEW-GATE.md), [REV-008 assurance](docs/ASSURANCE.md#rule-assurance-matrix) |  |
| R-04 | Istio STRICT mTLS on every agent, gateway and tool hop | doing | doing | next | `rgd/**`, `policies/**`, `cluster/**` | [mesh and TLS](evidence/mesh-tls.md), [transport gaps](docs/ASSURANCE.md#what-this-does-not-prove), [controller fence](evidence/kagent-fence.md), [plain-HTTP hops](evidence/http-hops.md), [chart hardening live](evidence/stack-proof.md#chart-path-hardening-live-proof-29-nov-2026-early-morning), [chart-path suites rerun](evidence/stack-proof.md#chart-path-suites-rerun-hardening-and-gitlab-live-29-nov-2026-morning) | P1-01, P1-02, P1-20, STACK-15, STACK-16 |
| R-05 | agentgateway JWT on every agent and tool route, with per-agent tool authorisation | done | doing | next | `rgd/**`, `charts/**`, `examples/grant-matrix.json` | [connectivity matrix](evidence/connectivity-matrix.md), [chart-path suites](evidence/stack-proof.md#chart-path-suites-catalog-tool-permissions-and-the-gitlab-entry-28-nov-2026-evening), [chart-path suites rerun](evidence/stack-proof.md#chart-path-suites-rerun-hardening-and-gitlab-live-29-nov-2026-morning) | P1-01, P1-18, P1-19, STACK-16 |
| R-06 | Tool grants, callers and owners admitted only from the reviewed grant matrix | done | doing | next | `policies/**`, `examples/grant-matrix.json`, `scripts/admission/**` | [scan fixes](evidence/scan-fixes.md), [admission fix](evidence/review-fix-admission.md) | P1-05, P1-07 |
| R-07 | Authenticated model route with a budget per agent | doing | next | next | `catalog/models.json`, `charts/**` | | P1-20 |
| R-08 | Secure agents created from the reviewed catalog through KRO, with a self-test | done | done | next | `rgd/**`, `catalog/**`, `tools/kro/**`, `tools/catalog/**` | [KRO design](docs/KRO.md), [KRO proof](evidence/kro-prove.md), [one path](evidence/stack-proof.md#one-path-skills-on-the-chart-path-every-example-agent-from-the-catalog-28-nov-2026-late-afternoon) | STACK-02, STACK-08 |
| R-09 | Traces, metrics and dashboards per agent | doing | doing | next | `scripts/observability/**`, `dashboards/**` | [observability](evidence/observability.md), [VM 202 telemetry gaps](evidence/stack-proof.md#results-by-step) | P2-04, P2-05 |
| R-10 | The base stack comes up via the rebuild script on an empty kind cluster | done | done | next | `cluster/**`, `scripts/disposable-cluster.sh` | [rebuild proof](evidence/cluster-rebuild-proof.md), [stack](docs/STACK.md), [VM 202 rebuild](evidence/stack-proof.md#results-by-step), [one path](evidence/stack-proof.md#one-path-skills-on-the-chart-path-every-example-agent-from-the-catalog-28-nov-2026-late-afternoon) | P2-01, STACK-10 |
| R-11 | Real tools behind the gateway (Kubernetes read-only, GitLab review) | done | doing | next | `scripts/real-tools/**`, `catalog/tools.json`, `catalog/tool-access.json` | [real tools](evidence/real-tools.md), [GitLab tool live on the lab](evidence/gitlab-tool.md), [native tool calls](evidence/function-proof.md), [pre-hardening chart-path suites](evidence/stack-proof.md#chart-path-suites-catalog-tool-permissions-and-the-gitlab-entry-28-nov-2026-evening), [GitLab live on the chart path](evidence/stack-proof.md#chart-path-suites-rerun-hardening-and-gitlab-live-29-nov-2026-morning) | P1-03, STACK-05, STACK-13, STACK-14, STACK-17 |
| R-12 | Attack suite proves each control refuses what it should | done | doing | next | `tools/attack/**`, `scripts/attack/**`, `docs/ATTACK-TESTS.md` | [attack results](evidence/attack-results.md), [pre-hardening chart-path suites](evidence/stack-proof.md#chart-path-suites-catalog-tool-permissions-and-the-gitlab-entry-28-nov-2026-evening), [chart-path suites rerun](evidence/stack-proof.md#chart-path-suites-rerun-hardening-and-gitlab-live-29-nov-2026-morning) | P2-02, P2-03, STACK-12 |
| R-13 | Kill switch scales down one agent and refuses tested ingress until re-enabled | done | done | next | `charts/**`, `rgd/**` | [offline toggle tests](tests/test_stack_catalog.py), [VM 202 kill switch](evidence/stack-proof.md#results-by-step) | STACK-04 |
| R-14 | Install the umbrella Helm chart and pass Helm tests on a fresh cluster | done | done | next | `charts/**` | [umbrella chart staging](evidence/stack-proof.md#results-by-step), [stack green](evidence/stack-proof.md#results-by-goal), [one path](evidence/stack-proof.md#one-path-skills-on-the-chart-path-every-example-agent-from-the-catalog-28-nov-2026-late-afternoon) | STACK-01, STACK-10 |
