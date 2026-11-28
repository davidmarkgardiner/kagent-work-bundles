# Team completion on the lab cluster (2026-11-28)

Specialists: kagent, Substrate and agentgateway; Kubernetes security and encryption; Istio and mesh.

What was changed and run on 2026-11-28 (UTC) on the factory host's one kind cluster (context `kind-kagent-lab`: kagent
1.0.1, Substrate v1.0.1, agentgateway v1.7.0, Istio 1.31.4 revision 1-31, kro v0.10.0). Lab evidence only: every control
stays **work-unverified** on the work cluster. Free memory was 15 GiB at every step (the scripts refuse below 5 or 6 GiB).
Tokens were minted from the lab issuer key outside the repository into private temporary files and never printed.

## Results per agent

| Agent | Ready | Allowed caller completes (HTTPS gateway) | No token | Other audience | Unlisted caller | Cross-agent | Granted tool through the gateway (lab token) | Own tool call by the agent |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| hello `uk8s-platform-hello` | yes | 200 `TASK_STATE_COMPLETED` | 401 | 403 | 403 | 403 | no tools | not applicable |
| Assay `uk8s-assay-evaluator` | yes | 200 completed | 401 | 403 | 403 | 403 | 200; 4 ungranted refused | not proven (below) |
| Warden `uk8s-warden-completion` | yes | 200 completed | 401 | 403 | 403 | 403 | 200; 3 ungranted refused | not proven |
| Lookout `uk8s-lookout-review` | **yes (new)** | **200 completed (new)** | 401 | 403 | 403 | 403 | 200; 4 ungranted refused | not proven |
| Sentinel `uk8s-sentinel-investigator` | **yes (new)** | **200 completed (new)** | 401 | 403 | 403 | 403 | 200; 2 ungranted refused | **not possible in this lab: exact blockers below** |
| Overseer `uk8s-overseer-health` | **yes (new agent)** | **200 completed** | 401 | 403 | 403 | 403 | 200; 2 ungranted refused | not proven |
| Guard `uk8s-guard-findings` | **yes (new agent)** | **200 completed** | 401 | 403 | 403 | 403 | no tools | not applicable |

Source: `bash scripts/kro/prove.sh hello assay warden lookout sentinel overseer guard`, 00:37:03Z to 00:39:43Z, exit 0,
**164 PASS, 0 FAIL** (the run before this work: 123 PASS, 6 FAIL for Lookout and Sentinel). The tool column uses tokens the
lab issuer mints with the agent's subject, as before; it proves the gateway's per-grant enforcement, not the agent's own call.

## 1. Lookout and Sentinel: a real skill source

### How kagent 1.0.1 loads skills (read from the lab CRD and observed)

`Agent.spec.template.inline.skills[].source` (api.kagent.dev/v1alpha3) takes exactly one of `git` {`url` http(s), full
40 or 64 hex `commit`}, `oci` (a reference pinned `@sha256:`) or `bucket.s3` {bucket, endpoint, key, versionId}, plus a
relative `path` (`kubectl --context kind-kagent-lab get crd agents.api.kagent.dev -o json`).

1. **Git cannot work in this design (defect found, fixed in the RGD).** An in-cluster read-only Git server (smart HTTP,
   reproducible commit) was built first. The runtime clones the commit itself, inside the gVisor sandbox, while the golden
   snapshot is built, and failed with `fatal: unable to access 'http://<skill git service>/gitops.git/': Could not resolve
   host` then `materialize skill "uk8s-merge-request-review": exit status 128`. The ActorTemplate Substrate received
   (ate-api-server `GetActorTemplate`) carries `golden_egress_policy` with one rule only: `<KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local`
   port 8083 with a `kagent-bootstrap` actor JWT. An `EgressPolicy` naming the Git origin, referenced from
   `Agent.spec.egressPolicyRefs`, was admitted (`EgressPoliciesApplied` True) and a new revision built, and the clone still
   failed the same way: kagent 1.0.1 does not add skill origins or EgressPolicies to the golden egress policy. The Git server
   and the EgressPolicies were removed again.
