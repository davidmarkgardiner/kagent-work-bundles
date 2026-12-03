# Image-by-image scan results

Grype 0.122.1 scanned the 14 public Linux amd64 images using the database built on 3 December 2026 at 06:27 UTC. The [image register](IMAGE-REGISTER.csv) records the observed OCI reference and the selected platform manifest separately. The [findings CSV](HIGH-CRITICAL-FINDINGS.csv) records package matches and scanner-reported fix versions.

| Image | Role | External-services candidate | Critical | High |
|---|---|---|---:|---:|
| `agentgateway` | Substrate router and egress workloads | Retain | 0 | 1 |
| `ate-idp-server` | Substrate actor identity service | Retain | 0 | 0 |
| `ateapi` | Substrate API and authorization | Retain | 0 | 1 |
| `atecontroller` | Substrate Kubernetes reconciliation | Retain | 0 | 0 |
| `atelet` | Node supervisor and snapshot movement | Retain | 0 | 15 |
| `ateworker-gvisor` | gVisor WorkerPool runtime | Retain | 0 | 0 |
| `controller` | kagent API and reconciliation | Retain | 0 | 14 |
| `golang-adk` | Go runtime imported by the Actor | Retain | 0 | 10 |
| `kubernetes-secrets` | Substrate Kubernetes credential provider | Retain | 0 | 0 |
| `objectstore-plugin` | Snapshot store adapter | Retain | 0 | 2 |
| `podcertcontroller` | Pod certificate controller | Retain | 0 | 0 |
| `aws-cli` | One-shot bundled bucket setup | Omit subject to render and test | 1 | 7 |
| `postgres` | Bundled lab PostgreSQL and TLS reloader | Omit subject to render and test | 13 | 131 |
| `rustfs` | Bundled lab snapshot store | Omit subject to render and test | 9 | 28 |

Counts use the single associated CVE where available and retain the scanner advisory ID for grouped advisories. An advisory reported at both severities is assigned the higher severity in the totals. Per-image counts can overlap.

| Application-image scope | Images | Distinct Critical | Distinct High |
|---|---:|---:|---:|
| Bundled lab profile | 14 | 14 | 147 |
| Retained public digests for the external-services candidate | 11 | 0 | 21 |

The external-services row counts the retained public digests. It excludes the chosen workplace PostgreSQL and object storage, any added helper, and separately provisioned platform dependencies. Validate those in their own approval scope. Scanner matches show package presence and vendor severity. Workplace exposure depends on the effective path.
