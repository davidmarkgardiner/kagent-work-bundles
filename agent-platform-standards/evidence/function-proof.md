# Function proof (lab, 2026-11-28T10:56:12Z)

`python3 tests/function/run.py` on `kind-kagent-lab` after the scan fixes and RT-01: **7 PASS, 5 FAIL,
0 INCONCLUSIVE, 0 SKIPPED** of 12 cells, exit 1. Raw result:
[function-proof.json](function-proof.json) (this page is a rendering of it). The same cells ran as P6 inside the full
connectivity matrix at 2026-11-28T10:47:06Z to 2026-11-28T10:53:40Z ([connectivity-matrix.md](connectivity-matrix.md)) with the same
verdicts. How to read it: [docs/CONNECTIVITY.md](../docs/CONNECTIVITY.md).

Each deployed agent gets a real A2A task through the HTTPS front door with its allowed caller's five-minute JWT; the
gateway's own decision line is recorded. Each agent with tool grants is then asked to call its own granted tool; that
call has to leave the gVisor sandbox through Substrate egress and reach the gateway.

| Agent | Task | State | Latency ms | Gateway decision (status, subject) | Own tool call |
| --- | --- | --- | --- | --- | --- |
| assay | PASS | TASK_STATE_COMPLETED | 3013 | 200 system:serviceaccount:uk8s-assay-pipeline:uk8s-assay-runner | FAIL (legitimate path refused: 0 not-at-gateway) |
| guard | PASS | TASK_STATE_COMPLETED | 2977 | 200 system:serviceaccount:uk8s-guard-detect:uk8s-guard-detector | no grants |
| lookout | PASS | TASK_STATE_COMPLETED | 5378 | 200 system:serviceaccount:uk8s-lookout-ci:uk8s-lookout-job | FAIL (legitimate path refused: 0 not-at-gateway) |
| overseer | PASS | TASK_STATE_COMPLETED | 3505 | 200 system:serviceaccount:uk8s-overseer-intake:uk8s-alert-intake | FAIL (legitimate path refused: 0 not-at-gateway) |
| hello | PASS | TASK_STATE_COMPLETED | 2579 | 200 system:serviceaccount:uk8s-platform-callers:uk8s-platform-smoke | no grants |
| sentinel | PASS | TASK_STATE_COMPLETED | 5626 | 200 system:serviceaccount:uk8s-sentinel-detect:uk8s-sentinel-detector | FAIL (legitimate path refused: 0 not-at-gateway) |
| warden | PASS | TASK_STATE_COMPLETED | 2485 | 200 system:serviceaccount:uk8s-warden-gate:uk8s-warden-gate | FAIL (legitimate path refused: 0 not-at-gateway) |

## Cells

| Cell | Verdict | Why |
| --- | --- | --- |
| FN-assay-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-assay-own-tool-call | FAIL | legitimate path refused: 0 not-at-gateway |
| FN-guard-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-lookout-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-lookout-own-tool-call | FAIL | legitimate path refused: 0 not-at-gateway |
| FN-overseer-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-overseer-own-tool-call | FAIL | legitimate path refused: 0 not-at-gateway |
| FN-hello-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-sentinel-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-sentinel-own-tool-call | FAIL | legitimate path refused: 0 not-at-gateway |
| FN-warden-task | PASS | allowed: 200 TASK_STATE_COMPLETED |
| FN-warden-own-tool-call | FAIL | legitimate path refused: 0 not-at-gateway |

## Reading

- **Holds:** all seven agents completed their task (TASK_STATE_COMPLETED) through the front door, each admitted by its
  own route with its listed caller subject.
- **FAIL (5), needs David:** the agents' own tool calls (Assay, Lookout, Overseer, Sentinel, Warden) never reach the
  gateway (`not-at-gateway`): the sandbox cannot resolve the gateway name and Substrate egress refuses the gateway
  address, before any JWT or MCP authorization (BACKLOG P1-03 and RT-02, PRODUCTION-READINESS rows 3 and 11). Tool
  calls with an agent's token from the lab client do work and are authorised per agent
  ([rt01.md](rt01.md), [connectivity-matrix.md](connectivity-matrix.md)).