2. **OCI works.** A throwaway diagnostic Agent with an `oci` skill (a public image by digest) showed atelet logging
   `Image cache miss` then `Image pulled into layer cache`, and the runtime reading the mounted artifact
   (`validate mounted artifact: lstat /run/kagent/artifacts/<id>/skills`): Substrate's atelet (ate-system, outside the
   sandbox) pulls the image and mounts it. The diagnostic Agent was deleted.

### What was built

- `scripts/kro/lab/skills_oci.py`: builds the skills in `examples/gitops/skills` as one OCI image (one uncompressed tar
  layer `skills/<name>/...`, owner 0:0, fixed mtime, sorted), offline and reproducibly: digest
  `sha256:c8c1df3224bb25f50d4a6b5439a66f772aab0f4b2db01b75a7fb8754189cebbb`.
- `scripts/kro/lab/skills_registry.py`: a read-only OCI distribution endpoint (GET and HEAD of one repository; every write
  answered 405), served from a ConfigMap.
- `scripts/kro/lab/uk8s-skills-source.yaml` and `scripts/kro/skills.sh`: namespace `uk8s-platform-skills` in the mesh
  (sidecar, STRICT, allow-nothing, default-deny NetworkPolicy), Python image pinned by digest, non-root, read-only root,
  all capabilities dropped. atelet is outside the mesh, so port 5000 of this one pod is PERMISSIVE
  (`uk8s-skills-atelet-pull`), the only allow rule is GET and HEAD on `/v2/` and `/v2/uk8s-skills/*`
  (`uk8s-skills-allow-pull`), and the NetworkPolicy admits only `ate-system` pods labelled `app=atelet`. The Service has a
  fixed private cluster IP (`SKILLS_REGISTRY_IP`, private settings) because the OCI client pulls a private address over
  plain HTTP and would try HTTPS for a DNS name.
- `rgd/uk8s-secure-agent.yaml`: every skill renders as `{"oci": "<SKILLS_OCI_REF>", "path": <skill path>}`; the owner
  requests are unchanged in shape (Lookout and Sentinel descriptions now name their skill).
- Admission (`policies/admission/uk8s-admission.yaml`): the two recorded exceptions above, exact by namespace, name,
  selector, port, methods and paths, beside the JWKS one; lookalike fixtures `bad/peer-skills-lookalike.yaml` and
  `bad/authz-skills-lookalike.yaml` must be refused. No policy was weakened otherwise.

### Commands and output

```text
$ ADMISSION_CONTEXT=kind-kagent-lab bash scripts/admission/up.sh          # 00:36Z
admission: applied: uk8s-agent-namespace-guard=["Deny"] uk8s-agent-pod-shape=["Deny"] uk8s-image-digest=["Warn","Audit"] uk8s-mesh-authorization=["Deny"] uk8s-mesh-peer-authentication=["Deny"] uk8s-pod-baseline=["Deny"]
$ bash scripts/kro/skills.sh                                               # 00:36Z (server-side dry run first)
deployment "uk8s-skills-registry" successfully rolled out
skills.sh: skill source ready on kind-kagent-lab
SKILLS_OCI_REF=<SKILLS_REGISTRY_IP>:5000/uk8s-skills@sha256:c8c1df3224bb25f50d4a6b5439a66f772aab0f4b2db01b75a7fb8754189cebbb
$ bash scripts/kro/install.sh                                              # 00:36:40Z, after SKILLS_OCI_REF was set
install.sh: kro 0.10.0 and uk8s-secure-agent applied to context kind-kagent-lab
$ kubectl --context kind-kagent-lab -n uk8s-<agent> get agent ...          # 00:36:56Z
["<SKILLS_REGISTRY_IP>:5000/uk8s-skills@","True","Ready","ActorTemplate golden snapshot is ready"]   (Lookout)
["<SKILLS_REGISTRY_IP>:5000/uk8s-skills@","True","Ready","ActorTemplate golden snapshot is ready"]   (Sentinel)
skill source access log (atelet's pull, through the sidecar):
"GET /v2/ HTTP/1.1" 200
"GET /v2/uk8s-skills/manifests/sha256:c8c1df32... HTTP/1.1" 200
"GET /v2/uk8s-skills/blobs/sha256:83df22d5... HTTP/1.1" 200
"GET /v2/uk8s-skills/blobs/sha256:b8eedce4... HTTP/1.1" 200
Lookout worker: "msg":"wired local skills","skill_count":1,"skills_directory":"/skills"
```

