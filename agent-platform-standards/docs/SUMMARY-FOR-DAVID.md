# Agent platform assurance for David

The bundle contains agent rules, pinned schemas, owner-request templates, kro deployment definitions,
offline checks, and lab proof scripts. The evidence comes from kind with kagent and Substrate 1.0.1,
agentgateway 1.7.0 and open-source Istio 1.31.4. The [assurance report](ASSURANCE.md) is the work
agent's baseline. The [backlog](../BACKLOG.md) assigns the remaining work.

## What the lab showed

**Headline (lab only, 28 November 2026):** break-in suite **36 of 47 passed, 11 not verified (3 inconclusive,
8 skipped), 0 failed**; not a complete proof. The 16 new cases come from the security scans (path tricks, MCP message tricks,
grants outside the reviewed matrix); all passed after their fixes. The AKS go/no-go list is
[PRODUCTION-READINESS](PRODUCTION-READINESS.md). Network isolation is **unproven**: the two direct-access cases (BP-01, BP-05)
were timeouts only, with no decision naming NetworkPolicy. Every admission result is **lab-Deny only**: in a work
cluster admission enforces only where the policies are applied in Deny (the shipped default; `up.sh --mode audit`
renders Warn and Audit), and no work cluster has been checked. JWT refusals rest on verification keys currently
fetched over plain HTTP (P1-02).

- All seven agents became Ready and completed authorized A2A tasks. Each route returned 401 without a
  token and 403 for the tested wrong audience and unlisted caller. On 28 November the full caller-by-route
  matrix ran: every agent's token on every other agent's route was refused (42 of 42, 403 `authorization
  failed`) and each agent's own caller was admitted (7 of 7); verification keys currently fetched over plain HTTP
  (P1-02), so these refusals are only as strong as key delivery. The audience is now derived from the agent's
  name, and admission refuses a duplicate (lab-Deny only; in a work cluster not applied in Deny the optional
  `audience` field would be unchecked). Gateway MCP policy passed for 5 of 7 agents (the five with tool
  grants) with lab-minted identities and stub servers; the agents' own outbound tool calls are unproven. [Team receipt](../evidence/team-complete.md#results-per-agent)
