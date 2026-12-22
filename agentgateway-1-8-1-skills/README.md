# Agent Gateway v1.8.1 and MCP-delivered kagent skills

Start with the [work-agent prompt](WORK-AGENT-PROMPT.md) and the [kagent 1.1 MCP Skills pilot](MCP-SKILLS-PILOT.md). The [22 December rerun](evidence/2026-12-22-rerun.md) records the fresh checks.

[Work-agent prompt](WORK-AGENT-PROMPT.md) · [Flux rollout receipt](evidence/flux-rehearsal.txt) · [Managed Agent invocation receipt](evidence/kagent-invocation.md) · [Agent manifest](examples/agent.yaml)

## What the lab proved

On 1 December 2026 a disposable kind cluster with Kubernetes v1.35.0 and Gateway API v1.6.2 reconciled **v1.7.0 → v1.8.1 → v1.7.0**. Flux managed the CRD and controller charts using OCIRepository and HelmRelease resources. At each phase, the controller and generated proxy ran the intended images, the route and policy were accepted, and the authorized client retrieved the MCP incident fixture. Missing token and wrong audience returned 401. Missing role and same-role sibling returned 403. The allowed tool reached the backend once per phase and the forbidden tool never reached it. The four Agent Gateway CRD UIDs and storage versions persisted.

The first baseline used a plain Service backend and tool discovery still listed both fixture tools. The successful three-phase run used an explicit MCP AgentgatewayBackend. Use platform-approved MCP routing and include tool discovery, a permitted call and a forbidden-call backend check in acceptance.

A separate **v1.8.1 standalone gateway** forwarded MCP Skills discovery and retrieval for one reviewed [Grafana Chaos Incident Triage skill](https://github.com/davidmarkgardiner/kagent-public/blob/40e61c7df6622e38b3fce761bcc433b0d9836228/agents/skills/grafana-chaos-incident-triage/SKILL.md). The fetcher checked the returned bytes against the catalog digest **and** the reviewed SHA-256. A declarative kagent **v0.10.1 Python Agent** mounted those exact bytes from an immutable ConfigMap. Its native `skills` tool returned the full instructions to an in-cluster deterministic model fixture during an A2A invocation.

## How to wire the skill

```text
Reviewed SKILL.md
  → MCP skill catalog → Agent Gateway v1.8.1
  → controlled fetch and digest verification → immutable ConfigMap
  → Agent's read-only /skills mount → native skills tool during invocation
```

1. Serve approved skills through a Skills-capable MCP catalog. Use `server/discover` to confirm the extension, `skills/list` to find the approved skill, `skills/get` to obtain its manifest, and `resources/read` to fetch each approved file. Use an independently reviewed digest or approved release record to authorize the content. Check paths, sizes and hashes before staging files.
2. For this one-file example, create an immutable ConfigMap named `mcp-skill-564df2daaeb0` in the Agent's namespace with a key named `SKILL.md`. The verified SHA-256 in the receipt identifies the exact file. For a different reviewed revision, create a new ConfigMap and update the Agent reference through its owner.
3. Use the [Agent example](examples/agent.yaml) to mount the file at `/skills/grafana-chaos-incident-triage/SKILL.md` with `KAGENT_SKILLS_FOLDER=/skills`. Resolve `skills-rehearsal` to the approved ModelConfig in the Agent's namespace. This uses v0.10.1 deployment customization. Confirm the target API and runtime before adopting the example.
4. Read back the Pod mount and digest, invoke the Agent, and verify the runtime's tool call and result. The lab fixture returned a success marker only after it saw the full reviewed file in a tool-result message.

The fetch happened **before deployment**. The lab did not prove native remote activation, automatic refresh, kagent 1.x on Substrate, Entra-protected skill delivery, or workplace runtime. The Flux proof used synthetic JWTs and a test backend. The skills proof used a local model fixture and separate standalone gateway. Reading a skill delivers instructions. Tool and command execution remain governed by the agent runtime and workload policy.

For the Flux rollout, target [v1.8.1](https://github.com/agentgateway/agentgateway/releases/tag/v1.8.1), whose CRD chart packaging fixes the [v1.8.0 Flux install issue](https://github.com/agentgateway/agentgateway/issues/4616). For discovery and file integrity details, see the [MCP Skills specification](https://skills.extensions.modelcontextprotocol.io/specification/beta/skills).
