# Istio mesh rules

These rules cover the managed AKS Istio add-on used by the work platform and open-source Istio used by the lab and the
later replica; each rule says which in `Applies to`. MSH-009 and MSH-010 come from the 2026-11-27 research sweep
([docs/RESEARCH.md](../docs/RESEARCH.md)). Nothing here is shown on the work cluster. The `2026-11-27` date in
each `Source` is that of the planning read recorded in
`specs/agent-platform-standards-s3.md` and is not a claim of a later re-check.

## MSH-001: STRICT mutual TLS

- **MUST:** every namespace that runs agents, gateways or tool servers in the mesh MUST be covered by a `PeerAuthentication` with `mtls.mode: STRICT` (mesh-wide in the root namespace, or namespace-wide). `PERMISSIVE` is allowed only during a migration recorded with an end date, and `DISABLE` never.
- **Why:** In `PERMISSIVE` mode a service also accepts plaintext, and no authentication or authorization checks are performed for plaintext traffic by default.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for what it cannot see
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** Istio API PeerAuthentication reference, https://istio.io/latest/docs/reference/config/security/peer_authentication/, `istio/api` `release-1.32`, commit `97748e4cb005`, checked 2026-11-27 (`STRICT` "Connection is an mTLS tunnel (TLS with client cert must be presented)"; `DISABLE` "Connection is not tunneled"; "PeerAuthentication policies with workload selectors are ignored when deployed in the root namespace."); Istio "Mutual TLS Migration", https://istio.io/latest/docs/tasks/security/authentication/mtls-migration/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("When `PERMISSIVE` mode is enabled, a service can accept both plaintext and mutual TLS traffic"; "when configured with `PERMISSIVE` mode, no authentication or authorization checks will be performed for plaintext traffic by default."); Istio "Security Best Practices", https://istio.io/latest/docs/ops/best-practices/security/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("It is recommended to migrate to strict mode when possible").
- **Lab evidence:** proven: on open-source Istio 1.31.4 a STRICT policy reset a client outside the mesh, PERMISSIVE accepted it, and an in-mesh client succeeded over mTLS (kind, Kubernetes 1.37.0). (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-002: Default-deny authorization

- **MUST:** every namespace that runs agents, gateways or tool servers in the mesh MUST have an `allow-nothing` `AuthorizationPolicy` (empty `spec`), and traffic is allowed only by `ALLOW` policies that use positive matching.
- **Why:** A request to a workload with no `ALLOW` policy is allowed unless something denies it, and `allow-nothing` makes denial the default.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for what it cannot see
- **Status:** upstream-recommended, work-unverified
- **Source:** Istio API AuthorizationPolicy reference, https://istio.io/latest/docs/reference/config/security/authorization-policy/, `istio/api` `release-1.32`, commit `97748e4cb005`, checked 2026-11-27 ("3. If there are no ALLOW policies for the workload, allow the request. 4. If any of the ALLOW policies match the request, allow the request. 5. Deny the request."; the `allow-nothing` example has `spec: {}`); Istio "Security Best Practices", https://istio.io/latest/docs/ops/best-practices/security/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("the authorization policy named `allow-nothing` makes sure all traffic is denied by default"; "Use the `ALLOW-with-positive-matching` or `DENY-with-negative-matching` patterns whenever possible").
- **Lab evidence:** not proven: shown on the factory lab on 2026-11-27 but not yet published at an https URL (evidence/mesh-tls.md in this repository; BACKLOG.md, Replica): with `uk8s-allow-nothing` in place, a meshed caller that is not the gateway got 403 from the agent `uk8s-hello`, both MCP tool servers and a Substrate gVisor worker's sidecar port; on 2026-11-28 admission refused deleting `uk8s-allow-nothing` or turning it into a DENY that matches nothing (server-side dry runs, evidence/review-fix-admission.md). Earlier: not proven: no lab receipt tested an AuthorizationPolicy. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-003: Callers named by workload identity

- **MUST:** every `ALLOW` rule for an agent, gateway or tool server MUST name exact caller principals `<TRUST_DOMAIN>/ns/<AGENT_NAMESPACE>/sa/<SERVICE_ACCOUNT>`, never `*` or a namespace-only source. It depends on MSH-001, because principals need mTLS.
- **Why:** Matching on principals requires mTLS, so a caller can be named by workload identity only where mTLS is enabled.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for what it cannot see
- **Status:** upstream-recommended, work-unverified
- **Source:** Istio API AuthorizationPolicy reference, https://istio.io/latest/docs/reference/config/security/authorization-policy/, `istio/api` `release-1.32`, commit `97748e4cb005`, checked 2026-11-27 (`principals`: "This field requires mTLS enabled").
- **Lab evidence:** not proven: shown on the factory lab on 2026-11-27 but not yet published at an https URL (evidence/mesh-tls.md in this repository; BACKLOG.md, Replica): ALLOW rules naming only the gateway principal let the gateway reach `uk8s-hello` and both tool servers over mTLS (destination sidecar counters for `cluster.local/ns/<GATEWAY_NAMESPACE>/sa/<GATEWAY_SERVICE_ACCOUNT>`) while every other meshed identity got 403; on 2026-11-28 admission refused ALLOW rules with namespace-only sources in uk8s-* namespaces and any ALLOW policy in the mesh root (server-side dry runs, evidence/review-fix-admission.md). Earlier: the lab saw the expected workload identities in mTLS telemetry but never enforced a policy on them. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-004: Sidecar data plane

- **MUST:** manifests for the work platform MUST use sidecar mode and MUST NOT use ambient labels (`istio.io/dataplane-mode: ambient`, `istio.io/use-waypoint`), because the add-on does not support ambient. The replica uses sidecar mode too so that it matches.
- **Why:** The AKS add-on does not support ambient mode, and a replica in another data plane mode would not match the work platform.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for what it cannot see
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** Microsoft Learn "Istio-based service mesh add-on for AKS", https://learn.microsoft.com/en-us/azure/aks/istio-about, page updated 2026-11-20, checked 2026-11-27 ("The add-on doesn't yet support the sidecar-less Ambient mode."); Istio ambient "Add workloads to the mesh", https://istio.io/latest/docs/ambient/usage/add-workloads/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("add the label `istio.io/dataplane-mode=ambient`").
- **Lab evidence:** proven: the lab ran open-source Istio 1.31.4 in sidecar mode, and a STRICT destination received mTLS from in-mesh clients and from agentgateway 1.7.0's Istio integration (kind, Kubernetes 1.37.0, kagent 1.0.1). (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-005: Revision label on the add-on

- **MUST:** a mesh namespace for the add-on MUST carry `istio.io/rev: <ASM_REVISION>` and MUST NOT carry `istio-injection`, and no namespace carries both sidecar and ambient labels.
- **Why:** On the add-on the revision label is required and the default `istio-injection=enabled` label makes sidecar injection skip the namespace.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for what it cannot see, including that `<ASM_REVISION>` is supported (MSH-006)
- **Status:** upstream-recommended, work-unverified
- **Source:** Microsoft Learn "Deploy the Istio-based service mesh add-on", https://learn.microsoft.com/en-us/azure/aks/istio-deploy-addon, page updated 2026-09-09, checked 2026-11-27 ("Explicit versioning matching the control plane revision (ex: `istio.io/rev=asm-1-24`) is required." "The default `istio-injection=enabled` label will not work and will cause the sidecar injection to skip the namespace for the add-on."); Istio "Installing the Sidecar", https://istio.io/latest/docs/setup/additional-setup/sidecar-injection/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("If the `istio-injection` label and the `istio.io/rev` label are both present on the same namespace, the `istio-injection` label will take precedence."); Istio ambient "Add workloads to the mesh", https://istio.io/latest/docs/ambient/usage/add-workloads/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("for each namespace, it either has the label for sidecar injection (`istio-injection=enabled`) or for ambient mode (`istio.io/dataplane-mode=ambient`), but never both.").
- **Lab evidence:** not proven: the lab used the istio-injection label, so the revision label was not exercised. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** AKS Istio add-on
- **Specialist:** Istio and mesh

## MSH-006: Supported add-on revision and matching replica

- **MUST:** `<ASM_REVISION>` MUST be on Microsoft's supported list on the check date (asm-1-29, asm-1-30 and asm-1-31 on 2026-11-27), and the replica's open-source Istio MUST be the same minor as the newest supported revision, with that pin recorded in `versions.lock.json` with the reason.
- **Why:** Add-on revisions reach end of life, and the replica should stand in for a supported one, although matching `asm-1-NN` to upstream Istio 1.NN is an inference that the support page does not state.
- **Check:** the `versions` check in `tools/check_bundle.py` (an older pin needs a reason); Reviewer: Upstream researcher
- **Status:** upstream-recommended, work-unverified
- **Source:** Microsoft Learn "Istio add-on support policy", https://learn.microsoft.com/en-us/azure/aks/istio-support-policy, page updated 2026-10-27, checked 2026-11-27 ("At any given time, at least two revisions of the Istio-based service mesh add-on are supported."; asm-1-28 end of life "Aug 2026", asm-1-29 "~Dec 2026 (expected)", asm-1-30 "~Jan 2027 (expected)", asm-1-31 "~Mar 2027 (expected)"); Microsoft Learn "Upgrade the Istio add-on", https://learn.microsoft.com/en-us/azure/aks/istio-upgrade, page updated 2026-09-17, checked 2026-11-27 ("A canary upgrade means the 1.24 control plane is deployed alongside the 1.23 control plane"; "Relabeling doesn't affect your workloads until they're restarted."); GitHub releases (non-draft, non-prerelease), https://github.com/istio/istio/releases/tag/1.31.4, tag `1.31.4` released 2026-11-06, newest stable 1.32.0 (2026-11-09), checked 2026-11-27.
- **Lab evidence:** not proven: no lab ran the add-on. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-007: Mesh egress settings are not an egress boundary

- **MUST:** a design MUST NOT rely on `outboundTrafficPolicy: REGISTRY_ONLY` or sidecar capture alone to keep traffic on approved paths. Egress is also enforced by NetworkPolicy on a CNI that enforces it, and for agents by `SEC-006`.
- **Why:** Istio does not capture all traffic unconditionally, so its egress settings are best-effort rather than a security boundary.
- **Check:** Reviewer: Istio and mesh
- **Status:** upstream-recommended, work-unverified
- **Source:** Istio "Security Best Practices", https://istio.io/latest/docs/ops/best-practices/security/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("it is not secure to rely on all traffic being captured unconditionally by Istio"; REGISTRY_ONLY "is not a strong security boundary as mentioned above, and should be considered best-effort"; "When combined with a Network Policy, you can enforce all traffic, or some subset, goes through the egress gateway."); Kubernetes "Network Policies", https://kubernetes.io/docs/concepts/services-networking/network-policies/, Kubernetes v1.37 documentation, `kubernetes/website` commit `61712ddb6196`, checked 2026-11-27 ("Creating a NetworkPolicy resource without a controller that implements it will have no effect."); Microsoft Learn "Deploy an Istio egress gateway", https://learn.microsoft.com/en-us/azure/aks/istio-deploy-egress, page updated 2026-06-25, checked 2026-11-27 ("you should set the Istio `outboundTrafficPolicy.mode` to `REGISTRY_ONLY`"; "the Istio add-on egress gateway isn't supported on Pod Subnet clusters").
- **Lab evidence:** not proven: the lab did not establish NetworkPolicy enforcement. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-008: Workloads outside the mesh are listed

- **MUST:** every workload in an agent namespace MUST be either in the mesh or listed in the agent's review as outside it, with how each of its connections is protected. Substrate workers and actors are never assumed to be in the mesh.
- **Why:** Mesh capture cannot be relied on to protect every connection, so what sits outside the mesh has to be visible together with its protection.
- **Check:** Reviewer: Istio and mesh
- **Status:** work-unverified
- **Source:** Istio "Security Best Practices", https://istio.io/latest/docs/ops/best-practices/security/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("it is not secure to rely on all traffic being captured unconditionally by Istio"); Bundle `agent-security-lab` receipt, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit `7a0401b6d676`, checked 2026-11-27 (Substrate workers were kept out of the mesh; a sidecar on the Substrate egress gateway failed readiness and was rolled back).
- **Lab evidence:** not proven: no check enforces the list. On 2026-11-27 the factory lab put the Substrate gVisor workers in the mesh with a sidecar (evidence/mesh-tls.md) and listed what stays outside: the worker's atunnel ports 443 and 8443 (Substrate's own mutual TLS from its router), the kagent controller (plain HTTP from the gateway) and the JWKS fetch by the agentgateway controller (plain HTTP, NetworkPolicy only). Earlier: the lab kept Substrate workers out of the mesh on purpose, and a sidecar on the Substrate egress gateway failed readiness and was rolled back. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-009: Request authentication is paired with a token requirement

