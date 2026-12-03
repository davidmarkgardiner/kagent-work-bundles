# What the kagent v1.0.1 upgrade covers

**The two Wiz Critical findings on v0.9.11 are covered by the dependency upgrades in upstream v1.0.1.** The 3 December 2026 Grype scans of the upstream Linux amd64 controller and Go ADK images matched **zero of the 20 distinct v0.9.11 Wiz advisories**. Those 20 advisories account for 37 rows across the two images. The workplace still needs to verify the imported images in Wiz and assess the full v1.0.1 stack. [v1.0.1 release](https://github.com/kagent-dev/kagent/releases/tag/v1.0.1) · [Tagged Go dependencies](https://github.com/kagent-dev/kagent/blob/v1.0.1/go/go.mod)

## v0.9.11 findings that the upgrade covers

| Finding | v0.9.11 position | v1.0.1 evidence |
|---|---|---|
| **CVE-2026-39821** · Wiz Critical on both images | Open. Requires evidence on outbound hostname handling and destination enforcement, or a patched image. | The tag declares Go 1.27.3 and `golang.org/x/net` 0.62.0, which cover the advisory's fixes. Neither scanned v1.0.1 image matched this finding. [Go advisory](https://pkg.go.dev/vuln/GO-2026-5026) |
| **CVE-2026-78663** · Wiz Critical on both images | Covered only on the tested HTTP/1.1 lab listeners. AKS protocol needed verification for that mitigation. | Go 1.27.3 and `x/net` 0.62.0 cover the fix. Neither scanned image matched it. [Go advisory](https://pkg.go.dev/vuln/GO-2026-6612) |
| **CVE-2026-78659 and CVE-2026-97032** · inbound HTTP/2 | Covered only on the tested lab listeners. | Neither scanned image matched either finding. The tag carries the fixed Go and `x/net` versions. [Go memory advisory](https://pkg.go.dev/vuln/GO-2026-6603) · [Go HPACK advisory](https://pkg.go.dev/vuln/GO-2026-6617) |
| **16 other Wiz advisories** · outbound HTTP/2, parsers, gRPC, SSH and build dependencies | Individual treatment in the [v0.9.11 risk matrices](KAGENT-V0.9.11-WIZ-RISK-MATRICES.md). | Zero matches across the corresponding v1.0.1 images. The tag updates `x/net`, `x/crypto`, `x/mod`, `x/text`, gRPC, JSON utilities and compression dependencies. Confirm each row in workplace Wiz, including any findings Grype did not detect in the older images. [Tagged Go dependencies](https://github.com/kagent-dev/kagent/blob/v1.0.1/go/go.mod) |

## What still needs a decision

| Upstream v1.0.1 image tested | Critical Grype advisories | Distinct High Grype advisories |
|---|---:|---:|
| Controller | 0 | 14 |
| Go ADK | 0 | 10 |
| **Across both images, deduplicated** | **0** | **14** |

Ten High advisory IDs are shared base-image findings involving BusyBox or OpenSSL. The controller has four additional High advisory IDs recorded against its Istio dependency. These are scanner findings that require package, call-path and deployment review. The Istio dependency matches are for the controller image. The managed AKS mesh runs separately and has its own version and support lifecycle.

- **Scan the deployed set.** Match the workplace imports to the platform digests below and run Wiz on every image the v1.0.1 deployment actually uses. The Go ADK result covers that specific image if the proposed runtime uses it.
- **Include Substrate in the approval scope.** The home-lab v1.0.1 controller failed to start successfully when Substrate was omitted, including the test with Substrate settings cleared. The separate smoke test with Substrate passed. Review the required Substrate images and the selected PostgreSQL, object storage and gateway dependencies as part of the v1.0.1 deployment. The two-image counts above cover the controller and Go ADK.
- **Verify the application boundaries on AKS.** Retain the controller allowlist, AgentGateway route and tool authorization, and approved-destination egress controls. Recheck the actual v1.0.1 port, identity and route shape before reusing a v0.9.11 policy.

## Scan basis

The comparison uses the original Wiz IDs and Grype vulnerability and alias IDs. Grype database build `2026-12-03T06:27:31Z`. Counts are distinct advisory IDs per image and across the pair.

| Public image | Scanned Linux amd64 manifest digest |
|---|---|
| `ghcr.io/kagent-dev/kagent/controller:1.0.1` | `sha256:f5cb3dec8d4270fe5e729bae849dff48d6b08ab4a112e3fef351af40c0e7ffeb` |
| `ghcr.io/kagent-dev/kagent/golang-adk:1.0.1` | `sha256:dd4053acadaf201fb4f75d16872d16225a0c9ac82badebe83a51de7c7a5f5e9d` |
