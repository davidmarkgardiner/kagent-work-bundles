# Mesh and gateway TLS on the lab cluster

Specialists: Istio and mesh; Kubernetes security and encryption; kagent, Substrate and agentgateway.

What was changed and run on 2026-11-27 (UTC), with the exact output. Lab evidence from the factory host's one local kind
cluster (contexts written `<REPLICA_CONTEXT>` and `<KRO_CONTEXT>`; the lab gateway host name is written
`<GATEWAY_HOST>`), never the work cluster: every control below stays **work-unverified** there.

## Starting point

A read-only review (2026-11-27 ~22:00Z) found only 2 of 12 `uk8s-*` pods with a mesh data plane (`uk8s-hello` and
Grafana): istiod admitted namespaces by name (`istio-system` and the replica's three), so no kro namespace was
discovered; the five Substrate gVisor workers carried `sidecar.istio.io/inject: "false"`; the platform gateway had no
Istio integration; no gateway listener had TLS. STRICT PeerAuthentication and AuthorizationPolicy therefore enforced
nothing on the agent, gateway or tool hops.

## What changed on the cluster

Only in what this project owns: `istio-system`, `kro-system` and `uk8s-*`.

| Change | Where |
| --- | --- |
| istiod `discoverySelectors`: its own namespace, or label `uk8s.io/mesh=enabled` (Helm upgrade of `istiod-1-31`, revision 2 to 3; istiod pod restarted) | `istio-system` |
| `uk8s.io/mesh=enabled` and `istio.io/rev=1-31` on every `uk8s-*` namespace | 10 namespaces |
| SecureAgent RGD: namespace label, worker sidecar (atunnel ports 443 and 8443 outside capture, hold the app until the proxy starts), egress to istiod 15012, routes on the `https` listener, MCP tool targets selected as Services | `rgd/uk8s-secure-agent.yaml`; kro rolled the five workers (**restart**) |
| LabPlatform RGD: both namespaces meshed, gateway Istio integration, HTTPS listener and HTTP redirect, STRICT and allow-only-the-gateway in the tool namespace, JWKS port exception for the agentgateway controller, default-deny NetworkPolicies with explicit flows | `scripts/kro/lab/uk8s-lab-platform.yaml`; JWKS and both tool servers **restarted** once by `lab.sh`, the gateway rolled by its controller |
| Replica gateway: HTTPS listener 8443 with a lab certificate, HTTP 8080 only redirects, agent route on `https` | `uk8s-gateway`, `uk8s-agents` |
| New namespace `uk8s-pki` with one Secret, `uk8s-lab-ca` (the lab CA; no pods) | `uk8s-pki` |
| Serving certificates `uk8s-replica-gateway-tls` and `uk8s-platform-gateway-tls` (signed by the lab CA) | `uk8s-gateway`, `uk8s-platform-gateway` |

Not changed: anything in `default`, `kagent`, `ate-system`, `agentgateway-system` (including `ai-gateway` and its
listeners), `podcertificate-controller-system`, `local-path-storage` or `kube-system`, and the node. Every object
(kind, namespace, name, uid; Leases, Events, Endpoints and EndpointSlices left out) in those namespaces was listed with
`scripts/kro/lab/snapshot.sh` at 22:05Z and again at 22:37Z, and every pod's restart count likewise (and once more at 22:50Z, with the same result):

```text
protected objects: 271 before, 271 after; diff exit 0
protected pods (namespace, name, uid, restarts): 28 before, 28 after; diff exit 0
node /etc/cni/net.d: 10-kindnet.conflist only, content unchanged; /opt/cni/bin unchanged (no istio-cni, no ztunnel)
```

A parallel observability build changed `uk8s-observability` and added NetworkPolicies in several `uk8s-*` namespaces
during this run; its two egress policies in `uk8s-platform-gateway` broke the platform gateway's DNS (503 "backends
required DNS resolution which failed") until the LabPlatform's explicit flows were applied. This run re-applied the
replica's Grafana Deployment once (`up.sh` at 22:20Z) and said so to the coordinator.

## The gVisor worker: sidecar, then ambient, then compensating controls

Tried in the brief's order; the first option worked, so ambient mode was not installed and the node was not touched.

1. **Sidecar (kept).** The earlier "sidecar breaks the worker" finding (evidence/kro-prove.md, defect 4) was Pod Security
   refusing `istio-init` while the namespace enforced `restricted`; with `enforce: privileged` (the recorded
   Substrate exception) and the namespace discovered by istiod, the worker (`ateworker-gvisor:v1.0.1`) runs with a
   sidecar. Real failures met on the way, each fixed and tested (`tests/test_kro.py`):
   - a trial WorkerPool in a scratch namespace `uk8s-mesh-trial` (removed) ran 2/2 with a sidecar and registered with
     Substrate; `ss -ltnp` in that pod showed only Envoy on 15001: the worker's atunnel egress listener
     (`--atunnel-egress-listen-address=0.0.0.0:15001`) was not bound in the pod network namespace, so the two did not
     collide (observed with no actor running; the real workers below ran actors with the sidecar);
   - the five real workers then stayed `Init:1/2`: the default-deny NetworkPolicy blocked the sidecar from istiod
     (`dial tcp <ISTIOD_SERVICE_IP>:15012: i/o timeout`), fixed by an egress rule to istiod 15012;
   - Substrate's router (in `ate-system`, outside the mesh) reaches the worker's atunnel ports 443 and 8443 with
     Substrate's own mutual TLS (worker args `--atunnel-credential-bundle`, `--atunnel-trust-bundle`,
     `--atunnel-client-identity=spiffe://cluster.local/ns/ate-system/sa/atenet-router`); a STRICT sidecar would refuse
     that, so those two ports are excluded from inbound capture
     (`traffic.sidecar.istio.io/excludeInboundPorts: "443,8443"`). All other inbound ports are STRICT and
     allow-nothing; all outbound traffic passes the sidecar.
   - hello, Assay and Warden then completed A2A tasks end to end through their meshed workers.
