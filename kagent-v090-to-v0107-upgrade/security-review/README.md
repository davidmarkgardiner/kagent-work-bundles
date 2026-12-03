# kagent v0.10.7 with PostgreSQL 18.6

Download the bundle and open the [HTML approval review](KAGENT-0107-BOARD-REVIEW.html) in Chrome. The [Excel register](KAGENT-0107-APPROVAL.xlsx) lists the 69 Critical and High findings for this exact public amd64 stack, with severity, exposure, mitigation and vendor evidence. The two views are scoped to the proposed controller, Go ADK and PostgreSQL 18.6 Alpine image.

**Board position.** Hold production approval for the reviewed PostgreSQL 18.6 digest. Some High PostgreSQL fixes address flaws reachable by authenticated database users. Use an approved 18.7 build or a vendor build containing the same fixes. Separately resolve the controller's open ordered-JSON finding and the applicability of the zlib match. [PostgreSQL 18.7 release notes](https://www.postgresql.org/docs/18/release-18-7.html)

| Finding | Current disposition |
|---|---|
| PostgreSQL 18.6 package, 38 High | Patch required. Upstream fixes the matched findings in 18.7. Private ingress and least-privilege roles reduce access. |
| PostgreSQL image base packages, 29 High | Verify and patch. Review OpenSSL, Kerberos, XML/XSLT and BusyBox paths and rescan the replacement image. |
| CVE-2026-4738, Critical zlib package match | Applicability pending. Static inspection of the exact public image found no GDAL or PostGIS package or named file path and no exported inflateBack9 symbol. Review workplace extensions and the actual image. [Alpine advisory](https://security.alpinelinux.org/vuln/CVE-2026-4738) |
| CVE-2026-93450, High controller parser | The public controller binary links affected ordered-JSON functions. Verify whether untrusted inputs reach it or use a supported rebuild with jsonutils 0.27.1 or later. [Vendor advisory](https://github.com/go-openapi/swag/security/advisories/GHSA-xh24-9qpg-8w28) |

PostgreSQL 18.7 passed a separate lab smoke test. See the [18.7 compatibility and scan note](POSTGRESQL-18.7-COMPATIBILITY.md) for scope and residual findings.

## Evidence the work agent should return

1. Match the running image digests and architecture, then scan the exact imported images in Wiz.
2. Verify PostgreSQL ingress, client roles, TLS and installed extensions. Confirm the database patch build and separately check base-image packages. Use an approved nonproduction backup and restore rehearsal before changing the database.
3. Inspect the controller input path and confirm which callers or upstream services can supply data to ordered JSON. Verify private controller ingress and that agents access approved MCP tools only through AgentGateway. Record the effective controls and their test evidence.
4. Hold any reachable unresolved issue for remediation or an explicit risk decision. For an exception, record the exact digest, impact, compensating controls, owner and expiry.

The public scan used Grype 0.122.1 with the database built at 06:27 UTC on 3 December 2026. Public amd64 findings and static binary evidence do not establish workplace reachability.