- **MUST:** a `RequestAuthentication` MUST be paired with an `ALLOW` `AuthorizationPolicy` whose sources name `requestPrincipals` (an issuer and subject, not `*` alone where the subject is known), so that a request without a token is refused.
- **Why:** A `RequestAuthentication` alone rejects an invalid token but accepts a request with no token, which then has no identity.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for policies outside the set
- **Status:** upstream-recommended, work-unverified
- **Source:** Istio API RequestAuthentication reference, https://istio.io/latest/docs/reference/config/security/request_authentication/, `istio/api` `release-1.32`, commit `97748e4cb005`, checked 2026-11-27 ("A request that does not contain any authentication credentials will be accepted but will not have any authenticated identity. To restrict access to authenticated requests only, this should be accompanied by an authorization rule."; examples use `requestPrincipals`).
- **Lab evidence:** not proven: no lab receipt tested Istio request authentication; the labs authenticated JWTs at agentgateway (`SEC-008`).
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-010: Istio TLS origination verifies the server

- **MUST:** a `DestinationRule` that originates TLS (`tls.mode` `SIMPLE` or `MUTUAL`, at any level, port or subset) MUST set `caCertificates` (or `credentialName`) and `subjectAltNames`, SHOULD set `sni`, and MUST NOT set `insecureSkipVerify: true`.
- **Why:** Checking the server certificate against a CA is not enough; the subject alternative names must also be checked, and `subjectAltNames` is ignored without a CA.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: Istio and mesh for the CA source and SNI
- **Status:** upstream-recommended, work-unverified
- **Source:** Istio "Security Best Practices", https://istio.io/latest/docs/ops/best-practices/security/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("In order to verify the server's certificate it is important that both `caCertificates` and `subjectAltNames` be set."; "Verification of the certificate presented by the server against a CA is not sufficient, as the Subject Alternative Names must also be validated."; "If no CA certificate is being used, `subjectAltNames` will not be used regardless of it being set or not.").
- **Lab evidence:** not proven: no lab receipt tested Istio TLS origination.
- **Applies to:** both
- **Specialist:** Istio and mesh

