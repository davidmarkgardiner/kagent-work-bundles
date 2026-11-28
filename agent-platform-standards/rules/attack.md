# Attack control evidence

## ATK-001: A pass requires a control-specific decision

- **MUST:** A case MUST count as PASS only when a corresponding positive control succeeded and the observed response and correlated enforcement event identify the specified refusal on the intended target. A generic status code, timeout, configured policy or unrelated event is insufficient.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** agentgateway structured access logs, https://agentgateway.dev/docs/kubernetes/latest/documentation/observability/access-logs/, version 1.7.x, website commit `59af5f8b6e9e`, checked 2026-11-27 in SEC-016; Istio AuthorizationPolicy, https://istio.io/latest/docs/reference/config/security/authorization-policy/, API commit `97748e4cb005`, checked 2026-11-27 in MSH-002.
- **Specialist:** Kubernetes security and encryption

## ATK-002: Evidence reports exclude credential material

- **MUST:** Reports MUST exclude request headers, bearer tokens, issuer signing material, Kubernetes Secret values and raw log lines. Reviewers MUST check that any exported decision fields carry only the data needed to attribute the result.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** Kubernetes Secrets good practices, https://kubernetes.io/docs/concepts/security/secrets-good-practices/, Kubernetes v1.37, checked 2026-11-26 in SEC-001; OWASP MCP Top 10, https://owasp.org/www-project-mcp-top-10/, beta MCP01, checked 2026-11-27 in SEC-012.
- **Specialist:** Kubernetes security and encryption
