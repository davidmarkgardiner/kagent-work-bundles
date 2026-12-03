# Work agent handoff for kagent v0.9.10 production exposure

Run a short **read-only review** of the named work cluster. Return a one-page assessment of the three exposure areas below. Identify the evidence that supports approval, the remaining risks, and the smallest mitigation for each open item.

## Scope and starting point

The candidate deployment uses the **v0.9.10 controller and slim Go ADK runtime**, backed by an approved PostgreSQL deployment or service. v0.9.10 defaults ordinary declarative agents to Python. Confirm the rendered or running runtime, including controller-generated pods and init containers. The intended environment is private, UI-free, and egress-restricted. Agents and external MCP services are intended to communicate through AgentGateway. Confirm which of those controls apply to the named workloads.

Use the authorized kubeconfig and named namespaces. Keep assessment evidence within the workplace. Print or record only the metadata needed for the decision. Avoid reading Secret objects, raw environment variables, complete Helm values, or application payloads. Use configuration, existing operational evidence, and approved scan results. Run no exploit tests, active port scans, or workload changes.

## 1. Controller and Go ADK HTTP/2 exposure

Both published core images matched **CVE-2026-78663 / GO-2026-6612** in a Linux amd64 Grype scan. It is a Go HTTP/2 server availability issue. The tagged kagent controller and Go ADK use standard plaintext HTTP listeners without explicit cleartext HTTP/2 enablement. That supports an HTTP/1.1-only applicability case for the published configuration. [Go advisory](https://pkg.go.dev/vuln/GO-2026-6612) · [Controller listener](https://github.com/kagent-dev/kagent/blob/v0.9.10/go/core/internal/httpserver/server.go#L117-L144) · [Go ADK listener](https://github.com/kagent-dev/kagent/blob/v0.9.10/go/adk/pkg/a2a/server/server.go#L61-L86)

- Match the running controller and agent digests, including the platform manifest that the runtime actually selected. Check the bank's scanner for those digests.
- Review listener configuration and effective gateway or mesh **upstream protocol**. Include internal Services, direct paths to the backends, sidecars, TLS termination, and any cleartext HTTP/2 opt-in. Edge HTTP/2 may terminate at the gateway while the kagent backend receives HTTP/1.1. A successful ordinary HTTP/1.1 request establishes that one request used HTTP/1.1. Use listener configuration or existing trusted operational evidence to establish the supported backend protocol set.
- If evidence confirms every relevant affected backend path is HTTP/1.1 only, report **feature inapplicable** for this CVE. If an affected HTTP/2 server is reachable, report **open** and recommend disabling backend HTTP/2 where safe or deploying a verified patched digest. Record **unverified** if the backend protocol remains unknown.
- Carry the separate High gRPC-Go availability finding, **CVE-2026-84304**, if the actual digests match it. Assess whether the affected gRPC server runs and is reachable. Use the same digest and application-role evidence. [gRPC-Go advisory](https://github.com/grpc/grpc-go/security/advisories/GHSA-vp52-pcj8-j9qc)

## 2. Authentication, gateway enforcement, and UI

- Verify the effective controller authentication mode. The v0.9.10 default is `unsecure`. If a validating proxy is used, confirm that it authenticates the intended principals and that the backend only admits the approved proxy or caller paths. Review controller/API and agent/MCP paths separately. Report a reachable controller with insecure authentication as a release blocker when untrusted callers can reach it. [Tagged chart defaults](https://github.com/kagent-dev/kagent/blob/v0.9.10/helm/kagent/values.yaml)
- For agent and MCP routes, inspect the running AgentGateway version, route attachments and readiness, required authentication, allowed identities, and tool policy. Check effective backend ingress and existing policy verdicts for direct Service or pod access. Review egress enforcement for the selected workloads and their permitted DNS, database, model, gateway, and Kubernetes API dependencies. Report the actual access evidence or the gap. Private networking reduces public reachability. Authenticated ingress and backend isolation determine which internal workloads can use the service. [AgentGateway tool access](https://agentgateway.dev/docs/kubernetes/latest/documentation/mcp/tool-access/) · [Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- Verify zero running UI pods, no ready UI endpoints, and no alternate active UI backend. A retained UI Service can be expected when the Deployment is scaled to zero. Record **component absent** for UI-only CVEs when evidence covers the serving paths. If the UI is running, identify the digest, routes, and applicable NGINX advisories. [NGINX advisories](https://nginx.org/en/security_advisories.html)
- Check that bundled MCP servers and the Python, full Go, and skills-init images are absent from the scoped workload. If an optional image runs, scan its digest and review that component separately. The reviewed Python, full Go, and skills-init images each matched the known-exploited Brotli CVE-2026-111497. Egress controls still allow inputs from approved peers and files. [Brotli advisory](https://www.cyber.gc.ca/en/alerts-advisories/al26-027-critical-vulnerability-impacting-google-brotli-cve-2026-111497)

## 3. PostgreSQL

Identify the actual service and its owner. For an imported container image, record the **deployed digest, approval record, and current scan** from the bank's registry or security service. For a managed service, use its patch and approval evidence. Verify the bundled evaluation database is absent, production database connections are authenticated and encrypted, and only approved clients can reach it. Keep the database item open if approval, patch status, or isolation is missing. [v0.9.10 database settings](https://github.com/kagent-dev/kagent/blob/v0.9.10/helm/kagent/values.yaml) · [v0.9 release notes](https://kagent.dev/docs/kagent/0.x/resources/release-notes/)

## Read-only collection examples

Fill in the context and namespace inside the work environment. Repeat for each explicitly approved agent, gateway, or database namespace as applicable. These commands write no resources. A denied read is an evidence gap.

```sh
KAGENT_REVIEW_CONTEXT='<approved-context>'
KAGENT_REVIEW_NAMESPACE='<approved-namespace>'

kread() {
  kubectl --context "$KAGENT_REVIEW_CONTEXT"     --namespace "$KAGENT_REVIEW_NAMESPACE" --request-timeout=15s "$@"
}

kread get deployments,statefulsets
kread get pods -o custom-columns='POD:.metadata.name,NODE:.spec.nodeName,IMAGE:.spec.containers[*].image,IMAGE_ID:.status.containerStatuses[*].imageID,INIT:.spec.initContainers[*].image,INIT_ID:.status.initContainerStatuses[*].imageID'
kread get svc,endpointslices,networkpolicy
kread api-resources --verbs=list -o name
```

Use discovery to select the installed Agent, Gateway, Route, and CNI policy resource types. Review only named resources with the matching GitOps overlay, effective policy, and any existing access evidence. Retain the work cluster details internally.

## Prior public image evidence

Published Linux amd64 image scans on 3 December 2026 used Grype 0.122.1 and its 06:27 UTC vulnerability database. These records are a comparison baseline. Query the approved scanner for the actual work digest and platform. A scan reports dependency matches, while the listener and traffic evidence establish applicability.

| Image | Scanned Linux amd64 manifest | Unique Critical matches |
|---|---|---:|
| `ghcr.io/kagent-dev/kagent/controller:0.9.10` | `sha256:2cf0068d0a469ac761f8167f01e7ad71e7372ee4f277290ce8bdbdbb49e5232b` | 1 |
| `ghcr.io/kagent-dev/kagent/golang-adk:0.9.10` | `sha256:4a38959475c7f89fda667f854884522f03018102763e11162847af0291129a6c` | 1 |

The one Critical match in each image is the **same Go advisory**. The optional Python app, full Go ADK, and skills-init images matched 24, 17, and 24 Critical advisory IDs respectively. The scanned bundled PostgreSQL image matched 22. These counts apply to the reviewed public digests. [v0.9.10 release](https://github.com/kagent-dev/kagent/releases/tag/v0.9.10) · [Tagged runtime default](https://github.com/kagent-dev/kagent/blob/v0.9.10/go/api/v1alpha2/agent_types.go#L272-L282)

## Return this assessment

| Item | Status | Workplace evidence reference | Residual risk and next action |
|---|---|---|---|
| Controller and agent image digests, runtime and backend protocol |  |  |  |
| Controller authentication, AgentGateway policy, and effective ingress and egress |  |  |  |
| UI, bundled MCP, and optional image presence |  |  |  |
| PostgreSQL digest or provider evidence, patch approval, and access controls |  |  |  |

Use **fixed**, **component absent**, **feature inapplicable**, **mitigated pending patch**, **open**, or **unverified**. If exposure remains, name the affected digest, route or listener, the control to change, and the evidence needed to close it. Finish with the production decision you can defend from the returned evidence.
