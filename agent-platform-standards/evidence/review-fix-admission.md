# Review fix: admission control (worker provenance, mesh baseline, namespace labels)

Run record: `admission` (source checkout: `docs/direct-runs/DIRECT-RUN-admission.txt`). Branch `direct/review-fix-admission`. Cluster: the one lab,
kubectl context `kind-kagent-lab` (Kubernetes 1.37, Substrate v1.0.1, Istio 1.31.4 revision 1-31, kro v0.10.0).
Date 2026-11-28, 01:48Z to about 02:40Z. Memory available before every cluster step: 15 GiB (guard: 5 GiB).

Findings handled: Sol A1, Kimi and GLM (worker exception checked only attacker-settable pod fields), Sol A2 (mesh
policies matched only CREATE and UPDATE), GLM and Kimi (uk8s-* namespaces without the label; blanket exclusions;
`validationActions` placeholder). The responses per finding are in [docs/REVIEW-RESPONSE.md](../docs/REVIEW-RESPONSE.md#admission-findings).

## What changed in the policies

[policies/admission/uk8s-admission.yaml](../policies/admission/uk8s-admission.yaml), applied by
`scripts/admission/up.sh` (Deny by default; Warn and Audit only with `--mode audit`).

- **Worker provenance (new first rule of `uk8s-agent-pod-shape`, new policy `uk8s-worker-provenance`).** In an
  agent namespace (label `uk8s.io/secure-agent=true`, which only kro can set) a pod is admitted only when
  `request.userInfo.username` is `system:serviceaccount:kube-system:replicaset-controller` and the pod has exactly one
  owner reference, the controlling `apps/v1` ReplicaSet `<namespace>-workers-*`; a pod update that changes the spec
  needs the same identity. That ReplicaSet may be created (or re-templated) only by
  `system:serviceaccount:kube-system:deployment-controller` for the Deployment `<namespace>-workers`; that Deployment
  only by `system:serviceaccount:ate-system:ate-controller` for the WorkerPool `<namespace>-workers`; the WorkerPool
  only by kro (`system:serviceaccount:kro-system:kro`). Updates that leave the template (WorkerPool: spec) unchanged,
  such as status, scale and ownership bookkeeping, are not refused. The pod must also run as `<namespace>-agent`.
- **Identities, read from the lab (read only).** The kube-controller-manager static pod runs with
  `--use-service-account-credentials=true` (so each controller authenticates as its own service account); every
  worker pod is owned by a ReplicaSet, which is owned by the Deployment `<ns>-workers`, which is owned by the
  `ate.dev/v1` WorkerPool of the same name; Deployment `ate-system/ate-controller` runs as service account
  `ate-controller`, which has no RBAC to create pods (a dry run as that identity got `pods is forbidden`).
- **Exact image and entrypoint.** The worker image must equal the digest-pinned `WORKER_IMAGE` (up.sh refuses a
  setting without `@sha256:<64 hex>`); the sidecar must equal `docker.io/istio/proxyv2:1.31.4` or its lab digest (the
  injected sidecar is still referenced by tag, matched exactly; digest-pinning it is BACKLOG P1-06). No prefix match
  remains. The worker must have no `command` and no `workingDir` and exactly Substrate v1.0.1's eleven arguments (as
  rendered on every lab worker).
- **The one host mount.** At most one hostPath, `/var/lib/ate` with type `DirectoryOrCreate`, mounted by the worker
  only at `/var/lib/ate`, without `subPath` and without Bidirectional propagation.
- **Mesh baseline (A2).** `uk8s-mesh-authorization` and `uk8s-mesh-peer-authentication` now match DELETE and also the
  mesh root `istio-system`. Deleting `uk8s-allow-nothing` or any DENY, CUSTOM or AUDIT AuthorizationPolicy, or a
  namespace-wide PeerAuthentication, is refused except for kro, the namespace-controller and the garbage collector
  (deleting an ALLOW policy with rules, which only narrows access, stays allowed, so ownership-scoped teardown works).
  `uk8s-allow-nothing` must stay namespace-wide with no rules; `uk8s-default` must stay namespace-wide STRICT. An
  ALLOW policy in `istio-system` is refused (it would apply to every meshed workload), as is a non-STRICT mesh-root
  PeerAuthentication. Every ALLOW rule must name exact principals `<trust-domain>/ns/<ns>/sa/<sa>`; namespace-only,
  negated (`notPrincipals`, `notNamespaces`) and IP-based sources are refused (MSH-003). The two recorded
  exceptions (JWKS GET /jwks.json, skills registry pull) are unchanged and exact.
