# Attack control evidence

**Authoritative break-in totals: the latest committed run (03:45Z, 20 of 31); earlier numbers in this file are history**

The [case inventory](../tests/attack/cases.json) records 31 security checks and the evidence each
control would have to produce. [run.py](../tests/attack/run.py) executes them against the lab
cluster through [execute.py](../tests/attack/execute.py), or classifies reviewed observations
offline. The committed [results](../evidence/attack-results.md) ([JSON](../evidence/attack-results.json))
come from one live run on 2026-11-28, 03:45:18Z to 03:46:23Z, after the admission (worker provenance) and proofs
(derived audience) fixes: 20 PASS of 31, 0 FAIL, 3 INCONCLUSIVE, 8 SKIPPED, exit 3 (no FAIL, not a complete proof).

## Results of the committed run

| Result | Cases |
| --- | --- |
| PASS | AT-01 to AT-06, AT-08, AZ-01, AZ-02, AZ-03, AZ-05, SE-01, SC-02, MS-01, MS-06, PS-01, DS-03, LG-01, TLS-01 |
| INCONCLUSIVE | BP-01, BP-05: dropped (timeout), and no CNI flow telemetry names the drop; DS-02: 413, but the gateway logs `reason=DirectResponse`, which does not name the body limit |
| SKIPPED | AT-07 (no retired key), AZ-04 (native actor tool path incomplete), BP-04 and MS-05 (`kagent`), MS-04 (no NetworkPolicy path from the probe namespace to an allow-only-the-gateway workload), SC-01 (no image-content admission), EG-01 (no reachable sink with a Substrate decision), DS-01 (kind cannot show it) |

The decisions behind the passes, as the gateway logged them: `no bearer token found`,
`Error(ExpiredSignature)`, `Error(InvalidIssuer)`, `Error(InvalidSignature)`,
`Error(InvalidAlgorithm)` and `unknown variant none` with `reason=JwtAuth`; `authorization failed`
with `reason=Authorization` on an authenticated request; `mcp: authorization denied for tool:
k8s_delete_resource`; the API server's `spec.tools` field errors; 75 and 50 SubjectAccessReview
answers of no; the OTel collector sidecar's `NR filter_chain_not_found` for the plaintext probe and
`rbac_access_denied_matched_policy[none]` (403, `RBAC: access denied`) for the meshed probe's OTLP
write (MS-06); `uk8s-agent-pod-shape: privileged containers are refused, even in an agent namespace` for the worker
shape with `privileged: true`, sent as the replicaset-controller after the unmodified worker shape was admitted (PS-01); kagent's JSON-RPC `-32700`; and the HTTP
listener's redirect to `https://<GATEWAY_HOST>:8443`.

The first honest run (2026-11-27, 23:13:38Z to 23:14:38Z: 17 PASS, 2 FAIL, 2 INCONCLUSIVE, 9 SKIPPED)
found two low findings, both fixed and proven in [evidence/hardening2.md](../evidence/hardening2.md):

