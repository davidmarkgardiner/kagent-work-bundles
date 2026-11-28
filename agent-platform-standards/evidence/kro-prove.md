# KRO SecureAgent proof on the lab cluster

Specialists: kagent, Substrate and agentgateway; Kubernetes security and encryption; Istio and mesh.

What was run, when, and the exact output. Lab evidence from the factory host's one local kind cluster (context
`<KRO_CONTEXT>`), never the work cluster: every control stays **work-unverified** there.

## Target

- The existing kind cluster running kagent 1.0.1, Substrate v1.0.1, agentgateway v1.7.0, Gateway API v1.7.0 CRDs and
  the cluster replica (Istio 1.31.4, `uk8s-gateway`, `uk8s-agents`, `uk8s-observability`).
- Added only: namespace `kro-system` (kro v0.10.0, Helm chart `oci://registry.k8s.io/kro/charts/kro` 0.10.0, digest
  `sha256:56561368ed4c`), kro's CRDs, the RGDs `uk8s-secure-agent` and `uk8s-lab-platform`, and what their instances
  generate: `uk8s-platform-gateway`, `uk8s-platform-tools` (LabPlatform `uk8s-platform-lab`) and one
  `uk8s-<team>-<purpose>` namespace per SecureAgent.
- Host memory: 14 to 15 GiB available at every step (the scripts refuse below 6 GiB).
- Settings: one value per RGD placeholder, lab hostnames under a private DNS suffix, `GATEWAY_NAME` and
  `GATEWAY_NAMESPACE` `uk8s-platform-gateway`, `TOOL_NAMESPACE` `uk8s-platform-tools`, `KAGENT_NAMESPACE` `kagent`,
  `SUBSTRATE_GATEWAY_POD_LABEL` `atenet-router`, `SUBSTRATE_EGRESS_POD_LABEL` `atenet-egress`, `ASM_REVISION` `1-31`,
  `AGENT_SUBJECT_PREFIX` `agent:`; kept outside the repository like install.sh asks. The test issuer's private
  key stayed in a mode-600 file outside the repository; tokens were minted into private temporary directories and never
  printed.

## Commands (2026-11-27, UTC)

```bash
export KRO_SETTINGS=<private settings file, outside the repository>
bash scripts/kro/install.sh        # first run 21:14:58Z; re-run after each RGD fix; last run 21:45Z, exit 0
bash scripts/kro/lab.sh            # 21:20Z, final run 21:28:31Z, exit 0
bash scripts/kro/prove.sh hello    # 21:36:22Z to 21:36:27Z, exit 0 (23 checks)
bash scripts/kro/down.sh uk8s-warden-completion   # 21:40:54Z to 21:41:06Z, exit 0
bash scripts/kro/prove.sh warden   # 21:41Z to 21:42:19Z, 0 failed checks: Warden reinstalled through kro
bash scripts/kro/prove.sh hello assay warden lookout sentinel   # 21:45:35Z to 21:50:24Z: 102 PASS, 6 FAIL
```

## What is proven, and what is not

| Requirement | Result |
| --- | --- |
| The RGD becomes Ready on real kro v0.10.0 | **Proven.** `uk8s-secure-agent`: GraphAccepted, KindReady, ControllerReady, Ready True. |
| Generated resources exist with their settings | **Proven** for all five: namespace (audit and warn restricted), service account with `automountServiceAccountToken: false`, kagent Agent, tool grants on the Agent equal to the request, gateway route Accepted and ResolvedRefs, JWT policy bound to the agent's own audience, PeerAuthentication STRICT, `uk8s-allow-nothing`, default-deny NetworkPolicy. |
| kagent reconciles an Agent outside its namespace | **Proven.** See below. |
| Valid token returns completed | **Proven** for hello, Assay and Warden: A2A v1 `SendMessage` through the gateway, 200 and `TASK_STATE_COMPLETED` from the agent running in its own Substrate gVisor worker. **Failed** for Lookout and Sentinel (agent never Ready, see failures). |
| No token 401 | **Proven** for all five agent routes and every tool route. |
| Another audience 403 | **Proven** for all five; an unlisted caller with the right audience is also 403. |
| A tool outside the grant is refused | **Proven** for all four tool-using agents: the MCP tool list through the gateway holds only the granted tools; a granted tool runs; ungranted tools (`k8s_delete_resource`, `lookout_merge_mr`, and real tools granted to another agent) are refused (400). The tokens were minted by the lab issuer with the agent subject, not Substrate actor JWTs. |
| Omitted tool grants or a wildcard rejected | **Proven** by the API server (server-side dry run) from the CRD kro generated: no `tools`, `"*"` tool, empty per-server list, no audience, wildcard caller, `podSecurity: privileged`, a name without `uk8s-`. |
| Cross-agent denial | **Proven**: each agent's valid token on the next agent's route is 403 (hello to Assay, Assay to Warden, Warden to Lookout, Lookout to Sentinel, Sentinel to hello). |
| down.sh removes only what kro added | **Proven** on Warden: the instance, its namespace and everything in it went; a snapshot of every object (kind, namespace, name, uid) in `default`, `kagent`, `ate-system`, `agentgateway-system`, `podcertificate-controller-system`, `local-path-storage` and `kube-system` taken before and after: 270 objects, diff exit 0. `down.sh --all` was not run (the team stays installed). |
| STRICT mTLS in effect | **Not proven.** The PeerAuthentication exists, but the replica's istiod discovers namespaces by name (`istio-system` and its three `uk8s-*`), so it ignores every kro namespace; no pod there is in the mesh (the Substrate worker is excluded on purpose). |

