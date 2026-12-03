# kagent v0.9.11 home-lab status

See the [work-agent entry point](START-HERE.md), [Wiz risk matrices](KAGENT-V0.9.11-WIZ-RISK-MATRICES.md), and [AKS policy runbook](AKS-CONTROLLER-CONTROLS.md).

**Home-lab verdict:** 🟢 **Operational checks passed.** 🟠 **The vulnerability review is still open.**

| Status | What we verified in the home lab |
|---|---|
| 🟢 **Core functionality passed** | The controller and slim Go ADK reached Ready and completed an A2A model call using the synthetic model fixture. |
| 🟢 **UI and bundled MCP exposure absent** | The running inventory showed zero UI, NGINX, and bundled MCP workloads. The kagent UI CVEs are outside this lab deployment. |
| 🟢 **Critical Go HTTP/2 finding is inapplicable on the tested listeners** | Both the controller and Go agent returned HTTP/1.1 on health checks and declined cleartext HTTP/2. CVE-2026-78663 requires the affected HTTP/2 server path. The scan still records the affected Go dependency in both images. |
| 🟢 **Tested policy path blocked** | The fixture could reach controller health before the policies were applied. Direct fixture-to-controller access was blocked afterward, while the synthetic agent calls still passed. |
| 🟠 **The full lab still has findings** | The running Python test agent and model fixture use the Python image, which matched 24 Critical scanner IDs. The lab uses bundled evaluation PostgreSQL. The High gRPC finding and other High matches still need their own applicability review. |

**Board wording:** “The home lab proved that kagent v0.9.11 runs without the UI, NGINX, or bundled MCP tools. The shared Critical Go HTTP/2 finding is inapplicable to the tested HTTP/1.1 listeners. The full lab still includes test dependencies and outstanding findings.”

**For a later work review:** Consider conditional approval for a Go-only deployment of the v0.9.11 controller and slim Go ADK, backed by approved PostgreSQL. Approval applies to the verified image digests and configuration. Set the agent runtime explicitly to Go because v0.9.11 defaults to Python. Keep the UI and bundled MCP tools disabled.

## What the lab proved

On 3 December 2026, an isolated Linux amd64 Proxmox VM running K3s hosted the v0.9.11 controller, one Go agent, one Python agent, and a lab PostgreSQL instance. Both agents reached Ready and returned the expected A2A response from an in-cluster synthetic model. The deployment omitted the UI Deployment, Service, ConfigMap, and service account, along with bundled MCP tools and preset agents. The running inventory contained no UI or NGINX workloads. No IngressClass was present. The test used laboratory PostgreSQL and a synthetic model instead of the bank's services.

- The controller and Go agent returned HTTP/1.1 200 to ordinary health requests with HTTP/2 upgrade enabled on the client. Cleartext HTTP/2 health requests did not negotiate on either lab listener.
- With scoped ingress and egress policies applied, the fixture's direct connection to the controller was blocked. Both agent calls continued to pass through the lab controller. The lab controller's API smoke tests used an administrator port-forward.
- The Python agent and synthetic model fixture remain in the home lab. Both are outside the proposed Go-only production scope. The lab result confirms listener and policy behavior. The bank's AgentGateway, identity provider, and PostgreSQL import still need verification. [v0.9.11 release](https://github.com/kagent-dev/kagent/releases/tag/v0.9.11)

## Findings and production treatment

