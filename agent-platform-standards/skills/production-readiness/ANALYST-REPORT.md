# External security analyst report

**Scope** — Record the candidate and previously deployed revisions, profile, review date, reviewed paths and supplied
observations. Use placeholders in the shareable copy. Treat the review as a first look at a deployment, even when the
only evidence available is the candidate's source.

**Decision** — Record hold or recommend dev verification, with the blocking finding IDs and owners. Assign severity
by exposure, prerequisites and impact. Critical means a credible path to broad privileged compromise. High means
credible unauthorized sensitive access or action. Medium means meaningful exposure or weakened defense with
constraints. Low means limited impact, including review-document gaps. A missing observation is unknown. State the
severity as provisional when impact depends on missing evidence.

**Findings** — Repeat one row per finding. Cite a relative path and line, safe receipt reference, or the evidence
missing. Describe the affected boundary, prerequisites and likely impact without reproducing sensitive values.
Track the evidence and the result separately.

| ID and severity | Boundary and source evidence | Exposure and impact | Control status | Action and proof needed | Owner |
| --- | --- | --- | --- | --- | --- |
| <FINDING_ID> | <SAFE_EVIDENCE> | <OBSERVED_OR_CONDITIONAL_IMPACT> | work-unverified | <ACTION_AND_CHECK> | <OWNER> |

## Pre-go-live checklist

Each row starts open. Record the result, candidate commit/version, evidence and named owner. The status labels below
describe the recommendation or target evidence. The rule links carry the versioned sources and any existing
lab receipts. Lab scope stays with its receipt.

| Review and verification needed | Owner role | Status and source |
| --- | --- | --- |
| Trace listeners and route bindings through the gateway to the actual backend. Check Strict JWT, trusted issuer, exact audience and subject/claim authorization. Review evidence that valid intended requests succeed and missing, invalid and wrong-audience credentials are rejected. Confirm direct controller access is restricted. | Gateway and identity owners | upstream-recommended, work-unverified. [Security rules](../../rules/security.md) SEC-008 and SEC-009. |
| Trace each agent-to-agent and agent-to-tool edge, including direct routes and callbacks. Record the initiating identity, resolved peer, per-agent named tool grants and gateway/server enforcement. Verify only the expected identity and tools can act, including where lists are omitted or translated. | Agent and tool owners | upstream-recommended, work-unverified. [Security rules](../../rules/security.md) SEC-002, SEC-003 and SEC-007. |
| Record TLS termination and any plaintext legs. Match backend trust and hostname validation to the exact target. Check mesh participation and effective STRICT mTLS and identity policy, including workloads outside the mesh. Obtain separate evidence for encryption, rejected untrusted peers and plaintext rejection. | Mesh and network owners | upstream-recommended, work-unverified. [Encryption rules](../../rules/encryption.md) and [Istio rules](../../rules/istio.md). |
| Check manifest references, build inputs, image config and layers, and logging and tracing configuration for credential exposure. Verify redaction using synthetic values and send any suspected live credential to the security owner for rotation through the private incident process. | Build, workload and security owners | upstream-recommended, work-unverified. [Security rules](../../rules/security.md) SEC-001, SEC-004 and SEC-005, plus the build and logging sources below. |
| Map actual egress, including DNS, providers, registries, telemetry, callbacks and inferred Substrate integrations when applicable. Verify allowed routes and denied direct egress with the owner, and confirm the network implementation enforces the intended boundary. | Network and runtime owners | upstream-recommended, work-unverified. [Security rules](../../rules/security.md) SEC-006 and [Istio rules](../../rules/istio.md) MSH-007. |
| Review rendered workload and effective RBAC for ServiceAccounts, token mounts, wildcards, secret reads and escalation. Verify Restricted Pod Security applies to the admitted workload and review exemptions. For Deployment-backed agents inspect the Pod template. For Substrate inspect runtime resources and actor boundaries. | Platform security owner | upstream-recommended, work-unverified. [Security rules](../../rules/security.md) SEC-007, SEC-010 and SEC-011. |
| Inventory images, base images, chart and CI dependencies. Confirm immutable image digests, exact dependency revisions and expected provenance for the candidate artifacts. | Release and build owners | upstream-recommended, work-unverified. Image and provenance sources below, plus [manifest rules](../../rules/manifests.md) MAN-001. |
| Trace gateway, agent and tool decisions, plus Kubernetes audit, to the expected sink. Check correlation, redaction, access, retention, and visibility of allowed and denied actions. | Observability and security owners | upstream-recommended, work-unverified. Kubernetes audit and OWASP logging sources below. |
| Inspect names and error or discovery metadata visible at boundaries for leaked internal identities. Apply the naming convention and record consumers of any affected name before planning a migration. | GitOps and security owners | work-unverified, naming approved by David on 27 Nov 2026. [Public safety](../../rules/public-safety.md) PUB-001 and [naming convention](../../naming/CONVENTION.md) NAM-001–011. |

**Promotion and rollback** — Record the dev checks and owners, candidate commit and artifact versions, hold
conditions, approval owner, last known-good GitOps revision and artifacts, restoration owner and health/policy
rechecks. If the current state or rollback reference is unknown, leave the promotion recommendation on hold.

Sources checked 2026-11-27. [Kubernetes v1.37 images](https://kubernetes.io/docs/concepts/containers/images/),
[Kubernetes v1.37 auditing](https://kubernetes.io/docs/tasks/debug/debug-cluster/audit/),
[SLSA v1.2 artifact verification](https://slsa.dev/spec/v1.2/verifying-artifacts),
[Dockerfile reference v1 secret mounts](https://docs.docker.com/reference/dockerfile/#run---mounttypesecret),
and [OWASP Cheat Sheet Series rolling edition, Logging](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html).