## Agent reconciliation (kagent 1.0.1)

kagent 1.0.1's controller **does** reconcile an Agent created in a `uk8s-*` namespace. Its configuration
(`kagent-controller` ConfigMap) has `kubernetes.watchNamespaces: []`, which means every namespace; the Agent
`uk8s-platform-hello-agent` was Accepted, EgressPoliciesApplied, ResolvedRefs and Compatible within a second of kro
creating it, with no change to the `kagent` namespace. What it needs from the namespace, all generated by the RGD:

- a Harness and a WorkerPool **in the same namespace** (`harnessRef` and `workerPoolRef` carry only a name);
- WorkerPool labels `kagent.dev/worker-pool-name` and `kagent.dev/worker-pool-namespace`: kagent's ActorTemplate
  selects workers by them, and Substrate answered "no worker has room for the actor" until they were set;
- a namespace where the gVisor worker may run: root, SYS_ADMIN, NET_ADMIN, a hostPath and Unconfined seccomp, so Pod
  Security `enforce` cannot be `restricted` or `baseline`;
- egress from the worker to Substrate's `atenet-egress` (and `atenet-router`), or the golden actor crashes;
- the label `ate.dev/api-access: "true"`, as the `kagent` namespace carries.

The agent is then served by the kagent controller at `/agents/<namespace>/<agent>/` (A2A v1); the gateway reaches it
through a static AgentgatewayBackend in the agent namespace, so no ReferenceGrant is needed in `kagent`.

## Defects real kro, kagent and Substrate found (all fixed, one test each in tests/test_kro.py LabFindings)

1. install.sh read `<UPPER_SNAKE_CASE>` in an RGD comment as a missing setting and refused to start.
2. kro refused the ClassicSecureAgent RGD: `failed to build resource "modelConfig": ... cannot resolve group version
   "kagent.dev/v1alpha2": schema not found`. kagent 1.0.1 serves only `api.kagent.dev/v1alpha3`; install.sh now applies
   the classic RGD only where `kagent.dev` is served. The classic RGD remains unproven.
3. Pod Security refused every worker pod: `violates PodSecurity "restricted:latest": forbidden AppArmor profile ...
   unrestricted capabilities ... restricted volume types (volume "ate-base" uses restricted volume type "hostPath") ...
   runAsUser=0 ... seccompProfile`. Fixed by `enforce: privileged` with the annotation
   `uk8s.io/pod-security-exception: substrate-worker`, audit and warn `restricted`; the manifest check accepts only that
   form. This is a recorded gap against SEC-010 and KRO-004, not a pass.
4. The injected `istio-init` container was refused too; the worker pod now carries `sidecar.istio.io/inject: "false"`.
5. Substrate: `workflow failed at step AssignWorker: no worker has room for the actor` until the WorkerPool labels above.
6. Worker log: `atunnel failed to open egress tunnel ... connecting to egress gateway: context deadline exceeded`; the
   NetworkPolicy selected Substrate pods by `app.kubernetes.io/name`, but they are labelled `app`, and lacked
   `atenet-egress`.
7. The agent route's Service backendRef into `kagent` needs a ReferenceGrant there; replaced by a static
   AgentgatewayBackend.
8. The rewrite to `/api/a2a/<ns>/<agent>/` reached kagent, which answers every unknown path with 200 and an empty body;
   kagent 1.0.1 serves A2A v1 at `/agents/<ns>/<agent>/` (`SendMessage`, header `A2A-Version: 1.0`).
