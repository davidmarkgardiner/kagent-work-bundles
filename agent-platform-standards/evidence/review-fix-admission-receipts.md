# Admission review-fix receipts (second review, builder r3-admission)

Cluster: kubectl context `kind-kagent-lab` (Kubernetes v1.37.0, one node). Captured 2026-11-28 between 03:10Z and
03:20Z. Every transcript below is the command's real output, unedited except that long lines are kept whole.
No token, key or credential appears in any of them (server dry runs and `kubectl exec -- true` only). Answers the
second review's GLM 4 and Kimi 1 (receipts for provenance, mesh DELETE and namespace guard), Sol A1, A2, A3, Kimi 2,
3, 7, 8 and GLM 3. Policies applied with `ADMISSION_CONTEXT=kind-kagent-lab scripts/admission/up.sh --mode deny`
(type-check finished with no warnings), and `policies/kro/uk8s-secure-agent-identity.yaml` with server-side apply.

## 1. Admission fixtures: `python3 -I scripts/admission/check.py --context kind-kagent-lab --mode deny`

Server-side dry runs (create, delete, patch); `get` before and after each live case shows nothing changed. Covers worker
provenance (forged pod, Deployment, ReplicaSet, WorkerPool; identities by `--as`), the mesh DELETE and UPDATE paths,
the cleanup identities and the namespace guard. Exit code 0.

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
OK   bad/authz-negated-operation.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use negated operations (notPorts, notPaths, notMethods, notHosts), a bare '*' path or host, a non-numeric port or a negated condition (MSH-003)
OK   bad/authz-wildcard-path.yaml (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use negated operations (notPorts, notPaths, notMethods, notHosts), a bare '*' path or host, a non-numeric port or a negated condition (MSH-003)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline mesh policies (allow-nothing, DENY, CUSTOM, AUDIT) in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-002)
OK   delete peerauthentications.security.istio.io/uk8s-default (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: a namespace-wide PeerAuthentication in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-001)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing as system:serviceaccount:kro-system:kro (accepted): accepted (server dry run)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-gateway (accepted): accepted (server dry run)
OK   patch authorizationpolicies.security.istio.io/uk8s-allow-nothing (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: a protected mesh policy (allow-nothing, DENY, CUSTOM, AUDIT) may not be changed in place; only kro may reconcile one it generated (MSH-002)
OK   patch peerauthentications.security.istio.io/uk8s-default (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: the baseline uk8s-default policy must stay namespace-wide and STRICT (MSH-001)
OK   patch deployments.apps/uk8s-platform-hello-workers (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only Substrate's ate-controller may create the <namespace>-workers Deployment for the agent's WorkerPool or change its pod template in an agent namespace
OK   patch deployments.apps/uk8s-platform-hello-workers as system:serviceaccount:ate-system:ate-controller (accepted): accepted (server dry run)
OK   patch workerpools.ate.dev/uk8s-platform-hello-workers (refused): refused by uk8s-worker-provenance: uk8s-worker-provenance: only kro (a SecureAgent instance) may create a WorkerPool or change its spec in an agent namespace
OK   patch namespace/uk8s-platform-tools (refused): refused by uk8s-agent-namespace-guard: uk8s-agent-namespace-guard: every uk8s-* namespace must carry uk8s.io/mesh=enabled and pod-security.kubernetes.io/warn=restricted and audit=restricted; a namespace without them is refused (fail closed)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing as system:serviceaccount:kube-system:namespace-controller (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline mesh policies (allow-nothing, DENY, CUSTOM, AUDIT) in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-002)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing as system:serviceaccount:kube-system:generic-garbage-collector (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline mesh policies (allow-nothing, DENY, CUSTOM, AUDIT) in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-002)
OK   delete authorizationpolicies.security.istio.io/uk8s-allow-nothing as system:serviceaccount:kro-system:kro (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline mesh policies (allow-nothing, DENY, CUSTOM, AUDIT) in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-002)
OK   delete peerauthentications.security.istio.io/uk8s-default as system:serviceaccount:kube-system:namespace-controller (refused): refused by uk8s-mesh-peer-authentication: uk8s-mesh-peer-authentication: a namespace-wide PeerAuthentication in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-001)
OK   patch authorizationpolicies.security.istio.io/uk8s-allow-nothing (accepted): accepted (server dry run)
OK   patch authorizationpolicies.security.istio.io/uk8s-allow-gateway (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: an ALLOW rule may not use negated operations (notPorts, notPaths, notMethods, notHosts), a bare '*' path or host, a non-numeric port or a negated condition (MSH-003)
OK   patch authorizationpolicies.security.istio.io/uk8s-adm-deny-probe (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: a protected mesh policy (allow-nothing, DENY, CUSTOM, AUDIT) may not be changed in place; only kro may reconcile one it generated (MSH-002)
OK   delete authorizationpolicies.security.istio.io/uk8s-adm-deny-probe (refused): refused by uk8s-mesh-authorization: uk8s-mesh-authorization: the baseline mesh policies (allow-nothing, DENY, CUSTOM, AUDIT) in a uk8s namespace or the mesh root may be deleted only by kro (an object it generated) or the namespace-controller and garbage collector while the namespace terminates (MSH-002)
check.py: 57 of 57 as expected in deny mode; nothing created, deleted or changed
```

The live DENY probe `uk8s-platform-tools/uk8s-adm-deny-probe` (tests/fixtures/admission-live/deny-probe.yaml) was created
for these cases with `kubectl create`; it denies a principal that does not exist, so it changes no traffic. It stays on
the cluster (removal: `kubectl delete` impersonating kro, the only identity the policy lets delete it).

## 2. Worker admission gate: `python3 -I scripts/admission/gate.py --context kind-kagent-lab ...` (Sol A1)

Run with the lab's digest-pinned worker image and trust domain cluster.local. Exit code 0.

```text
gate: bindings ok: uk8s-agent-pod-shape uk8s-worker-provenance uk8s-pod-baseline uk8s-agent-namespace-guard uk8s-mesh-authorization uk8s-mesh-peer-authentication uk8s-agent-pod-connect enforce [Deny]
gate: namespace guard pair ok (refused for the caller, admitted for kro)
gate: worker pair in uk8s-assay-evaluator ok (admitted as replicaset-controller, refused for the caller)
gate: worker pair in uk8s-guard-findings ok (admitted as replicaset-controller, refused for the caller)
gate: worker pair in uk8s-lookout-review ok (admitted as replicaset-controller, refused for the caller)
gate: worker pair in uk8s-overseer-health ok (admitted as replicaset-controller, refused for the caller)
gate: worker pair in uk8s-platform-hello ok (admitted as replicaset-controller, refused for the caller)
gate: worker pair in uk8s-sentinel-investigator ok (admitted as replicaset-controller, refused for the caller)
gate: worker pair in uk8s-warden-completion ok (admitted as replicaset-controller, refused for the caller)
gate: passed
```

## 3. exec, attach, port-forward in an agent namespace (Kimi 2), uk8s-agent-pod-connect

As the kind cluster admin (group system:masters), on pod `uk8s-platform-hello/uk8s-platform-hello-workers-6df9d7b968-kb76k`:

```text
$ kubectl --context kind-kagent-lab -n uk8s-platform-hello exec <worker pod> -c istio-proxy -- true
error: unable to upgrade connection: pods "uk8s-platform-hello-workers-6df9d7b968-kb76k" is forbidden: ValidatingAdmissionPolicy 'uk8s-agent-pod-connect' with binding 'uk8s-agent-pod-connect' denied request: uk8s-agent-pod-connect: exec, attach and port-forward into a pod in an agent namespace are refused for everyone except the break-glass group (the only exception is the read-only sidecar stats read pilot-agent request GET stats)

$ kubectl --context kind-kagent-lab -n uk8s-platform-hello attach <worker pod> -c worker
All commands and output from this session will be recorded in container logs, including credentials and sensitive information passed through the command prompt.
If you don't see a command prompt, try pressing enter.
error: unable to upgrade connection: pods "uk8s-platform-hello-workers-6df9d7b968-kb76k" is forbidden: ValidatingAdmissionPolicy 'uk8s-agent-pod-connect' with binding 'uk8s-agent-pod-connect' denied request: uk8s-agent-pod-connect: exec, attach and port-forward into a pod in an agent namespace are refused for everyone except the break-glass group (the only exception is the read-only sidecar stats read pilot-agent request GET stats)

$ kubectl --context kind-kagent-lab -n uk8s-platform-hello port-forward pod/<worker pod> 0:15021
error: error upgrading connection: unable to upgrade connection: pods "uk8s-platform-hello-workers-6df9d7b968-kb76k" is forbidden: ValidatingAdmissionPolicy 'uk8s-agent-pod-connect' with binding 'uk8s-agent-pod-connect' denied request: uk8s-agent-pod-connect: exec, attach and port-forward into a pod in an agent namespace are refused for everyone except the break-glass group (the only exception is the read-only sidecar stats read pilot-agent request GET stats)

$ kubectl ... exec <worker pod> -c istio-proxy -- pilot-agent request GET config_dump      (not the allowed stats read)
error: unable to upgrade connection: pods "uk8s-platform-hello-workers-6df9d7b968-kb76k" is forbidden: ValidatingAdmissionPolicy 'uk8s-agent-pod-connect' with binding 'uk8s-agent-pod-connect' denied request: uk8s-agent-pod-connect: exec, attach and port-forward into a pod in an agent namespace are refused for everyone except the break-glass group (the only exception is the read-only sidecar stats read pilot-agent request GET stats)

$ kubectl ... exec <worker pod> -c istio-proxy -- pilot-agent request GET stats | grep -c version_text   (the one read-only exception)
2

$ kubectl ... exec <worker pod> -c istio-proxy --as=kubernetes-admin --as-group=system:masters --as-group=uk8s:break-glass -- true
exit=0
```

The break-glass control ran `true` and nothing else. The attack case PS-02 (tests/attack) automates this pair; it has not
yet been run through the attack runner (tests/attack/run.sh), only its unit tests.

## 4. Cross-kind audience and namespace collision (Sol A3)

The lab serves only the 1.x kind (`classicsecureagents.kro.run` does not exist: kagent.dev/v1alpha2 is not served), so the
ClassicSecureAgent half of the rule is offline only (tests/test_admission.py `Identity`). The SecureAgent half, dry run:

```text
$ kubectl --context kind-kagent-lab create --dry-run=server -f <SecureAgent uk8s-platform-hello-classic, purpose hello-classic>
The secureagents "uk8s-platform-hello-classic" is invalid: : ValidatingAdmissionPolicy 'uk8s-secure-agent-identity' with binding 'uk8s-secure-agent-identity' denied request: uk8s-secure-agent-identity: a ClassicSecureAgent's name must end in -classic and a SecureAgent's must not, so the two kinds never derive the same namespace or audience (KRO-003)

$ kubectl --context kind-kagent-lab create --dry-run=server -f <SecureAgent uk8s-platform-hellox, purpose hellox>   (control)
secureagent.kro.run/uk8s-platform-hellox created (server dry run)
```

The first attempt right after the policy update was admitted; the same request 5 s later was refused (the API server's
policy cache lags an update by a few seconds). The refusal above is the re-run.

## 5. AlreadyExists by server dry run (Kimi 8)

A second SecureAgent with an existing name, server dry run (the live object's spec, metadata reduced to the name):

```text
$ kubectl --context kind-kagent-lab get secureagent uk8s-platform-hello -o json | jq '<strip server fields>' | kubectl --context kind-kagent-lab create --dry-run=server -f -
Error from server (AlreadyExists): error when creating "STDIN": secureagents.kro.run "uk8s-platform-hello" already exists
```

## 6. Binding scope of uk8s-secure-agent-identity (Kimi 7)

`secureagents.kro.run` (and `classicsecureagents.kro.run` where served) are cluster-scoped; the binding has no
`matchResources`, so it matches every instance of either kind cluster-wide. There is no namespaced instance: a
SecureAgent cannot exist "outside uk8s-*" because it has no namespace; the namespace it generates is
uk8s-<team>-<purpose>, forced by the name rule. Live instances: 7 SecureAgents, all named uk8s-<team>-<purpose>, none with spec.audience set.

## 7. 01:57Z worker rollout facts (Kimi 1)

The kubectl events from 01:57Z have expired (the cluster keeps events about one hour; `kubectl get events` now returns
none in uk8s-* namespaces). What the API still shows:

```text
ValidatingAdmissionPolicy	uk8s-agent-namespace-guard	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicy	uk8s-agent-pod-connect	2026-11-28T03:10:56Z	1
ValidatingAdmissionPolicy	uk8s-agent-pod-shape	2026-11-27T23:48:42Z	3
ValidatingAdmissionPolicy	uk8s-image-digest	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicy	uk8s-mesh-authorization	2026-11-27T23:48:42Z	5
ValidatingAdmissionPolicy	uk8s-mesh-peer-authentication	2026-11-27T23:48:42Z	5
ValidatingAdmissionPolicy	uk8s-pod-baseline	2026-11-27T23:48:42Z	1
ValidatingAdmissionPolicy	uk8s-worker-provenance	2026-11-28T01:55:09Z	1
ValidatingAdmissionPolicyBinding	uk8s-agent-namespace-guard	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicyBinding	uk8s-agent-pod-connect	2026-11-28T03:10:56Z	1
ValidatingAdmissionPolicyBinding	uk8s-agent-pod-shape	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicyBinding	uk8s-image-digest	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicyBinding	uk8s-mesh-authorization	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicyBinding	uk8s-mesh-peer-authentication	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicyBinding	uk8s-pod-baseline	2026-11-27T23:48:42Z	2
ValidatingAdmissionPolicyBinding	uk8s-worker-provenance	2026-11-28T01:55:09Z	1
```

```text
uk8s-assay-evaluator	uk8s-assay-evaluator-workers-7f666bf6b7-fmxbc	2026-11-28T01:57:46Z	uk8s-assay-evaluator-workers-7f666bf6b7	Running
uk8s-guard-findings	uk8s-guard-findings-workers-747b4f5d5b-l69bf	2026-11-28T01:57:46Z	uk8s-guard-findings-workers-747b4f5d5b	Running
uk8s-lookout-review	uk8s-lookout-review-workers-7cf75cb6-4x2pg	2026-11-28T01:57:47Z	uk8s-lookout-review-workers-7cf75cb6	Running
uk8s-overseer-health	uk8s-overseer-health-workers-5fd587c54b-cj4nw	2026-11-28T01:57:47Z	uk8s-overseer-health-workers-5fd587c54b	Running
uk8s-platform-hello	uk8s-platform-hello-workers-6df9d7b968-kb76k	2026-11-28T01:57:48Z	uk8s-platform-hello-workers-6df9d7b968	Running
uk8s-sentinel-investigator	uk8s-sentinel-investigator-workers-57dd69685d-6n9h4	2026-11-28T01:57:46Z	uk8s-sentinel-investigator-workers-57dd69685d	Running
uk8s-warden-completion	uk8s-warden-completion-workers-84d6df587d-5f79p	2026-11-28T01:57:46Z	uk8s-warden-completion-workers-84d6df587d	Running
```

So: `uk8s-worker-provenance` (Deny) was created at 01:55:09Z and is still generation 1; the seven current worker pods and
their ReplicaSets were created at 01:57:46-48Z, under it, and are Running. The ReplicaSet creations therefore passed the
deployment-controller provenance rule. Which generation of `uk8s-agent-pod-shape` admitted the pods at 01:57Z is not
recoverable from the API now (it is at generation 3 and has no change history); today's gate and fixture runs (sections 1
and 2) show the current generation admitting the exact worker only from the replicaset-controller.

## 8. Who can impersonate (GLM 3): `python3 -I scripts/admission/who-can-impersonate.py --context kind-kagent-lab`

```text
roles granting impersonate: ClusterRole admin, cluster-admin, edit, kagent-tools-cluster-admin-role, kro-cluster-role, system:aggregate-to-edit; Role none
ClusterRoleBinding cluster-admin (cluster-wide, role cluster-admin): Group system:masters
ClusterRoleBinding kagent-tools-cluster-admin-rolebinding (cluster-wide, role kagent-tools-cluster-admin-role): ServiceAccount kagent/kagent-tools
ClusterRoleBinding kro-cluster-role-binding (cluster-wide, role kro-cluster-role): ServiceAccount kro-system/kro
ClusterRoleBinding kubeadm:cluster-admins (cluster-wide, role cluster-admin): Group kubeadm:cluster-admins
who-can-impersonate: 4 binding(s) grant impersonate; read only, nothing changed
```

Each of these subjects can pass every provenance check by impersonating the replicaset-controller, kro or ate-controller.
Notably the kagent tools service account (`kagent/kagent-tools`, part of the pre-existing kagent install, not changed
here) holds cluster-admin, impersonate included. Recorded as BACKLOG ADM-IMP-01.

## 9. Shared hostPath /var/lib/ate (Kimi 3), read only

One node (`<LAB_NODE>`). Pods that mount hostPath /var/lib/ate:

```text
ate-system	atelet-klr6d	<LAB_NODE>
kagent	kagent-default-7965d96fb5-7ht6t	<LAB_NODE>
uk8s-assay-evaluator	uk8s-assay-evaluator-workers-7f666bf6b7-fmxbc	<LAB_NODE>
uk8s-guard-findings	uk8s-guard-findings-workers-747b4f5d5b-l69bf	<LAB_NODE>
uk8s-lookout-review	uk8s-lookout-review-workers-7cf75cb6-4x2pg	<LAB_NODE>
uk8s-overseer-health	uk8s-overseer-health-workers-5fd587c54b-cj4nw	<LAB_NODE>
uk8s-platform-hello	uk8s-platform-hello-workers-6df9d7b968-kb76k	<LAB_NODE>
uk8s-sentinel-investigator	uk8s-sentinel-investigator-workers-57dd69685d-6n9h4	<LAB_NODE>
uk8s-warden-completion	uk8s-warden-completion-workers-84d6df587d-5f79p	<LAB_NODE>
```

Directory on the node (`docker exec <node> ls -la /var/lib/ate`, top level and subdirectories; the per-actor, per-snapshot and per-worker directory names are UUIDs, replaced by `<id-N>` here, the same N for the same UUID):

```text
total 8
drwxr-xr-x 1 root root 322 Nov 26 14:43 .
drwxr-xr-x 1 root root 156 Nov 26 14:41 ..
drwx------ 1 root root 360 Nov 28 03:02 actors
-rw------- 1 root root  37 Nov 26 14:41 cache-boot-id
drwx------ 1 root root  44 Nov 26 14:41 image-cache
drwxr-xr-x 1 root root  20 Nov 26 14:41 sandbox-asset-cache
drwx------ 1 root root   0 Nov 26 14:42 sandbox-asset-scratch
-rw------- 1 root root 656 Nov 26 14:42 sandbox-runtime-index.json
drwxr-xr-x 1 root root  20 Nov 26 14:41 snapshot-cache
drwx------ 1 root root   0 Nov 28 03:02 snapshot-scratch
drwx------ 1 root root 360 Nov 28 03:02 snapshots
srw------- 1 root root   0 Nov 26 14:41 worker-support.sock
drwx------ 1 root root 576 Nov 28 01:57 workers
/var/lib/ate/cache-boot-id
/var/lib/ate/sandbox-runtime-index.json
/var/lib/ate/worker-support.sock

/var/lib/ate/actors:
<id-1>
<id-2>
<id-3>
<id-4>
<id-5>

/var/lib/ate/image-cache:
layers
manifests
version

/var/lib/ate/sandbox-asset-cache:
entries
tmp

/var/lib/ate/sandbox-asset-scratch:

/var/lib/ate/snapshot-cache:
entries
tmp

/var/lib/ate/snapshot-scratch:

/var/lib/ate/snapshots:
<id-1>
<id-2>
<id-3>
<id-4>
<id-5>

/var/lib/ate/workers:
<id-6>
<id-7>
<id-8>
<id-9>
<id-10>
<id-11>
<id-12>
<id-13>
162M	/var/lib/ate/actors
4.0K	/var/lib/ate/cache-boot-id
219M	/var/lib/ate/image-cache
159M	/var/lib/ate/sandbox-asset-cache
0	/var/lib/ate/sandbox-asset-scratch
4.0K	/var/lib/ate/sandbox-runtime-index.json
880K	/var/lib/ate/snapshot-cache
0	/var/lib/ate/snapshot-scratch
300K	/var/lib/ate/snapshots
0	/var/lib/ate/worker-support.sock
```

Finding: all seven agents' worker pods (plus Substrate's atelet and the pre-existing kagent-default pod) mount the same
node directory read-write. Per-actor, per-snapshot and per-worker subdirectories are root-owned with mode 0700, which does
not separate them: every worker runs as root with DAC_OVERRIDE and FOWNER, so each can read and write every other
agent's actors, snapshots, image cache and the shared worker-support socket. Separation is not proven; it is an open
security defect (BACKLOG ADM-HOST-01). Whether Substrate's gVisor sandbox confines the agent code inside a worker from
this mount was not tested here.