Both had been retrying the golden build since 2026-11-27T21:34Z (17 retries). Then `prove.sh` (above) passed every check
for both, including A2A completion through the HTTPS gateway.

## 2. Overseer and Guard

Owner requests `examples/gitops/secure-agents/overseer.yaml` and `guard.yaml`, from the reference team's
`guard/manifests/agent-health-agent.yaml` and `guard-agent.yaml` (docs/PROVENANCE.md). Overseer: four read-only
Kubernetes tools; Guard: no tools. Added to `examples/grant-matrix.json` and the agent map. Review gate:

```text
$ bash scripts/review-agent-change.sh fdb792c HEAD      # 00:44Z
PASS: no blocking findings, 29 advisory
```

(The first gate run blocked on PUB-001: a cluster IP in `skills.sh` and a test; the address moved to the private settings.)
Installed through kro by `prove.sh` (server-side apply of the owner request); both Ready within the run and passing every
check in the table. The reference's evaluator sub-agents (Warden contracts) were not carried over: the SecureAgent RGD has
no sub-agent field (BACKLOG).

## 3. The agent's own outbound tool call: not possible in this lab, and why

`bash scripts/kro/actor-tool-call.sh sentinel k8s_get_resources` (00:40:25Z, and again 00:42:02Z) asks Sentinel, as its
allowed caller through the HTTPS gateway, to call its granted tool once. Result: the task completes, but the agent has no
MCP tools at all:

```text
agent reply: {"http": 200, "state": "TASK_STATE_COMPLETED", "reply": "I can't make that call: I don't have a tool named
`k8s_get_resources`. My available tools are only: read_file, write_file, edit_file, list_files, grep_file, bash,
ask_user, list_skills, load_skill, and load_skill_resource. ..."}
worker: "msg":"adding MCP tool","tool_filter_count":6,"url":"https://uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>/mcp/uk8s-sentinel-investigator/uk8s-kubernetes-readonly-mcp"
worker: "error":"failed to list MCP tools: ... dial tcp: lookup uk8s-<ENV>.<GATEWAY_DNS_SUFFIX> on <SANDBOX_DNS>:53: no such host",
        "msg":"failed to discover MCP tools; omitting toolset for this invocation"
egress (atenet-egress) for atespace uk8s-sentinel-investigator: only POST /zai/v1/chat/completions 200 (the model)
platform gateway access log for /mcp/uk8s-sentinel-investigator/...: nothing
```

A diagnostic (a throwaway Agent and RemoteMCPServer in `uk8s-sentinel-investigator` pointing at the gateway's in-cluster
Service name, plus a temporary NetworkPolicy admitting `atenet-egress` to the gateway; all three deleted afterwards) took
the call one hop further:

```text
2026-11-28T00:43:24.798045Z	error	request gateway=default/default listener=listener0 route=default/route0 endpoint=uk8s-platform-gateway.uk8s-platform-gateway.svc.cluster.local:8443 http.method=POST http.host=uk8s-platform-gateway.uk8s-platform-gateway.svc.cluster.local http.path=/mcp/uk8s-sentinel-investigator/uk8s-kubernetes-readonly-mcp http.version=HTTP/2.0 http.status=503 protocol=http ate.atespace=uk8s-sentinel-investigator error="upstream call failed: Connect: invalid peer certificate: UnknownIssuer" reason=UpstreamFailure duration=9ms substrate.connect.authority="<GATEWAY_SERVICE_IP>:8443"
worker: "failed to list MCP tools: failed to init MCP session: ... Service Unavailable"
```

The exact missing pieces, in order:

1. **Name**: the RemoteMCPServer URL host `uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>` exists only in the
   test client's pinned resolution; the sandbox resolves through cluster DNS (protected `kube-system`). Fix in our own
   files: point the tool URL at the gateway Service name and add it to the route hostnames (the serving certificate already
   has that name).
2. **Network**: the gateway's NetworkPolicy admits only agent namespaces, but the runtime's calls arrive from Substrate's
   egress gateway (`ate-system/atenet-egress`). Fix in our own files (LabPlatform RGD).
