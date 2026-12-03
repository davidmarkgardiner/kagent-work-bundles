# kagent v0.9.11 production exposure review

**Decision requested.** Assess a Go-only kagent v0.9.11 deployment on private AKS with approved PostgreSQL, the UI and bundled tools disabled, authenticated AgentGateway routes, and restricted network access.

1. Read the [policy and exposure summary](README.md), the [home-lab board review](KAGENT-V0.9.11-BOARD-REVIEW.md) and the [sanitized Wiz matrices](KAGENT-V0.9.11-WIZ-RISK-MATRICES.md). Green applies to the tested lab listener. Red indicates evidence or remediation is outstanding.
2. Follow the [AKS network and HTTP/2 runbook](AKS-CONTROLLER-CONTROLS.md). Start with read-only inventory. Render the policy templates using the actual AKS selectors, identities, and ports.
3. Return the running digests, effective access and protocol evidence, and a status for each finding. Use a change-approved nonproduction environment for policy rollout and connectivity checks. Keep workplace evidence inside the workplace.

For the next release, use the [v1.0.1 upgrade comparison](KAGENT-V1.0.1-UPGRADE-COVERAGE.md) to rescan the proposed imports and account for Substrate dependencies.

## Live cluster checks for the work agent

**Design to confirm.** Agents reach only approved tools through AgentGateway, including MCP tools. Agent and tool routes use JWTs or Microsoft Entra workload identities. Treat this as the intended design until you have evidence from the deployed policies and routes.

1. **Confirm the gateway is the only tool path.** Inventory the effective pod egress, gateway routes and backend ingress. In an approved nonproduction cluster, use ordinary requests to confirm an approved agent can call an approved tool via AgentGateway, a direct tool connection is denied, and an authenticated caller without tool permission is denied.
2. **Confirm who controls the final destination.** Identify where the gateway or client chooses the MCP backend and whether caller input can change it. Check whether redirects are followed. If they are, verify that every new destination is checked against the same approved destination policy before connecting. If redirects are unsupported or disabled, record the effective setting and where it is enforced. Use an approved synthetic backend if a connectivity check is needed. Keep CVE-2026-39821 open until the applicable paths are verified or the running images are patched.
3. **Confirm controller isolation and HTTP/2 status.** Check the installed image digests and prove that approved controller and Go agent traffic works, unrelated pods are denied, and the application-facing listeners and gateway upstream connections do not accept HTTP/2 where the mitigation is claimed. Record any alternate listeners.
4. **Return a short evidence table.** For each check, report Passed, Failed, or Unverified with the image digest, policy or route revision, and a brief result. Map results back to the Wiz rows. Start with read-only inspection on the live cluster. Use a change-approved nonproduction cluster for active checks or rollout.

**Board wording**

> kagent is planned for private AKS. Controller access is restricted to approved operators and workloads. Agents and MCP tools use authenticated AgentGateway routes with JWTs or Microsoft Entra workload identities. Those controls reduce exposure to unapproved callers. The home lab showed that the tested controller and Go agent listeners declined cleartext HTTP/2. Production approval depends on confirming that workload access, protocol, and egress controls apply to the deployed images.
