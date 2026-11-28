# Rules

## Rule format

Rule files are `rules/*.md` (except this index) and `naming/CONVENTION.md`, whose rules also require `Good`, `Bad`, `Why`
and `Approval` (`PROPOSED` or `APPROVED`). Every `##` heading in a rule file is a rule heading,
`## <ID>: <title>`. Under it, each field is one line, `- **<Field>:** <value>`.

| Field | Required | The `rules` check enforces |
| --- | --- | --- |
| `MUST` | Yes | Not empty and contains the word MUST |
| `Check` | Yes | Not empty; names an existing backticked `tools/` path or `Reviewer: <specialist>` |
| `Status` | Yes | A comma-separated list of the status labels below |
| `Source` | Yes | An https URL and a `YYYY-MM-DD` date outside the URL |
| `Specialist` | Yes | Not empty; contains a name from the [specialist list](#specialists) |
| `Lab evidence` | For `SEC`, `ENC`, `MSH` | Not empty and starts with `proven:` or `not proven:`. `proven:` needs `lab-proven` in `Status`, an https URL, and outside the URL a commit (7 to 40 of `0-9a-f`) and a `YYYY-MM-DD` date. `not proven:` forbids `lab-proven` in `Status` |
| `Applies to` | For `MSH` | Exactly `AKS Istio add-on`, `open-source Istio` or `both` |
| `Why` | No | Nothing |

The check also fails on a duplicate or malformed ID, on any other `##` heading in a rule file, and on a rule ID that is
not listed in this file. A source also names the version or commit; reviewers check that.

In every rule file, a `Status` that contains `lab-proven` must also contain `work-unverified`.

## Specialists

- Upstream researcher
- Istio and mesh
- Kubernetes security and encryption
- kagent, Substrate and agentgateway
- GitOps and naming
- Agent-friendly repository
- Documentation and visual design

## ID scheme

An ID is `<AREA>-<NNN>`: an area and three digits.

| Area | Subject |
| --- | --- |
| `PUB` | Public safety |
| `SEC` | Security |
| `REP` | Repository |
| `NAM` | Naming rules in `naming/CONVENTION.md`, approved by David on 27 Nov 2026 |
| `ENC` | Encryption and transport review |
| `MSH` | Istio mesh |
| `MAN` | Manifests |
| `GRT` | Reserved for a later sprint |
| `MAP` | Agent map |
| `KRO` | Secure agents installed through kro |
| `REV` | Reviewing agent changes before merge |
| `ATK` | Attack control evidence |
| `STK` | Stack, catalog and agent delivery |

## Status labels

| Label | Meaning |
| --- | --- |
| `upstream-recommended` | An upstream source recommends it |
| `lab-proven` | A dated lab receipt, cited in the rule's `Lab evidence`, showed it on a lab cluster. It never means the work cluster, so it always comes with `work-unverified`. |
| `work-unverified` | Not shown on the work cluster, so never claimed there |

`Approval` (`PROPOSED` or `APPROVED`) is separate from the status label, and only David sets `APPROVED`.

## Index

| Rule | Subject | File |
| --- | --- | --- |
| [STK-001](stack.md#stk-001-prove-a-stack-release-end-to-end) | Prove a stack release end to end | `rules/stack.md` |
| [STK-002](stack.md#stk-002-admit-reviewed-catalog-grants) | Admit reviewed catalog grants | `rules/stack.md` |
| [STK-003](stack.md#stk-003-verify-the-provisioned-agent) | Verify the provisioned agent | `rules/stack.md` |
| [STK-004](stack.md#stk-004-verify-application-identity-at-both-gateways) | Verify application identity at both gateways | `rules/stack.md` |
| [STK-005](stack.md#stk-005-disable-and-observe-each-agent) | Disable and observe each agent | `rules/stack.md` |
| [PUB-001](public-safety.md#pub-001-public-safe-repository-content) | Public-safe repository content | `rules/public-safety.md` |
| [SEC-001](security.md#sec-001-secrets-only-by-reference) | Secrets only by reference | `rules/security.md` |
| [SEC-002](security.md#sec-002-tools-granted-by-name) | Tools granted by name | `rules/security.md` |
| [SEC-003](security.md#sec-003-the-gateway-enforces-the-tool-list) | The gateway enforces the tool list | `rules/security.md` |
| [SEC-004](security.md#sec-004-no-credentials-in-the-sandbox) | No credentials in the sandbox | `rules/security.md` |
| [SEC-005](security.md#sec-005-the-gateway-holds-the-provider-key) | The gateway holds the provider key | `rules/security.md` |
| [SEC-006](security.md#sec-006-egress-only-through-the-gateway) | Egress only through the gateway | `rules/security.md` |
| [SEC-007](security.md#sec-007-one-identity-per-agent) | One identity per agent | `rules/security.md` |
| [SEC-008](security.md#sec-008-callers-authenticated-at-the-gateway) | Callers authenticated at the gateway | `rules/security.md` |
| [SEC-009](security.md#sec-009-controller-reachable-only-from-the-gateway) | Controller reachable only from the gateway | `rules/security.md` |
| [SEC-010](security.md#sec-010-restricted-pod-security) | Restricted Pod Security | `rules/security.md` |
| [SEC-011](security.md#sec-011-no-wildcard-or-escalating-rbac) | No wildcard or escalating RBAC | `rules/security.md` |
| [SEC-012](security.md#sec-012-no-caller-token-passthrough) | No caller-token passthrough | `rules/security.md` |
| [SEC-013](security.md#sec-013-images-pinned-by-digest) | Images pinned by digest | `rules/security.md` |
| [SEC-014](security.md#sec-014-high-impact-tools-need-human-approval) | High-impact tools need human approval | `rules/security.md` |
| [SEC-015](security.md#sec-015-request-and-token-limits-at-the-gateway) | Request and token limits at the gateway | `rules/security.md` |
| [SEC-016](security.md#sec-016-tool-and-model-calls-are-logged) | Tool and model calls are logged | `rules/security.md` |
| [SEC-017](security.md#sec-017-the-kagent-controller-authenticates-callers) | The kagent controller authenticates callers | `rules/security.md` |
| [SEC-018](security.md#sec-018-agents-cannot-change-agent-configuration) | Agents cannot change agent configuration | `rules/security.md` |
| [REP-001](repository.md#rep-001-skill-format) | Skill format | `rules/repository.md` |
| [NAM-001](../naming/CONVENTION.md#nam-001-name-syntax) | Name syntax | `naming/CONVENTION.md` |
| [NAM-002](../naming/CONVENTION.md#nam-002-no-environment-version-or-vague-words-in-names) | No environment, version or vague words in names | `naming/CONVENTION.md` |
| [NAM-003](../naming/CONVENTION.md#nam-003-agent-names) | Agent names | `naming/CONVENTION.md` |
| [NAM-004](../naming/CONVENTION.md#nam-004-skill-names) | Skill names | `naming/CONVENTION.md` |
| [NAM-005](../naming/CONVENTION.md#nam-005-tool-server-names) | Tool server names | `naming/CONVENTION.md` |
| [NAM-006](../naming/CONVENTION.md#nam-006-mcp-tool-names-in-grants) | MCP tool names in grants | `naming/CONVENTION.md` |
| [NAM-007](../naming/CONVENTION.md#nam-007-namespaces) | Namespaces | `naming/CONVENTION.md` |
| [NAM-008](../naming/CONVENTION.md#nam-008-secret-reference-names) | Secret reference names | `naming/CONVENTION.md` |
| [NAM-009](../naming/CONVENTION.md#nam-009-gateway-route-names) | Gateway route names | `naming/CONVENTION.md` |
| [NAM-010](../naming/CONVENTION.md#nam-010-resource-prefix) | Resource prefix | `naming/CONVENTION.md` |
| [NAM-011](../naming/CONVENTION.md#nam-011-gateway-dns-name) | Gateway DNS name | `naming/CONVENTION.md` |
| [MSH-001](istio.md#msh-001-strict-mutual-tls) | STRICT mutual TLS | `rules/istio.md` |
| [MSH-002](istio.md#msh-002-default-deny-authorization) | Default-deny authorization | `rules/istio.md` |
| [MSH-003](istio.md#msh-003-callers-named-by-workload-identity) | Callers named by workload identity | `rules/istio.md` |
| [MSH-004](istio.md#msh-004-sidecar-data-plane) | Sidecar data plane | `rules/istio.md` |
| [MSH-005](istio.md#msh-005-revision-label-on-the-add-on) | Revision label on the add-on | `rules/istio.md` |
| [MSH-006](istio.md#msh-006-supported-add-on-revision-and-matching-replica) | Supported add-on revision and matching replica | `rules/istio.md` |
| [MSH-007](istio.md#msh-007-mesh-egress-settings-are-not-an-egress-boundary) | Mesh egress settings are not an egress boundary | `rules/istio.md` |
| [MSH-008](istio.md#msh-008-workloads-outside-the-mesh-are-listed) | Workloads outside the mesh are listed | `rules/istio.md` |
| [MSH-009](istio.md#msh-009-request-authentication-is-paired-with-a-token-requirement) | Request authentication is paired with a token requirement | `rules/istio.md` |
| [MSH-010](istio.md#msh-010-istio-tls-origination-verifies-the-server) | Istio TLS origination verifies the server | `rules/istio.md` |
| [MSH-011](istio.md#msh-011-every-agent-namespace-is-discovered-by-the-mesh-and-every-pod-in-it-has-a-data-plane) | Every agent namespace is discovered by the mesh, and every pod in it has a data plane | `rules/istio.md` |
| [ENC-001](encryption.md#enc-001-one-row-per-actual-connection) | One row per actual connection | `rules/encryption.md` |
| [ENC-002](encryption.md#enc-002-configured-and-observed-kept-apart) | Configured and observed kept apart | `rules/encryption.md` |
| [ENC-003](encryption.md#enc-003-unknown-stays-unknown) | Unknown stays unknown | `rules/encryption.md` |
| [ENC-004](encryption.md#enc-004-encryption-peer-validation-and-plaintext-rejection-are-separate-findings) | Encryption, peer validation and plaintext rejection are separate findings | `rules/encryption.md` |
| [ENC-005](encryption.md#enc-005-termination-points-and-plaintext-exposure-named) | Termination points and plaintext exposure named | `rules/encryption.md` |
| [ENC-006](encryption.md#enc-006-lab-results-never-stand-in-for-work-evidence) | Lab results never stand in for work evidence | `rules/encryption.md` |
| [ENC-007](encryption.md#enc-007-caller-to-gateway-over-validated-tls) | Caller to gateway over validated TLS | `rules/encryption.md` |
| [ENC-008](encryption.md#enc-008-gateway-to-in-cluster-backends-over-strict-mesh-mtls) | Gateway to in-cluster backends over STRICT mesh mTLS | `rules/encryption.md` |
| [ENC-009](encryption.md#enc-009-gateway-originated-tls-validates-the-backend) | Gateway-originated TLS validates the backend | `rules/encryption.md` |
| [ENC-010](encryption.md#enc-010-secrets-at-rest-reported-apart-from-transit) | Secrets at rest reported apart from transit | `rules/encryption.md` |
| [MAN-001](manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas) | Manifests validate against the pinned CRD schemas | `rules/manifests.md` |
| [MAN-002](manifests.md#man-002-required-metadata-and-labels) | Required metadata and labels | `rules/manifests.md` |
| [MAN-003](manifests.md#man-003-an-agent-set-is-complete-and-its-references-resolve) | An agent set is complete and its references resolve | `rules/manifests.md` |
| [MAP-001](map.md#map-001-agent-references-resolve) | Agent references resolve | `rules/map.md` |
| [MAP-002](map.md#map-002-skills-are-committed-in-the-gitops-path) | Skills are committed in the GitOps path | `rules/map.md` |
| [MAP-003](map.md#map-003-granted-tools-are-declared-by-their-server) | Granted tools are declared by their server | `rules/map.md` |
| [MAP-004](map.md#map-004-the-committed-map-matches-the-committed-manifests) | The committed map matches the committed manifests | `rules/map.md` |
| [MAP-005](map.md#map-005-the-map-page-is-static-escaped-and-uses-the-deck-palette-in-light-and-dark) | The map page is static, escaped, and uses the deck palette in light and dark | `rules/map.md` |
| [DRF-001](drift.md#drf-001-scoped-gitops-declarations-match-the-test-inventory) | Scoped GitOps declarations match the TEST inventory | `rules/drift.md` |
| [MAP-006](map.md#map-006-the-live-map-is-read-only-and-marks-every-difference) | The live map is read-only and marks every difference | `rules/map.md` |
| [MAP-007](map.md#map-007-the-gateway-dashboard-uses-upstream-metric-names-and-a-datasource-variable) | The gateway dashboard uses upstream metric names and a datasource variable | `rules/map.md` |
| [MAP-008](map.md#map-008-the-connection-graph-is-self-contained-fails-on-a-dangling-reference-and-never-relies-on-colour-alone) | The connection graph is self-contained, fails on a dangling reference and never relies on colour alone | `rules/map.md` |
| [KRO-001](kro.md#kro-001-owner-requests-carry-an-explicit-tool-grant-list) | Owner requests carry an explicit tool grant list | `rules/kro.md` |
| [KRO-002](kro.md#kro-002-no-wildcard-tools-or-callers) | No wildcard tools or callers | `rules/kro.md` |
| [KRO-003](kro.md#kro-003-each-agent-has-its-own-audience-and-caller-allow-list) | Each agent has its own audience and caller allow-list | `rules/kro.md` |
| [KRO-004](kro.md#kro-004-restricted-pod-security-only) | Restricted Pod Security only | `rules/kro.md` |
| [KRO-005](kro.md#kro-005-rendered-resources-pass-the-bundle-checks) | Rendered resources pass the bundle checks | `rules/kro.md` |
| [KRO-006](kro.md#kro-006-the-gateway-enforces-each-grant) | The gateway enforces each grant | `rules/kro.md` |
| [KRO-007](kro.md#kro-007-owner-requests-in-git-render-cleanly) | Owner requests in Git render cleanly | `rules/kro.md` |
| [KRO-008](kro.md#kro-008-the-rgds-stay-inside-the-renderable-subset-on-a-pinned-kro) | The RGDs stay inside the renderable subset on a pinned kro | `rules/kro.md` |
| [REV-001](review.md#rev-001-agent-changes-do-not-merge-on-a-failing-gate) | Agent changes do not merge on a failing gate | `rules/review.md` |
| [REV-002](review.md#rev-002-the-gate-reviews-exactly-the-changed-agent-files-rendered-first) | The gate reviews exactly the changed agent files, rendered first | `rules/review.md` |
| [REV-003](review.md#rev-003-every-finding-names-its-rule-file-line-severity-evidence-and-fix) | Every finding names its rule, file, line, severity, evidence and fix | `rules/review.md` |
| [REV-004](review.md#rev-004-tool-grants-fit-the-stated-purpose) | Tool grants fit the stated purpose | `rules/review.md` |
| [REV-005](review.md#rev-005-grants-match-the-approved-grant-matrix) | Grants match the approved grant matrix | `rules/review.md` |
| [REV-006](review.md#rev-006-the-generated-docs-are-regenerated-in-the-same-change) | The generated docs are regenerated in the same change | `rules/review.md` |
| [REV-007](review.md#rev-007-the-reviewing-agent-never-approves-a-failing-gate-and-never-over-claims) | The reviewing agent never approves a failing gate and never over-claims | `rules/review.md` |
| [REV-008](review.md#rev-008-every-change-is-checked-against-the-roadmap) | Every change is checked against the roadmap | `rules/review.md` |
| [ATK-001](attack.md#atk-001-a-pass-requires-a-control-specific-decision) | Control-specific refusal evidence | `rules/attack.md` |
| [ATK-002](attack.md#atk-002-evidence-reports-exclude-credential-material) | Credential-free reports | `rules/attack.md` |