3. **TLS trust (blocking, protected namespace)**: atenet-egress terminates the runtime's TLS (its own MITM CA,
   `egress-mitm.ate.dev`, mounted into the sandbox) and re-originates TLS to the gateway, and refuses the lab CA:
   `invalid peer certificate: UnknownIssuer`. Trusting the lab CA needs a change to Substrate's egress configuration in
   `ate-system`, which this build may not touch (David to decide), or a gateway certificate from a CA atenet-egress already
   trusts.
4. **Token (not reached)**: atenet-egress would inject a Substrate actor JWT (audience `<ns>/<server>`), but the tool
   routes trust only the lab issuer (`AGENT_JWT_ISSUER`); Substrate's issuer, JWKS and subject format are still unverified.

So "a granted tool called by the agent itself succeeds" and "an ungranted tool called by the agent itself is refused at the
gateway" are **not proven**. Also observed: kagent 1.0.1's runtime gives every agent built-in `read_file`, `write_file`,
`edit_file`, `bash` and `ask_user` tools inside its gVisor sandbox, whatever its tool grants (BACKLOG).

## 4. Re-runs

The quoted smoke output below predates the live-sync check. Mesh-check verified live istiod sync for 16 of 18 pods. The 2 agentgateway pods were UNVERIFIED. mTLS traffic was proven on 3 sampled hops. [Mesh receipt](mesh-tls.md).