## MSH-011: Every agent namespace is discovered by the mesh, and every pod in it has a data plane

- **MUST:** every `uk8s-*` namespace MUST carry `uk8s.io/mesh: enabled` (the label istiod's `discoverySelectors` select, besides its own namespace) together with the revision label (MSH-005), and every running pod in it MUST have a mesh data plane: an `istio-proxy` sidecar, or agentgateway's own Istio integration for a gateway proxy. A port left out of capture (for example the Substrate worker's atunnel ports) MUST be listed with the protection it has instead (MSH-008).
- **Why:** `discoverySelectors` hide every namespace they do not select from istiod, so a namespace admitted by a list of names silently drops a new agent out of the mesh: its PeerAuthentication and AuthorizationPolicy exist but nothing enforces them, and an injected pod there never gets a certificate.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`) for the namespace label; `scripts/replica/mesh-check.sh` on a live cluster (in `scripts/replica/smoke.sh` and `scripts/kro/prove.sh`; since 2026-11-28 it lists the inventory, fails on an empty one or a missing expected namespace, and requires a Ready proxy and, for sidecars, istiod CDS and LDS configuration; it shows data-plane state, not that traffic was encrypted); `tools/drift/drift.py --live-test` reports a live pod without a data plane; Reviewer: Istio and mesh for ports outside capture
- **Status:** work-unverified
- **Source:** Istio MeshConfig reference, `discoverySelectors`, https://istio.io/latest/docs/reference/config/istio.mesh.v1alpha1/, `istio/api` `release-1.32`, commit `97748e4cb005`, checked 2026-11-27 ("A list of Kubernetes selectors that specify the set of namespaces that Istio considers when computing configuration updates for sidecars."; "If omitted, Istio will use the default behavior of processing all namespaces in the cluster."; selectors are ORed); Istio "Resource Annotations", `traffic.sidecar.istio.io/excludeInboundPorts`, https://istio.io/latest/docs/reference/config/annotations/, `istio/api` `release-1.32`, checked 2026-11-27 ("A comma separated list of inbound ports to be excluded from redirection to Envoy.").
- **Lab evidence:** not proven: on 2026-11-28, mesh-check verified live istiod sync for 16 of 18 pods. The 2 agentgateway pods were UNVERIFIED. mTLS traffic was proven on 3 sampled hops. The result remains work-unverified. See [the lab receipt](../evidence/mesh-tls.md).
- **Applies to:** both
- **Specialist:** Istio and mesh
