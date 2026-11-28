# Proof build: the one cluster rebuilt from nothing by cluster/rebuild.sh (28 Nov 2026)

Date: 2026-11-28, 01:27 to 01:39 UTC. Commit built: 7861bcd (the integration branch that became main). Host free memory at start: 15 GiB (preflight needs 12 for a proof build).
Command: `cluster/rebuild.sh --prove-as kagent-proof` (settings file outside the repository; the model key only from the environment, delivered to the cluster on stdin).
The live cluster (kind-kagent-lab, kind cluster <LAB_CLUSTER>) was beside it throughout and was not touched: every call used the proof context.

## What happened
1. First build, from nothing: preflight, cluster, gateway-api, agentgateway, model-route, substrate, kagent, replica, kro, platform, skills, admission, agents and the first smoke ran in about five minutes (images were cached on the host). The base smoke and the replica smoke passed (all checks). The KRO proof then failed at its first gateway call with "could not forward both gateway ports": stale kubectl port-forwards left by earlier builders on the live context held the local ports 18190, 18191 and 18300. This is a defect in the proof script (it takes fixed local ports and does not say who holds them); it is in BACKLOG.md.
2. After the three stale forwards were stopped, `cluster/rebuild.sh --cluster kagent-proof --prove-as kagent-proof --only smoke`: **187 PASS, 0 FAIL**, exit 0. This covers the base smoke (releases at the pins, the hello agent completes over A2A), the replica smoke (JWT 200, 401 without a token, 403 for another audience, 401 for an unknown key, STRICT PeerAuthentication, plaintext refused, a meshed non-gateway caller refused with 403), the mesh check (every uk8s pod has a mesh data plane), the hop-by-hop mTLS proofs for both tool servers, the JWKS note (plain HTTP, recorded as such), the Substrate worker checks, and the KRO proof for all seven agents (the grant, audience, wildcard and privileged-pod refusals at admission; each agent route refusing another agent's token with 403).
3. Break-in suite on the proof cluster (`--only attack`): **PASS 18, FAIL 0, INCONCLUSIVE 2 (BP-01, BP-05: observed as timeouts only; no decision names NetworkPolicy or any other layer), SKIPPED 10**. The live cluster's run had 20 PASS: on the proof cluster MS-01 and MS-06 were SKIPPED because the OTel collector is not installed, so the rebuild was missing an observability step at the time (BACKLOG.md; added at 01:44 UTC, commit 2d508fa). No case that ran recorded a FAIL, but 12 of 30 cases had no verdict (2 INCONCLUSIVE, 10 SKIPPED), so this run does not show that no attack would succeed.
4. A second full run on the same cluster: every setup step reported "already applied" (Gateway API CRDs, agentgateway, Substrate and kagent, replica, kro, platform, skills, admission) and changed nothing. Its KRO proof failed again on a port: a forward started by the previous prove run was still bound to 18190 and 18191, so the proof script leaves its own port-forward behind. Also in BACKLOG.md.

Reading (added 2026-11-28 after the final review): the break-in step of this run was incomplete (10 SKIPPED, not a complete proof), and step 4's kro proof failed; the "187 PASS" is the smoke step re-run after the stale forwards were stopped by hand, not an unattended clean run.

## What this proves, and what it does not
- Proves: the whole stack (kind, Gateway API, agentgateway, Substrate, kagent, Istio, the replica gateway and JWT, kro, the lab platform, the OCI skills source, the six admission policies and the seven agents) comes up from this repository in about five minutes on this host, with the pins in versions.lock.json, and passes the smoke and the KRO proof.
- Does not prove: a rebuild with cold image caches or without the lab's network; the observability stack (not a rebuild step at the time of this run; added afterwards, offline coverage only); the plain-HTTP hops and the other items listed in docs/ASSURANCE.md; anything on the work AKS cluster.
- The two defects found by this run (fixed ports in the proof script, no cleanup of its own port-forward; the missing observability step) were open when it ran; both were fixed later on 2026-11-28 with offline coverage only. The full proof run has not been repeated, so it is not yet shown clean end to end.


## Second proof, 28 Nov 2026, 10:00 to 10:55 UTC: cold start on lab VM 203, completed on the factory host

Base: trunk main 74035c6. Fixes were made on branch direct/rebuild-proof-vm, commits 6ed1074 to 3f7b9d0. Command each time:
`REAL_TOOLS=1 CLUSTER_SETTINGS=<proof-settings.env> cluster/rebuild.sh --cluster kagent-proof --prove-as kagent-proof [--from STEP]`.
The model key came from the environment only and reached the remote process on ssh stdin. The optional `tools` step ran.

### Part 1: VM 203, cold image caches, partial (10:03 to 10:30 UTC)

This was the first build with no images in the cluster's cache. The VM had 15 GiB free and 8 CPUs, and the kindest/node image was already on the VM's
Docker. Two stopped kind clusters were on the VM and were not touched. The work moved off the VM at 10:31 on David's instruction.
That cluster was then destroyed (`cluster/destroy.sh`, recorded in the lab registry). VM 203 was unreachable from 10:55, so the cold run was not repeated there.

| Run (UTC) | Commit | From | Result | Step durations |
| --- | --- | --- | --- | --- |
| 10:03:28 (673 s) | 6ed1074 | start | FAIL at `replica` | cluster 64 s, gateway-api 2 s, agentgateway 18 s, model-route 1 s, **substrate 6 min 7 s** (cold pulls), kagent 15 s, replica 3 min 26 s, then timed out |
| 10:15:36 (63 s) | 7612a08 | replica | FAIL at `admission` | replica 8 s, observability 55 s |
| 10:18:18 (62 s) | fff9553 | admission | FAIL at `admission` | type-checking did not finish (kube-controller-manager down, see below) |
| 10:19:54 (4 s) | fff9553 | admission | FAIL at `kro` | admission 2 s |
| 10:23:25 (189 s) | d64ea26 | kro | FAIL at `smoke` | kro 21 s, platform 9 s, skills 5 s, agents 10 s, tools 50 s, smoke 93 s: 221 PASS, 36 FAIL |
| 10:29:43 (0 s) | d33d33c | substrate | refused by preflight | 11 GiB free with the 12 GiB proof floor |

What the VM showed about the environment: while images were being pulled, iowait was 10 to 26 %. etcd logged 110 "apply request took too long" warnings, some
up to 9 s. kube-controller-manager and kube-scheduler lost their leases and went into CrashLoopBackOff five or six times, and the agentgateway
controller restarted six times. The control plane recovered once the pulls stopped. This is a property of the VM disk. The bundle did not change because of it, but it
is why the admission type-check timed out once.

### Part 2: factory build host, warm image caches, complete (10:33 to 10:55 UTC)

**This is not a cold-cache run.** The host had pulled every image before. The proof cluster was built beside the live cluster (kind cluster <LAB_CLUSTER>,
context kind-kagent-lab), which was not touched. Every call used context kind-kagent-proof. Free memory was 15 GiB at the start.

First build from nothing, commit 23048ec: **exit 3, built, smoke passed, break-in suite inconclusive (no FAIL)**. Total 638 s (10 min 38 s).
Step durations: preflight 1 s, cluster 28 s, gateway-api 1 s, agentgateway 10 s, model-route 1 s, substrate 2 min 8 s, kagent 11 s, replica 51 s,
observability 19 s (it finished between replica and kro), admission 1 s, kro 15 s, platform 7 s, skills 5 s, agents 21 s, tools 1 min 32 s, smoke 3 min 3 s, attack 1 min 4 s.

- Smoke: **305 PASS, 0 FAIL**. That is 79 in the real-tools proof, 23 in the base and replica smoke, 202 in the KRO proof (all seven SecureAgents Ready
  and proven), and admission fixtures 57 of 57 as expected in deny mode. These are historical runner counts.
  The real-tools event cell in both smoke runs awaits the [stricter check](real-tools.md).
- Break-in suite (the rebuild's `attack` step, then again directly with `tests/attack/run.py --context kind-kagent-proof --proof-context
  kind-kagent-proof`, same result): **31 cases: PASS 20, FAIL 0, INCONCLUSIVE 3 (BP-01, BP-05, DS-02), SKIPPED 8 (AT-07, AZ-04, BP-04,
  MS-04, MS-05, SC-01, EG-01, DS-01)**, exit 3. MS-01 and MS-06 ran and PASSED, so the observability step works. The result matches the committed
  lab run. It is not a complete proof, because 11 cases have no verdict.
- Idempotence: a second full run at 10:45 stopped at `tools` (defect 7 below). After the fix, a full run at commit 3f7b9d0 (10:48:43 to 10:54:44, 361 s) reported
  every setup step "already applied / up to date" (all 15 setup steps in 9 s). tools re-applied its manifests and proved them again, and smoke passed again with 305 PASS, 0 FAIL, 57 of 57.
  The break-in suite gave the same totals. Diffs taken before the second run and after the third run: `helm list -A` (11 releases: name, namespace, revision, chart, status)
  was **identical**. The generations of 167 objects (Gateways, HTTPRoutes, agentgateway backends and policies, SecureAgents, RGDs, admission
  policies, Deployments, Istio AuthorizationPolicies and PeerAuthentications) were **identical**. Nothing changed.
- Destroy: `cluster/destroy.sh --cluster kagent-proof --yes` at 10:55 deleted only kind cluster kagent-proof. <LAB_CLUSTER> and the current
  context kind-kagent-lab were unchanged.

### Defects found and fixed (each with an offline test)

1. **Preflight counted stopped kind clusters as live** (6ed1074). Two exited clusters on the VM blocked every proof build. A proof build now counts only clusters with a
   running node (it fails closed on a Docker error) and lists stopped ones as untouched. `test_proof_build_ignores_stopped_clusters`.
2. **Pod readiness waits of 180 to 300 s were too short for cold image pulls** (7612a08). uk8s-hello needed 1 min 29 s waiting for its pull
   on the VM and missed the rollout deadline. Every rollout and pod Ready wait now uses `ROLLOUT_TIMEOUT` (default 600 s). `tests/test_cold_cache_timeouts.py`.
3. **A tag-only WORKER_IMAGE failed 13 minutes into the build** (fff9553). Preflight now refuses it before anything is built.
   `test_tag_only_worker_image_stops_before_creation`.
4. **On a fresh cluster the worker admission gate could never pass** (d64ea26). Its namespace pair dry-runs as kro's ServiceAccount, which has no RBAC until
   the kro chart is installed, and the chart came after the gate. The chart is now installed first. The identity policy and RGDs still wait for the gate. tests/test_kro.py
   InstallScripts. Note: this narrows the second-review A1 wording "stops before helm" to "stops before the identity policy and any RGD".
5. **Defects in the fresh-cluster smoke** (d33d33c). A full `MODEL_GATEWAY_HOST` gave the model URL `.svc.cluster.local` twice, so every agent task
   failed. Preflight now refuses it. A fresh cluster lacked the live DENY probe `uk8s-adm-deny-probe`, which smoke now creates once. real-tools prove left
   its probe namespace terminating, so mesh-check saw an unmeshed pod; it now waits for the namespace to go. kro prove called `probes` from its EXIT trap before defining it, and its
   worker `stats/prometheus` read (refused in an agent namespace by uk8s-agent-pod-connect) ended the proof under `set -e`. Both are fixed.
   `test_full_model_gateway_host_stops_before_creation`, `test_smoke_creates_the_live_deny_probe_once`.
6. **The 12 GiB proof floor also applied to re-runs on the existing proof cluster** (23048ec). Its own memory is already in use, so every re-run on a 15 GiB host
   was refused. Re-runs now use `MIN_AVAILABLE_GIB`. `test_proof_rerun_uses_the_normal_memory_floor`.
7. **real-tools install bound terminating namespaces** (3f7b9d0). Straight after a break-in run, `uk8s-attack-probe` was terminating and
   refused the RoleBinding. Only Active namespaces are bound now. `test_install_binds_only_active_namespaces`.

The private proof settings file outside the repository also had two wrong values, a tag-only `WORKER_IMAGE` and a full `MODEL_GATEWAY_HOST`. Both were corrected
to the documented forms (the placeholder, and the `<service>.<namespace>` form). Defects 3 and 5 now catch both in preflight.

### What this proves, and what it does not

- Proves: at 3f7b9d0, `cluster/rebuild.sh --prove-as` builds the whole stack from nothing unattended on the factory host, including real tools. It passes
  the smoke and the KRO proof with 0 FAIL, the break-in suite gives 0 FAIL, and a second run changes nothing.
- Does not prove: a complete unattended cold-cache build. On the VM the cold run reached smoke only after fixes and re-runs from the failing step, and the
  fixed bundle was not re-run cold. It also does not prove that no attack would succeed (3 INCONCLUSIVE, 8 SKIPPED), or anything on the work AKS cluster.