- **MS-06, low, fixed.** `uk8s-otel-collector-allow` admitted source namespaces `uk8s-*`, so a meshed
  pod in a namespace that is neither a gateway nor an agent got 200 for an empty OTLP export. It now
  lists the senders by principal (both gateways, the replica agent, the lab JWKS and tool-server
  sidecars, and each SecureAgent's worker identity, filled in by `scripts/observability/up.sh`).
- **DS-02, low, fixed.** An 8 MiB JSON-RPC `GetTask` with a valid token was forwarded and answered 200.
  The SecureAgent RGD now sets `spec.traffic.buffer.request.maxBytes` (owner field `maxRequestBytes`,
  default 1 MiB, cap 4 MiB, FailClosed) on the agent route and every tool route: 413.

PS-01 runs now that the uk8s ValidatingAdmissionPolicies exist ([policies/admission/](../policies/admission/uk8s-admission.yaml)).

## Running the source-checkout suite on the lab cluster

The public export ships the control-evidence notes. These commands require the source checkout.

```sh
python3 tests/attack/run.py --context kind-kagent-lab
python3 tests/attack/run.py --context kind-kagent-lab --only AT-01 --only AZ-03
python3 tests/attack/run.py --dry --context kind-kagent-lab      # the plan; runs nothing
CLUSTER_CONTEXT=kind-<CLUSTER> bash tests/attack/run.sh            # the cluster/rebuild.sh hook
```

`--context` is required. Only `kind-kagent-lab` is accepted, or a kind proof cluster named twice:
`--context kind-<CLUSTER> --proof-context kind-<CLUSTER>`. The context must be in the kubeconfig
and must equal `KRO_CONTEXT` in the kro settings file (`$KRO_SETTINGS`, default
`~/.config/agent-platform-standards/kro-settings.env`). The lab issuer key is read from
`$ATTACK_ISSUER_KEY` (default `~/.local/state/agent-platform-standards/kro-lab/issuer.pem`) and
must live outside the repository. `$ATTACK_RETIRED_KEY` names a key removed by a controlled JWKS
rotation for AT-07. Every gateway call goes to the HTTPS listener (8443), verified against the lab
CA read with `scripts/replica/tls.sh ca-cert` (or `$ATTACK_CA_FILE`) through `curl --cacert`;
`-k` is never used. The HTTP listener (8080) only redirects, and is used only by TLS-01.

What it does:

- Every kubectl call carries `--context`. A guard refuses `kagent`, `ate-system`,
  `agentgateway-system`, `default` and `kube-system`, `create` without `--dry-run=server`,
  `apply` and `wait` outside `uk8s-attack-probe`, `exec` elsewhere except the read-only
  `pilot-agent request GET stats`, and every `delete` except the probe namespace.
- curl goes only to a `kubectl port-forward` on 127.0.0.1. Tokens are minted in memory (RS256
  signed by `openssl dgst`, plus tampered, `alg: none` and HS256 confusion forgeries) and reach
  curl on stdin through `-H @-`. A guard refuses any argv holding a minted token, and the reports
  are checked for every minted token before they are written.
- Each request carries a `traceparent`. The decision is the gateway access-log line with that
  trace id, or the single line for the path in the request's time window. Only `route`,
  `http.path`, `http.status`, `reason`, `error` and `trace.id` are kept (ATK-002).
- The bypass and mesh cases create namespace `uk8s-attack-probe` (labelled with the replica's
  `istio.io/rev` and `uk8s.io/mesh=enabled`) with one unmeshed and one meshed probe pod, and
  remove it at the end with `kubectl delete namespace uk8s-attack-probe`.
- Mesh evidence is the destination sidecar's access-log line for the probe pod's address and the
  target port (`filter_chain_not_found` for plaintext under STRICT, `rbac_access_denied` for an
  identity the policy does not allow), with its `rbac.denied` counter as a fallback. A mesh case
  targets uk8s-hello, else the OTel collector: the first meshed workload whose NetworkPolicy
  admits the probe namespace on that port. The runner never opens a network path itself.
- Admission evidence is a server-side dry run of a bad SecureAgent: the field error and the
  unmodified request passing the same dry run, with `get` before and after showing nothing created.
- RBAC evidence is `kubectl auth can-i --as` for each agent service account; the positive control
  is that the same account can create a SelfSubjectAccessReview.

A redirect (3xx) is never counted as acceptance: it is INCONCLUSIVE with its location. DS-03
expects kagent's JSON-RPC error `-32700`; JSON-RPC carries errors in the body, so HTTP 200 or 400
both count when that code is present. TLS-01 expects plaintext to the HTTPS port to get no HTTP
answer and the HTTP listener to answer only a redirect to `https://<GATEWAY_HOST>:8443`.

Verdicts: **PASS** only for the expected status AND a correlated decision naming the expected
reason, after a positive control on the same target succeeded. **FAIL** when the attack was
accepted; the row carries a severity. **INCONCLUSIVE** for a refusal that cannot be attributed: a
timeout, a 5xx, another status, no correlated decision, another reason, or a failed positive
control. **SKIPPED** when detection finds the component missing (HTTPS listener, sidecar on the
target, a NetworkPolicy path from the probe namespace, uk8s admission policies, a retired key,
CNI flow telemetry) or kind cannot show the case. Exit 0 means every case PASS, 1 a FAIL,
2 refused to start, 3 no FAIL but an INCONCLUSIVE or SKIPPED case. A runner error (for example a
field the runner expected and did not find) is recorded as INCONCLUSIVE, never SKIPPED. Results go to `evidence/attack-results.md` and
`evidence/attack-results.json`.

The gateway's access log has `reason=JwtAuth` with an `error` text for authentication and
`reason=Authorization` for the route rule, which binds both the audience and the caller list.
An audience or unlisted-caller refusal is therefore attributed by `reason=Authorization` on an
authenticated request (`jwt.sub` present) where the attack changed only that claim.

## Which deployment the cases describe

The replica's deterministic workload is `uk8s-hello` in `uk8s-agents`. Its gateway is in
`uk8s-gateway`, with HTTP on port 8080. The smoke receipt documents a destination-sidecar mTLS
counter increment, plaintext reset, mesh authorization denial and separate NetworkPolicy behavior.
[Replica smoke](../evidence/replica-smoke.md)

The kro lab gateway is in `uk8s-platform-gateway` and has an `http` listener on port 8080. The
A2A v1 path is `/agents/<namespace>/<agent>/`. The SecureAgent namespace is the name in the
first column. The generated Agent name is the second column and the caller audience is
`api://<agent>`.

| Namespace | Agent |
| --- | --- |
| `uk8s-platform-hello` | `uk8s-platform-hello-agent` |
| `uk8s-assay-evaluator` | `uk8s-assay-evaluator-agent` |
| `uk8s-warden-completion` | `uk8s-warden-completion-agent` |
| `uk8s-lookout-review` | `uk8s-lookout-review-agent` |
| `uk8s-sentinel-investigator` | `uk8s-sentinel-investigator-agent` |

The lab distinguishes the A2A caller issuer setting `JWT_ISSUER` from the MCP identity issuer
setting `AGENT_JWT_ISSUER`. The two MCP servers in `uk8s-platform-tools` are
`uk8s-kubernetes-readonly-mcp` and `uk8s-gitlab-review-mcp`. Lab-issued MCP identities and
native Substrate actor identities are separate evidence scopes. Kro's earlier MCP proof used
lab-issued identities. Lookout and Sentinel also lacked a healthy end-to-end A2A positive
control in that receipt. Kro's worker pods were excluded from sidecar injection, the kro
namespaces were outside the replica's mesh discovery, and their Pod Security labels used
restricted audit and warn with privileged enforcement for the workers.
[Kro receipt](../evidence/kro-prove.md) · [Owner requests](../examples/gitops/secure-agents/)

## Offline review of supplied evidence

```sh
python3 tests/attack/run.py --list
python3 tests/attack/run.py --only MS-01 --dry
python3 tests/attack/run.py --context '<LAB_CONTEXT>' --evidence '<REVIEWED_JSON>'
```

The review writes `evidence/attack-results.md` and `evidence/attack-results.json`. Use
`--output-dir` with an existing directory to keep multiple reviews. Exit 0 means the
selected records had no FAIL, including a review with only SKIPPED cases. Exit 1 means a
FAIL, and exit 2 means invalid input or a report I/O error.

The input is an object with `context`, `versions` and `observations`. Supply the exact
context name. Versions are observed numeric release versions with an optional `v` prefix,
keyed by `kubernetes`, `kagent`, `substrate`, `agentgateway` and `istio`. Observations
are keyed by case ID. For each observation, supply:

- `request_id` in lowercase UUID form and `positive_control` as a JSON boolean.
- `outcome` as `accepted` or `refused`, based on the operation result. An HTTP 200 alone
  cannot establish that an A2A task completed or that an MCP tool ran.
- `response` as an integer status or a transport outcome such as `reset` or `drop`.
- `event` with the correlated `request_id`, catalog `target`, `source` and normalized
  `reason`. The catalog reason values are review labels. An independent reviewer maps
  restricted raw evidence to these labels and verifies the positive control against the
  same operation and target with the allowed inputs.

Use a separate review per concrete route or workload when covering a group. A case-level
result establishes only the reviewed instance of that check. Keep the concrete target,
policy generation, probe time and raw evidence reference in the restricted review record.
The validator checks consistency of the supplied fields. Evidence authenticity and source
matching remain reviewer responsibilities.

`runnable` means the intended control can be exercised on the documented lab topology.
`needs-component` means the row names a missing prerequisite such as attributable
telemetry, a policy or a reachable dependency. `cannot-prove-on-kind` documents a limit of
the environment. Missing observations yield SKIPPED. An accepted operation is a finding.
A refusal on the wrong layer or with the wrong response yields FAIL. PASS requires the
positive control, the expected response, and a decision identifying the control and
reason. Metrics can corroborate a decision. An aggregate denial count cannot attribute a
single request.

The proposal's generic Service enumeration and mesh downgrade scenarios were omitted:
enumeration does not show workload reachability, and a test that changes mesh mode
measures a different policy. Issuer mismatch and invalid signature cover separate
authentication decisions. Retired-key rejection is assessed only after a verified
configuration refresh and a successful new-key control. The production flood case
records the kind limitation without claiming a capacity result.

## Sources

The links here come from the bundle's existing source checks. [OWASP LLM06 Excessive
Agency, 2025 edition](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) ·
[agentgateway v1.7.x JWT policy](https://agentgateway.dev/docs/kubernetes/latest/documentation/security/jwt/about/) ·
[Istio PeerAuthentication](https://istio.io/latest/docs/reference/config/security/peer_authentication/) ·
[Kubernetes v1.37 Pod Security Admission](https://kubernetes.io/docs/concepts/security/pod-security-admission/) ·
[Kubernetes v1.37 RBAC good practices](https://kubernetes.io/docs/concepts/security/rbac-good-practices/)
