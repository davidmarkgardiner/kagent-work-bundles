# Replica smoke on the real cluster

Specialists: Istio and mesh; Kubernetes security and encryption; kagent, Substrate and agentgateway.

What was run, on which cluster, with the exact output. This is lab evidence from the factory host's local kind cluster,
never the work cluster: every control below stays **work-unverified** there.

## Target

- One existing kind cluster (kind v0.33.0 node image `kindest/node:v1.37.0`, kindnet `kindest/kindnetd:v20260820-69b56db7`),
  kubectl context `<REPLICA_CONTEXT>`, already running kagent 1.0.1, Substrate v1.0.1, agentgateway v1.7.0 and Gateway API
  v1.7.0 CRDs. The replica was added beside them; nothing that existed was changed.
- Scripts at commit `ab65eea` of this repository (branch `direct/cluster-replica`).
- Host memory: 15 GiB available at every step (the scripts refuse below 6 GiB).

## Commands

Run from the repository root on 2026-11-27, in this order:

```bash
export REPLICA_CONTEXT=<REPLICA_CONTEXT>
bash scripts/replica/down.sh     # 21:01:19Z to 21:03:03Z, exit 0: removes the earlier replica
bash scripts/replica/up.sh       # 21:03:03Z to 21:03:22Z, exit 0: fresh install
bash scripts/replica/up.sh       # 21:03:22Z to 21:03:29Z, exit 0: second run, idempotence
bash scripts/replica/smoke.sh    # 21:03:29Z to 21:04:27Z, exit 0
```

Before the `down.sh` and after the `smoke.sh`, every object (kind, namespace, name, uid, resourceVersion; Leases,
Events and Endpoints excluded) in `default`, `kagent`, `ate-system`, `agentgateway-system`,
`podcertificate-controller-system`, `local-path-storage` and `kube-system` was listed with `kubectl get ... -o json`:

```text
protected objects: 223 before, 223 after; diff exit: 0
```

The existing Helm releases (kagent, kagent-crds, substrate, substrate-atelet, substrate-crds, substrate-podcert,
agentgateway, agentgateway-crds) kept their revisions; the only new releases are `istio-base` and `istiod-1-31` in
`istio-system`. That snapshot was first taken at 20:54Z, after the build's earlier installs, which also only created new
namespaces.

## smoke.sh output

```text
### smoke.sh start 2026-11-27T21:03:29Z available_gib=15
PASS valid token, route audience: 200 completed
PASS gateway to agent hop identity: spiffe://cluster.local/ns/uk8s-gateway/sa/uk8s-replica-gateway
PASS destination sidecar counted the call as mutual_tls: yes
PASS no token: 401
PASS token for another audience: 403
PASS token signed by an unknown key: 401
PASS PeerAuthentication in uk8s-gateway: STRICT
PASS PeerAuthentication in uk8s-agents: STRICT
PASS PeerAuthentication in uk8s-observability: STRICT
PASS NetworkPolicy: plaintext pod outside the mesh, direct to the agent: timeout
PASS NetworkPolicy: pod in the mesh, direct to the agent: timeout
PASS Istio STRICT: plaintext into the mesh: reset
PASS Istio authorization: meshed caller that is not the gateway: http-403
smoke: all checks passed
### smoke.sh exit=0 end 2026-11-27T21:04:27Z
```

The full response to the valid call, from the same script at 20:57:23Z (one line, tokens never printed):

```text
  valid token response: 200 {"kind":"task","status":{"state":"completed"},"artifacts":["hello from uk8s-hello"],"metadata":{"meshPeer":"spiffe://cluster.local/ns/uk8s-gateway/sa/uk8s-replica-gateway"}}
```

What each check shows:

| Requirement | Check | Result |
| --- | --- | --- |
| Valid token returns completed | A2A `message/send` through the gateway with a token for audience `uk8s-hello`, subject `uk8s-smoke-caller` | 200, task state `completed` |
| No token returns 401 | Same call with no Authorization header | 401 `authentication failed` |
| Token for another audience returns 403 | Token from the same issuer for `uk8s-other` | 403 `authorization failed` |
| Forged token refused | Token signed by a fresh key that is not in the JWKS | 401 |
| Bypassing the gateway is refused | Pods in `uk8s-observability`, one outside and one inside the mesh, call `uk8s-hello` directly | Dropped by NetworkPolicy (timeout); with the network path opened for the probes, still refused by Istio (reset, 403) |
| Plaintext into the mesh is refused | Plaintext call from the pod outside the mesh with the network path open | Connection reset by the STRICT sidecar |
| mTLS is STRICT | `PeerAuthentication uk8s-default` mode in each `uk8s-*` namespace; the destination sidecar's `istio_requests_total{connection_security_policy="mutual_tls"}` for source `spiffe://cluster.local/ns/uk8s-gateway/sa/uk8s-replica-gateway` rose for the valid call; the agent saw that identity in `X-Forwarded-Client-Cert` | STRICT in all three; counter rose; identity matched |

## NetworkPolicy enforcement on kind

Kind's CNI enforces NetworkPolicy on this cluster: with only the default-deny and the gateway allow rules, both probe
pods timed out calling `uk8s-hello`, and the plaintext probe was instead reset by Istio once `smoke-open.yaml` allowed
the path. kind ships kube-network-policies in kindnet since v0.24.0
(https://github.com/kubernetes-sigs/kind/releases/tag/v0.24.0, checked 2026-11-27). This corrects the earlier lab
bundle, which could not establish enforcement on its kind network.

## down.sh and idempotence

`down.sh` removed the three `uk8s-*` namespaces, both Istio releases, `istio-system` and the 15 Istio CRDs that the
`istio-base` chart keeps on uninstall:

```text
### down.sh start 2026-11-27T21:01:19Z available_gib=15
replica: deleting namespace uk8s-gateway
replica: deleting namespace uk8s-agents
replica: deleting namespace uk8s-observability
replica: uninstalling istiod-1-31
replica: uninstalling istio-base
replica: deleting namespace istio-system
replica: deleting 15 Istio CRDs from the istio-base release
replica: removed
### down.sh exit=0 end 2026-11-27T21:03:03Z
```

Fresh `up.sh`:

```text
### up.sh start 2026-11-27T21:03:03Z available_gib=15
replica: namespaces
replica: Istio 1.31.4, revision 1-31
Release "istio-base" does not exist. Installing it now.
Release "istiod-1-31" does not exist. Installing it now.
replica: JWT test issuer
replica: Grafana admin Secret
replica: mesh and network policy, gateway, agent, Grafana
replica: waiting for readiness
replica: ready
### up.sh exit=0 end 2026-11-27T21:03:22Z
```

The second `up.sh` reported 29 objects `unchanged` and 0 created or configured; the Helm releases were
upgraded in place to the same chart version.

## Not proven here

- A kagent `Agent` on Substrate behind the gateway: `uk8s-hello` is a deterministic A2A workload (see
  [scripts/replica/README.md](../scripts/replica/README.md#limits)).
- The caller-to-gateway hop is HTTP over `kubectl port-forward`; no TLS front door. (Closed later the same day: HTTPS
  listener, [evidence/mesh-tls.md](mesh-tls.md).)
- Pod Security `restricted` is not enforced in the `uk8s-*` namespaces (Istio's init container needs NET_ADMIN and
  NET_RAW).
- Nothing about the work cluster.
