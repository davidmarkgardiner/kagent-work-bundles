# F3 lab-only stopgap: the kagent controller port admits only the runtime API from agent sandboxes

Run 2026-11-28 (f3-stopgap direct run, Opus builder) on the lab cluster (kind-kagent-lab: kagent 1.0.1, Substrate
1.0.1, agentgateway v1.7.0). Approval: David, 28 Nov, "make it as secure as you can but obviously without messing with
the functionality", covering a reversible change to Substrate's egress gateway route config in `ate-system` with
rollback and a function proof. **Lab only, off by default.** It is a stopgap until the upstream fixes
(kagent-dev/kagent#3823, kagent-dev/substrate#196) land; it is not a production control (see
[PRODUCTION-READINESS](../docs/PRODUCTION-READINESS.md#f3-lab-only-stopgap-and-the-upstream-fixes)).

**Result: applied 2026-11-28T15:37:48Z, hot-reloaded by atenet-egress at 15:38:13Z (no pod restart), held, left in
place.** Every agent sandbox's A2A call to another agent through the controller is now refused by Substrate's egress
gateway with 403 `authorization failed` (matrix decision `egress-path-denied`), and so are `/api/*` and `/health`.
The runtime's own calls (`/kagent.runtime.v1.TaskStoreService/*`, `BootstrapService/GetBootstrapConfig`) all still
answer 200, all seven agents complete their task through the front door, and the real tool proof passes.

## Before and after

| | Before (stopgap off) | After (stopgap on) |
| --- | --- | --- |
| `AC-*-a2a-*` (F3, P4) | 6 FAIL: Substrate egress `200` for `/agents/<other>/` ([kagent-fence](kagent-fence.md#f3-why-a-networkpolicy-cannot-close-it), 12:27Z run) | 15:48:08Z to 15:54:32Z run: **5 PASS `403 egress-path-denied`** (assay to guard, lookout to overseer, hello to sentinel, sentinel to warden, warden to assay), 2 INCONCLUSIVE `no-egress-line` (overseer and guard declined to run the probe command; no request left their sandbox), **0 FAIL** |
| Connectivity matrix (`tests/connectivity/run.py`) | 12:27:20Z: 341 PASS, 19 FAIL, 35 INCONCLUSIVE, 2 SKIPPED of 397 | 15:48:08Z: **364 PASS, 12 FAIL**, 50 INCONCLUSIVE, 2 SKIPPED of 428 ([connectivity-matrix.json](connectivity-matrix.json)); P4 138/0/19/0. The 12 FAILs are the agents' own tool calls (9, P1-03) and the three plain-HTTP hops (P5), none F3 |
| Sandbox GET `/api/agents`, `/health` on the controller | not measured from a sandbox before (the controller answers `/api/agents` 200 to its permitted callers, [kagent-fence](kagent-fence.md#proof)); the sandbox path through egress was not fenced | 403 `authorization failed` from hello's and warden's sandboxes ([f3-stopgap-api-probe.json](f3-stopgap-api-probe.json), `scripts/f3-stopgap/probe_api.py`) |
| Function proof (`tests/function/run.py`) | 12:49Z: 7 PASS, 5 FAIL (5 = own tool calls, P1-03) | 15:38:20Z: **7 PASS, 5 FAIL**, the same: all seven tasks `TASK_STATE_COMPLETED` through the front door; the 5 FAILs are unchanged P1-03 |
| Real tool proof (`scripts/real-tools/prove.sh`) | exit 0 | 15:40:33Z: **exit 0**, failures=0 |
| Runtime calls in the egress log | 12:24Z to 15:34Z: UpdateTask 3,471, GetTask 48, SettleTask 48, CreateTask 47, GetBootstrapConfig 1, all 200 | 15:38:13Z to 15:55:26Z (17 min, four suites): UpdateTask 4,776, GetTask 67, SettleTask 67, CreateTask 67, **all 200; 0 runtime calls refused** ([f3-stopgap-egress-summary.json](f3-stopgap-egress-summary.json)) |

Final watch before the commit (15:38:13Z to 16:08:31Z): 4,977 runtime calls through egress, all 200, none refused; the
lab was idle after 15:55Z. No pod restart at any point.

## The change

One agentgateway `authorization` rule (CEL, `require`, so an evaluation error refuses) added to the two internal
listener routes of `atenet-egress` that carry actor traffic (HTTP, and the HTTPS MITM listener for consistency; all
controller traffic is on the HTTP listener):

```
destination.port != 8083 || (request.method == "POST" && request.path.startsWith("/kagent.runtime.v1.")
  && !request.path.contains("..") && !request.path.contains("%"))
```

`destination.port` is the CONNECT target port (the egress log's `substrate.connect.authority`), not the client-set
`Host` header, so a spoofed Host cannot dodge it. Substrate's own `substrateEgress` decision still runs on every request;
other destinations (the model route on 80, everything Substrate already refuses) are unchanged. Text insertion only: the
other lines of `config.yaml` stay as Substrate's chart wrote them ([render.py](../scripts/f3-stopgap/render.py),
[tests](../tests/test_f3_stopgap.py)).

Checked offline first against the same agentgateway image digest in a local container: runtime `POST`s 200; `GET` on a
runtime path, `/agents/*`, `/api/agents`, `/health`, `..` and `%2e%2e` traversal all 403 `authorization failed`;
another port unaffected.

## How the config is loaded and who owns it (step 1, read only)

- `atenet-egress` runs agentgateway v1.7.0 with `-f /etc/agentgateway/config.yaml`, the ConfigMap mounted read-only.
  agentgateway's state manager watches that file (re-watching after the kubelet's symlink swap) and reloads it; a
  failed reload keeps the previous config (`reload_config_after_change`). Observed: replace at 15:37:48Z, `loaded
  config from File` at 15:38:13Z, no restart, no reload error. So no restart window.
- Owner: the `substrate` Helm release (labels and annotations; `managedFields` manager `helm` only; resourceVersion
  unchanged since install). Substrate's `ate-controller` cannot update or patch ConfigMaps in `ate-system` (`kubectl auth
  can-i` as its service account: no), so it does not reconcile it. **A `helm upgrade` of the `substrate` release puts
  the original back** (the stopgap then needs re-applying; `apply.sh` refuses unless the live object is exactly the
  recorded Substrate 1.0.1 state).

## Rollback

Before state: [f3-stopgap-before-configmap.yaml](f3-stopgap-before-configmap.yaml) (server fields dropped; no secrets,
the config names certificate paths only). Undo: `scripts/f3-stopgap/rollback.sh kind-kagent-lab` replaces the live
ConfigMap with exactly that, waits for the hot reload (restarts `deploy/atenet-egress` only if none is logged in
150 s) and confirms the live data equals the before state. Not needed; not run. Re-apply:
`scripts/f3-stopgap/apply.sh kind-kagent-lab` or `F3_STOPGAP=1 cluster/rebuild.sh --cluster kagent-lab --only f3-stopgap`.

## Limits

- It closes F3 at the egress gateway by path and port. It is not caller authentication: the controller still accepts
  unauthenticated A2A from anything that reaches 8083 another way (the platform gateway, the kagent UI; F1 is fenced by
  kagent-fence). SEC-017 stays open.
- Any destination on port 8083 reached through Substrate egress gets the rule; in the lab only the controller listens on
  8083 behind egress (egress log: one 8083 authority).
- Overseer and guard declined the probe command in both runs, so their two cells are INCONCLUSIVE; the rule is one route
  for all actors (the same `listener1`, `default/route0` every sandbox uses), and overseer's earlier F3 call went
  through that route.
- A new runtime method outside `/kagent.runtime.v1.` (a kagent upgrade) would be refused; the function proof would show
  it at once.