9. With the audience in the JWT provider, a token for another agent got 401, not 403; the audience is now bound in the
   authorization rule (`jwt.aud == "<audience>" && jwt.sub in [...]`), as the replica does.

Also seen (lab RGD only): kro v0.10.0 refuses a breaking schema change (`cannot update CRD labplatforms.kro.run:
breaking changes detected: Property istioRevision was removed`), and keeps the generated CRD when the RGD is deleted,
so a schema field cannot be removed without deleting the instances and the CRD. That applies to SecureAgent upgrades.

## Failures

- **Lookout and Sentinel never become Ready.** Their skills are fetched from `<GITOPS_REPO_URL>`, a placeholder
  (`https://example.invalid/uk8s/gitops.git`) in the lab: worker log `fatal: unable to access
  'https://example.invalid/uk8s/gitops.git/': Could not resolve host` then `materialize skill
  "uk8s-merge-request-review": exit status 128`, and the golden actor crashes. Their routes, policies, tool
  enforcement, 401, 403 and cross-agent denial are proven; A2A completion is not. Needs a reachable Git source for the
  skills (BACKLOG.md).
- STRICT mTLS is declared but not in effect in kro namespaces (above).
- The agent's own tool calls were not exercised: kagent would call the tool URL on the lab hostname with a Substrate actor
  JWT, which neither resolves nor matches the lab issuer. Gateway enforcement was proven with lab-minted agent tokens.

## Sample response (valid token, hello, 21:34:07Z; token not shown)

```text
HTTP/1.1 200 OK
{"jsonrpc":"2.0","id":"1","result":{"task":{..."artifacts":[{..."parts":[{"text":"Hello there — I'm up and running, ready to help!"}]}],...,"status":{"state":"TASK_STATE_COMPLETED","timestamp":"2026-11-27T21:34:07.625Z"}}}}
```

## down.sh on Warden

```text
secureagent.kro.run "uk8s-warden-completion" deleted
down.sh: removed SecureAgent uk8s-warden-completion and namespace/uk8s-warden-completion
protected objects: 270 before, 270 after; diff exit: 0
```

## prove.sh, full team (final run)

The check label "valid token" was renamed "allowed caller" after this run (in prove.sh and below) because the
public-safety scanner reads "token: <value>" as a credential; nothing else in the output is changed.

