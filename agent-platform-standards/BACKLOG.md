# Prioritized backlog

P1 closes a security gap. P2 closes a proof gap. P3 is polish. Owners are accountable for obtaining
the listed prerequisites. The rule column includes the controls or evidence contracts affected.

## P1 · Security gaps

| ID | What and why it remains open | What it needs | Owner | Rules |
| --- | --- | --- | --- | --- |
| P1-01 | Close platform gateway → kagent controller HTTP and direct reachability. The protected namespace stayed unchanged. **Proven live 2026-11-28 (connectivity matrix, F1): any pod, with or without mesh identity and with no token, completes an A2A task on every SecureAgent at `kagent-controller.kagent:8083/agents/<ns>/<agent>/` and reads `/api/agents` and the kagent UI; the gateway's JWT checks are bypassed.** [Connectivity](evidence/connectivity-matrix.md#findings-first) **Direct reachability closed on the lab 2026-11-28 12:13Z (kagent-fence, David's approval for additive NetworkPolicies in `kagent`): only the platform gateway, Substrate `atenet-egress`, the kagent UI and the controller reach 8083; matrix F1 cells 18 FAIL to 0; function proof unchanged (7 tasks).** [kagent-fence](evidence/kagent-fence.md) Still open: plain HTTP on the hop, no caller authentication. | Remaining: meshed controller or proxy, trusted-proxy authentication, then plaintext negatives (MS-05); at work, the namespace owner's approval for the fence (rebuild step `kagent-fence`, off by default). David's authorization, meshed controller or proxy, approved caller policy, trusted-proxy authentication, then direct-access and plaintext negatives (BP-04/MS-05). [Mesh](evidence/mesh-tls.md#hop-by-hop-after-this-change) | David | SEC-009, SEC-017, MSH-001, MSH-003, ENC-008 |
| P1-02 | Serve the remote JWKS over verified HTTPS and remove its PERMISSIVE/source-free exceptions. The off-mesh controller fetches over HTTP. | Supported controller trust configuration, managed issuer endpoint, wrong-CA and wrong-name negatives followed by removal of HTTP allowance. [Mesh](evidence/mesh-tls.md#hop-by-hop-after-this-change) | David | SEC-008, MSH-001, MSH-008, ENC-009 |
| P1-03 | Bound native tool calls and prove allow/deny with their actual identity. The lab reached an egress CA error before JWT validation. | Gateway Service DNS and route hostname, narrow ingress for `atenet-egress`, David's approval to change trust in `ate-system` or a cert already trusted there, native issuer/JWKS/audience/subject proof, AZ-04 and authenticated MCP panel. Check Service name labels and `agentgateway.dev/mcp` port compatibility. [Actor diagnostic](evidence/team-complete.md#3-the-agents-own-outbound-tool-call-not-possible-in-this-lab-and-why) | work agent | SEC-003, SEC-006, SEC-007, SEC-008, SEC-016, ENC-009, KRO-006, MAP-007 |
| P1-04 | Decide whether every agent may have built-in bash and file tools. MCP grants do not govern them. | Inspect Harness/runtime switches, define read-only and writing profiles, test file/shell/interactive restrictions and evidence. [Actor diagnostic](evidence/team-complete.md#3-the-agents-own-outbound-tool-call-not-possible-in-this-lab-and-why) | David | SEC-002, SEC-004, SEC-014 |
| P1-05 | Replace or formally govern the privileged namespace exception. Current same-namespace worker and Istio init need elevated capabilities. | Worker compatible with Restricted, or supported shared worker namespace with cross-namespace refs. Meanwhile record owner, expiry, reason and trusted nodes. Protect admission policy/binding changes and deletion with RBAC (VAPs cannot guard themselves), and restrict who can impersonate or mint tokens for replicaset-controller, deployment-controller, ate-controller and kro, which the worker provenance rules now trust ([admission fix](evidence/review-fix-admission.md)). [Deny evidence](evidence/hardening2.md#deny-mode-negative-and-positive-tests) | work agent | SEC-010, SEC-011, SEC-018, KRO-004, MSH-004 |
| P1-06 | Pin runtime images and enforce admission. The Substrate worker image is now digest-pinned and admitted only by exact digest in agent namespaces ([admission fix](evidence/review-fix-admission.md)); the Istio proxy (matched exactly, by tag) and both gateway proxy images still use tags. Air-gap Istio chart/images are not pinned by digest. | Pin artifacts by digest, test rollout under Deny, signature and image-content control (SC-01) and repeat against pinned versions. [Hardening limits](evidence/hardening2.md#not-proven) | factory | SEC-001, SEC-013, MSH-006, MAN-001 |
| P1-07 | Extend runtime admission to identities, RBAC and egress. Tool grants, callers and owner team are now enforced from the reviewed matrix by `uk8s-grant-matrix` (lab-Deny, [scan fixes](evidence/scan-fixes.md)); its ConfigMap is still writable by cluster-admin. | Define review-record format for named grants/shared identities, then positive and negative admission fixtures, including agent-configuration writes. [Research](docs/RESEARCH.md#gap-table-existing-rules-against-upstream) · [Admission](evidence/hardening2.md#ps-01-admission-control-for-the-uk8s--namespaces) | work agent | SEC-002, SEC-006, SEC-007, SEC-011, SEC-018, REV-005 |
| P1-08 | Rotate gateway certificates/Secrets. Actor and lab caller JWTs are now five minutes and an emergency subject deny list is lab-proven ([scan fixes](evidence/scan-fixes.md)); bearer tokens still have no sender binding ([readiness #8](docs/PRODUCTION-READINESS.md)). Serving reissue only happens when the script runs and retired-key replay is skipped. | Renewal schedule or cert-manager with validated issuer, provider credential rotation cadence, maximum `actorJwt.expirationSeconds`, controlled JWKS refresh with active- and retired-key tests (AT-07). [Attack evidence](evidence/attack-results.md) · [TLS provenance](docs/PROVENANCE.md#mesh-and-gateway-tls-2026-11-27) | work agent | SEC-004, SEC-005, SEC-008, ENC-007, ENC-009 |
| P1-09 | Add global (cross-replica) caller limits and model token budgets. The replica body ceiling and a per-subject local rate limit on every SecureAgent and replica route are lab-proven ([scan fixes](evidence/scan-fixes.md)). | Rate and budget policy across replicas, replica body ceiling, controlled load evidence and precedence regression before any gateway-wide traffic policy or upgrade. [Body limit receipt](evidence/hardening2.md#ds-02-a-request-body-limit-at-the-gateway) | factory | SEC-015, KRO-005 |
| P1-10 | Check path-based policy normalization on AKS. In the lab agentgateway matched dot segments raw; a path guard now refuses them (PC-01…PC-08, MC-07 PASS, [scan fixes](evidence/scan-fixes.md)). AKS add-on lists the setting as allowed but unsupported. | Owner-approved AKS configuration and route matching/normalization proof. [Research](docs/RESEARCH.md#sources-read) | work agent | MSH-005, MSH-006, SEC-008 |
| P1-11 | Harden gateway and tool pods and install identity. These workloads sit outside agent-set checks and development bootstrap uses `ate-client`. | Set token automount off where possible, read-only root filesystems and metadata API filtering. Approve non-development `ateapi.authz.bootstrapOwners`. [Research](docs/RESEARCH.md#gap-table-existing-rules-against-upstream) | work agent | SEC-004, SEC-006, SEC-010, SEC-011 |
| P1-12 | Verify approval for impact-bearing tools. Binding types and documentation disagree on runtime MCP approval via AgentTemplate. | Test approval and rejection with positive control, including Lookout posting a note, then encode the review policy. [Research findings](docs/RESEARCH.md#external-review-findings-kimi-verified) · [Team](evidence/team-complete.md#results-per-agent) | work agent | SEC-014, REV-004 |
| P1-13 | Replace long-lived 0.9 per-server token Secrets where supported. Classic design uses platform-issued Secrets. | Short-lived projected token or recorded compatibility reason and rotation controls. [Kro designs](docs/KRO.md#two-rgds) | work agent | SEC-001, SEC-004, SEC-012, KRO-006 |
| P1-14 | Obtain HTTPS-trusted or approved air-gap skills source and verify model transport. Lab skills pull is plaintext, and earlier model egress was HTTP. | A registry trusted by atelet and digest-pinned `SKILLS_OCI_REF`, remove lab HTTP exception at promotion, verify model gateway/client and provider TLS including certificate negatives. [Skills](evidence/team-complete.md#1-lookout-and-sentinel-a-real-skill-source) · [ENC-009](rules/encryption.md#enc-009-gateway-originated-tls-validates-the-backend) | work agent | ENC-008, ENC-009, SEC-005, SEC-013, KRO-005 |
| P1-15 | Give Overseer and Guard their intended credential/route separation. The lab shares a model route. | Decide and provision separate model route and credentials with per-agent identity tests. [Team](evidence/team-complete.md#2-overseer-and-guard) | work agent | SEC-005, SEC-007, KRO-003 |
| P1-16 | Fail closed on malformed source mappings or unreadable version locks in reusable readiness entry points. Generic roots can be incomplete or untrusted. | Non-scalar chart/repository/path/revision regression fixtures, conservative inventory rules for unrelated malformed files, bounded reference reads and recursion handling. [Reference design](docs/DECISIONS.md#s14-version-scoped-offline-references) | factory | DRF-001, MAN-001, REV-002 |
| P1-17 | Remove or fence `kagent-tools` (kagent's bundled Kubernetes MCP server, `kagent` namespace, 8084): any pod opens an MCP session on it without a token (connectivity matrix F2). No SecureAgent is granted it. **Fenced on the lab 2026-11-28 (kagent-fence): 8084 only from the kagent controller, 8085 from nobody; `IC-*-kagent-tools` 2 FAIL to 0 (dropped, positive control matched).** [kagent-fence](evidence/kagent-fence.md) Its service account still holds cluster-admin (ADM-IMP-01). | David's decision on the protected namespace: NetworkPolicy admitting only approved callers, or drop it from the install; then re-run `tests/connectivity/run.py` (`IC-*-kagent-tools`). [Connectivity](evidence/connectivity-matrix.md#findings-first) | David | SEC-002, SEC-006, SEC-009 |
| P1-18 | Stop agent-to-agent calls through the kagent controller (connectivity matrix F3). Substrate's actor egress policy admits the controller (the runtime needs it), so an agent's sandbox can POST an A2A task to any other agent with no gateway and no token; Substrate egress logs 200. Direct tool, worker and `kagent-tools` calls from the sandbox are refused (`actor egress policy denied destination`). | **Not closable with a NetworkPolicy** (kagent-fence, 2026-11-28): the runtime callbacks (`kagent.runtime.v1.*` gRPC) and the A2A calls arrive from the same `atenet-egress` pod on the same port 8083 and listener; after the fence F3 still shows in 6 agents. Needs one of: kagent serving the runtime API on its own port (then a NetworkPolicy can separate them), an L7 path rule in Substrate's actor egress policy allowing only `/kagent.runtime.v1.*` to the controller, or controller-side authentication of A2A callers bound to the gateway; then `AC-*-a2a-*` must show 403. [kagent-fence, F3](evidence/kagent-fence.md#f3-why-a-networkpolicy-cannot-close-it) [Connectivity](evidence/connectivity-matrix.md#findings-first) | David | SEC-006, SEC-009, SEC-017, KRO-003 |
| P1-19 | Refuse gateway-wide authorization policies that can widen route rules. During a concurrent rollout of the gateway-wide `uk8s-subject-denylist` (another build, 2026-11-28 ~09:28 to 09:36Z), the platform gateway admitted 34 cross-agent, wrong-audience and unlisted-caller tokens with 200 (gateway log: route of agent A, `jwt.sub` of agent B); a run after the policy settled on `action: Require` refused all of them. agentgateway merges authorization across attachment points (P2-08). | Admission (Deny) refusing an AgentgatewayPolicy that targets a Gateway with `authorization.action` other than Require or Deny; a regression cell in the connectivity matrix while such a policy is applied; confirm with the policy author which generation was live. [Connectivity](evidence/connectivity-matrix.md#findings-first) | factory | SEC-008, KRO-003, P2-08 Cause confirmed by the scan-fixes builder: its first path-guard change added a second line to the agent route's allow rule and agentgateway v1.7.0 ORs those lines, so any valid lab-issuer token could call any agent route from 09:30:30 to 09:34:30 UTC on 28 Nov; fixed, two tests guard it (evidence/scan-fixes.md). |
| P1-20 | Authenticate the shared model route and give each agent its own budget. The route in protected `agentgateway-system` (ai-gateway) has no route-level JWT policy and one provider credential (Sol 7). Not changed by the scan-fixes run. | The exact policy, HTTPS and budget change and its tests in [PRODUCTION-READINESS](docs/PRODUCTION-READINESS.md#model-route-authentication); David's approval for the protected namespace. | David | SEC-005, SEC-007, SEC-015, ENC-009 |
| P1-21 | Authenticate kagent's Postgres (finding F5, kagent-fence 2026-11-28). `kagent-postgresql` runs with `POSTGRES_HOST_AUTH_METHOD=trust` and holds kagent's and Substrate's API server data; until the fence any pod connected on 5432. Now fenced to the controller and `ate-system/ate-api-server`, not authenticated. [kagent-fence](evidence/kagent-fence.md#f5-kagents-postgres-was-open-to-every-pod-with-trust-authentication) | A Postgres with password or certificate authentication and TLS for kagent and Substrate (PRODUCTION-READINESS row 12); a connection without credentials refused by Postgres itself; function proof still 7 tasks. | David | SEC-006, SEC-009, ENC-008 |

## P2 · Proof gaps

| ID | What and why it remains open | What it needs | Owner | Rules |
| --- | --- | --- | --- | --- |
| P2-01 | Execute the rebuild from empty on a named disposable proof cluster. Existing component runs are separate. Hooks for LabPlatform and attack exist, but admission has never run in rebuild and the final attack exit 3 blocks it. | David's go-ahead and 12 GiB free. Wire skills artifact and settings into platform step, prove all seven in smoke, exercise generic `model`/`/model`, reconcile the attack gate with attributable evidence, record repeat/idempotence and let David decide promotion/disposal. [Run record](docs/CLUSTER.md#run-record) · [Team](evidence/team-complete.md#4-re-runs) | factory | KRO-005, KRO-007, KRO-008, ATK-001, MAN-003 |
| P2-02 | Add reason-level CNI and actor-egress proof. BP-01/BP-05 timed out and EG-01 had no known reachable sink plus policy log. | CNI flow correlation, allowed positive controls and one approved disposable sink for the actor. Independent review of all attack inventory observations. [Committed results](evidence/attack-results.md) | factory | ATK-001, SEC-006, MSH-007 |
| P2-03 | Close mesh/telemetry attribution test gaps. MS-04 cannot reach a gateway-only load through NetworkPolicy. (PS-01 closed 2026-11-28: matched worker pair, PASS.) DS-02 is INCONCLUSIVE (agentgateway logs reason=DirectResponse for the 413). Audience and subject share the gateway reason. | Approved isolated probe path or explicitly cite separate mesh proof, same-port allowed controls for the collector cases, per-condition policy or structured reason. [Committed results](evidence/attack-results.md) · [Deny tests](evidence/hardening2.md#deny-mode-negative-and-positive-tests) | factory | ATK-001, MSH-003, SEC-008, SEC-010, SEC-016 |
| P2-04 | Make gateway, sidecar, runtime and model telemetry correlate. Sidecar OTLP exports reset, runtime exporters are off and agent principals need a script rerun. | Diagnose collector gRPC/ALPN/receiver path, authorize protected kagent and Substrate settings with content capture off, port OTel egress/scrape and collector principals into LabPlatform/SecureAgent RGDs or a constrained label design. Validate trace and log fields. [Observability](evidence/observability.md#not-proven) · [Sender hardening](evidence/hardening2.md#ms-06-an-explicit-otlp-sender-list) | work agent | SEC-016, MSH-003, MAP-007 |
| P2-05 | Establish durable observability and panel coverage. EmptyDir loses evidence, and all panels were never populated. | Persistent volumes, retention and alerts, authenticated MCP session (P1-03), verify JWT-derived agent metric label and panel outputs. [Observability](evidence/observability.md#real-traffic-and-the-real-counts-per-route) | work agent | SEC-016, MAP-007 |
| P2-06 | Record dated evidence on the allowed work TEST target after publication. Existing fixtures are offline; lab Istio and issuer differ from AKS and Entra. | Run private 0.9 release/branch readiness review, evidence-backed gaps and owners, authorized inventory of Istio revision, add-on behavior, Entra claims and routes, isolation, credential storage/rotation and load on representative infrastructure. [Work prompt](WORK-AGENT-PROMPT.md) · [Research](docs/RESEARCH.md#gap-table-existing-rules-against-upstream) | work agent | DRF-001, MSH-005, MSH-006, SEC-007, SEC-008, SEC-015, ENC-006, ENC-010 |
| P2-07 | Resolve ClassicSecureAgent support. Current kagent 1.0.1 does not serve its 0.9 API and the mapper reads the newer API only. | Real 0.9 test or retirement decision, map its rendered kinds if retained. Confirm a SandboxAgent shape only if a version actually serves it. [Kro](docs/KRO.md#two-rgds) · [Live map](evidence/observability.md#live-map-against-the-real-cluster) | factory | KRO-005, KRO-007, KRO-008, MAP-001, MAP-006 |
| P2-08 | Confirm kro compatibility and upgrade story. Current A2A controller port/path already ran, but static/native validation parity and multiple attached Allow policies remain open. | Verify pinned CRD type-checking coverage, wrong-input/Allow-precedence fixtures and generated CRD migration/versioning plan. Actor JWT format is tracked in P1-03. [Kro proof](evidence/kro-prove.md#defects-real-kro-kagent-and-substrate-found-all-fixed-one-test-each-in-teststest_kropy-labfindings) · [Kro guide](docs/KRO.md#proving-it-on-a-cluster) | factory | KRO-003, KRO-005, KRO-008, MAN-001 |
| P2-09 | Reconcile Gateway API support matrix. Installed v1.7.0 worked for sampled traffic, while the recorded agentgateway 1.7.x matrix ends at 1.6. | Recheck each release and pin a supported pair or record an explicit exception with regression evidence. [Cluster pins](docs/CLUSTER.md#pins-and-where-they-differ-from-the-lab) | factory | MAN-001, KRO-008 |
| P2-11 | Turn the connectivity matrix INCONCLUSIVE cells into decisions. NetworkPolicy drops (JWKS, tool servers, replica hello, tool-namespace egress) have no decision event on kind; Guard and Overseer decline to run the sandbox probe command (their instructions), so their sandbox cells have no egress decision. | CNI flow logs (P2-02); a sandbox probe that does not depend on the agent obeying (Substrate-side test actor) or an approved instruction exception for the probe. [Connectivity](evidence/connectivity-matrix.md) | factory | ATK-001, SEC-006, MSH-007 |
| P2-10 | Exercise ambient networking in a disposable lab. The production-shaped sidecar test worked, and ambient changes the node chain. | Separate kind build with Istio CNI/ztunnel, documented comparison, no assumption of AKS add-on ambient support. [Worker receipt](evidence/mesh-tls.md#the-gvisor-worker-sidecar-then-ambient-then-compensating-controls) | factory | MSH-004, MSH-006, SEC-010 |
| P2-11 | Record publishable references for local observations and distinguish older version receipts. Existing MSH-001 and SEC-008 already have formal status; MSH-002, MSH-003 and MSH-011 lack publishable current receipts. | David's publication decision, private denylist, export/verifier and disclosure review of screenshots/evidence. Add HTTPS commit/date citations and review lab status vocabulary. [Export](docs/EXPORT.md) · [Mesh results](evidence/mesh-tls.md#provesh-output-final-run) | David | PUB-001, ENC-006, MSH-001, MSH-002, MSH-003, MSH-011, SEC-008 |
| P2-12 | Establish reference evaluator workflow parity. The RGD has no sub-agent field, and front door, approval record and Golden verification Job were left outside M4. | David decides which pieces to carry over. If approved, model and test Warden contracts for Overseer and Guard and desired admission/workflow artifacts. [KRO provenance](docs/PROVENANCE.md#team-completion-overseer-guard-and-the-skill-source-2026-11-28) | David | KRO-001, KRO-005, REV-004, REV-005 |
| P2-13 | Verify additional upstream guidance. Two research PDFs were not fully reviewed. | Read the NSA/CISA v1.2 guide via an approved source after previous 403 and OWASP Agentic Top 10 2026 mitigations, cite applicable deltas. [Research](docs/RESEARCH.md#sources-read) | factory | SEC-010, SEC-011, SEC-013, SEC-014 |
| P2-14 | Strengthen readiness evidence fidelity. Existing fixtures leave line attribution and conservative unsupported-source boundaries open. | Assert exact one-based line, document/test exit-2 versions, SandboxAgent evidence, multiple policy targets, foreign charts, unreferenced canonical URLs and decoys. [Reference design](docs/DECISIONS.md#s14-version-scoped-offline-references) | factory | DRF-001, MAN-001, REV-003 |
| P2-15 | Default-deny MCP list methods. `resources/list` and `prompts/list` reach the tool server through the gateway, while `resources/read`, `prompts/get` and unknown methods are refused ([scan fixes](evidence/scan-fixes.md#new-findings)). | Confirm whether agentgateway filters list results by the authorization rule against a server that exposes resources and prompts; if not, a method allow-list on tool routes and an MC case for it. | factory | KRO-006, SEC-003 |
| P2-16 | Survive tool pod loss for open MCP sessions. A session is pinned to the pod that served `initialize`; deleting it fails the next call with 500 `no healthy backends` (1 of 15 calls once, [scan fixes](evidence/scan-fixes.md#results-per-item)). | Check kagent's MCP client re-initialises on that error, or agentgateway session resumption across backends; repeat the failover proof with a real agent call. | factory | SEC-015 |
| P2-17 | Name the refusing policy in the gateway log. A deny-list refusal and an audience refusal both log `reason=Authorization`, `error=authorization failed`. | Per-policy reason or a separate response header from the deny-list rule, then a TK case asserting it. | factory | SEC-016, ATK-001 |

## P3 · Polish

| ID | What and why it remains open | What it needs | Owner | Rules |
| --- | --- | --- | --- | --- |
| P3-01 | Unify rebuild version sources and reduce Helm churn. Some kro and replica versions are duplicated and replica file changes rerun Helm. | Load kro, Istio revision, Python and Grafana pins from lock, skip releases already at pins, check generated lab settings use a reserved DNS suffix. [Cluster pins](docs/CLUSTER.md#pins-and-where-they-differ-from-the-lab) | factory | KRO-008, MSH-006, SEC-013, NAM-011 |
| P3-02 | Refresh live-map status and improve discovery display. A real collection ran but the committed example is stubbed, and gateway-protected RemoteMCPServer statuses are empty. | Regenerate stub example and accurately update liveModeTested/banner, decide alternate authoritative tool inventory, compare gateway accepted audiences to requested audiences when agent routes can be linked. [Live collection](evidence/observability.md#live-map-against-the-real-cluster) | factory | MAP-003, MAP-004, MAP-006, KRO-003 |
| P3-03 | Extend the graph to live traffic and gateway decisions. Current edges are declared grants or samples, and MkDocs does not embed the graph. | Add labeled Prometheus traffic, gateway MCP allowed/denied edges, nav and CSP validation. Keep committed graph regenerated. [Graph design](docs/DECISIONS.md#static-connection-view-in-the-docs-site) | factory | MAP-004, MAP-007, MAP-008, REV-006 |
| P3-04 | Migrate deprecated spanmetrics alias when the collector pin moves. Rename was deferred to avoid changing the pinned working stack. | Update metric queries and verify dashboards on the new pin. [Observability trace](evidence/observability.md#a-trace-for-an-agent-call) | factory | SEC-016, MAP-007 |
| P3-05 | Reduce process-wide import-path mutation and repeated readiness module execution. The existing checks work on the bundle path. | Reuse a bounded loader and preserve fixture behavior. [Reference design](docs/DECISIONS.md#s14-version-scoped-offline-references) | factory | DRF-001, REV-002 |

## Evidence closing superseded entries

- TLS listeners and remote in-cluster JWKS fetching landed. HTTPS for the JWKS fetch itself remains P1-02. Mesh discovery and sidecar presence are demonstrated locally, with publication tracked in P2-11. [Mesh receipt](evidence/mesh-tls.md#hop-by-hop-after-this-change)
- Kro install/prove/down and platform scripts landed. Hello, Assay and Warden passed the initial run, and Lookout, Sentinel, Overseer and Guard completed later. The rebuild remains P2-01. [Kro receipt](evidence/kro-prove.md#what-is-proven-and-what-is-not) · [Team receipt](evidence/team-complete.md#4-re-runs)
- OTel, Prometheus, Tempo, dashboards, real live-map collection, gateway route counts and a gateway trace landed. Remaining observability and display work is P2-04, P2-05 and P3-02. [Observability receipt](evidence/observability.md)
- MS-06, DS-02 and PS-01 passed after collector, body-limit and admission changes. The attack hook landed. Restricted enforcement, image Deny, residual coverage and full rebuild remain open. [Hardening](evidence/hardening2.md#the-break-in-suite-clean-run) · [Hook](tests/attack/run.sh)

- Run `cluster/rebuild.sh --prove-as <name>` from nothing on the factory host (needs 12 GiB free and the owner's go-ahead),
  record it in docs/CLUSTER.md "Run record", then let the owner promote or delete the proof cluster. A successful clean-cluster proof is still pending.
- Addressed offline in Workflow v2 ([clean-cluster audit](docs/CLUSTER.md#clean-cluster-audit)). The rebuild
  generates private kro settings from the documented template and scopes the issuer key and reports to the target.
  The skills digest is available at RGD install, then the registry is deployed and both skills keys are saved.
  Registry code changes trigger rollout. Admission fixtures wait for the agent namespaces, agent readiness failures
  stop the build, and smoke covers all seven agents. The readiness checks cover cluster and node enumeration, CoreDNS,
  Gateway API, model and platform gateways, admission type-checking, and smoke port forwards. The in-cluster
  model Gateway now explicitly uses a ClusterIP. The Secret uses `data` for server-side apply, with provider
  keys scrubbed before child commands run.
- Closed offline after the first real proof build. Rebuild now installs observability after replica and before kro,
  supplying the backend and collector policy required by MS-01 and MS-06. The shell proof and smoke scripts fall back
  from busy local ports and stop their own forwards on exit. The next clean-cluster proof still needs to confirm both
  fixes. [Proof procedure](docs/CLUSTER.md#run-record)
- Verify in the next clean proof that the configured snapshot location and skills Service IP work with the pinned
  Substrate and kind configuration. Run the existing break-in suite through the proof hook and record its exit status.
- Follow-up maintenance. Read the kro version, Istio revision and workload image pins consistently from
  `versions.lock.json`. Avoid new Istio Helm revisions when only unrelated replica files change.
- Gateway API v1.7.0 is outside agentgateway 1.7.x's published matrix (1.4 to 1.6); recheck with each agentgateway release.
- The model route under its generic names (`model`, `/model`) is unproven; the lab proved the same shape under
  provider-specific names.
## Attack control evidence

- Collect and independently review control-specific evidence for the [attack inventory](docs/ATTACK-TESTS.md).
  Wire reason-level gateway and CNI events, cover the kro agent hops with the mesh, and add a TLS listener
  and namespace admission enforcement for unapproved privileged workloads.
- Establish native actor JWT and tool-host integration and a controlled JWKS rotation fixture before
  assessing those controls.

## Attack runner (2026-11-27)

- Done 2026-11-28 (evidence/hardening2.md): MS-06 (explicit OTLP sender list) and DS-02 (1 MiB request body limit on the
  agent and tool routes, 413) are fixed and PASS; PS-01 runs and PASSes against the uk8s admission policies.
- PS-01 records only the refusing policy's name; record its message too, and add a positive control (the worker shape
  accepted by the same dry run), as `scripts/admission/check.py` does.
- BP-01 and BP-05 stay INCONCLUSIVE (a timeout at the NetworkPolicy) until CNI flow telemetry names the drop.
- MS-04 skips: no allow-only-the-gateway workload admits `uk8s-attack-probe` at the network layer. Either ship a
  probe allow rule with the mesh manifests (as `scripts/kro/lab/mesh-probes.yaml` does for prove.sh) or accept
  prove.sh's mesh checks as the evidence for MSH-003.
- AT-07 needs a JWKS rotation fixture that leaves a retired key for `ATTACK_RETIRED_KEY`.
- SC-01 skips (no image-content admission); MS-05 and BP-04 target `kagent`, which the runner never
  touches, and need a separate, approved probe.
- AT-03 and AZ-05 are both attributed by `reason=Authorization`: the gateway's log does not say whether the audience
  or the caller list failed. A per-condition policy or log field would make the attribution exact.
## Observability (scripts/observability)

- Done 2026-11-27: Prometheus, OpenTelemetry collector and Tempo in `uk8s-observability`, gateway tracing, Istio Telemetry,
  Grafana datasources and dashboards; real 401 and 403 counts per route and an agent-call trace (evidence/observability.md).
- Istio sidecar spans do not arrive: the sidecars carry the OpenTelemetry tracer, but their exports end in `UR` at the
  collector's sidecar and `rq_error` at the client. Find out why (gRPC over the inbound passthrough, ALPN, or the
  collector's receiver) and prove one sidecar span in Tempo.
- kagent 1.0.1 and Substrate do not export telemetry: set `otel.exporter.otlp.endpoint` and traces on (message content and
  raw API body capture off) on the `kagent` release, and the Substrate chart's OTLP settings, once a change in the
  protected `kagent` and `ate-system` namespaces is allowed. Then correlate gateway, agent and model spans.
- Prove the MCP panel with an authenticated MCP session (agent issuer and subject at the gateway).
- Move the sender-side OTLP egress and scrape allow policies into the owning templates (the LabPlatform and SecureAgent
  RGDs) so a new namespace gets them without re-running `up.sh`; today a namespace isolated after `up.sh` ran needs it again.
- Persistent storage for Prometheus and Tempo (emptyDir today: a restart loses metrics and traces), retention and alerting.
- `traces_span_metrics_calls_total` uses the deprecated `spanmetrics` alias; rename to `span_metrics` when the pin moves.
- The live map's `liveModeTested` flag and "untested" banner still say untested; change them once the committed stub
  example can be regenerated in the same change.
- Kagent RemoteMCPServer `status.discoveredTools` is empty for every lab tool server (tools behind the JWT gateway route);
  decide whether the live map should read discovered tools from somewhere else.

## Public export

- Before publication, supply the private denylist, rerun the [export and verifier](docs/EXPORT.md), and review the screenshots and evidence for disclosure.
- After publication, review the current kagent 0.9 work branch using the [work-agent prompt](WORK-AGENT-PROMPT.md) and report gaps, unknowns and owners privately.

## Hardening2 (2026-11-28)

- Pin the Istio sidecar (`docker.io/istio/proxyv2:1.31.4`), both agentgateway proxies and the Substrate worker image by
  digest, then move `uk8s-image-digest` from Warn and Audit to Deny (it warns on every agent and gateway pod today).
- agentgateway v1.7.0 applied a Gateway-attached `traffic.buffer` policy instead of a route's own (a 2 MiB body passed a
  1 MiB route while a 4 MiB Gateway policy existed). Check the documented precedence with each agentgateway release
  before adding any Gateway-wide traffic policy.
- Add the same body limit to the replica gateway's route (`scripts/replica/manifests/gateway.yaml`, `uk8s-hello-auth`).
- Rate limits per caller and token budgets (SEC-015) are still missing on every route.
- Run the `admission` step through `cluster/rebuild.sh` in the proof build.
- Restrict who may delete or change `validatingadmissionpolicies` and their bindings (RBAC), so the policies cannot be
  removed by an identity that only manages workloads.
- Move the collector's agent principals into the SecureAgent RGD (or a label-driven rule) so a new agent's traces do not
  wait for a re-run of `scripts/observability/up.sh`.

## From the proof build of 28 Nov 2026

- **P2, rebuild:** the rebuild has no observability step, so a rebuilt cluster has no OTel collector, Prometheus, Tempo or the collector's authorization policy, and MS-01 and MS-06 skip. Add `scripts/observability/up.sh` as a step (after replica, before kro) and test it with the strict stubs. Owner: the factory. Evidence: evidence/cluster-rebuild-proof.md.
- **P2, rebuild:** scripts/kro/prove.sh (and the other proof scripts) use fixed local ports (18190, 18191) and leave their own port-forward running when they finish or fail, so a second run fails with "could not forward both gateway ports" until the stale forward is stopped by hand. Pick free ports, trap the forward's pid, and name the process that holds a port. Owner: the factory.
- **P3:** record a rebuild with cold image caches (the proof build had cached images). Owner: David.

## Attack reconcile (2026-11-28)

- Done: the break-in runner reconciled with the admission and proofs fixes (former P2-01a and PR-02). It reads the
  derived audience `api://uk8s-<team>-<purpose>-agent` (never `spec.audience`), AZ-03 uses the compliant probe name
  `uk8s-attack-grant-probe`, PS-01 sends the matched worker pair (`tests/fixtures/admission/good/agent-worker-shape.yaml`
  and `bad/agent-worker-privileged.yaml`) as the replicaset-controller and reads only the denied-request text, and a
  runner error (such as a KeyError) is INCONCLUSIVE instead of a silent SKIPPED. Live run 02:40:21Z to 02:41:25Z:
  PASS 19, FAIL 0, INCONCLUSIVE 3 (BP-01, BP-05, DS-02), SKIPPED 8, exit 3. No FAIL, so no new finding.
- Still open: DS-02 attribution (PR-03), BP-01/BP-05 drop attribution (P2-02), MS-04 probe path (P2-03), and the
  eight SKIPPED cases' prerequisites (AT-07 retired key, AZ-04 native actor path, BP-04/MS-05 protected `kagent`,
  SC-01 image-content admission, EG-01 sink, DS-01 not provable on kind).

## Proofs, second review (r3-proofs, 2026-11-28)

- Done (Sol A4): TLS-01 needs the HTTPS listener's own fatal TLS alert, CA-verified HTTPS before and after, and the
  exact redirect; live run 03:01:45Z to 03:02:49Z: TLS-01 PASS on `tls-alert-2-50`, totals 19 passed, 11 not verified
  (3 inconclusive, 8 skipped), exit 3.
- Done (Sol A5): mesh-check reads istiod's live `/debug/syncz` per sidecar, checks expected workload identities, and
  reports agentgateway and ambient marker rows UNVERIFIED (live: 16 of 18 verified, 2 gateways UNVERIFIED; PR-04).
- Done offline (Sol A6): `scripts/kro/down.sh` deletes only uk8s-* instances labelled `app.kubernetes.io/part-of=uk8s-kro`,
  keeps RGDs while unowned instances remain, deletes CRDs only on a verified disposable uninstall, and fails on a
  namespace wait. The eight live instances were labelled; down.sh was not run against the cluster (it would delete).
- Done offline (Sol A7): publish needs an effective denylist and a screenshot review record bound to the SHA-256 of
  every staged PNG.
- Open (PR-07): a fresh disposable proof rebuild with the port and observability fixes. Not run here: the rules for this
  host forbid creating a second kind cluster. Owner: David (approve a host or window).
- Open (PR-08): independent adjudication of the break-in verdicts (they are the runner's own). Owner: factory.
## Admission (second review findings, 2026-11-28, builder r3-admission)

Done (receipts: [evidence/review-fix-admission-receipts.md](evidence/review-fix-admission-receipts.md)): worker admission
gate before RGD activation and before instances (Sol A1), mesh UPDATE, ALLOW operation and cleanup-identity limits (Sol A2),
disjoint names across the two SecureAgent kinds (Sol A3), exec, attach and port-forward refused in agent namespaces
(Kimi 2), impersonation trust stated and holders listed (GLM 3), binding scope and AlreadyExists text recorded (Kimi 7, 8).

| ID | What and why it remains open | What it needs | Owner | Rules |
| --- | --- | --- | --- | --- |
| ADM-HOST-01 | **Open security defect.** Every agent's privileged worker on a node mounts the same host directory `/var/lib/ate` read-write (DirectoryOrCreate), as do Substrate's atelet and the pre-existing kagent-default pod. Its actors, snapshots, workers, image and asset caches and the worker-support socket are root 0700, which does not separate root workers with DAC_OVERRIDE and FOWNER. Observed read-only on the one-node lab 2026-11-28; cross-agent read was not attempted. | Per-agent separation (Substrate support for a per-pool base directory or subPath the policy can pin, or one node pool per agent), or proof that the gVisor sandbox keeps agent code away from the mount; then narrow the admission rule. Needs David (runtime change). | David | SEC-010, SEC-006 |
| ADM-IMP-01 | Admission provenance trusts `request.userInfo`; any impersonate holder passes it. Holders on the lab: system:masters, kubeadm:cluster-admins, kro-system/kro (kro-cluster-role) and the pre-existing kagent/kagent-tools service account (cluster-admin). | Restrict impersonate (drop cluster-admin from kagent-tools; scope kro's role), or add an admission rule on `request.userInfo.extra` impersonation markers where the API exposes them; re-run who-can-impersonate.py. kagent namespace is protected: needs David. | David | SEC-011 |
| ADM-GATE-01 | The worker pair of the activation gate cannot run on a cluster with no agent namespace yet (a pod dry run needs its namespace and service account), so a first build is gated on the bindings and the namespace-guard pair only. The new rebuild order (admission before kro) and the install gate are offline-tested with stubs; no fresh rebuild was run. | A disposable probe agent namespace created by kro before the first instance, or `--require-worker-pair` after the first instance with rollback; then a full proof rebuild. | factory | KRO-004, SEC-010 |
| ADM-CLASSIC-01 | The ClassicSecureAgent half of the cross-kind name rule is offline only: the lab does not serve kagent.dev/v1alpha2, so the kind does not exist there. | A dry run on a cluster with the 0.9 profile. | factory | KRO-003 |
| ADM-PS02-01 | Closed for the lab. The 03:45Z committed run recorded PS-02 PASS when admission returned 403 and no command ran. The control was non-executing and checked RBAC permission and the live Deny policy and binding. | Work-cluster proof remains open. | factory | SEC-010 |

## Proofs (final review findings, 2026-11-28)

Closed with live proof on kind-kagent-lab: KRO-003 audience is derived and admission (`uk8s-secure-agent-identity`, Deny)
refuses duplicates and other values; full 7 by 7 caller-by-route matrix (42 refusals, 7 admitted); prove.sh refusals now
need a matched control and the specific decision text; TLS plaintext refusal is the listener's fatal TLS alert with
health checked around it; mesh-check lists the inventory, needs expected namespaces, Ready proxies and istiod
configuration. Closed offline with tests: PS-01/DS-02 attribution and the complete-proof exit (run.py), ownership-scoped
`down.sh`, export `--publish` refusal and the observed-host-name scan.

Open from this work:

| ID | What and why | What it needs | Owner | Rules |
| --- | --- | --- | --- | --- |
| PR-01 | The deprecated `spec.audience` property stays in the SecureAgent CRD because kro v0.10.0 refuses to remove a live property ("breaking changes detected"). Admission makes it inert. | A CRD version migration (or a kro release that supports it) to drop the field, then remove the admission rule for it. | factory | KRO-003, KRO-008 |
| PR-03 | DS-02's 413 is logged as `reason=DirectResponse`, which does not name the buffer policy. | A gateway log field or metric that names the body limit, or a policy-scoped probe that differs only in the limit; then re-run. | factory | ATK-001, SEC-015 |
| PR-04 | The agentgateway-integrated gateway pods cannot be verified by mesh-check: agentgateway takes xDS from its own control plane, not istiod, and its admin port refused a connection. Since 2026-11-28T03:04Z they are reported UNVERIFIED (mesh-check exits 3, never PASS). | A readable agentgateway status for its Istio certificate (SPIFFE identity, expiry) or an attributed mTLS decision at the gateway itself; then count them verified. | factory | MSH-004, MSH-011 |
| PR-05 | Closed. Rebuild requires `MODEL_GATEWAY_HOST` from private settings, and export rejects the lab hostname. | Done. | factory | PUB-001 |
| PR-06 | Done 2026-11-28 02:40Z: full live attack run after PR-02 (see "Attack reconcile" above); PR-03 still open, so DS-02 stays INCONCLUSIVE. | — | factory | ATK-001 |

## Real tools (2026-11-28)

The read-only Kubernetes MCP server runs live behind the gateway and is lab-proven through the gateway with agent tokens
([evidence](evidence/real-tools.md), [guide](docs/REAL-TOOLS.md)). Open:

| ID | What and why | What it needs | Owner | Rules |
| --- | --- | --- | --- | --- |
| RT-01 | **Done 2026-11-28** ([evidence](evidence/rt01.md)): both RGDs take an optional per-grant `namespace` (tool namespaces only, default `<TOOL_NAMESPACE>`), the matrix names `server_namespace` per row and `uk8s-grant-matrix` admission enforces it; Sentinel, Overseer and Warden get `uk8s-k8s-reader-mcp` from their SecureAgents, proven through the gateway with each agent's token. Left: retiring the stub k8s server, and per-server gateway hosts for the agents' own calls (kagent 1.0.1 credential-per-host finding, PRODUCTION-READINESS item 11). | David (NAM-011 host change); RGD owner (retire the stub) | KRO-006, SEC-007 |
| RT-02 | The agents' own runtime cannot call any tool through the gateway (name, network, atenet-egress TLS trust, actor JWT issuer); unchanged by the real server. | As P1-03; then re-run `scripts/kro/actor-tool-call.sh` against `uk8s-k8s-reader-mcp` and record real data in the agent's own answer. | David (ate-system trust) | SEC-003, SEC-007, SEC-008 |
| RT-03 | GitLab is prepared but not enabled: no instance URL or token. Tool names in the Lookout row (`get_merge_request` and others) follow the open-source server's documentation, not a live `tools/list`. | David: GitLab URL, host addresses, a digest-pinned image he trusts, a `read_api`-only token typed into the Secret ([steps](docs/REAL-TOOLS.md#gitlab-what-david-provides)); then the live test and a matrix correction if names differ. | David | SEC-005, SEC-006, SEC-007 |
| RT-04 | The tool server's RoleBindings cover the uk8s-* namespaces present at install time; a new namespace is unreadable until `install.sh` runs again, and the tool's Kubernetes errors reach the caller only as "exit status 1" (the API text is in the tool's log). | A controller or kro resource that binds new uk8s-* namespaces (with an exclusion list), and an upstream option to return the API error text. | factory | SEC-011, SEC-016 |
| RT-05 | The tool namespace cannot enforce Pod Security `restricted` while the sidecar's `istio-init` needs NET_ADMIN (same as the stub namespace); the injected Istio images are tag-pinned. | Istio CNI (P1-05) and digest-pinned Istio images (P1-06). | factory | SEC-010, MAN-001 |

## Fresh stack and catalog proof

| ID | Live evidence to collect |
| --- | --- |
| STACK-01 | Closed 2026-11-28 (stack-green): the umbrella installed on empty kind clusters by `scripts/stack/up.sh` and all three Helm hooks passed (model completion, every catalog tool's tools/list, the test agent's A2A task with a real tool call through its actor identity). [Stack green](evidence/stack-proof.md#results-by-goal) |
| STACK-02 | Activate the catalog RGD and admission policy. Verify valid selectors, unknown entries, unapproved grants and a failed self-test. Prove the worker can resolve the gateway, establish TLS through Substrate egress and satisfy the actor issuer, audience and subject checks. |
| STACK-03 | Prove HTTPS at both ingress hops and mTLS to tools. Exercise missing/invalid JWT, cross-agent audience, correct caller and blocked direct/ungated access. |
| STACK-04 | Disable one loaded agent, verify inbound and outbound denial and zero workers, and observe the disposition of in-flight work. Re-enable it and collect fresh proof plus per-agent metrics, traces and decision logs. |
| STACK-05 | Prove reviewed skill delivery from GitLab and additional model and tool entries once their reviewed artifacts, access settings and credentials exist. |
| STACK-06 | Closed 2026-11-28 (stack-green): `scripts/stack/up.sh` scripts every prerequisite and runs `helm test` (7 min 45 s from no cluster, 3/3 hooks). `cluster/rebuild.sh` stays the lab path for now (STACK-10). [Stack green](evidence/stack-proof.md#results-by-goal) |
| STACK-07 | Closed 2026-11-28 (stack-green): HTTPS model route in the chart, API server and Substrate IdP keys fetched through backends that trust their CAs, the app listener and private DNS from `scripts/stack/catalog-up.sh`; a catalog agent reached `status.selfTest=Passed` 25 to 31 s after the request with its own model and tool calls through the gateways. [Stack green](evidence/stack-proof.md#results-by-goal) |
| STACK-08 | Partly closed 2026-11-28 (stack-green): `scripts/catalog/migrate.sh` moves mapped agents from the legacy graph to the catalog graph with no CRD or agent deletion (live: CRD UID and worker pod unchanged; the migrated agent stayed `IN_PROGRESS` on the rebuild path, whose self-test needs the chart path's HTTPS model route). Open: the six example agents without a catalog mapping stay suspended until an owner maps or retires them; kro 0.10 keeps the union schema, so they cannot be written meanwhile. [Stack green](evidence/stack-proof.md#results-by-goal) |
| STACK-09 | Closed 2026-11-28 (stack-green): istiod fetches the application issuer's keys itself (`jwksUri`, cluster CA through `jwksResolverExtraRootCA`, no inline keys) and the front door passed every case; the platform gateway has a tracing policy with per-agent attributes and OTLP egress (trace in Tempo). The rebuild path's lab JWKS endpoint (HTTP, PERMISSIVE port) is unchanged. [Stack green](evidence/stack-proof.md#results-by-goal) |
| STACK-10 | One path: make `cluster/rebuild.sh` install Layer 1 through the chart (`scripts/stack/up.sh`) and port its later steps, smoke, break-in suite and connectivity matrix to the chart stack and the catalog graph. Needs every example agent mapped to catalog entries (STACK-08) and a skills registry on the chart path. [Stack green, decision](evidence/stack-proof.md#decision-two-paths-for-now) |
| STACK-11 | Skills on the chart path: publish the reviewed skills artifact on a chart-built cluster so catalog agents get their skill (the stack-green proof requested the agent without it, `CATALOG_SKILLS=0`). |
