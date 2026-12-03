# kagent v0.9.11 production exposure review

**Decision requested.** Assess a Go-only kagent v0.9.11 deployment on private AKS with approved PostgreSQL, the UI and bundled tools disabled, authenticated AgentGateway routes, and restricted network access.

1. Read the [policy and exposure summary](README.md), the [home-lab board review](KAGENT-V0.9.11-BOARD-REVIEW.md) and the [sanitized Wiz matrices](KAGENT-V0.9.11-WIZ-RISK-MATRICES.md). Green applies to the tested lab listener. Red indicates evidence or remediation is outstanding.
2. Follow the [AKS network and HTTP/2 runbook](AKS-CONTROLLER-CONTROLS.md). Start with read-only inventory. Render the policy templates using the actual AKS selectors, identities, and ports.
3. Return the running digests, effective access and protocol evidence, and a status for each finding. Use a change-approved nonproduction environment for policy rollout and connectivity checks. Keep workplace evidence inside the workplace.

**Board wording**

> kagent is planned for private AKS. Controller access is restricted to approved operators and workloads. Agents and MCP tools use authenticated AgentGateway routes with JWTs or Microsoft Entra workload identities. Those controls reduce exposure to unapproved callers. The home lab showed that the tested controller and Go agent listeners declined cleartext HTTP/2. Production approval depends on confirming that workload access, protocol, and egress controls apply to the deployed images.