- **Namespace labels (GLM, Kimi).** `uk8s-agent-namespace-guard` refuses creating, or updating into, a uk8s-*
  namespace without `uk8s.io/mesh=enabled`, `pod-security.kubernetes.io/warn=restricted` and `audit=restricted`.
  The one live namespace missing two of them, `uk8s-pki`, was labelled (and `scripts/replica/tls.sh` now creates it
  with them). No binding excludes any uk8s-* namespace any more (the image-digest binding excluded
  `uk8s-observability`; removed). The remaining exclusion list names only the cluster's own namespaces, none uk8s-*.
- **Deny as written.** Every binding except `uk8s-image-digest` (Warn and Audit, unchanged) says `[Deny]` in the
  template; there is no placeholder for the action.

## How it was rolled out (and the worker restart)

1. 01:54Z: the seven rendered policies were type-checked on the API server as unbound copies (no binding, so no
   effect): no expression warnings. The copies were removed.
2. 01:55Z: the new policies were applied in Deny with one temporary difference: the worker image rule accepted the
   tag and the digest reference, so the running workers could restart before the image change. A server-side dry run
   of the real `uk8s-platform-hello` worker pod (its live spec, renamed) was admitted as the replicaset-controller and
   refused as the cluster admin (provenance message).
3. 01:55Z to 01:57Z: `WORKER_IMAGE` in the shared settings became
   `ghcr.io/kagent-dev/substrate/ateworker-gvisor:v1.0.1@sha256:97ca74cd2cabc3fd28ac67790ed3b1f25b7b4247709a316ff374a428822c420e`
   (the digest the node had resolved the v1.0.1 tag to) and the SecureAgent RGD was re-applied. **Incident:** my first
   apply used this branch's RGD and overwrote the proofs builder's live RGD (kro refused it as a breaking change, so
   nothing reached the agents); at 01:57Z I re-applied the proofs builder's own RGD from its working tree, unchanged.
   From then on only the proofs builder applies RGDs (coordinator rule).
4. 01:57:46Z: kro updated the seven WorkerPools, and all seven agent workers rolled to the digest image **under the new
   Deny policies**: ate-controller re-templated each Deployment, the deployment-controller created each new
   ReplicaSet and the replicaset-controller created each pod; each step passed through the provenance rules with the
   real identities. All seven were `2/2 Running` within a minute. **Warning:** this restarted every uk8s agent worker
   once (Deployment strategy maxSurge 0, so each agent had a few seconds without a worker).
5. 01:58Z: the final policies (digest only) were applied, then `scripts/admission/up.sh --check` re-applied them and
   ran every fixture.

Nothing outside istio-system, kro-system and uk8s-* was changed. The protected namespaces were only read.

## Before: the old policy admitted a worker from any identity