| Finding | Mitigation and residual risk |
|---|---|
| **Controller and slim Go ADK: CVE-2026-78663**, one shared Critical scanner finding | The lab demonstrates the mitigation for an HTTP/2 server availability issue. Verify all production kagent backend listeners remain HTTP/1.1 only, including gateway upstream protocol and direct paths. Keep controller metrics and webhook HTTP/2 disabled unless required. If a reachable affected server accepts HTTP/2, disable that protocol or patch before approval. **Conditionally feature-inapplicable**, pending production evidence. [Go advisory](https://pkg.go.dev/vuln/GO-2026-6612) |
| **Controller and slim Go ADK: CVE-2026-84304**, High gRPC-Go finding | Check the affected server role and listeners for each running binary. The tested controller and Go A2A routes used plain HTTP/1.1. Require a patched gRPC-Go digest if an affected gRPC server is reachable. [gRPC-Go advisory](https://github.com/grpc/grpc-go/security/advisories/GHSA-vp52-pcj8-j9qc) |
| **UI and NGINX findings** | **Component absent in the lab.** Verify production has no UI pods or ready alternate UI backend. Any NGINX deployed elsewhere, including as infrastructure ingress, needs its own inventory. The kagent UI image CVEs fall outside the scope of the minimal running kagent stack. |
| **Controller identity, AgentGateway, and direct access** | The v0.9.11 controller defaults to insecure authentication. Use a verified identity-aware ingress. In trusted-proxy mode kagent relies on upstream validation. Limit backend access to the validating proxy and any explicitly authenticated agent path, and prevent untrusted callers from controlling identity headers. For MCP, verify route and tool authorization plus gateway-only backend ingress. Deny other ingress and egress by default and document the approved exceptions. The lab isolation result supports the approach. The bank policy and identity paths remain **unverified**. [Controller auth source](https://github.com/kagent-dev/kagent/blob/v0.9.11/go/core/internal/httpserver/auth/proxy_authn.go) · [AgentGateway tool access](https://agentgateway.dev/docs/kubernetes/latest/documentation/mcp/tool-access/) |
| **Controller profiling and startup logs** | The lab controller opened a profiling listener on TCP 6060. Permit only required backend ports and verify profiling has no Service, route, or untrusted pod path. Startup logs included the lab PostgreSQL URL when supplied inline. Supply the production URL through a mounted secret file and `database.postgres.urlFile`. Verify logs omit real connection credentials before shipping them. Review namespace-scoped controller RBAC and existing log retention. [Controller source](https://github.com/kagent-dev/kagent/blob/v0.9.11/go/core/pkg/app/app.go) · [Chart values](https://github.com/kagent-dev/kagent/blob/v0.9.11/helm/kagent/values.yaml) |
| **Python ADK and optional runtime images** | **Outside the Go-only production scope once verified absent.** Confirm every declarative Agent explicitly selects Go and the running main containers and init containers use only approved digests. Verify the Python app, full Go ADK, and skills-init are absent. Features such as skills can select a different image and trigger a new review. The Python scan included known-exploited Brotli CVE-2026-111497. [Tagged runtime selection](https://github.com/kagent-dev/kagent/blob/v0.9.11/go/api/v1alpha2/agent_types.go#L272-L282) · [Runtime image resolver](https://github.com/kagent-dev/kagent/blob/v0.9.11/go/core/internal/controller/translator/agent/deployments.go) · [Brotli advisory](https://www.cyber.gc.ca/en/alerts-advisories/al26-027-critical-vulnerability-impacting-google-brotli-cve-2026-111497) |
| **PostgreSQL** | The bundled evaluation database was used only to prove the lab stack. In production use the bank's approved imported digest or an approved database service. Check its patch and vulnerability evidence, authenticated TLS, and client allowlist. Disable the chart's bundled database and verify it is absent. The imported image remains **unverified**. [Chart database settings](https://github.com/kagent-dev/kagent/blob/v0.9.11/helm/kagent/values.yaml) |

## Image scan evidence

Grype 0.122.1 used its 3 December 2026 06:27 UTC database. The running OCI image indexes were resolved to the Linux amd64 manifests below. Counts are distinct scanner advisory IDs per image. The three images have the same Critical advisory sets as their v0.9.10 counterparts.

| v0.9.11 image | Scanned Linux amd64 manifest | Critical | High |
|---|---|---:|---:|
| Controller | `sha256:92a78333dd878df7c006eec245fcc2c9cf2c947a30190c8266712b1e265574cd` | 1 | 21 |
| Slim Go ADK | `sha256:8ba59432e789a00b5775f6225dfc223568fa18b5fcb828e4d901c4fd7e51b93c` | 1 | 18 |
| Python ADK (lab only) | `sha256:c8c4595352723e8cef9ab66ebd92d155fe85c9ab255a035a540c8fe2611fb63f` | 24 | 158 |

## Historical Python scan for any future scope change

These findings concern the earlier Python test image. If Python is added later, use each advisory to identify affected code and inputs, and close package findings against the actual deployed digest. A compatible hardened build must select the patched runtime digest explicitly. v0.9.11's controller embeds runtime image digest references. [Tagged runtime resolver](https://github.com/kagent-dev/kagent/blob/v0.9.11/go/core/internal/controller/translator/agent/deployments.go)

| Advisory IDs | Approval evidence |
|---|---|
| CVE-2026-111497 | Verify a patched Brotli package or establish whether the vulnerable decoder processes allowed inputs. Prioritize the update given known exploitation. |
| CVE-2026-109383, CVE-2026-109829, CVE-2026-84961, GHSA-23hp-3jrh-7fpw, GHSA-w7jw-789q-3m8p | Verify whether the bundled Node tooling executes the affected TLS, cache, archive, or shell path. Remove unused tooling or patch it. |
| CVE-2026-115557, CVE-2026-19445, CVE-2026-91403, GHSA-6q48-6c7w-9gw2, GHSA-82r6-8w77-94w6 | Check Python TLS server and client paths, trust bundles, and peers. Refresh trust material and patch affected TLS components. |
| CVE-2026-63073, CVE-2026-75803 | Identify whether the workload uses the affected OpenSSL CMP or AEAD functionality. Patch the library and verify its use. |
| CVE-2026-18924, CVE-2026-19931, CVE-2026-86411, CVE-2026-86413, CVE-2026-86414, CVE-2026-87861, CVE-2026-87866, CVE-2026-92388, CVE-2026-94265 | Patch or remove curl where unused. For retained clients, document the actual protocol, proxy, redirect, and peer controls relevant to the advisory. |
| GHSA-6v38-4h7w-rj9h, GHSA-ffc3-869f-jxw9 | Check affected JWS and JWT validation code paths. Enforce explicit verified issuers and algorithms and patch the runtime libraries. |
