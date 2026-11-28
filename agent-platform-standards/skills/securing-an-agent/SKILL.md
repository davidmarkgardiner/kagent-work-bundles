---
name: securing-an-agent
description: "Use when you create, change or review an agent's tool grants, credentials, egress or identity"
---

# Securing an agent

The rules are in [rules/security.md](../../rules/security.md). Controls marked `lab-proven` are lab results only and are
not claimed for the work cluster. This skill reviews manifests only and never changes a cluster.

## Steps

Start from `templates/agent/` (see its README): [the agent template](../../templates/agent/README.md).

1. Grant least-privilege tools. Each MCP binding names only the tools the job needs; an empty or omitted list fails
   (SEC-002). The gateway enforces the list again with `Allow` or `Require` rules on caller identity and
   `mcp.tool.name`; a `Deny` rule is not the control (SEC-003). Put high-impact tools in their own binding with
   `requireApproval: true` (SEC-014).

   ```yaml
   # Agent (fragment): tools listed by name
   apiVersion: api.kagent.dev/v1alpha3
   kind: Agent
   metadata:
     name: uk8s-grafana-evidence-agent
     namespace: <AGENT_NAMESPACE>
   spec:
     template:
       inline:
         tools:
           - mcp:
               server:
                 kind: RemoteMCPServer
                 name: uk8s-grafana-observability-mcp
               tools:
                 - list_datasources
                 - query_loki_logs
   ```

   The field layout of the next example, and of the one in step 3, was not checked against the installed CRDs. Check it
   against them before use. It shows one allow expression, for one tool and one caller.

   ```yaml
   # Illustrative shape, not validated against the CRD.
   apiVersion: agentgateway.dev/v1alpha1
   kind: AgentgatewayPolicy
   metadata:
     name: uk8s-grafana-observability-mcp-tools
     namespace: <AGENT_NAMESPACE>
   spec:
     targetRefs:
       - group: agentgateway.dev
         kind: AgentgatewayBackend
         name: <MCP_SERVER_NAME>
     backend:
       mcp:
         authorization:
           action: Allow
           policy:
             matchExpressions:
               - 'jwt.sub == "<CALLER_SUBJECT>" && mcp.tool.name == "list_datasources"'
   ```

2. Keep credentials out of the sandbox. Runtime and `Harness` `env` hold literal non-secret values only (SEC-004). The
   agent references a scoped gateway credential or `actorJwt`, and the gateway holds the provider key from a Secret
   (SEC-005), never an inline `key`. No `tokenPassthrough` (SEC-012). Every secret is a reference, never a value
   (SEC-001). Images are pinned by digest (SEC-013).

3. Send egress only through the gateway. Model and tool server URLs are gateway routes, every referenced `EgressPolicy`
   names gateway origins only, and the namespace has a default-deny NetworkPolicy on a CNI that enforces it (SEC-006).
   Mesh egress settings alone are not a boundary (MSH-007).

   ```yaml
   # Illustrative shape, not validated against the CRD.
   apiVersion: api.kagent.dev/v1alpha3
   kind: EgressPolicy
   metadata:
     name: uk8s-gateway-only
     namespace: <AGENT_NAMESPACE>
   spec:
     destinations:
       - origin: <GATEWAY_ORIGIN>
   ```

4. Give each agent its own identity. Grants name that agent only, and agents with different egress or credential needs
   run in different namespaces (SEC-007). Agent routes require a `Strict` JWT (never `Optional` or `Permissive`) from a
   pinned issuer and remote JWKS, with a route-specific audience and listed subjects (SEC-008). Mesh `ALLOW` rules name
   exact principals (MSH-003). Routes have per-caller rate limits and model routes a token budget (SEC-015), and the
   gateway logs every call and decision outside the agent namespace (SEC-016).

5. Check the platform guards. Only the gateway and listed platform callers reach the kagent controller (SEC-009), and
   the controller does not run with `auth.mode: insecure` (SEC-017). Namespaces enforce restricted Pod Security; a
   namespace running Substrate workers is a recorded exception with owner, expiry and compensating controls (SEC-010).
   Roles have no wildcard, escalating, Secret-reading or token-minting RBAC unless the review records why (SEC-011), and
   agent identities cannot write agent configuration (SEC-018).

6. Report each rule as met, broken or unknown, with the file and line, and the rule's lab status from its `Status` and
   `Lab evidence`, including the versions the lab ran. Use unknown when the manifests do not show it.
