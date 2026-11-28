---
name: istio-mesh
description: "Use when you configure or review Istio for agents, gateways or tool servers: mTLS mode, authorization policy, data plane mode or namespace labels"
---

# Istio mesh

First say which platform you target: the managed AKS Istio add-on or the open-source replica. Nothing here is proven on
the work cluster. The rules are in [rules/istio.md](../../rules/istio.md).

This skill is read-only on any live cluster: it reviews manifests and never changes a cluster.

## Steps

1. Check namespace labels. On the add-on only (MSH-005), a mesh namespace carries `istio.io/rev: <ASM_REVISION>` and no
   `istio-injection` label: on the add-on, `istio-injection` makes injection skip the namespace. No namespace carries both
   sidecar and ambient labels.

   ```yaml
   apiVersion: v1
   kind: Namespace
   metadata:
     name: <AGENT_NAMESPACE>
     labels:
       istio.io/rev: <ASM_REVISION>
   ```

   Use sidecar mode (MSH-004). The AKS add-on does not support ambient mode, so reject `istio.io/dataplane-mode: ambient`
   and `istio.io/use-waypoint`. The replica uses sidecar mode too.

2. Require STRICT mutual TLS (MSH-001), mesh-wide in the root namespace or namespace-wide as below. Accept `PERMISSIVE`
   only for a migration recorded with an end date, and never `DISABLE`.

   ```yaml
   apiVersion: security.istio.io/v1
   kind: PeerAuthentication
   metadata:
     name: uk8s-default
     namespace: <AGENT_NAMESPACE>
   spec:
     mtls:
       mode: STRICT
   ```

   Scope of `uk8s-default` under [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls): in Istio 1.31.4, sidecar
   PeerAuthentication selection uses selector, namespace and creation timestamp, not a required object name; the name is
   used for logging, not selection. An absent or empty selector is evaluated by namespace. Outside the mesh root
   namespace a selector-less policy is namespace-wide; the root namespace has separate mesh-wide treatment. When several
   namespace-wide policies apply, the oldest by creation timestamp is selected, so `uk8s-default` is not guaranteed to
   be the effective one if an older namespace-wide policy exists. Sources:
   [PeerAuthentication API](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L135-L141),
   [sidecar policy applier](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L369-L407),
   [API selector and namespace scope](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L141-L146)
   and
   [sidecar namespace and timestamp selection](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L406-L420)
   (checked 2026-11-27, specialist Istio and mesh, work-unverified). This is source-confirmed selection only: runtime
   behaviour, actual workload mTLS and work-cluster results are unverified, and nothing is claimed for ambient mode.

3. Require default deny (MSH-002), then allow callers by exact principal (MSH-003).

   ```yaml
   apiVersion: security.istio.io/v1
   kind: AuthorizationPolicy
   metadata:
     name: uk8s-allow-nothing
     namespace: <AGENT_NAMESPACE>
   spec: {}
   ---
   apiVersion: security.istio.io/v1
   kind: AuthorizationPolicy
   metadata:
     name: uk8s-allow-caller
     namespace: <AGENT_NAMESPACE>
   spec:
     action: ALLOW
     rules:
       - from:
           - source:
               principals:
                 - <TRUST_DOMAIN>/ns/<AGENT_NAMESPACE>/sa/<SERVICE_ACCOUNT>
   ```

   The `ALLOW` example has no workload selector, so it applies to every workload in the namespace; narrow it to the
   workload being called. In the principal, use the caller's namespace and service account. Reject `*`, a namespace-only
   source and negative matching in an `ALLOW` rule.

4. Check the revision (MSH-006). `<ASM_REVISION>` must be on Microsoft's supported list on the day you check, and the
   replica's Istio must be the same minor as the newest supported revision, pinned with a reason in
   [versions.lock.json](../../versions.lock.json). The list dated in the rule goes out of date.

5. Check egress (MSH-007). `outboundTrafficPolicy: REGISTRY_ONLY` and sidecar capture are not a boundary on their own.
   Require NetworkPolicy on a CNI that enforces it, and for agents `SEC-006` in `rules/security.md`.

6. List workloads outside the mesh (MSH-008). Each workload in an agent namespace is either in the mesh or listed in the
   agent's review as outside it, with how each of its connections is protected. Never assume Substrate workers or actors
   are in the mesh.

7. Pair every `RequestAuthentication` with an `ALLOW` policy that requires `requestPrincipals` (MSH-009), and make
   every TLS-originating `DestinationRule` set `caCertificates` and `subjectAltNames`, never `insecureSkipVerify`
   (MSH-010).

8. Require `uk8s.io/mesh: enabled` on every agent namespace, the label istiod discovers (MSH-011); on a live cluster
   run `scripts/replica/mesh-check.sh <CONTEXT>`, which fails on any `uk8s-*` pod without a data plane.

Report each finding with its rule ID, the manifest and what is missing.

## What this does not prove

- A STRICT policy is configuration, not an observation of a connection. To review a connection, use the [`encryption-review` skill](../encryption-review/SKILL.md) (`ENC-002`).
- An `AuthorizationPolicy` manifest does not show that a request was denied or allowed.
- A namespace label does not show that a sidecar was injected into a running pod.
- A NetworkPolicy does not show that the CNI enforces it.
- Nothing here is shown on the work cluster; lab results are lab results only.
