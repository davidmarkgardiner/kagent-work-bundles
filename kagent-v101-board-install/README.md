# Board brief | kagent v1.0.1 on private AKS

**Decision requested.** Approve preparation of the pinned images and a scoped nonproduction pilot of kagent v1.0.1 with the Go runtime, Agent Substrate v1.0.0, approved PostgreSQL and approved S3-compatible storage. Keep production approval subject to the [approval checklist](APPROVAL-CHECKLIST.md).

| Profile | Application images | Distinct Critical | Distinct High | Evidence |
|---|---:|---:|---:|---|
| Bundled lab install | 14 | 14 | 147 | A Go agent session passed. All 14 public amd64 digests were scanned. |
| Candidate using approved PostgreSQL and object storage | 11 | 0 | 21 | Installer render omitted three images. All 11 retained public digests were scanned. The external services and AKS install need their own verification. |

The **14 Critical advisory IDs** were concentrated in the bundled PostgreSQL image, RustFS and the one-shot AWS CLI bucket job. Prefer approved services and a pre-created bucket. The main remaining security concern in the retained set is the **High OpenFGA authorization advisory CVE-2026-137181 in Substrate's API**, alongside the privilege review for the node supervisor and the runtime. [Security review](SECURITY-REVIEW.md) · [OpenFGA advisory](https://github.com/openfga/openfga/security/advisories/GHSA-637h-v79h-mvqf)

## What is needed

- **2 kagent images.** Controller and Go ADK. The Go runtime is loaded into a Substrate Actor. The lab omitted the UI, bundled MCP tools, Python, Claude and Codex harnesses, and the standalone sandbox-guest image.
- **8 Substrate images.** API, identity service, controller, atelet node supervisor, gVisor worker, Kubernetes credentials provider, object-store adapter and pod certificate controller. Substrate is required. Both lab runs that omitted it failed controller readiness. [Lab evidence](LAB-EVIDENCE.md)
- **1 Substrate AgentGateway image.** Used by the Substrate router and egress workloads. The workplace's approved AgentGateway for agent and MCP routes is a separate dependency to identify, even if both use the same image.
- **3 conditional lab service images.** PostgreSQL, RustFS and AWS CLI for bucket setup. Confirm approved PostgreSQL has a new empty database and that the approved object store has a pre-created bucket before using the smaller profile.
- **Helm and platform prerequisites.** Import kagent and kagent-crds 1.0.1 and Substrate's substrate, substrate-crds, substrate-atelet and substrate-podcert 1.0.0 charts. Verify AKS certificate APIs, gVisor runtime assets, registry access, and platform add-ons separately. Plan a fresh v1.0.1 installation and resource migration with a new database. [Installation guide](https://kagent.dev/docs/kagent/latest/setup/installation/) · [0.x migration guidance](https://www.kagent.dev/docs/kagent/latest/operations/upgrade-from-0x/)

The two v0.9.11 Wiz Critical advisories, **CVE-2026-39821** and **CVE-2026-78663**, were absent from the v1.0.1 controller and Go ADK scans. The expanded supporting-image review adds its own findings, including a prior compression advisory in Substrate components. [Earlier upgrade comparison](https://github.com/davidmarkgardiner/kagent-work-bundles/blob/main/kagent-v0911-core-exposure/KAGENT-V1.0.1-UPGRADE-COVERAGE.md) · [Security review](SECURITY-REVIEW.md)

## Files for the work agent

- [START-HERE.md](START-HERE.md) gives the work-agent instructions and evidence to return.
- [IMAGE-INVENTORY.md](IMAGE-INVENTORY.md) shows per-image counts. [IMAGE-REGISTER.csv](IMAGE-REGISTER.csv) provides image roles and OCI and amd64 digests for import reconciliation.
- [SECURITY-REVIEW.md](SECURITY-REVIEW.md) summarizes treatment and residual risk. [HIGH-CRITICAL-FINDINGS.csv](HIGH-CRITICAL-FINDINGS.csv) supplies the package-level evidence and fix references.
- [APPROVAL-CHECKLIST.md](APPROVAL-CHECKLIST.md) records the decision gates. [LAB-EVIDENCE.md](LAB-EVIDENCE.md) records the positive and negative tests.