2. **Ambient (not needed).** Not installed: no istio-cni, no ztunnel, no change on the node.
3. **Compensating controls (not needed for the worker).** They are used for the two hops below that cannot be in the
   mesh without changing protected namespaces.

## Hop by hop, after this change

| Hop | Protection | Evidence |
| --- | --- | --- |
| Caller to replica gateway (`uk8s-gateway`) | TLS 1.3, lab CA, name checked | smoke: 401 over verified TLS, wrong CA `curl-60`, name mismatch `curl-60`, plain HTTP to 8443 refused, 8080 answers only 301 to https |
| Caller to platform gateway (`uk8s-platform-gateway`) | TLS 1.3, lab CA, name checked | prove: the same six TLS checks; every A2A and MCP call in prove.sh went over `https://<GATEWAY_HOST>` with `PROBE_CACERT` (no unverified mode) |
| Replica gateway to `uk8s-hello` | **Istio mTLS**, STRICT, allow only the gateway principal | destination sidecar `istio_requests_total{connection_security_policy="mutual_tls"}` for the gateway identity rose; plaintext reset; other meshed caller 403 |
| Platform gateway to both MCP tool servers | **Istio mTLS**, STRICT, allow only the gateway principal | destination sidecar `istio_tcp_connections_opened_total{connection_security_policy="mutual_tls"}` for `spiffe://cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway` rose; plaintext refused; other meshed caller 403 |
| Platform gateway to the kagent controller (agent route backend) | **Not mTLS: plain HTTP.** The controller is in `kagent` (protected, outside the mesh). NetworkPolicy limits the gateway's egress to the controller pods on 8083 | configuration only |
| kagent controller to Substrate router to worker atunnel 443/8443 | **Substrate's own mutual TLS**, not Istio (router identity pinned by the worker) | plain HTTP to 443 answered 400, nothing served; TLS without the router's client certificate refused |
| Worker sidecar ports (all but 443/8443) | **Istio STRICT**, allow-nothing plus allow-gateway | plaintext refused; other meshed caller 403 (through a temporary Service) |
| Worker outbound (atunnel to `atenet-egress`, Substrate API) | Through the sidecar as plain TCP (destination outside the mesh, PassthroughCluster), carrying Substrate's TLS | `INFO` line: 6 passthrough connections, `connection_security_policy="unknown"` |
| agentgateway controller to JWKS endpoint | **Not mTLS: plain HTTP.** agentgateway v1.7.0 fetches a remote JWKS in its controller (`agentgateway-system`, outside the mesh) and pushes the keys to the proxies; port 8080 is PERMISSIVE, only `GET /jwks.json` is allowed, NetworkPolicy admits only the controller | jwks sidecar counted a 200 with `connection_security_policy="none"`; both probes timed out at the NetworkPolicy |
| `uk8s-*` pods at the time of the check | Configuration markers only at the time (container name, annotation or CA address); retracted as a claim about every pod, see the correction below | `mesh-check.sh`: PASS in smoke and prove at the time (it earlier printed three observability pods with `sidecar.istio.io/inject: "false"` and failed); superseded 2026-11-28T03:04Z by the live-sync check below, which reports the two agentgateway pods UNVERIFIED |