- Both lab gateways served CA- and hostname-verified TLS 1.3. Destination sidecars measured Istio
  mTLS on 3 sampled hops (replica gateway to the one replica hello pod, platform gateway to each of the two stub
  tool servers), not every connection; mesh-check reports 16 of 18 `uk8s-*` pods as sidecars istiod reported
  synced and the two agentgateway pods as unverified. Admission narrowed the gVisor worker Pod Security exception
  on the lab cluster in Deny; the shipped default is Deny, but every admission claim is lab-Deny only until it is
  verified on a work cluster. Prometheus counted route outcomes and Tempo recorded
  gateway spans. [Transport](../evidence/mesh-tls.md#hop-by-hop-after-this-change) · [Admission](../evidence/hardening2.md#deny-mode-negative-and-positive-tests) · [Telemetry](../evidence/observability.md#a-trace-for-an-agent-call)
- The 28 November 2026 12:27 UTC post-fence connectivity matrix recorded **341 PASS, 19 FAIL,
  35 INCONCLUSIVE, 2 SKIPPED** across 397 cells. The lab kagent fence closed the tested F1/F2 paths.
  P3 still had 20 INCONCLUSIVE cells. The failures were F3 controller bypass (6), plaintext hops
  (3) and P6 native tool calls (10). The 28 November 2026 10:47 UTC pre-fence baseline was
  **336 PASS, 37 FAIL, 22 INCONCLUSIVE, 2 SKIPPED**. All 34 requests with wrong tokens admitted
  during the temporary 09:30–09:34 rule change were refused in the follow-up.
  [Remaining failures](PRODUCTION-READINESS.md#remaining-connectivity-fails-2026-11-28) · [Evidence](../evidence/connectivity-matrix.md)
- Real tool (RT-01): Sentinel, Overseer and Warden now get the read-only Kubernetes tool from their SecureAgents (each
  grant names its server's namespace; admission checks it against the reviewed matrix). Through the gateway with each
  agent's token it returned real cluster data; ungranted tools and Assay were refused. The stricter event check was re-run live at 13:40Z: 80 PASS, 0 FAIL.
  [Evidence](../evidence/rt01.md)
- Break-in: **36 of 47 passed, 11 not verified** (INCONCLUSIVE 3: BP-01, BP-05, DS-02; SKIPPED 8: AT-07,
  AZ-04, BP-04, MS-04, MS-05, SC-01, EG-01, DS-01), 0 failed. Not a complete proof. The committed run is 28 November
  10:56 UTC, after the scan fixes and RT-01 (verdicts unchanged from 10:04); its 31 older cases repeat the 03:45 UTC verdicts (20 of 31), which was
  the first full run with PS-02: a shell (`exec -- true`) into the hello worker as a cluster admin was refused by
  the `uk8s-agent-pod-connect` policy with its exact message, and nothing ran (control checked without executing:
  RBAC would allow it, and the server's Deny policy exempts only the break-glass group). The HTTPS listener returned its own fatal TLS alert, with HTTPS answering before and after. TLS-01 passed on exactly that evidence. The verdicts are the runner's own (self-graded, no independent adjudication); to
  re-run independently: `python3 tests/attack/run.py --context <KIND_CONTEXT> --output-dir <NEW_DIR>` and compare
  with evidence/attack-results.json, or read each case's recorded decision fields there. PS-01 (privileged pod) now passes on a
  matched pair: the real worker shape is admitted and the same spec with only `privileged: true` is refused with the
  policy's privileged message. DS-02 (oversized body) is refused with 413 but the gateway log does not name the body
  limit, so it stays INCONCLUSIVE. The passes cover invalid or missing credentials, cross-agent and ungranted tool
  access, invalid grants, plaintext at tested TLS and STRICT listeners, selected Secret and RBAC requests, unlisted
  telemetry writes, a privileged pod, exec into the worker and malformed requests. The two direct-access cases were timeouts only, with no
  decision naming NetworkPolicy, so network isolation is unproven. [Case results](ASSURANCE.md#break-in-results)

- Scan fixes (28 November, [receipts](../evidence/scan-fixes.md)): SecureAgent grants, callers and owner now must
  match the reviewed matrix at admission (lab-Deny); agent and caller tokens live five minutes and one command
  disables a subject at the gateway; dot segments and encoded slashes are refused before the backend; a planted
  instruction to call an ungranted tool reached no tool, and each tool call now carries its agent's verified identity;
  the sampled tool pods timed out against the metadata endpoint, API server Service, kagent controller
  Service and an observability pod IP. DNS and istiod are allowed, and the real Kubernetes reader
  has its own API server allowance. Requests are limited per caller (429) and the replica route has
  a body ceiling; tool servers, JWKS and the gateway run two replicas and survived a pod deletion. One mistake on the
  way: for about four minutes a policy change let any lab token reach any agent; the suite caught it and it is fixed
  and guarded by tests.

## What remains unproven

Native MCP discovery failed first at DNS and, in a diagnostic, at Substrate egress certificate
validation. The gateway's native actor JWT integration remains untested. Worker namespaces still
enforce privileged with restricted audit/warn and a narrow admission policy. The lab has additional
plaintext exposure in the OCI skills pull and historical model path. Work AKS Istio add-on and
Entra behavior, rotation, load and controller authentication need separate evidence. The script-based
base-stack rebuild was demonstrated on kind. The umbrella Helm install and tests on a fresh cluster
and the rebuild on the work cluster still need evidence. [Limits](ASSURANCE.md#what-this-does-not-prove)

## Open security defects (each needs David's approval to fix)

These are unresolved defects, not design choices.

1. Plain-HTTP hops: the gateway to kagent controller hop and the JWKS fetch are HTTP. Anyone on that path
   could read A2A traffic or substitute verification keys. Fixing it needs work in the protected `kagent`
   namespace and verification keys served over HTTPS with verified controller trust. [P1-01 and P1-02](../BACKLOG.md#p1--security-gaps)
2. Admission at work: every admission claim (worker provenance, audience refusal, namespace guard, mesh-policy
   protection, Pod Security exception) is lab-Deny only. The shipped policies and `scripts/admission/up.sh`
   default to Deny, but a work cluster enforces only where they are applied in Deny, and none has been checked.
3. Native agent tool calls fail at Substrate egress. Fixing it needs a Substrate egress trust change in protected `ate-system` for native agent calls, or
   select a gateway certificate that it already trusts. [Native call evidence](../evidence/team-complete.md#3-the-agents-own-outbound-tool-call-not-possible-in-this-lab-and-why)
4. Sandbox tools: every kagent sandbox exposes bash and file read/write/edit tools, and an empty MCP grant
   list does not remove them, so the grant list does not bound what an agent can do. [P1-04](../BACKLOG.md#p1--security-gaps)

## First three actions

1. Approve fixes for the open defects and assign owners for the two control-plane boundaries and sandbox posture.
2. Under those approvals, close the controller and JWKS HTTP paths, then prove native actor MCP
   allow and deny with real issuer and subject evidence.
3. Prove the umbrella Helm install and tests on a named, disposable cluster, including all seven agents,
   admission and attributed boundary tests. Use that evidence to scope an authorized work-cluster rebuild proof. [Proof backlog](../BACKLOG.md#p2--proof-gaps)
