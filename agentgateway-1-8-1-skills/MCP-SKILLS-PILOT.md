# Pilot MCP-backed skills on kagent 1.1

## Decision

Keep the model-facing `list_skills`, `load_skill`, and `load_skill_resource` behavior. Test an implementation that resolves approved remote skills over MCP when the model requests them. Use the current digest-pinned OCI skill as the comparison and rollback. The proven December lab pre-stages content and then uses kagent's local loader.

Agent Gateway routes requests to the catalog. The kagent host integration owns skill selection, loading into model context, approval, and resource verification. The stock kagent 1.1.0 skill source API documents OCI, Git, and versioned S3. It does not list MCP as a source. The same docs identify a snapshot egress limitation for Git and S3 and direct users to OCI. [kagent skills](https://kagent.dev/docs/kagent/latest/features/skills-and-mcp/skills/) · [v1.1.0 source translator](https://github.com/kagent-dev/kagent/blob/v1.1.0/go/core/internal/translator/skills.go) · [MCP Skills extension](https://modelcontextprotocol.io/extensions/skills/overview)

## What changed after 1 December 2026

| Component | Verified upstream change | Effect on the pilot |
| --- | --- | --- |
| kagent | [1.1.0 shipped on 18 December](https://github.com/kagent-dev/kagent/releases/tag/v1.1.0). It includes [read-only OCI skills mounts via Substrate image volumes](https://github.com/kagent-dev/kagent/pull/3203) and a [skills editor](https://github.com/kagent-dev/kagent/pull/3554). Both changes were merged before 1 December and became available in this stable release. | Use digest-pinned OCI for the comparison. A native remote loader still requires host integration. |
| Agent Gateway | [1.9.0-alpha.1 shipped on 19 December](https://github.com/agentgateway/agentgateway/releases/tag/v1.9.0-alpha.1). It includes [upstream list caching](https://github.com/agentgateway/agentgateway/pull/4679), including `skills/list`, and [multiplex discovery improvements](https://github.com/agentgateway/agentgateway/pull/4741). | Test cache and routing behavior separately on the alpha if needed. [1.8.1](https://github.com/agentgateway/agentgateway/releases/tag/v1.8.1) remained the latest stable release at this review. |
| MCP Skills | The [19 December update](https://github.com/modelcontextprotocol/ext-skills/commit/1556add740cef9fb4322ee084f6ecaa4574fdece) refreshed the [implementation inventory](https://github.com/modelcontextprotocol/ext-skills/blob/main/docs/implementations.md) and added 45 entries. The commit changed only the inventory. | The extension's discovery, on-demand loading, and approval rules still govern the pilot. |

## Pilot acceptance

1. Record the deployed kagent, Substrate, and Agent Gateway versions, the approved DEV environment, and the catalog owner. Capture one clean invocation using the reviewed, pinned OCI skill as a baseline.
2. Use one instructions-only skill with a supporting Markdown file and one named disposable agent. Discover the server capability and list metadata without downloading files. Retain the server identity, skill URI, and approved manifest. Keep same-name skills from different servers distinct.
3. On `load_skill`, fetch `SKILL.md` from the originating server. Verify its byte size, digest, and frontmatter against the retained manifest before exposing it to the model. On `load_skill_resource`, fetch only the requested and approved supporting file from that same server and verify its size and digest. Capture the native tool calls, the catalog request trace, and the final invocation result.
4. Use synthetic cases to confirm that the host rejects mismatched content and a file outside the manifest. Confirm that a changed manifest requires fresh approval. Confirm that an unavailable catalog returns a clear error and that restoring the pinned OCI reference resumes the baseline.
5. Record whether the DEV catalog uses Entra and capture identity behavior separately. Keep credentials and target identifiers in workplace records. Keep script execution and grants outside this instructions-only pilot.

If a host integration is unavailable, a reviewed promotion job can package the approved catalog content as a digest-pinned OCI artifact. It provides central distribution with the stock loader. Record that result as an OCI delivery test. Native remote loading requires the invocation-time evidence above.