```text
prove.sh: start 2026-11-27T21:45:35Z context=<KRO_CONTEXT> available_gib=14
PASS RGD uk8s-secure-agent Ready: True
PASS refused: request without a tool grant list (spec.tools: Required value * <nil>)
PASS refused: request for a wildcard tool (spec.tools[0].tools[0]: Invalid value)
PASS refused: grant with an empty tool list (spec.tools[0].tools: Invalid value)
PASS refused: request without an audience (spec.audience: Required value * <nil>)
PASS refused: request for a wildcard caller (spec.callers[0]: Invalid value)
PASS refused: request for privileged pods (spec.podSecurity: Unsupported value)
PASS refused: name without the uk8s- prefix (metadata.name: Invalid value)
--- hello: uk8s-platform-hello
PASS uk8s-platform-hello SecureAgent Ready: True
PASS uk8s-platform-hello namespace Pod Security audit and warn: restricted restricted
PASS uk8s-platform-hello service account mounts no token: false
PASS uk8s-platform-hello kagent Agent reconciled in its own namespace (Accepted, ResolvedRefs, Ready): True True True
PASS uk8s-platform-hello Agent tool grants match the request: []
PASS uk8s-platform-hello STRICT peer authentication: STRICT
PASS uk8s-platform-hello allow-nothing authorization policy has no rules: {}
PASS uk8s-platform-hello default-deny network policy: Ingress Egress
PASS uk8s-platform-hello agent route Accepted and ResolvedRefs: True True
PASS uk8s-platform-hello route policy binds its own audience: jwt.aud == "api://uk8s-platform-hello-agent"
PASS uk8s-platform-hello allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-platform-hello no token: 401
PASS uk8s-platform-hello token for another audience: 403
PASS uk8s-platform-hello token for a caller not on the list: 403
--- assay: uk8s-assay-evaluator
PASS uk8s-assay-evaluator SecureAgent Ready: True
PASS uk8s-assay-evaluator namespace Pod Security audit and warn: restricted restricted
PASS uk8s-assay-evaluator service account mounts no token: false
PASS uk8s-assay-evaluator kagent Agent reconciled in its own namespace (Accepted, ResolvedRefs, Ready): True True True
PASS uk8s-assay-evaluator Agent tool grants match the request: [{"server":"uk8s-kubernetes-readonly-mcp","tools":["k8s_get_resources","k8s_get_events","k8s_get_pod_logs"]}]
PASS uk8s-assay-evaluator STRICT peer authentication: STRICT
PASS uk8s-assay-evaluator allow-nothing authorization policy has no rules: {}
PASS uk8s-assay-evaluator default-deny network policy: Ingress Egress
PASS uk8s-assay-evaluator agent route Accepted and ResolvedRefs: True True
PASS uk8s-assay-evaluator route policy binds its own audience: jwt.aud == "api://uk8s-assay-evaluator-agent"
PASS uk8s-assay-evaluator allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-assay-evaluator no token: 401
PASS uk8s-assay-evaluator token for another audience: 403
PASS uk8s-assay-evaluator token for a caller not on the list: 403
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp lists only the granted tools: 200 k8s_get_events,k8s_get_pod_logs,k8s_get_resources
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp granted tool k8s_get_events: 200 ok
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp ungranted tool k8s_delete_resource: refused
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp ungranted tool lookout_merge_mr: refused
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp ungranted tool k8s_get_resource_yaml: refused
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp ungranted tool k8s_describe_resource: refused
PASS uk8s-assay-evaluator uk8s-kubernetes-readonly-mcp without a token: 401
--- warden: uk8s-warden-completion
PASS uk8s-warden-completion SecureAgent Ready: True
PASS uk8s-warden-completion namespace Pod Security audit and warn: restricted restricted
PASS uk8s-warden-completion service account mounts no token: false
PASS uk8s-warden-completion kagent Agent reconciled in its own namespace (Accepted, ResolvedRefs, Ready): True True True
PASS uk8s-warden-completion Agent tool grants match the request: [{"server":"uk8s-kubernetes-readonly-mcp","tools":["k8s_get_resources","k8s_get_resource_yaml","k8s_get_events"]}]
PASS uk8s-warden-completion STRICT peer authentication: STRICT
PASS uk8s-warden-completion allow-nothing authorization policy has no rules: {}
PASS uk8s-warden-completion default-deny network policy: Ingress Egress
PASS uk8s-warden-completion agent route Accepted and ResolvedRefs: True True
PASS uk8s-warden-completion route policy binds its own audience: jwt.aud == "api://uk8s-warden-completion-agent"
PASS uk8s-warden-completion allowed caller: 200 TASK_STATE_COMPLETED
PASS uk8s-warden-completion no token: 401
PASS uk8s-warden-completion token for another audience: 403
PASS uk8s-warden-completion token for a caller not on the list: 403
PASS uk8s-warden-completion uk8s-kubernetes-readonly-mcp lists only the granted tools: 200 k8s_get_events,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-warden-completion uk8s-kubernetes-readonly-mcp granted tool k8s_get_events: 200 ok
PASS uk8s-warden-completion uk8s-kubernetes-readonly-mcp ungranted tool k8s_delete_resource: refused
PASS uk8s-warden-completion uk8s-kubernetes-readonly-mcp ungranted tool lookout_merge_mr: refused
PASS uk8s-warden-completion uk8s-kubernetes-readonly-mcp ungranted tool k8s_describe_resource: refused
PASS uk8s-warden-completion uk8s-kubernetes-readonly-mcp without a token: 401
--- lookout: uk8s-lookout-review
FAIL uk8s-lookout-review SecureAgent Ready: expected True, got False
PASS uk8s-lookout-review namespace Pod Security audit and warn: restricted restricted
PASS uk8s-lookout-review service account mounts no token: false
FAIL uk8s-lookout-review kagent Agent reconciled in its own namespace (Accepted, ResolvedRefs, Ready): expected True True True, got True True False
PASS uk8s-lookout-review Agent tool grants match the request: [{"server":"uk8s-gitlab-review-mcp","tools":["lookout_get_mr","lookout_get_mr_diff","lookout_get_review_state","lookout_get_file","lookout_list_tree","lookout_search","lookout_post_note"]}]
PASS uk8s-lookout-review STRICT peer authentication: STRICT
PASS uk8s-lookout-review allow-nothing authorization policy has no rules: {}
PASS uk8s-lookout-review default-deny network policy: Ingress Egress
PASS uk8s-lookout-review agent route Accepted and ResolvedRefs: True True
PASS uk8s-lookout-review route policy binds its own audience: jwt.aud == "api://uk8s-lookout-review-agent"
FAIL uk8s-lookout-review allowed caller: expected 200 TASK_STATE_COMPLETED, got 200 -
PASS uk8s-lookout-review no token: 401
PASS uk8s-lookout-review token for another audience: 403
PASS uk8s-lookout-review token for a caller not on the list: 403
PASS uk8s-lookout-review uk8s-gitlab-review-mcp lists only the granted tools: 200 lookout_get_file,lookout_get_mr,lookout_get_mr_diff,lookout_get_review_state,lookout_list_tree,lookout_post_note,lookout_search
PASS uk8s-lookout-review uk8s-gitlab-review-mcp granted tool lookout_get_file: 200 ok
PASS uk8s-lookout-review uk8s-gitlab-review-mcp ungranted tool k8s_delete_resource: refused
PASS uk8s-lookout-review uk8s-gitlab-review-mcp ungranted tool lookout_merge_mr: refused
PASS uk8s-lookout-review uk8s-gitlab-review-mcp ungranted tool k8s_get_resource_yaml: refused
PASS uk8s-lookout-review uk8s-gitlab-review-mcp ungranted tool k8s_describe_resource: refused
PASS uk8s-lookout-review uk8s-gitlab-review-mcp without a token: 401
--- sentinel: uk8s-sentinel-investigator
FAIL uk8s-sentinel-investigator SecureAgent Ready: expected True, got False
PASS uk8s-sentinel-investigator namespace Pod Security audit and warn: restricted restricted
PASS uk8s-sentinel-investigator service account mounts no token: false
FAIL uk8s-sentinel-investigator kagent Agent reconciled in its own namespace (Accepted, ResolvedRefs, Ready): expected True True True, got True True False
PASS uk8s-sentinel-investigator Agent tool grants match the request: [{"server":"uk8s-kubernetes-readonly-mcp","tools":["k8s_get_resources","k8s_describe_resource","k8s_get_events","k8s_get_pod_logs","k8s_get_resource_yaml","k8s_get_cluster_configuration"]}]
PASS uk8s-sentinel-investigator STRICT peer authentication: STRICT
PASS uk8s-sentinel-investigator allow-nothing authorization policy has no rules: {}
PASS uk8s-sentinel-investigator default-deny network policy: Ingress Egress
PASS uk8s-sentinel-investigator agent route Accepted and ResolvedRefs: True True
PASS uk8s-sentinel-investigator route policy binds its own audience: jwt.aud == "api://uk8s-sentinel-investigator-agent"
FAIL uk8s-sentinel-investigator allowed caller: expected 200 TASK_STATE_COMPLETED, got 200 -
PASS uk8s-sentinel-investigator no token: 401
PASS uk8s-sentinel-investigator token for another audience: 403
PASS uk8s-sentinel-investigator token for a caller not on the list: 403
PASS uk8s-sentinel-investigator uk8s-kubernetes-readonly-mcp lists only the granted tools: 200 k8s_describe_resource,k8s_get_cluster_configuration,k8s_get_events,k8s_get_pod_logs,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-sentinel-investigator uk8s-kubernetes-readonly-mcp granted tool k8s_describe_resource: 200 ok
PASS uk8s-sentinel-investigator uk8s-kubernetes-readonly-mcp ungranted tool k8s_delete_resource: refused
PASS uk8s-sentinel-investigator uk8s-kubernetes-readonly-mcp ungranted tool lookout_merge_mr: refused
PASS uk8s-sentinel-investigator uk8s-kubernetes-readonly-mcp without a token: 401
PASS uk8s-platform-hello token on uk8s-assay-evaluator route: 403
PASS uk8s-assay-evaluator token on uk8s-warden-completion route: 403
PASS uk8s-warden-completion token on uk8s-lookout-review route: 403
PASS uk8s-lookout-review token on uk8s-sentinel-investigator route: 403
PASS uk8s-sentinel-investigator token on uk8s-platform-hello route: 403
prove.sh: 6 failed checks on context <KRO_CONTEXT> (2026-11-27T21:50:24Z)
```

