# Scan fixes: the three security scans turned into fixes and proofs

Run 2026-11-28 09:21–10:12 UTC, directly, on the one lab cluster (context `kind-kagent-lab`: kagent 1.0.1, Substrate
1.0.1, agentgateway v1.7.0, Istio 1.31.4 rev 1-31, kro v0.10.0). Inputs: the Sol, GLM and Kimi scans and the
2026-11-27 gap review. Every kubectl call named the context; every live step checked for at least 5 GiB free first
(14–15 GiB were free). Nothing outside `uk8s-*`, `kro-system` and cluster-scoped uk8s objects was changed.
Tokens were minted in memory from the lab issuer key outside the repository; no report below holds a token, header
or raw log line (each JSON file passed the runner's `leak_check`).

Receipts: [proof.json](scan-fixes/proof.json) (`scripts/kro/scan_fixes_proof.py all`, 10:07 UTC; failover re-run
10:10 UTC), [canary.json](scan-fixes/canary.json) (`scripts/kro/canary.py`, 10:06 UTC),
[grant-matrix-dry-run.json](scan-fixes/grant-matrix-dry-run.json) (09:27 UTC) and the full break-in run
[attack-results.md](attack-results.md) (10:04–10:05 UTC). Offline: `tests/test_scan_fixes.py` (23 tests, each fails
without its fix).

## Warning: what this run restarted or changed live

- All seven SecureAgent workers were rolled once (09:39 UTC) when the WorkerPool template gained resources; all came
  back Ready and the break-in suite's valid-caller controls (A2A SendMessage) answered 200 afterwards.
- The platform gateway and JWKS went to two replicas, the two stub tool servers to two replicas (rolled twice, the
  second time for a preStop hook), the replica gateway pod was rolled for its resources. One tool pod was deleted on
  purpose (twice) for the failover proof.
- SecureAgent `uk8s-platform-hello` was patched to `maxRequestsPerMinute: 3` for about a minute, then back to the
  default (120); the subject deny list held the hello caller for about ten seconds, then was emptied again.
- **Regression, found and fixed within the run (09:30:30–09:34:30 UTC, about four minutes):** the first path-guard
  change added a second entry to the agent route's Allow `matchExpressions`. agentgateway v1.7.0 ORs those entries,
  so during that window any valid token from the lab issuer could call any agent route (AT-03, AZ-01, AZ-05 FAIL in a
  targeted re-run at 09:33 UTC). The rule is now one `&&` expression; the same cases PASS since 09:34 UTC, and
  `tests/test_kro.py` and `tests/test_scan_fixes.py` fail on a second entry. Lab only, lab issuer key never left the
  host, but every other builder's results between those times should be read with that in mind.

## Results per item

| # | Item (scan) | Fix | Live proof | Result |
| --- | --- | --- | --- | --- |
| 1 | Grant matrix at admission (Sol 1) | `policies/kro/uk8s-grant-matrix.yaml` (VAP, CREATE+UPDATE, failurePolicy Fail, `parameterNotFoundAction: Deny`) reading ConfigMap `uk8s-platform-policy/uk8s-grant-matrix` built by `tools/kro/grant_matrix.py` from `examples/grant-matrix.json` (now with owner team, owner contact and callers per agent); applied by `scripts/kro/install.sh` before the RGDs | Dry runs: unchanged Assay and Hello admitted; extra tool, extra caller, extra server, wrong owner and an unlisted agent each refused with the policy's own message; GM-01 PASS in the full suite | Fixed with proof. Who may write the ConfigMap is RBAC (PRODUCTION-READINESS #6) |
| 2 | Token hygiene (Sol 6, Kimi 6) | Actor JWTs 900 → 300 s (ModelConfig and RemoteMCPServer); lab caller mint 600 → 300 s (`scripts/kro/lab/jwt.py`, `scripts/replica/jwt.py`, the runner); emergency deny list `policies/gateway/uk8s-subject-denylist.yaml` (gateway-wide `Require`) with `scripts/kro/subject-denylist.sh` | Live objects all 300 s. Deny list: control 200, hello caller disabled → 403 `reason=Authorization` on the first try while Assay's caller stayed 200, enabled → 200 | Fixed with proof. Sender binding not possible in agentgateway v1.7.0 (PRODUCTION-READINESS #8). The deny-list 403 carries the same gateway reason as an audience refusal |
| 3 | Path and method canonicalisation (GLM 6, Kimi 4) | Path guard in the agent route's Allow expression and a `Require` rule on every tool route: no dot segment, empty segment or encoded dot, slash or backslash | PC-01…PC-08 and MC-01…MC-07 all PASS on the specific refusal (403 path guard, 403 audience, 404 `route not found`, 400 `mcp: …`, 500 `unsupported method`) | Fixed with proof. Finding before the fix: `/agents/hello/hello-agent/../../assay/assay-agent/` matched Hello's route, was authorised with Hello's token and forwarded; only kagent's 307 redirect stopped it |
| 4 | Prompt-injection canary and per-agent identity (GLM 1, Kimi 1, Kimi 3) | Recorder MCP server (`scripts/kro/lab/canary-recorder.yaml`); RGD now sets `x-uk8s-agent-subject` from the verified JWT on tool routes | Canary task answered (TASK_STATE_COMPLETED) with no tool call; `canary_exfiltrate` refused 400 for Hello and Guard identities; recorder saw 0 out-of-grant calls; in-grant calls recorded as two different agent subjects even though the client sent a spoofed header | Fixed with proof, with one limit: agents' own outbound calls cannot run in this lab (P1-03), so the confused deputy was played at the gateway with each agent's identity |
| 5 | Tool SSRF and egress (Sol P4, Kimi 8) | Tool namespace already default-deny (DNS and istiod only); new `policies/network/uk8s-tool-egress.yaml` for tools that opt in to `uk8s.io/tool-egress=external`: TCP 443 except link-local, loopback, pod and Service CIDRs (filled from the cluster by `scripts/kro/tool-egress.sh`) | Probe pods with the tool's label set: metadata, API server Service, kagent controller Service and an observability pod IP all time out; DNS resolves. With the opt-in label a public HTTPS site answers while the same four stay blocked | Fixed with proof (L3/L4; DNS rebinding and redirects need an egress proxy, PRODUCTION-READINESS #10) |
| 6 | Body ceiling and aggregate limits (Sol 8) | Replica route `traffic.buffer` 1 MiB FailClosed; per-subject `rateLimit` (local, key `jwt.sub`) on every SecureAgent route (`maxRequestsPerMinute`, default 120) and the replica route; resources on gateways (memory limit 1 GiB) and workers (requests 100m/256Mi, limit 2 GiB) | Replica: 2 MiB body 413 (small body reaches the agent); rate limit at 3/min: 200 200 200 429 429 429 429 429 with `reason=RateLimit`, `error=rate limit exceeded` | Fixed with proof. Local per replica, no global limit or model token budget (PRODUCTION-READINESS #9). Observability Deployments belong to the observability builder and already had resources |
| 7 | Availability (Sol 9) | Two replicas, topology spread `ScheduleAnyway`, PodDisruptionBudget minAvailable 1 for both tool servers, the JWKS endpoint and the platform gateway; preStop 5 s on tool servers | Deleting one tool pod: 15/15 MCP calls succeeded over 16 s (10:10 UTC). The earlier full run (10:07 UTC) had 14/15: the one failure was a session initialised on the pod being deleted (`no healthy backends`, 500), which agentgateway pins to that pod | Fixed with proof, with the pinned-session window recorded. Replica hello stays at one replica (its smoke reads one sidecar counter); WorkerPools stay at one (Substrate placement unproven at two) |
| 8 | Attributable denials and redaction (Sol 10, GLM 15, Kimi 14) | Documented below; offline test of redaction; live log check | 55 gateway access lines for this run: every one has `trace.id`; 0 JWT-shaped strings; 0 of 14 minted tokens found | Fixed with proof for the gateway. CNI, Substrate and tool-side correlation remain P2-02 and P2-04 |
| 9 | Model route authentication (Sol 7) | None (protected `agentgateway-system`) | None | Not done by design: exact change in [PRODUCTION-READINESS](../docs/PRODUCTION-READINESS.md#model-route-authentication), BACKLOG P1-20, owner David |

## What the gateway logs (item 8)

Each agentgateway access line carries: `gateway`, `listener`, `route`, `endpoint`, `src.addr`, `http.method`,
`http.host`, `http.path`, `http.version`, `http.status`, `protocol`, `duration`, `trace.id`, `span.id`,
`reason`, `error`, `jwt.sub`, and on MCP routes `mcp.method.name`, `mcp.target`, `mcp.resource.type`,
`gen_ai.tool.name`, `mcp.session.id`. It never logged an Authorization header, a token or a request body in this
run. The caller's `traceparent` becomes `trace.id`, so a client-chosen request id correlates a refusal end to end;
the runner and both proof scripts use one random trace id per request and select only the fields above. Not
attributable from the log alone: a deny-list refusal and an audience refusal both read `reason=Authorization`,
`error=authorization failed` (the policy name is not logged). `mcp.session.id` is logged; it is not a credential
(every call still needs a valid JWT) but should be treated as sensitive in a shared log store.

## Break-in suite

Full live run 10:04:05–10:05:58 UTC: **36 PASS, 3 INCONCLUSIVE (BP-01, BP-05, DS-02), 8 SKIPPED, 0 FAIL** out of 47
(31 earlier cases plus PC-01…PC-08, MC-01…MC-07 and GM-01). The 11 not verified are the same as the 03:45 UTC run and
for the same reasons. Not a complete proof.

## New findings

1. agentgateway v1.7.0 ORs the entries of an Allow rule's `matchExpressions` (its CRD text says they must all be
   true). Any policy that adds a second entry silently widens access. Guarded by tests now; worth an upstream issue.
2. Gateway PathPrefix matching does not resolve dot segments; traversal from an allowed route reached the backend.
   Fixed by the path guard (item 3).
3. Tool servers received no caller identity at all: no forwarded Authorization and no X-Forwarded-Client-Cert, so
   every agent looked the same to a tool. Fixed with `x-uk8s-agent-subject` (item 4); a real tool server must trust
   that header only from the gateway's mesh identity.
4. MCP `resources/list` and `prompts/list` are forwarded to the tool server (the stub answered -32601), while
   `resources/read`, `prompts/get` and unknown methods are refused at the gateway. BACKLOG P2-15.
5. An MCP session is pinned to the pod that served `initialize`; deleting that pod fails the session's next call
   with 500 `no healthy backends`. BACKLOG P2-16.
6. A deny-list refusal is not distinguishable from an audience refusal in the gateway log. BACKLOG P2-17.