| Run | When (UTC) | Result |
| --- | --- | --- |
| `scripts/kro/prove.sh` (seven agents) | 00:37:03 to 00:39:43 | exit 0, 164 PASS, 0 FAIL |
| `scripts/replica/smoke.sh` | 00:41 to 00:43 | exit 0, "smoke: all checks passed", 20 PASS |
| `scripts/replica/mesh-check.sh` | 00:46:13 | Historical marker check passed for 18 pods in 14 uk8s-* namespaces (a run at 00:45:00 during the break-in suite flagged only the suite's own deliberately plain probe pod in `uk8s-attack-probe`, which the suite then removed) |
| `python3 tests/attack/run.py --context kind-kagent-lab` | 00:43:53 to 00:44:57 | exit 3: PASS 20, FAIL 0, INCONCLUSIVE 2 (BP-01, BP-05: a drop with no decision event to attribute it), SKIPPED 8; the same totals as the hardening2 run, no regression; the current evidence files contain the later 03:45Z run |

### prove.sh lines per agent

```text
prove.sh: start 2026-11-28T00:37:03Z context=kind-kagent-lab available_gib=15
PASS TLS: caller to gateway, certificate verified for uk8s-<ENV>.<GATEWAY_DNS_SUFFIX> (no token: the gateway answers 401): 401
PASS uk8s-platform-hello SecureAgent Ready: True
PASS uk8s-platform-hello service account mounts no token: false
PASS uk8s-platform-hello allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-platform-hello no token: 401
PASS uk8s-platform-hello token for another audience: 403
PASS uk8s-platform-hello token for a caller not on the list: 403
PASS uk8s-assay-evaluator SecureAgent Ready: True
PASS uk8s-assay-evaluator service account mounts no token: false
PASS uk8s-assay-evaluator allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-assay-evaluator no token: 401
PASS uk8s-assay-evaluator token for another audience: 403
PASS uk8s-assay-evaluator token for a caller not on the list: 403
PASS uk8s-warden-completion SecureAgent Ready: True
PASS uk8s-warden-completion service account mounts no token: false
PASS uk8s-warden-completion allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-warden-completion no token: 401
PASS uk8s-warden-completion token for another audience: 403
PASS uk8s-warden-completion token for a caller not on the list: 403
PASS uk8s-lookout-review SecureAgent Ready: True
PASS uk8s-lookout-review service account mounts no token: false
PASS uk8s-lookout-review allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-lookout-review no token: 401
PASS uk8s-lookout-review token for another audience: 403
PASS uk8s-lookout-review token for a caller not on the list: 403
PASS uk8s-sentinel-investigator SecureAgent Ready: True
PASS uk8s-sentinel-investigator service account mounts no token: false
PASS uk8s-sentinel-investigator allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-sentinel-investigator no token: 401
PASS uk8s-sentinel-investigator token for another audience: 403
PASS uk8s-sentinel-investigator token for a caller not on the list: 403
PASS uk8s-overseer-health SecureAgent Ready: True
PASS uk8s-overseer-health service account mounts no token: false
PASS uk8s-overseer-health allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-overseer-health no token: 401
PASS uk8s-overseer-health token for another audience: 403
PASS uk8s-overseer-health token for a caller not on the list: 403
PASS uk8s-guard-findings SecureAgent Ready: True
PASS uk8s-guard-findings service account mounts no token: false
PASS uk8s-guard-findings allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-guard-findings no token: 401
PASS uk8s-guard-findings token for another audience: 403
PASS uk8s-guard-findings token for a caller not on the list: 403
PASS mesh-check: every uk8s-* pod has a mesh data plane: PASS
PASS uk8s-platform-hello token on uk8s-assay-evaluator route: 403
PASS uk8s-assay-evaluator token on uk8s-warden-completion route: 403
PASS uk8s-warden-completion token on uk8s-lookout-review route: 403
PASS uk8s-lookout-review token on uk8s-sentinel-investigator route: 403
PASS uk8s-sentinel-investigator token on uk8s-overseer-health route: 403
PASS uk8s-overseer-health token on uk8s-guard-findings route: 403
PASS uk8s-guard-findings token on uk8s-platform-hello route: 403
prove.sh: 0 failed checks on context kind-kagent-lab (2026-11-28T00:39:43Z)
```

## Checks

`bash factory/checks.sh` (00:54Z to 00:58Z): exit 0, 573 tests OK, `check_bundle: OK (384 files, 783 links, 81 rules, 10
skills)`. `scripts/kro/skills.sh` re-ran at 00:53Z after the manifest's flow mappings were rewritten in block style for the
naming check (no change on the cluster). Defects fixed with a test each (tests/test_team_complete.py): skills rendered as
Git (`RgdUsesOciSkills`), the admission policies refusing the skill source (`AdmissionExceptions` and two lookalike
fixtures), a cluster IP in the repository (`test_requires_the_registry_address_setting`), and the probe script staying
read-only (`ActorToolCallScript`); the team tests in tests/test_kro.py, tests/test_live_map.py,
tests/test_agent_map_graph.py and tests/test_agent_map_page.py now expect seven owner requests.

## Changes on the cluster

- Added: namespace `uk8s-platform-skills` (ServiceAccount, Deployment and Service `uk8s-skills-registry`, ConfigMaps
  `uk8s-skills-code` and `uk8s-skills-blobs`, PeerAuthentications `uk8s-default` and `uk8s-skills-atelet-pull`,
  AuthorizationPolicies `uk8s-allow-nothing` and `uk8s-skills-allow-pull`, NetworkPolicies `uk8s-default-deny` and
  `uk8s-skills-flows`).
- Added through kro: SecureAgents `uk8s-overseer-health` and `uk8s-guard-findings` and everything they generate in their
  namespaces.
- Changed: the `uk8s-secure-agent` RGD (skills from OCI) and, through it, the Lookout and Sentinel Agents (new revisions;
  kro and kagent rebuilt their golden snapshots; their worker pods were not restarted); the SecureAgents
  `uk8s-lookout-review` and `uk8s-sentinel-investigator` (description); the ValidatingAdmissionPolicies
  `uk8s-mesh-authorization` and `uk8s-mesh-peer-authentication` (the two exceptions); `helm upgrade --install kro` re-ran
  at the same version (no change).
- Created and deleted again during diagnosis: Deployment, Service, ServiceAccount, ConfigMaps and Istio policies of the
  first Git-based skill server in `uk8s-platform-skills`; EgressPolicies `uk8s-lookout-review-skills` and
  `uk8s-sentinel-investigator-skills`; Agents `uk8s-skilltest-agent` (in `uk8s-lookout-review`) and
  `uk8s-actordiag-agent` with RemoteMCPServer `uk8s-actordiag-mcp` (in `uk8s-sentinel-investigator`); NetworkPolicy
  `uk8s-actordiag-allow-egress` (in `uk8s-platform-gateway`, about one minute). A manual patch of Sentinel's
  RemoteMCPServer URL was reverted by kro within seconds.
- Nothing in `default`, `kagent`, `ate-system`, `agentgateway-system`, `podcertificate-controller-system`,
  `local-path-storage` or `kube-system` was changed; their Services were only read or port-forwarded.
- The private settings file (outside the repository) gained `SKILLS_OCI_REF` and `SKILLS_REGISTRY_IP`.