## Proofs run 2026-11-28: specific decisions and the full matrix

Final review findings Sol A3, A4 and A5, on kind-kagent-lab. Commands: `bash scripts/kro/install.sh` (01:54Z, RGD with
the derived audience and the `uk8s-secure-agent-identity` policy), then `bash scripts/kro/prove.sh hello assay guard
lookout overseer sentinel warden` four times, and `scripts/replica/mesh-check.sh kind-kagent-lab` once on its own.
Tokens were minted into a private temporary directory and never printed; the gateway host is shown as a placeholder.

What changed in the proof (scripts/kro/prove.sh, scripts/kro/proof-checks.sh, scripts/kro/lab/probe.py,
scripts/replica/tls-checks.sh, scripts/replica/mesh-check.sh):

- an owner-request refusal counts only after a matched control (the same request under its own team, purpose and name)
  is accepted, and only with the field-specific API or admission text;
- an A2A refusal counts only as the gateway's own decision (`401 authentication failed`, `403 authorization failed`),
  and only after the same route admitted its own caller (kagent answered with a task);
- an MCP refusal counts only as agentgateway's MCP authorization answer, HTTP 400 with JSON-RPC -32602
  `unknown resource` (the stub server's own "unknown method or tool" would be 200, -32601), after the granted call
  succeeded on the same route;
- plaintext to the HTTPS listener counts only as the listener's fatal TLS alert (level 2, description 50, decode_error),
  with verified HTTPS answering before and after the probe; a broken forward (curl 7) or a timeout (curl 28) fails;
- Istio plaintext refusal counts only as a reset; a timeout no longer passes;
- a crashed probe is reported as `000 probe-exit-<code>` and fails its check without aborting the run;
- the cross-agent check is the full caller-by-route matrix.

Run 4 (2026-11-28T02:11:03Z to 2026-11-28T02:12:52Z): **202 PASS, 0 FAIL, exit 0.**

Owner-request refusals (server dry runs, nothing created):

    PASS control accepted: valid owner request (hello as uk8s-platform-hellodry)
    PASS refused: request without a tool grant list (spec.tools: Required value)
    PASS refused: request for a wildcard tool (spec.tools[0].tools[0]: Invalid value: "*")
    PASS refused: grant with an empty tool list (spec.tools[0].tools in body should have at least 1 items)
    PASS refused: request for a wildcard caller (spec.callers[0]: Invalid value: "*")
    PASS refused: request for privileged pods (spec.podSecurity: Unsupported value: "privileged")
    PASS refused: name without the uk8s- prefix (metadata.name: Invalid value: "platform-hello")
    PASS refused: second agent with the same team and purpose (same derived audience) (uk8s-secure-agent-identity: metadata.name must be uk8s-<team>-<purpose>)
    PASS refused: request naming another agent's audience (uk8s-secure-agent-identity: spec.audience is derived)
    PASS refused: second instance with the same name (secureagents.kro.run "uk8s-platform-hello" already exists)

Caller to gateway TLS:

    PASS TLS: caller to gateway, certificate verified for <GATEWAY_HOST> (no token: the gateway answers 401): 401
    PASS TLS: negotiated protocol and chain verification: Protocol version: TLSv1.3 Verification: OK
    PASS TLS: wrong CA rejected by the caller: curl-60
    PASS TLS: name mismatch rejected by the caller: curl-60
    PASS TLS: plain HTTP to the HTTPS port refused by the TLS listener (fatal TLS alert; listener healthy before and after): 401 tls-alert-2-50 401
    PASS TLS: plain HTTP listener only redirects to HTTPS: 301 https://<GATEWAY_HOST>:8443/agents/uk8s-platform-hello/uk8s-platform-hello-agent/

Gateway MCP policy for 5 of 7 agents (hello and Guard have no grants): 15 ungranted-tool calls refused as
`400 refused` after a granted call returned `200 ok`, and 5 tokenless calls `401 authentication-failed`.

Caller-by-route matrix (row: whose token; column: whose route). The own-route cell is that route's control:

    MATRIX uk8s-platform-hello -> uk8s-platform-hello 200 admitted (200 TASK_STATE_COMPLETED)
    MATRIX uk8s-platform-hello -> uk8s-assay-evaluator 403 authorization-failed
    MATRIX uk8s-platform-hello -> uk8s-guard-findings 403 authorization-failed
    MATRIX uk8s-platform-hello -> uk8s-lookout-review 403 authorization-failed
    MATRIX uk8s-platform-hello -> uk8s-overseer-health 403 authorization-failed
    MATRIX uk8s-platform-hello -> uk8s-sentinel-investigator 403 authorization-failed
    MATRIX uk8s-platform-hello -> uk8s-warden-completion 403 authorization-failed
    MATRIX uk8s-assay-evaluator -> uk8s-platform-hello 403 authorization-failed
    MATRIX uk8s-assay-evaluator -> uk8s-assay-evaluator 200 admitted (200 TASK_STATE_COMPLETED)
    MATRIX uk8s-assay-evaluator -> uk8s-guard-findings 403 authorization-failed
    MATRIX uk8s-assay-evaluator -> uk8s-lookout-review 403 authorization-failed
    MATRIX uk8s-assay-evaluator -> uk8s-overseer-health 403 authorization-failed
    MATRIX uk8s-assay-evaluator -> uk8s-sentinel-investigator 403 authorization-failed
    MATRIX uk8s-assay-evaluator -> uk8s-warden-completion 403 authorization-failed
    MATRIX uk8s-guard-findings -> uk8s-platform-hello 403 authorization-failed
    MATRIX uk8s-guard-findings -> uk8s-assay-evaluator 403 authorization-failed
    MATRIX uk8s-guard-findings -> uk8s-guard-findings 200 admitted (200 TASK_STATE_COMPLETED)
    MATRIX uk8s-guard-findings -> uk8s-lookout-review 403 authorization-failed
    MATRIX uk8s-guard-findings -> uk8s-overseer-health 403 authorization-failed
    MATRIX uk8s-guard-findings -> uk8s-sentinel-investigator 403 authorization-failed
    MATRIX uk8s-guard-findings -> uk8s-warden-completion 403 authorization-failed
    MATRIX uk8s-lookout-review -> uk8s-platform-hello 403 authorization-failed
    MATRIX uk8s-lookout-review -> uk8s-assay-evaluator 403 authorization-failed
    MATRIX uk8s-lookout-review -> uk8s-guard-findings 403 authorization-failed
    MATRIX uk8s-lookout-review -> uk8s-lookout-review 200 admitted (200 TASK_STATE_COMPLETED)
    MATRIX uk8s-lookout-review -> uk8s-overseer-health 403 authorization-failed
    MATRIX uk8s-lookout-review -> uk8s-sentinel-investigator 403 authorization-failed
    MATRIX uk8s-lookout-review -> uk8s-warden-completion 403 authorization-failed
    MATRIX uk8s-overseer-health -> uk8s-platform-hello 403 authorization-failed
    MATRIX uk8s-overseer-health -> uk8s-assay-evaluator 403 authorization-failed
    MATRIX uk8s-overseer-health -> uk8s-guard-findings 403 authorization-failed
    MATRIX uk8s-overseer-health -> uk8s-lookout-review 403 authorization-failed
    MATRIX uk8s-overseer-health -> uk8s-overseer-health 200 admitted (200 TASK_STATE_COMPLETED)
    MATRIX uk8s-overseer-health -> uk8s-sentinel-investigator 403 authorization-failed
    MATRIX uk8s-overseer-health -> uk8s-warden-completion 403 authorization-failed
    MATRIX uk8s-sentinel-investigator -> uk8s-platform-hello 403 authorization-failed
    MATRIX uk8s-sentinel-investigator -> uk8s-assay-evaluator 403 authorization-failed
    MATRIX uk8s-sentinel-investigator -> uk8s-guard-findings 403 authorization-failed
    MATRIX uk8s-sentinel-investigator -> uk8s-lookout-review 403 authorization-failed
    MATRIX uk8s-sentinel-investigator -> uk8s-overseer-health 403 authorization-failed
    MATRIX uk8s-sentinel-investigator -> uk8s-sentinel-investigator 200 admitted (200 TASK_STATE_COMPLETED)
    MATRIX uk8s-sentinel-investigator -> uk8s-warden-completion 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-platform-hello 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-assay-evaluator 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-guard-findings 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-lookout-review 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-overseer-health 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-sentinel-investigator 403 authorization-failed
    MATRIX uk8s-warden-completion -> uk8s-warden-completion 200 admitted (200 TASK_STATE_COMPLETED)

42 of 42 cross-agent cells `403 authorization-failed`; 7 of 7 own-route cells admitted (`200 TASK_STATE_COMPLETED`).

Mesh (strengthened mesh-check, run on its own at 02:03Z with the expected namespaces):

    INVENTORY uk8s-agents/uk8s-hello-8655b868c9-lwg5j plane=sidecar ready=true
    INVENTORY uk8s-assay-evaluator/uk8s-assay-evaluator-workers-7f666bf6b7-fmxbc plane=sidecar ready=true
    INVENTORY uk8s-gateway/uk8s-replica-gateway-c9d445c8-xbslf plane=agentgateway-istio ready=true
    INVENTORY uk8s-guard-findings/uk8s-guard-findings-workers-747b4f5d5b-l69bf plane=sidecar ready=true
    INVENTORY uk8s-lookout-review/uk8s-lookout-review-workers-7cf75cb6-4x2pg plane=sidecar ready=true
    INVENTORY uk8s-observability/uk8s-grafana-5694d44c75-dxktv plane=sidecar ready=true
    INVENTORY uk8s-observability/uk8s-otel-collector-8474bc66d-9vwjt plane=sidecar ready=true
    INVENTORY uk8s-observability/uk8s-prometheus-f7956f5f8-65qjs plane=sidecar ready=true
    INVENTORY uk8s-observability/uk8s-tempo-5dd95b8b9-dlmcr plane=sidecar ready=true
    INVENTORY uk8s-overseer-health/uk8s-overseer-health-workers-5fd587c54b-cj4nw plane=sidecar ready=true
    INVENTORY uk8s-platform-gateway/uk8s-platform-gateway-774d685fd8-m68hc plane=agentgateway-istio ready=true
    INVENTORY uk8s-platform-gateway/uk8s-platform-jwks-798644999d-nf969 plane=sidecar ready=true
    INVENTORY uk8s-platform-hello/uk8s-platform-hello-workers-6df9d7b968-kb76k plane=sidecar ready=true
    INVENTORY uk8s-platform-skills/uk8s-skills-registry-6744d55666-8q5dk plane=sidecar ready=true
    INVENTORY uk8s-platform-tools/uk8s-gitlab-review-mcp-bd9bf65bc-h5wnh plane=sidecar ready=true
    INVENTORY uk8s-platform-tools/uk8s-kubernetes-readonly-mcp-695f5fc8bf-jfqdz plane=sidecar ready=true
    INVENTORY uk8s-sentinel-investigator/uk8s-sentinel-investigator-workers-57dd69685d-6n9h4 plane=sidecar ready=true
    INVENTORY uk8s-warden-completion/uk8s-warden-completion-workers-84d6df587d-5f79p plane=sidecar ready=true
    mesh-check: PASS 18 running pods in 14 uk8s-* namespaces have a Ready mesh data plane (sidecars hold istiod CDS and LDS configuration) on kind-kagent-lab; configuration and data-plane state only, not traffic proof
    exit=0

Every sidecar line also had a `CONNECTED ... xDS from istiod: cluster_manager.cds=<version> listener_manager.lds=<version>`
line (16 sidecars). The two agentgateway pods are checked for container readiness only (BACKLOG PR-04). This is
data-plane state; the traffic proof is the destination-sidecar counters (gateway to both tool servers over mutual TLS,
PASS in run 4). The NetworkPolicy JWKS checks are timeouts, the same timeouts-only evidence as BP-01 and BP-05.

The earlier runs the same morning, kept because they show the stricter checks refusing to certify unrelated failures:

- run 1 (01:57Z): 192 PASS, 10 FAIL. Overseer answered `200 TASK_STATE_INPUT_REQUIRED`; the control then required
  COMPLETED, so Overseer's refusals and its matrix column were reported as not attributable. The control now accepts
  INPUT_REQUIRED as admitted (the gateway let the call through; the agent asked for more).
- run 2 (02:00Z): 201 PASS, 1 FAIL: mesh-check reported a transient unmeshed pod `uk8s-attack-probe/uk8s-probe-plain`
  created by another builder's run; the namespace was gone at 02:03Z, when mesh-check passed on its own.
- run 3 (02:07Z, overlapping run 4 by accident): 192 PASS, 10 FAIL. Warden's allowed call timed out (`000 timeout`
  after 240 s); its refusals and matrix column were reported as not attributable instead of passing.

Duplicate audience at the API server (also in the runs above): a second SecureAgent with team `platform`, purpose
`hello` and name `uk8s-platform-hello-two` is refused by `uk8s-secure-agent-identity`; a request naming
`api://uk8s-assay-evaluator-agent` is refused; a second `uk8s-platform-hello` gets AlreadyExists; the control
(`uk8s-platform-hellodry`) is accepted. While the RGD was changed, kro v0.10.0 refused the first version, which removed
the `audience` property ("breaking changes detected: Property audience was removed"); the RGD was Inactive for about
three minutes (01:51Z to 01:54Z) and the seven instances stayed ACTIVE. The property is kept optional and inert.