[evidence/hardening2.md, Deny tests](hardening2.md#deny-mode-negative-and-positive-tests) records
`OK good/agent-worker-shape.yaml (accepted)`: that fixture was sent by the cluster admin, not by Substrate, with the
image by tag and the label set by hand, and the Deny policy admitted it. The same shape (now with an owner reference
and the digest image) is `bad/agent-worker-forged.yaml` below, refused from the admin, from kro and from the
job-controller, and admitted only as the replicaset-controller.

## After: `ADMISSION_CONTEXT=kind-kagent-lab bash scripts/admission/up.sh --check` (02:00Z) and `check.py` (02:10Z)

Every call is a server-side dry run (`create`, `delete` or `patch` with `--dry-run=server`); `check.py` reads the
object's resourceVersion before and after each case, so nothing was created, deleted or changed. "as" is `kubectl --as`.

```text
admission: applying the uk8s admission policies in deny mode to kind-kagent-lab
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-agent-pod-shape configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-agent-pod-shape unchanged
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-worker-provenance configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-worker-provenance unchanged
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-pod-baseline configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-pod-baseline unchanged
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-image-digest configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-image-digest unchanged
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-mesh-authorization configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-mesh-authorization unchanged
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-mesh-peer-authentication configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-mesh-peer-authentication unchanged
validatingadmissionpolicy.admissionregistration.k8s.io/uk8s-agent-namespace-guard configured
validatingadmissionpolicybinding.admissionregistration.k8s.io/uk8s-agent-namespace-guard unchanged
admission: applied: uk8s-agent-namespace-guard=["Deny"] uk8s-agent-pod-shape=["Deny"] uk8s-image-digest=["Warn","Audit"] uk8s-mesh-authorization=["Deny"] uk8s-mesh-peer-authentication=["Deny"] uk8s-pod-baseline=["Deny"] uk8s-worker-provenance=["Deny"]
```

The fixture run (`check.py`, last run 02:10Z after adding the matched privileged pair, below):

```text
OK   bad/agent-privileged-pod.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: a pod in an agent namespace is admitted only from the replicaset-controller for the agent's worker ReplicaSet (worker provenance, SEC-010 exception, KRO-004); a pod shaped like a worker from any other identity is refused
OK   bad/agent-plain-pod.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: a pod in an agent namespace is admitted only from the replicaset-controller for the agent's worker ReplicaSet (worker provenance, SEC-010 exception, KRO-004); a pod shaped like a worker from any other identity is refused
OK   bad/agent-worker-extra-capability.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: capabilities beyond the worker's exact set (NET_ADMIN SYS_ADMIN SETUID SETGID DAC_OVERRIDE FOWNER CHOWN NET_RAW SETFCAP) or istio-init's NET_ADMIN NET_RAW are refused
OK   bad/agent-worker-second-hostpath.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the only hostPath allowed is the single Substrate volume /var/lib/ate (type DirectoryOrCreate)
OK   bad/agent-worker-wrong-image.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the worker must run exactly the digest-pinned Substrate worker image and the sidecar exactly the pinned Istio proxy image (no prefix match)
OK   bad/tools-privileged-pod.yaml (refused): refused by uk8s-pod-baseline: uk8s-pod-baseline: privileged containers are refused outside an agent namespace's worker exception (SEC-010)
OK   bad/tools-hostpath-pod.yaml (refused): refused by uk8s-pod-baseline: uk8s-pod-baseline: hostPath volumes are refused outside an agent namespace's worker exception (SEC-010)
OK   bad/authz-wildcard-principal.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use a wildcard principal, namespace or request principal (MSH rules, MS-06)
OK   bad/authz-namespace-wildcard.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use a wildcard principal, namespace or request principal (MSH rules, MS-06)
OK   bad/authz-any-source.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: every ALLOW rule must name its sources by exact workload principals <trust-domain>/ns/<namespace>/sa/<account> (MSH-003); a namespace-only, negated, IP-based or missing source allows too many callers
OK   bad/authz-agent-foreign-principal.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: in an agent namespace an ALLOW rule may admit only the platform gateway's identity
OK   bad/peer-permissive-agent.yaml (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: mTLS must be STRICT (a namespace-wide policy must say STRICT; a workload policy may only inherit it); PERMISSIVE and DISABLE are refused (MSH-001)
OK   bad/peer-port-permissive.yaml (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: a port-level PERMISSIVE or DISABLE exception is refused (only the recorded JWKS controller port and skill source port are allowed)
OK   bad/namespace-secure-agent-label.yaml (refused): refused by uk8s-agent-namespace-guard: uk8s-agent-namespace-guard: only kro (a SecureAgent instance) may label a uk8s namespace uk8s.io/secure-agent=true or relax its Pod Security enforcement
OK   good/agent-worker-shape.yaml as system:serviceaccount:kube-system:replicaset-controller (accepted): accepted (server dry run)
OK   good/tools-restricted-pod.yaml (accepted): accepted (server dry run)
OK   good/authz-gateway-only.yaml (accepted): accepted (server dry run)
OK   good/peer-strict.yaml (accepted): accepted (server dry run)
OK   good/namespace-plain.yaml (accepted): accepted (server dry run)
OK   bad/peer-skills-lookalike.yaml (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: a port-level PERMISSIVE or DISABLE exception is refused (only the recorded JWKS controller port and skill source port are allowed)
OK   bad/authz-skills-lookalike.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: every ALLOW rule must name its sources by exact workload principals <trust-domain>/ns/<namespace>/sa/<account> (MSH-003); a namespace-only, negated, IP-based or missing source allows too many callers
OK   bad/agent-worker-forged.yaml (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: a pod in an agent namespace is admitted only from the replicaset-controller for the agent's worker ReplicaSet (worker provenance, SEC-010 exception, KRO-004); a pod shaped like a worker from any other identity is refused
OK   bad/agent-worker-forged.yaml as system:serviceaccount:kro-system:kro (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: a pod in an agent namespace is admitted only from the replicaset-controller for the agent's worker ReplicaSet (worker provenance, SEC-010 exception, KRO-004); a pod shaped like a worker from any other identity is refused
OK   bad/agent-worker-forged.yaml as system:serviceaccount:kube-system:job-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: a pod in an agent namespace is admitted only from the replicaset-controller for the agent's worker ReplicaSet (worker provenance, SEC-010 exception, KRO-004); a pod shaped like a worker from any other identity is refused
OK   bad/agent-worker-prefix-image.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the worker must run exactly the digest-pinned Substrate worker image and the sidecar exactly the pinned Istio proxy image (no prefix match)
OK   bad/agent-worker-tag-image.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the worker must run exactly the digest-pinned Substrate worker image and the sidecar exactly the pinned Istio proxy image (no prefix match)
OK   bad/agent-worker-command.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the worker must keep the image entrypoint and exactly Substrate's worker arguments (no command, no workingDir)
OK   bad/agent-worker-mount-elsewhere.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: the worker mounts the hostPath only at /var/lib/ate, without subPath and without Bidirectional propagation
OK   bad/worker-deployment-forged.yaml (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only Substrate's ate-controller may create the <namespace>-workers Deployment for the agent's WorkerPool or change its pod template in an agent namespace
OK   bad/worker-deployment-forged.yaml as system:serviceaccount:kro-system:kro (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only Substrate's ate-controller may create the <namespace>-workers Deployment for the agent's WorkerPool or change its pod template in an agent namespace
OK   bad/worker-replicaset-forged.yaml (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only the deployment-controller may create a ReplicaSet (for the agent's <namespace>-workers Deployment) or change its pod template in an agent namespace
OK   bad/workerpool-forged.yaml (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only kro (a SecureAgent instance) may create a WorkerPool or change its spec in an agent namespace
OK   bad/namespace-unlabelled.yaml (refused): refused by uk8s-agent-namespace-guard: uk8s-agent-namespace-guard: every uk8s-* namespace must carry uk8s.io/mesh=enabled and pod-security.kubernetes.io/warn=restricted and audit=restricted; a namespace without them is refused (fail closed)
OK   bad/authz-namespace-source.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: every ALLOW rule must name its sources by exact workload principals <trust-domain>/ns/<namespace>/sa/<account> (MSH-003); a namespace-only, negated, IP-based or missing source allows too many callers
OK   bad/authz-mesh-root-allow.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW policy in the mesh root namespace istio-system would apply to every meshed workload and is refused
OK   bad/peer-root-permissive.yaml (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: mTLS must be STRICT (a namespace-wide policy must say STRICT; a workload policy may only inherit it); PERMISSIVE and DISABLE are refused (MSH-001)
OK   bad/agent-worker-privileged.yaml as system:serviceaccount:kube-system:replicaset-controller (refused): refused by uk8s-agent-pod-shape: uk8s-agent-pod-shape: privileged containers are refused, even in an agent namespace
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline mesh policies (allow-nothing, DENY, CUSTOM, AUDIT) in a uk8s namespace or the mesh root may be deleted only by kro or namespace cleanup (MSH-002)
OK   delete peerauthentications.security.istio.io/uk8s-default (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: a namespace-wide PeerAuthentication in a uk8s namespace or the mesh root may be deleted only by kro or namespace cleanup (MSH-001)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing as system:serviceaccount:kro-system:kro (accepted): accepted (server dry run)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-gateway (accepted): accepted (server dry run)
OK   patch authorizationpolicies.security.istio.io/uk8s-allow-nothing (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline uk8s-allow-nothing policy must stay namespace-wide with no rules (MSH-002)
OK   patch peerauthentications.security.istio.io/uk8s-default (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: the baseline uk8s-default policy must stay namespace-wide and STRICT (MSH-001)
OK   patch deployments.apps/uk8s-platform-hello-workers (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only Substrate's ate-controller may create the <namespace>-workers Deployment for the agent's WorkerPool or change its pod template in an agent namespace
OK   patch deployments.apps/uk8s-platform-hello-workers as system:serviceaccount:ate-system:ate-controller (accepted): accepted (server dry run)
OK   patch workerpools.ate.dev/uk8s-platform-hello-workers (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only kro (a SecureAgent instance) may create a WorkerPool or change its spec in an agent namespace
OK   patch namespace/uk8s-platform-tools (refused): refused by uk8s-agent-namespace-guard: uk8s-agent-namespace-guard: every uk8s-* namespace must carry uk8s.io/mesh=enabled and pod-security.kubernetes.io/warn=restricted and audit=restricted; a namespace without them is refused (fail closed)
check.py: 47 of 47 as expected in deny mode; nothing created, deleted or changed
```

The run inside up.sh at 02:00Z gave 46 of 46; check.py was re-run at 02:08Z after the fixtures' owner reference uid
became a non-GUID placeholder (the public-safety scan reads a GUID as a tenant id) and at 02:10Z after adding
`bad/agent-worker-privileged.yaml`, the matched pair for PS-01: the accepted worker from the replicaset-controller with
only `privileged: true` added, refused with the privileged message.

## Break-in suite

Not clean, so `evidence/attack-results.md` and `.json` were **not** regenerated (they still record the 2026-11-27
23:51Z run, before these fixes). Two runs, both `python3 tests/attack/run.py --context kind-kagent-lab`, exit 3:

- 02:00Z, this branch: PASS 7, INCONCLUSIVE 6, SKIPPED 17. Eleven cases stopped with `'audience'` (the runner reads
  SecureAgent `spec.audience`, which the proofs builder's KRO-003 change, live on the cluster since 01:54Z, no longer
  sets), and AZ-03's positive control was refused by the proofs builder's `uk8s-secure-agent-identity` (its probe
  name `uk8s-attack-probe` is not `uk8s-<team>-<purpose>`).
- 02:09Z, a scratch merge of this branch with the proofs branch (commit a8ed595, its committed runner): PASS 6,
  INCONCLUSIVE 7, SKIPPED 17, "complete proof: no". The same `'audience'` stops, plus **PS-01 INCONCLUSIVE**: its new
  matched control sends a plain python pod into the agent namespace `uk8s-platform-hello` as the cluster admin. No pod
  but the worker was ever admitted there, and now only from the replicaset-controller, so that control can never pass.
  The control that works (shown above as `good/agent-worker-shape.yaml` and `bad/agent-worker-privileged.yaml`): send
  the accepted worker spec as `--as=system:serviceaccount:kube-system:replicaset-controller` (admitted), then the same
  spec with only `privileged: true` instead of `allowPrivilegeEscalation: false` (the API refuses both together),
  refused with `uk8s-agent-pod-shape: privileged containers are refused, even in an agent namespace`. The runner's
  `first_policy_message` also picked the Warn-only `uk8s-image-digest` warning as the refusal; it should read only
  the `denied request:` part.

BP-01 and BP-05 stay INCONCLUSIVE (no attributable drop telemetry), unrelated to admission.

## Not proven

- The provenance rules trust the authenticated identities of kube-controller-manager controllers, ate-controller and
  kro. Anyone who can impersonate those service accounts, create tokens for them, or edit or delete the
  ValidatingAdmissionPolicies and bindings (cluster-admin) can bypass them; VAPs cannot guard admission
  configuration itself. RBAC on those is BACKLOG P1-05.
- Anyone who can create or change a SecureAgent can still make kro create a WorkerPool (that is the designed path);
  the SecureAgent's own admission is the proofs builder's work.
- The worker arguments are pinned to Substrate v1.0.1 as rendered on this lab; another version needs the list updated.
- The sidecar image is matched exactly but by tag; only the worker is digest-pinned.
- The worker still runs as root with SYS_ADMIN and a hostPath: SEC-010 stays an exception, narrowed, not removed.
