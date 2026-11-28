# kagent-fence: closing the gateway bypass at the kagent controller (live, lab cluster)

Lab evidence only (kind-kagent-lab, kagent 1.0.1, Substrate 1.0.1, agentgateway v1.7.0, kindnet NetworkPolicy); every
control stays **work-unverified** on the work cluster. David approved the change on 2026-11-28 at 12:00 UTC: additive
NetworkPolicies, and only NetworkPolicies, in the otherwise protected `kagent` namespace. Nothing else in `kagent`,
`ate-system` or `agentgateway-system` was changed or restarted.

**Result:** applied 2026-11-28T12:13:21Z and left in place (renamed at 12:46Z to the platform prefix, `uk8s-kagent-fence-*`, NAM-010: the renamed set was applied before the first set was deleted by name, identical specs, re-proven at once: fence probe PASS, function proof below). Findings F1 (controller, API, UI open to any pod) and F2
(kagent-tools open to any pod) are closed on the lab, plus a fifth finding found while mapping callers (F5, below). All
seven agents still complete their task through the HTTPS front door, the real tool proof still passes, Substrate's
runtime callbacks still flow. F3 (agent to agent through the controller) is **not** closable with a NetworkPolicy: see
[F3](#f3-why-a-networkpolicy-cannot-close-it).

| | Before (no fence) | After (fence applied) |
| --- | --- | --- |
| Connectivity matrix (`tests/connectivity/run.py`) | 10:47:06Z to 10:53:40Z: **336 PASS, 37 FAIL**, 22 INCONCLUSIVE, 2 SKIPPED of 397 | 12:27:20Z to 12:34:50Z: **341 PASS, 19 FAIL**, 35 INCONCLUSIVE, 2 SKIPPED of 397 |
| F1 and F2 cells (`IC-app-*-controller-*`, `-kagent-ui`, `-kagent-tools`) | 20 FAIL (HTTP 200, no token) | 0 FAIL: 20 dropped (INCONCLUSIVE by the runner's rule, a drop has no decision event); the drop is attributed by the matched positive control below |
| P1 / P2 / P3 FAIL | 2 / 2 / 18 | 0 / 0 / 0 |
| Function proof (`tests/function/run.py`) | 12:11:07Z: 7 PASS, 5 FAIL | 12:17:36Z, and 12:49:09Z after the rename ([function-proof.json](function-proof.json)): 7 PASS, 5 FAIL (all seven tasks `TASK_STATE_COMPLETED` via the gateway; the 5 FAILs are the agents' own tool calls, P1-03, unchanged) |
| Real tool proof (`scripts/real-tools/prove.sh`) | 12:11:44Z: historical exit 0, event cell unverified | 12:17:36Z: historical exit 0, event cell unverified |
| Fence probe (`scripts/kagent-fence/prove.py`) | 12:11:19Z: all 7 destinations answer a pod with no token | 12:13:26Z and again after the rename (packet in the repo): all 7 dropped, all 7 reached again with the probe-only control policy, re-closed after it; PASS |

The 19 FAILs left after the fence: F3 (6 cells, P4), the agents' own tool calls (10, P6: P1-03, RT-02) and the three
plain-HTTP hops (P5: P1-01, P1-20, P1-02). The matrix's other change (overseer's sandbox cells, INCONCLUSIVE before,
now attributable: 5 PASS, `AC-overseer-a2a-hello` FAIL as F3, `AC-overseer-gateway-own-tool` FAIL as P1-03) is the
agent answering this time, not the fence. Full cell lists: [connectivity-matrix.md](connectivity-matrix.md).

## Caller map (read only, before writing any policy)

Sources: the kagent controller's gRPC log (`peer` field, 25,523 lines), the kind node's connection tracking table
(sampled every 5 s for 60 s, `/proc/net/nf_conntrack`, destination = each kagent pod and Service), the
AgentgatewayBackends and HTTPRoutes of every namespace, the existing NetworkPolicies (egress rules naming `kagent`),
Substrate's `atenet-egress` access log and the `ate-api-server` arguments. Addresses are resolved to pods here and
not recorded.

| Destination | Caller | Evidence | Admitted |
| --- | --- | --- | --- |
| controller 8083 (A2A `/agents/<ns>/<agent>/`) | platform gateway pods (`uk8s-platform-gateway`, label `app.kubernetes.io/name=uk8s-platform-gateway`) | All seven agent routes' AgentgatewayBackend is `static: <KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local:8083`; the gateway's egress policy `uk8s-gateway-flows` names the controller pods on 8083 | yes |
| controller 8083 (gRPC `kagent.runtime.v1.BootstrapService`, `TaskStoreService`) | Substrate `ate-system/atenet-egress` (the agents' sandboxes, through the egress gateway) | Every gRPC `peer` in the controller log is the egress pod (25,523 of 25,525 lines; the other 2 are loopback health checks). Egress log: 13,420 lines to the controller, all `substrate.connect.authority=<controller>:8083`, paths `/kagent.runtime.v1.*` and 17 `/agents/<ns>/<agent>/` (F3) | yes |
| controller 8083 | kagent UI pod (`/api` proxy) | UI fronts the controller API; after the fence `/api/agents` through the UI answers 200 | yes |
| controller 8083 | the controller itself (hairpin through its Service) | conntrack: controller pod to the controller Service | yes |
| tools 8084 | controller (tool discovery) | conntrack: controller pod to the kagent-tools Service | yes |
| tools 8085 (metrics) | none | no conntrack entries; Prometheus egress (`uk8s-prometheus-flows`) does not include 8085 | no |
| postgres 5432 | controller | conntrack | yes |
| postgres 5432 | **Substrate `ate-system/ate-api-server`** (both replicas) | conntrack: both API server pods to the `kagent-postgresql` Service; its `--postgres-*-connection-string=@env` (values not read); there is no Postgres pod in `ate-system` | yes |
| UI 8080 | none in the cluster | no conntrack entries besides kubelet probes | no |
| any | kubelet probes (node address) | conntrack; kindnet admits node-originated traffic (the Substrate worker `kagent-default` stays Ready under `substrate-kagent-default`, which admits only `atenet-router`) | not needed |
| not callers | replica gateway (`uk8s-gateway`: egress only to `uk8s-hello`), `agentgateway-system/ai-gateway` (one route, to the model provider), the agents' worker pods (egress only to the platform gateway, `atenet-router`, `atenet-egress`, istiod, DNS), the Substrate worker `kagent-default` (actor traffic leaves through `atenet-egress`), `ate-controller`, `atelet`, `atenet-router` (the controller is their client, not their server), kro (talks to the API server), Prometheus, the OTel collector | | no |

## The policies

[policies/network/kagent-fence.yaml](../policies/network/kagent-fence.yaml), all `policyTypes: [Ingress]`, peers by
namespace and pod labels, no `ipBlock`:

| Name | Selects | Admits |
| --- | --- | --- |
| `uk8s-kagent-fence-default-deny` | `app.kubernetes.io/instance=kagent` (controller, UI, tools, Postgres; not the Substrate worker) | nothing |
| `uk8s-kagent-fence-controller` | the controller | 8083 from the platform gateway pods, `ate-system/atenet-egress`, the kagent UI and the controller |
| `uk8s-kagent-fence-tools` | kagent-tools | 8084 from the controller |
| `uk8s-kagent-fence-postgresql` | Postgres | 5432 from the controller and `ate-system/ate-api-server` |

Before state, recorded before applying: [kagent-fence-before-netpol.yaml](kagent-fence-before-netpol.yaml) (one policy,
`substrate-kagent-default`, owned by Substrate's WorkerPool; untouched). Rollback, deleting exactly these four by name:
[scripts/kagent-fence/rollback.sh](../scripts/kagent-fence/rollback.sh) `kind-kagent-lab` (not needed; not run).

## Proof

[kagent-fence-probe-before.json](kagent-fence-probe-before.json) and [kagent-fence-probe-after.json](kagent-fence-probe-after.json),
from a pod with no token and no mesh identity in a fresh `uk8s-fence-probe` namespace:

| Destination | Before | After | After, probe-only control policy | After, control removed |
| --- | --- | --- | --- | --- |
| controller `/health` | 200 | timeout (dropped) | 200 | |
| controller `/api/agents` | 200 | timeout | 200 | timeout |
| agent card through the controller | 200 | timeout | 200 | |
| kagent UI | 200 | timeout | 200 | |
| kagent-tools MCP initialize | 200 | timeout | 200 | |
| kagent-tools metrics | 200 | timeout | 200 | |
| Postgres (SSLRequest) | answered | timeout | answered | |

The control policy `uk8s-kagent-fence-probe-open` admitted only `uk8s-fence-probe` and was deleted by name straight after,
so the drop is the fence's decision (same pod, same destination), not a broken probe. From the host after the fence:
`kubectl port-forward svc/kagent-ui` answers 200 (**port-forward is not subject to NetworkPolicy**: the kubelet
connects inside the pod's network namespace) and `/api/agents` through the UI answers 200 (UI to controller allowed).
All four kagent pods stayed Ready with 0 restarts; `ate-system` pods unchanged (0 restarts); after the fence the
controller logged 985 runtime gRPC calls from `atenet-egress` (CreateTask 19, GetTask 18, SettleTask 18, UpdateTask
930), all OK.

In the matrix the plain probe's cells to kagent are a timeout and the meshed probe's A2A cells a reset from its own
sidecar (kagent is not meshed, so that reset is not a destination decision); both are INCONCLUSIVE by the runner's rule
and attributed by the control above. kind's CNI logs no NetworkPolicy decisions (BACKLOG P2-02).

## F5: kagent's Postgres was open to every pod, with trust authentication

Found while mapping callers. `kagent-postgresql` runs with `POSTGRES_HOST_AUTH_METHOD=trust` (no password) and, before
the fence, answered any pod on 5432 (probe: `answered`). It holds kagent's data and Substrate's API server data
(`ate-api-server` uses it; roles `substrate_readwrite`, `substrate_owner`). The fence admits only the controller and
`ate-api-server`. Still open: trust authentication itself (a development PostgreSQL from `kagent install`); for work,
a managed Postgres with password or certificate authentication and TLS. BACKLOG P1-21.

## F3: why a NetworkPolicy cannot close it

The agents' sandboxes reach the controller only through Substrate's egress gateway. The egress access log shows the
runtime callbacks and the A2A call to another agent on the **same listener, route and endpoint**
(`listener1`, `default/route0`, `<KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local:8083`), from the same egress pod, differing
only in the HTTP path (`/kagent.runtime.v1.TaskStoreService/*` and `BootstrapService/GetBootstrapConfig` against
`/agents/<ns>/<agent>/`). A NetworkPolicy sees source pod, destination pod and port: both are `atenet-egress` to the
controller on 8083, so admitting the callbacks admits F3, and refusing F3 breaks every agent (the TaskStore calls carry
every task's state). After the fence the matrix still shows F3 in all 6 agents that ran the probe (Substrate egress
`200` for `/agents/<other>/...`).

What closes it (one of, in order of preference):

1. **kagent: a separate listener for the runtime API.** Serve `kagent.runtime.v1.*` (Bootstrap, TaskStore) on its own
   port; then a NetworkPolicy admits `atenet-egress` only on that port and 8083 only from the gateway, and the golden
   egress policy names only the runtime port. This is also PRODUCTION-READINESS row 1's "move Substrate bootstrap to its
   own authenticated listener".
2. **Substrate: an L7 path rule in the actor egress policy.** The egress gateway already terminates HTTP and logs
   `http.path`; the golden egress policy for the controller destination should allow only `/kagent.runtime.v1.*` (gRPC)
   and refuse everything else (`/agents/*`, `/api/*`). Today the golden policy admits the controller destination as a
   whole (the egress log shows every path forwarded with 200). Whether Substrate 1.0.1's egress policy can carry a path
   rule was not established in this run (it is a preview feature, `--preview=GoldenEgressPolicy`, generated by kagent);
   if it cannot, this is an upstream Substrate and kagent change.
3. **kagent: authenticate A2A callers** (SEC-017): accept `/agents/*` only with the gateway's identity (mTLS principal
   or a signed forwarded identity), so an A2A request arriving from `atenet-egress` is refused.

Not tested here and worth a check with the fix: whether the controller binds TaskStore calls to the calling actor (an
actor updating another agent's task).

## At work

`kagent` is a namespace the platform stack owns at work. The rebuild step `kagent-fence` is off by default
(`KAGENT_FENCE=1` or `--only kagent-fence`) and the policies need that owner's approval there. Names to check against
the work install before applying: the gateway namespace and pod label, `ate-system` and its `app` labels, and whether
Substrate's API server uses kagent's Postgres there too. A renamed gateway would lose its backend (the function proof
shows it at once).

## Runner fixes made on the way (with tests)

Two real defects in `tests/connectivity/run.py`, exposed by this change, fixed with tests in
[tests/test_kagent_fence.py](../tests/test_kagent_fence.py): the in-cluster source control was the kagent controller's
`/healthz`, reachable only because of F1, so once the fence was on every in-cluster cell lost its control (first
after-run 12:19:13Z to 12:25:21Z: 301 PASS, 14 FAIL, 80 INCONCLUSIVE); it is now an echo server in the probe namespace
(`uk8s-conn-echo`, no sidecar). And the actor and function phases reused the front door's five-minute caller tokens, so
on a run longer than five minutes the last function cell got `401 ExpiredSignature` (`FN-warden-task` in that run); each
phase now mints fresh tokens. The standalone function proof was not affected.