Correction, 2026-11-28 (final review, Sol A5): this receipt earlier said "mTLS is end to end on the replica path".
That is retracted. The replica path is caller-to-gateway **server** TLS (the caller is not authenticated by a client
certificate) followed by a separate gateway-to-replica Istio mTLS hop; the gateway-to-tool hop is Istio mTLS. The
agent path is not mTLS: the gateway-to-kagent-controller hop is plain HTTP, the controller-to-worker hops are
Substrate's TLS, not Istio's, and the JWKS fetch is plain HTTP. The mesh-check PASS lines below came from a check that
read configuration markers only and would also have passed with zero pods; they do not show "every pod" in the mesh.
The strengthened check (inventory listed, expected namespaces present, Ready proxy, sidecar holding istiod CDS and LDS
configuration) passed on 2026-11-28 for 18 running pods in 14 namespaces ([evidence/kro-prove.md](kro-prove.md#proofs-run-2026-11-28-specific-decisions-and-the-full-matrix));
that is data-plane state, and the traffic proof is only the per-hop counters in the table above.

## Second review, 2026-11-28 (Sol A5, GLM 5): live istiod sync, identities, marker-only rows

**mesh-check now reads live sync, not cached versions.** `scripts/replica/mesh-check.sh` asks every istiod pod for
`/debug/syncz` (what `istioctl proxy-status` reads) and passes a sidecar only when istiod lists the proxy
`<pod>.<namespace>` with CDS, LDS and RDS sent and acknowledged at the same version. The Envoy `version_text`
counters it read before were cached state and are no longer accepted. agentgateway's Istio integration (a
`CA_ADDRESS` pointing at istiod) and the ambient annotation are markers only: agentgateway takes its xDS from the
agentgateway control plane, not istiod, and its admin port refused a connection, so those rows are **UNVERIFIED** (exit 3,
never PASS). Expected workload identities (`MESH_EXPECT_IDENTITIES`, `<namespace>/<serviceaccount>`) must each have a
running pod with a verified data plane. Tests: `tests/test_mesh_check.py` (stale, unlisted and unreadable syncz fail;
marker rows are UNVERIFIED; a missing identity fails).

Live run, 2026-11-28T03:04Z, `MESH_EXPECT_IDENTITIES` = the seven KRO worker identities, `uk8s-agents/uk8s-hello`,
the JWKS and tool servers (`default`), and both gateways; exit 3:

```text
INVENTORY uk8s-agents/uk8s-hello-8655b868c9-lwg5j identity=uk8s-agents/uk8s-hello plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-assay-evaluator/uk8s-assay-evaluator-workers-7f666bf6b7-fmxbc identity=uk8s-assay-evaluator/uk8s-assay-evaluator-agent plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-gateway/uk8s-replica-gateway-c9d445c8-xbslf identity=uk8s-gateway/uk8s-replica-gateway plane=agentgateway-istio ready=true UNVERIFIED sync=marker only (CA_ADDRESS); not readable from istiod
INVENTORY uk8s-guard-findings/uk8s-guard-findings-workers-747b4f5d5b-l69bf identity=uk8s-guard-findings/uk8s-guard-findings-agent plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-lookout-review/uk8s-lookout-review-workers-7cf75cb6-4x2pg identity=uk8s-lookout-review/uk8s-lookout-review-agent plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-observability/uk8s-grafana-5694d44c75-dxktv identity=uk8s-observability/uk8s-grafana plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-observability/uk8s-otel-collector-8474bc66d-9vwjt identity=uk8s-observability/uk8s-otel-collector plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-observability/uk8s-prometheus-f7956f5f8-65qjs identity=uk8s-observability/uk8s-prometheus plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-observability/uk8s-tempo-5dd95b8b9-dlmcr identity=uk8s-observability/uk8s-tempo plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-overseer-health/uk8s-overseer-health-workers-5fd587c54b-cj4nw identity=uk8s-overseer-health/uk8s-overseer-health-agent plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-platform-gateway/uk8s-platform-gateway-774d685fd8-m68hc identity=uk8s-platform-gateway/uk8s-platform-gateway plane=agentgateway-istio ready=true UNVERIFIED sync=marker only (CA_ADDRESS); not readable from istiod
INVENTORY uk8s-platform-gateway/uk8s-platform-jwks-798644999d-nf969 identity=uk8s-platform-gateway/default plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-platform-hello/uk8s-platform-hello-workers-6df9d7b968-kb76k identity=uk8s-platform-hello/uk8s-platform-hello-agent plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-platform-skills/uk8s-skills-registry-6744d55666-8q5dk identity=uk8s-platform-skills/uk8s-skills-registry plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-platform-tools/uk8s-gitlab-review-mcp-bd9bf65bc-h5wnh identity=uk8s-platform-tools/default plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-platform-tools/uk8s-kubernetes-readonly-mcp-695f5fc8bf-jfqdz identity=uk8s-platform-tools/default plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-sentinel-investigator/uk8s-sentinel-investigator-workers-57dd69685d-6n9h4 identity=uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent plane=sidecar ready=true VERIFIED sync=synced
INVENTORY uk8s-warden-completion/uk8s-warden-completion-workers-84d6df587d-5f79p identity=uk8s-warden-completion/uk8s-warden-completion-agent plane=sidecar ready=true VERIFIED sync=synced
IDENTITY uk8s-agents/uk8s-hello VERIFIED
IDENTITY uk8s-platform-hello/uk8s-platform-hello-agent VERIFIED
IDENTITY uk8s-assay-evaluator/uk8s-assay-evaluator-agent VERIFIED
IDENTITY uk8s-guard-findings/uk8s-guard-findings-agent VERIFIED
IDENTITY uk8s-lookout-review/uk8s-lookout-review-agent VERIFIED
IDENTITY uk8s-overseer-health/uk8s-overseer-health-agent VERIFIED
IDENTITY uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent VERIFIED
IDENTITY uk8s-warden-completion/uk8s-warden-completion-agent VERIFIED
IDENTITY uk8s-platform-gateway/default VERIFIED
IDENTITY uk8s-platform-tools/default VERIFIED
UNVERIFIED pod uk8s-gateway/uk8s-replica-gateway-c9d445c8-xbslf: agentgateway-istio marker only (CA_ADDRESS); not readable from istiod
UNVERIFIED pod uk8s-platform-gateway/uk8s-platform-gateway-774d685fd8-m68hc: agentgateway-istio marker only (CA_ADDRESS); not readable from istiod
UNVERIFIED expected identity uk8s-platform-gateway/uk8s-platform-gateway: no pod with a verified data plane
UNVERIFIED expected identity uk8s-gateway/uk8s-replica-gateway: no pod with a verified data plane
mesh-check: UNVERIFIED 4 row(s) marker-only or unverified; 16 of 18 running pods verified (sidecars synced with istiod) in 14 uk8s-* namespaces on kind-kagent-lab
```

So: 16 of 18 running `uk8s-*` pods are sidecars that istiod reported synced at that moment, and the two agentgateway
gateway pods are **unverified** by this check. This is control-plane state only, not traffic proof.

**Sample size of the mTLS traffic proof.** Istio mTLS was *measured* (destination sidecar counters with
`connection_security_policy="mutual_tls"` for the gateway's SPIFFE identity) on **3 hops**: replica gateway to the one
`uk8s-hello` replica pod, and platform gateway to each of the two MCP tool servers. No other hop's mTLS was measured;
the seven KRO workers' sidecar ports were shown to refuse plaintext and other meshed callers, which is not a measurement
of mTLS on traffic that reached them.

**The `uk8s-hello` entry in evidence/attack-results.json** (`"gateway_only": true, "admitted": false`) does not
contradict the measured hop. `gateway_only` says the target's AuthorizationPolicy is expected to allow only the
gateway principal (which is what MS-04 tests); `admitted` says whether a NetworkPolicy admits the attack runner's
probe namespace to that pod (`admits_probe` in tests/attack/execute.py). The replica's NetworkPolicy admits only the
gateway, so the probe pod cannot reach it, and MS-04 is SKIPPED for that reason; the gateway-to-hello mTLS hop above is a
different caller.

## Commands

```bash
# 22:05Z  protected snapshot, pod restart counts and node CNI listing (scratch files outside the repository)
helm upgrade istiod-1-31 istiod --repo https://blob.istio.io/istio-release/charts --version 1.31.4 \
  -n istio-system --values <rendered scripts/replica/istiod-values.yaml> --wait   # with --kube-context
kubectl --context <REPLICA_CONTEXT> label ns <every uk8s-* namespace> uk8s.io/mesh=enabled istio.io/rev=1-31 --overwrite
bash scripts/kro/install.sh        # 22:07Z, 22:09Z, 22:16Z, 22:27Z: RGD changes, exit 0
bash scripts/kro/lab.sh            # 22:16Z, 22:27Z, 22:28Z: LabPlatform changes and the lab CA, exit 0
REPLICA_CONTEXT=<REPLICA_CONTEXT> bash scripts/replica/up.sh      # 22:20Z, exit 0
PROVE_TIMEOUT=60s bash scripts/kro/prove.sh hello assay warden lookout sentinel   # 22:32:04Z to 22:35:56Z
REPLICA_CONTEXT=<REPLICA_CONTEXT> bash scripts/replica/smoke.sh   # 22:35:57Z to 22:36:57Z, exit 0
# 22:37Z  protected snapshot, pod restart counts and node CNI listing again: no difference
# 22:44Z  redirect routes renamed to the {backend}-{purpose}-route shape (NAM-009): gateway.yaml re-applied, the old
#         replica route deleted, lab.sh re-run (kro pruned the old platform route); then the final runs below
REPLICA_CONTEXT=<REPLICA_CONTEXT> bash scripts/replica/smoke.sh   # 22:45:02Z to 22:46:02Z, exit 0 (output below)
PROVE_TIMEOUT=60s bash scripts/kro/prove.sh hello assay warden lookout sentinel   # 22:46:02Z to 22:50:01Z, 123 PASS, 6 FAIL (below)
# 22:50Z  protected snapshot and pod restart counts again: no difference from 22:05Z; node CNI unchanged
```

The KRO settings file was rebuilt outside the repository from the live RGD (a server-side diff of the filled RGD against
the cluster was empty before any change). The lab issuer key stayed at its mode-600 path outside the repository; the
lab CA key exists only in the Secret `uk8s-pki/uk8s-lab-ca` and, during `tls.sh`, in a mode-700 temporary directory
removed on exit. No key, token or certificate body is printed by the scripts or recorded here.

## smoke.sh output (final run)

```text
### smoke.sh start 2026-11-27T22:45:02Z available_gib=15
PASS mesh-check: every uk8s-* pod has a mesh data plane: PASS
PASS TLS: caller to gateway, certificate verified for uk8s-replica-gateway.uk8s-gateway.svc.cluster.local (no token: the gateway answers 401): 401
PASS TLS: negotiated protocol and chain verification: Protocol version: TLSv1.3 Verification: OK
PASS TLS: wrong CA rejected by the caller: curl-60
PASS TLS: name mismatch rejected by the caller: curl-60
PASS TLS: plain HTTP to the HTTPS port refused: refused
PASS TLS: plain HTTP listener only redirects to HTTPS: 301 https://uk8s-replica-gateway.uk8s-gateway.svc.cluster.local:8443/uk8s-hello/
  valid token response: 200 {"kind":"task","status":{"state":"completed"},"artifacts":["hello from uk8s-hello"],"metadata":{"meshPeer":"spiffe://cluster.local/ns/uk8s-gateway/sa/uk8s-replica-gateway"}}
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
### smoke.sh exit=0 end 2026-11-27T22:46:02Z
```

## prove.sh output (final run)

123 checks pass. The 6 failures are the known Lookout and Sentinel ones (their skills come from a placeholder Git
source, evidence/kro-prove.md); nothing new failed.

```text
prove.sh: start 2026-11-27T22:46:02Z context=<KRO_CONTEXT> available_gib=15
PASS RGD uk8s-secure-agent Ready: True
PASS refused: request without a tool grant list (spec.tools: Required value * <nil>)
PASS refused: request for a wildcard tool (spec.tools[0].tools[0]: Invalid value)
PASS refused: grant with an empty tool list (spec.tools[0].tools: Invalid value)
PASS refused: request without an audience (spec.audience: Required value * <nil>)
PASS refused: request for a wildcard caller (spec.callers[0]: Invalid value)
PASS refused: request for privileged pods (spec.podSecurity: Unsupported value)
PASS refused: name without the uk8s- prefix (metadata.name: Invalid value)
PASS TLS: caller to gateway, certificate verified for <GATEWAY_HOST> (no token: the gateway answers 401): 401
PASS TLS: negotiated protocol and chain verification: Protocol version: TLSv1.3 Verification: OK
PASS TLS: wrong CA rejected by the caller: curl-60
PASS TLS: name mismatch rejected by the caller: curl-60
PASS TLS: plain HTTP to the HTTPS port refused: refused
PASS TLS: plain HTTP listener only redirects to HTTPS: 301 https://<GATEWAY_HOST>:8443/agents/uk8s-platform-hello/uk8s-platform-hello-agent/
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
PASS mesh-check: every uk8s-* pod has a mesh data plane: PASS
PASS gateway to uk8s-platform-tools/uk8s-kubernetes-readonly-mcp over mutual TLS (destination sidecar, gateway identity): yes
PASS gateway to uk8s-platform-tools/uk8s-gitlab-review-mcp over mutual TLS (destination sidecar, gateway identity): yes
PASS JWKS fetched by the agentgateway controller (outside the mesh, plain HTTP, recorded as such): yes
PASS uk8s-platform-hello worker has a sidecar (gVisor worker in the mesh): yes
  INFO uk8s-platform-hello worker outbound through its sidecar to destinations outside the mesh (PassthroughCluster): 7 connections, not Istio mTLS (Substrate's atunnel carries its own TLS to atenet-egress)
PASS NetworkPolicy: uk8s-probe-plain to the JWKS endpoint (only the agentgateway controller may connect): timeout
PASS NetworkPolicy: uk8s-probe-mesh to the JWKS endpoint (only the agentgateway controller may connect): timeout
PASS Istio STRICT: plaintext to the tool server uk8s-kubernetes-readonly-mcp: refused
PASS Istio authorization: meshed caller that is not the gateway, to the tool server uk8s-kubernetes-readonly-mcp: http-403
PASS Istio STRICT: plaintext to the tool server uk8s-gitlab-review-mcp: refused
PASS Istio authorization: meshed caller that is not the gateway, to the tool server uk8s-gitlab-review-mcp: http-403
PASS Istio STRICT: plaintext to the uk8s-platform-hello worker (sidecar port 8080): refused
PASS Istio authorization: meshed caller that is not the gateway, to the uk8s-platform-hello worker (sidecar port 8080): http-403
PASS uk8s-platform-hello worker atunnel port 443: plain HTTP answered 400 by Substrate's TLS listener, nothing served: http-400
PASS uk8s-platform-hello worker atunnel port 443: TLS without the router's client certificate refused: refused
PASS uk8s-platform-hello token on uk8s-assay-evaluator route: 403
PASS uk8s-assay-evaluator token on uk8s-warden-completion route: 403
PASS uk8s-warden-completion token on uk8s-lookout-review route: 403
PASS uk8s-lookout-review token on uk8s-sentinel-investigator route: 403
PASS uk8s-sentinel-investigator token on uk8s-platform-hello route: 403
prove.sh: 6 failed checks on context <KRO_CONTEXT> (2026-11-27T22:50:01Z)
exit=1
```

## The review gate flags an agent namespace outside the mesh

In a scratch clone, removing `uk8s.io/mesh: enabled` from `examples/gitops/agents/support-triage/namespace.yaml` and
running `python3 -B tools/review/review.py HEAD~1 HEAD`:

```text
BLOCKED: 1 blocking and 4 advisory findings
blocking: MSH-011: examples/gitops/agents/support-triage/namespace.yaml:6: Namespace uk8s-support-triage: missing uk8s.io/mesh: enabled (istiod would not discover the namespace)
```

## Not proven here

- mTLS on the gateway-to-kagent-controller hop and the JWKS fetch (both plain HTTP, above). Closing them needs the kagent
  controller in the mesh (a change to the `kagent` namespace) and an HTTPS JWKS with a CA agentgateway verifies.
- The agent's own outbound tool calls through the gateway (Substrate actor JWTs), as before.
- Certificate rotation: the serving certificates last 90 days and the CA 365 days; `tls.sh` reissues a serving
  certificate that will expire within 7 days, but nothing runs it on a schedule. No cert-manager.
- Pod Security `restricted` is still not enforced (istio-init needs NET_ADMIN and NET_RAW; the worker needs more).
- Ambient mode was not tried on this cluster because the sidecar worked.
- Nothing about the work cluster.
