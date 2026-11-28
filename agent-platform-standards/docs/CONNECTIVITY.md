# Connectivity matrix and function proof

**What it proves:** for every source and destination that matters on the lab cluster, whether the lockdown refuses what
it must refuse (properties P1 to P4), whether each hop is encrypted and authenticated (P5), and whether the agents still
work (P6). It is a live test with the same rules as the [attack tests](ATTACK-TESTS.md): a cell passes only with the
specific decision, after a matched positive control.

Latest committed run: [evidence/connectivity-matrix.md](../evidence/connectivity-matrix.md)
([JSON](../evidence/connectivity-matrix.json)). The cells and their expectations: [tests/connectivity/matrix.json](../tests/connectivity/matrix.json).

## The properties

| | Property | Cells that test it |
| --- | --- | --- |
| P1 | Only agents connect to tools, and only to their granted tools, via agentgateway policy | `P1-*` (every grant in [the grant matrix](../examples/grant-matrix.json): list, each granted call, each ungranted call, no token, another agent's token, another agent's subject on this audience), `FD-app-*`, `IC-*-kagent-tools`, `IC-*-istio-tool-*` |
| P2 | Applications reach only their own allowed agents, never tools or workers | `FD-*` (each agent's token on each agent route: 7 allowed, 42 refused; no token, wrong audience, unlisted caller, unknown key), `FD-app-*`, `IC-*-istio-worker-*`, `IC-*-gateway` |
| P3 | Agents are not reachable except through the gateway | `IC-*-controller-*`, `IC-*-kagent-ui`, `IC-*-istio-worker-*`, `IC-plain-atunnel-*`, `FD-unrouted-*` |
| P4 | Agents never reach tools directly, nor each other unless allowed | `AC-*` (each agent's own sandbox), `P1-*-on-*-route`, `P1-*-as-sub-on-*` |
| P5 | Encrypted, authenticated at every hop | `P5-*`, `IC-plain-*` (STRICT plaintext refusal, atunnel mutual TLS), `FD-none-*`, `FD-unknown-key-*` |
| P6 | The agents still complete tasks and tool calls | `FN-*` (each agent completes a real task; each agent with grants is asked to call its own tool), `FD-*-own`, `P1-*-granted-*`, `AC-*-gateway-own-tool` |

## How to re-run it

On the factory host, against the one lab cluster (`kind-kagent-lab`), with at least 5 GiB of memory free:

```bash
python3 tests/connectivity/run.py            # about ten minutes; --skip-actor and --skip-function shorten it
python3 tests/connectivity/report.py         # evidence/connectivity-matrix.md from the JSON
python3 tests/function/run.py                # the function proof on its own (evidence/function-proof.json)
python3 -m unittest tests.test_connectivity  # offline: verdict rules, redaction, plan and evidence agree
```

Exit codes: 0 every cell PASS, 1 any FAIL, 3 no FAIL but INCONCLUSIVE or SKIPPED cells, 2 a refused precondition
(another context, under 5 GiB free, no lab issuer key or settings). The runner reads the private settings file and mints
tokens from the lab issuer key (`scripts/kro/lab.sh`), both outside the repository, into a private temporary directory;
tokens never reach argv or a report, and every reported line is redacted (tokens, cluster IP addresses, private
settings values). What it creates, all in `uk8s-*` and all removed at the end: namespace `uk8s-conn-probe` (two probe
pods, and the echo pod and Service `uk8s-conn-echo` that are the in-cluster source control), NetworkPolicy `uk8s-conn-open` in the tool namespace, `uk8s-agents` and each agent namespace, Service
`uk8s-conn-worker` in each agent namespace. While it runs, `scripts/replica/mesh-check.sh` will report the plain probe pod and the echo pod.

With [kagent-fence](../evidence/kagent-fence.md) applied (2026-11-28), the in-cluster cells to the kagent controller,
UI and kagent-tools are drops (INCONCLUSIVE by rule; the meshed probe sees a reset from its own sidecar, not a
destination decision). Their attribution is the fence proof's matched positive control,
`scripts/kagent-fence/prove.py --phase after`.

## How to read a cell

Each cell has a source, a destination, the request, the **expected** result and its basis (a grant matrix row or a named
policy), the **observed** result and the **evidence**:

- **Front door** cells (`FD-`, `P1-`, `FN-`) go through an HTTPS port-forward to the platform gateway with the lab CA and
  host name verified. Evidence is the gateway's own access-log line for that request (route, status, `reason`, `error`,
  `jwt.sub`, backend endpoint), matched by path, status and time. A refusal counts only with that line and after the same
  route admitted its own caller.
- **In-cluster** cells (`IC-`, `TL-`) run one HTTP request in a probe pod (or the tool server's own container). The
  NetworkPolicy layer drops silently on kind, so those cells are INCONCLUSIVE by rule; the same destinations are then
  probed with the network path opened for the probe namespace only, so Istio is what decides: a STRICT reset for the
  plain pod and `RBAC: access denied` (403) for the meshed pod, the reset counted only when the meshed probe got the
  sidecar's own 403 from the same destination.
- **Agent sandbox** cells (`AC-`) ask the agent, over A2A, to run one shell command in its gVisor sandbox. The verdict
  comes from Substrate's egress gateway log for that agent's atespace (`actor egress policy denied destination`, or the
  status it forwarded), never from the agent's reply. An agent whose instructions make it decline is INCONCLUSIVE.
- **P5** cells read configuration and counters: destination sidecar `mutual_tls` request counts from the gateway's
  principal (before and after the tool calls), the gateway's backend for agent routes, the worker sidecar and
  PeerAuthentication, the JWKS URL and the egress hop to the model.

Verdicts: **PASS** (the expected decision, attributable), **FAIL** (a forbidden path allowed, a legitimate path refused or
a plaintext hop), **INCONCLUSIVE** (a timeout, a drop, another status, or no matched control), **SKIPPED** (not deployed,
or the build rules forbid originating the traffic). A FAIL with an expected refusal is a finding: it is listed first in
the evidence and in [BACKLOG.md](../BACKLOG.md).

## What it cannot show

- The worker pods' own sidecar identity as a source, and the kagent controller as a source: exec and ephemeral
  containers are refused in agent namespaces, and the build may not exec in protected namespaces. An agent's real
  outbound path (its sandbox, through Substrate egress) is tested instead.
- Reason-level NetworkPolicy decisions (kind's CNI logs none): see BACKLOG P2-02.
- Agents' own tool calls through the gateway: not possible in this lab (BACKLOG P1-03); the lab-issued agent tokens prove
  the gateway's per-grant enforcement, not the agent's own call.
- Work: lab evidence only. On AKS the front door is an Istio ingress gateway in front of agentgateway; here the HTTPS
  listener is agentgateway's own.

## Sources

- [scripts/kro/prove.sh](../scripts/kro/prove.sh), [scripts/replica/smoke.sh](../scripts/replica/smoke.sh) and
  [tests/attack/execute.py](../tests/attack/execute.py): token minting, probes and the decision-first verdict rules reused here.
- [examples/grant-matrix.json](../examples/grant-matrix.json): the expected tool grants.
