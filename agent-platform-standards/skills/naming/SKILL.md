---
name: naming
description: Use when you name or review the name of an agent, skill, tool server, MCP tool, namespace, secret reference, gateway route or declared gateway hostname. Applies the naming convention approved by David on 27 Nov 2026 and its offline check.
---

# Naming

David approved the [naming convention](../../naming/CONVENTION.md) on 27 Nov 2026.

## Never

- Never rename a deployed resource as a style fix.
- Never rewrite an upstream MCP tool name as a style fix.
- Never claim that a name grants anything: it does not enforce authorisation, isolation or TLS.

## Steps

1. Identify the kind of thing being named and its uniqueness scope (the namespace, object, tool server or list in which
   the name must not repeat).
2. Apply the matching rules:

   | Rule | Applies to |
   | --- | --- |
   | NAM-001 | Name syntax: every checked name, GitOps skill files included |
   | NAM-002 | No environment, version or vague words: every manifest name NAM-001 checks |
   | NAM-003 | Agent names, `uk8s-{purpose}-agent` |
   | NAM-004 | Skill names referenced in `Agent` and `AgentTemplate` manifests, `uk8s-{purpose}` |
   | NAM-005 | Tool server names, `uk8s-{purpose}-mcp` |
   | NAM-006 | MCP tool names in grants: keep the server's exact name |
   | NAM-007 | Namespaces: explicit, not `default`, not `kube-*` |
   | NAM-008 | Secret reference names, `{consumer}-{purpose}` |
   | NAM-009 | Gateway route names, `{backend}-route` or `{backend}-{purpose}-route` |
   | NAM-010 | Every checked name starts with `uk8s-` and a purpose: `uk8s-<purpose>` or `uk8s-<team>-<purpose>` |
   | NAM-011 | Declared `Gateway` and `HTTPRoute` hostnames: the literal `uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>` |

   The bundle's own skills under `skills/` are not covered by NAM-004 or NAM-010; REP-001 names them. The platform's
   GitOps skills, `examples/gitops/skills/<dir>/SKILL.md`, need the prefix on both the directory and the front-matter
   `name`. The prefix and the hostname template are local choices, not upstream requirements.

3. Run the check on the manifests, from the repository root:

   ```bash
   python3 tools/check_naming.py <PATH>
   ```

4. Read each finding. The line is `naming: <path>:<line>: <RULE-ID>: ...`, followed on the same line by the kind, field,
   name and reason. Exit code 0 means clean, 1 findings, and 2 a usage error, unreadable file or unsupported YAML.
   Documents without `apiVersion` and `kind`, block scalar names and placeholder manifest names are not checked, so a
   clean run does not cover them. A GitOps skill differs: only an empty or absent directory or front-matter `name` is
   skipped, and a placeholder-shaped value fails NAM-001. Hostnames differ: NAM-011 rejects a block scalar or a generic
   placeholder in a set hostname.
5. Return the proposed name, the rule and the reason. For a deployed resource or an upstream tool name, report the
   finding and leave the name as it is.

Good examples are in [naming/examples/](../../naming/examples/).
