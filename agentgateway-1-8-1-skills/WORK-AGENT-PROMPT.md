# Work-agent prompt

Review the [Agent Gateway v1.8.1 and MCP skills bundle](README.md) against the current workplace GitOps and kagent configuration. Start with the two lab receipts. Report the actual controller, proxy, CRD and kagent runtime versions in scope. Check the supported Gateway API version, chart and image availability through the approved supply chain, and the existing release owner.

For an approved DEV upgrade, begin with v1.8.1 and the existing policy and route baseline. Use the approved GitOps path. Verify CRDs, controller and generated proxies separately, then test authenticated MCP discovery, the permitted call and expected denials with backend evidence. Capture rollback inputs and rehearse recovery where approved.

For skills, read the [22 December rerun](evidence/2026-12-22-rerun.md) and follow the [kagent 1.1 MCP Skills pilot](MCP-SKILLS-PILOT.md). Compare the installed Agent API and runtime with the upstream release. Record how a pinned OCI skill loads on the target and identify where an MCP-backed implementation would hook into the three model-facing skill tools. Replay the acceptance checks in an authorized disposable DEV environment. Return the exact runtime and catalog evidence, the OCI rollback result, and any unresolved gate. Keep sensitive target values in approved workplace records.
