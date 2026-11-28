# kagent 0.9 secure reference

Synthetic static configuration for offline comparison in TEST mode, not install instructions or a runtime receipt.
David approved the [naming convention](../../naming/CONVENTION.md) on 27 Nov 2026. See the [profile](../../profiles/kagent-0.9/README.md).

Deployment-backed Agent with a dedicated ServiceAccount and automount disabled. The model references a scoped gateway Secret, never the upstream provider key. This is not sandbox isolation or Substrate credential injection.

The namespace asks for Restricted Pod Security; admission of the complete workload and sidecar is unknown.
NetworkPolicy and mesh selectors express limited gateway, DNS and caller access; their effective enforcement depends
on the CNI, workload labels and other additive policies. STRICT peer authentication can be overridden by a more specific
policy or an older namespace-wide policy; static configuration does not prove the selected policy or observed mTLS.
The gateway policy targets the route, separates Strict JWT validation from an allowlisted subject authorization, and
sets issuer, route audience and JWKS placeholders. Backend TLS declares a hostname and CA reference; the actual peer,
certificate validation, gateway enforcement, controller reachability and tool-level authorization remain unverified.
A separate gateway MCP Allow policy binds the approved agent subject and the named tools; its actual backend attachment and enforcement remain unknown. The controller ingress policy is limited to the selected controller pods and gateway identity where that controller is in the illustrated namespace; its real namespace, labels, platform callers and other additive policies must be reviewed. The reference does not prove egress enforcement, DNS labels, gateway routing or workload reachability. No secret values are included. Each placeholder is a value to decide outside this repository; no actual deployment has
been demonstrated. Kubernetes/mesh equivalents do not prove sandbox isolation.

Sources: [kagent v0.9.0](https://github.com/kagent-dev/kagent/tree/v0.9.0),
[agentgateway v1.7.0 policy types](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go),
[authorization type](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/rbac.go),
[Kubernetes documentation commit 61712ddb6196](https://github.com/kubernetes/website/tree/61712ddb6196/content/en/docs),
[Istio 1.31.4 PeerAuthentication](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto)
and [policy selection](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go),
[Gateway API v1.7.0](https://github.com/kubernetes-sigs/gateway-api/tree/v1.7.0/apis); checked 2026-11-27.
Evidence: upstream-recommended, work-unverified. Specialists: kagent, Substrate and agentgateway; Kubernetes security and
encryption; Istio and mesh; GitOps and naming.
