# Agent stack

## STK-001: Prove a stack release end to end

- **MUST:** the release owner MUST run the Helm hooks against the installed release and record a successful model answer, MCP discovery for every active catalog tool server and an A2A task with evidence of a real tool invocation.
- **Check:** Reviewer: kagent, Substrate and agentgateway
- **Specialist:** kagent, Substrate and agentgateway
- **Status:** work-unverified
- **Source:** Helm chart tests, https://helm.sh/docs/topics/chart_tests/, Helm v3, design reference checked 2026-11-28.

## STK-002: Admit reviewed catalog grants

- **MUST:** catalog maintainers MUST pin and review skill sources and tool and model definitions, restrict catalog writes to platform maintainers and reject SecureAgent selections outside the approved catalog and grant matrix.
- **Check:** Reviewer: Kubernetes security and encryption
- **Specialist:** Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** Kubernetes ValidatingAdmissionPolicy parameter resources, https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/, Kubernetes v1.37, design reference checked 2026-11-28.

## STK-003: Verify the provisioned agent

- **MUST:** agent provisioning MUST expose a self-test result tied to the agent configuration and show a successful A2A answer with a granted tool call before the platform reports the configuration ready.
- **Check:** Reviewer: kagent, Substrate and agentgateway
- **Specialist:** kagent, Substrate and agentgateway
- **Status:** work-unverified
- **Source:** Agent2Agent protocol SendMessage, https://a2a-protocol.org/latest/specification/, A2A v1.0, design reference checked 2026-11-28.

## STK-004: Verify application identity at both gateways

- **MUST:** the public listener MUST use HTTPS and require a verified application JWT at the dedicated Istio ingress, originate verified TLS to agentgateway and preserve the token for route-specific caller and audience checks.
- **Check:** Reviewer: Istio and mesh
- **Specialist:** Istio and mesh
- **Status:** work-unverified
- **Source:** Istio RequestAuthentication and security best practices, https://istio.io/latest/docs/ops/best-practices/security/, Istio v1.31, design reference checked 2026-11-28.

## STK-005: Disable and observe each agent

- **MUST:** operators MUST be able to deny new inbound and tool traffic per agent and scale its Substrate WorkerPool to zero. The platform MUST correlate gateway request and MCP metrics, trace spans and authorization decisions by namespaced agent route.
- **Check:** Reviewer: kagent, Substrate and agentgateway
- **Specialist:** kagent, Substrate and agentgateway
- **Status:** work-unverified
- **Source:** agentgateway release, https://github.com/agentgateway/agentgateway/releases/tag/v1.7.0, v1.7.0, design reference checked 2026-11-28.
