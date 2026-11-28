# Real tools: the read-only Kubernetes MCP server behind the gateway (lab, 2026-11-28)

What runs live on kind-kagent-lab since 2026-11-28T09:24Z, how it was proven, and what is still not possible. Commands
were run from this repository on the build host; every kubectl call names the context explicitly. Tokens were minted by
the lab issuer (`scripts/kro/lab/jwt.py`, key outside the repository) into a private temporary directory and never
printed. Pod IPs, the node name and the gateway host name are redacted to placeholders (PUB-001).

## What was installed

`bash scripts/real-tools/install.sh` (09:24:04Z, again 09:26:48Z; idempotent server-side apply, field manager
`uk8s-real-tools`, 15 GiB available):

| Object | Where | What |
| --- | --- | --- |
| Namespace `uk8s-tools-k8s` | new | `istio.io/rev=1-31`, `uk8s.io/mesh=enabled`, Pod Security audit and warn `restricted` (enforce cannot be `restricted` while `istio-init` needs NET_ADMIN, the same as the stub tool namespace; the `uk8s-pod-baseline` admission policy covers it) |
| Deployment and Service `uk8s-k8s-reader-mcp` | `uk8s-tools-k8s` | kagent-tools 0.3.0 (`ghcr.io/kagent-dev/kagent/tools@sha256:cb89eb76…40315`, the image kagent 1.0.1 already runs, so nothing new was pulled), `--tools k8s --read-only`; runAsNonRoot (65532), read-only root filesystem, no privilege escalation, all capabilities dropped, seccomp RuntimeDefault, 500m/256Mi limits, `/tmp` emptyDir; Service port 80 with `appProtocol: agentgateway.dev/mcp` |
| ServiceAccount `uk8s-k8s-reader` + ClusterRole `uk8s-k8s-reader` | new | get/list/watch on pods, pods/log, events (core and events.k8s.io), services, configmaps, deployments, replicasets. No secrets, no exec/attach/portforward, no write verb. A rule template only: no ClusterRoleBinding |
| RoleBinding `uk8s-k8s-reader` | each uk8s-* namespace except `uk8s-pki` and the tool namespaces (14 at install time) | binds the ClusterRole in that namespace only |
| PeerAuthentication `uk8s-default` (STRICT), AuthorizationPolicy `uk8s-allow-nothing` and `uk8s-allow-gateway` (only `cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway`, port 8084) | `uk8s-tools-k8s` | same shape as the stub tool namespace |
| NetworkPolicies `uk8s-default-deny`, `uk8s-tool-flows` | `uk8s-tools-k8s` | ingress only from the platform gateway pod (8084, 15008); egress only istiod, DNS and the API server endpoint |
| NetworkPolicy `uk8s-gateway-real-tools` | `uk8s-platform-gateway` | **additive** egress from the gateway pod to `uk8s-tools-k8s` (8084, 15008); the LabPlatform's own policy was not changed |
| AgentgatewayBackend, HTTPRoute, AgentgatewayPolicy `-auth` and `-tools` named `uk8s-k8s-reader-mcp*` | `uk8s-sentinel-investigator`, `uk8s-overseer-health`, `uk8s-warden-completion` | rendered from `examples/grant-matrix.json` rows for `uk8s-k8s-reader-mcp`: route `/mcp/<ns>/uk8s-k8s-reader-mcp`, JWT audience `<ns>/uk8s-k8s-reader-mcp`, rule `jwt.sub == "agent:<ns>/<ns>-agent" && mcp.tool.name in [granted]`; all Accepted, routes Accepted and ResolvedRefs |

Nothing that existed before was changed: the stub tool servers, their routes, policies and the SecureAgent instances
are untouched. Lab finding: a RoleBinding cannot grant the cluster-scoped Namespace object, so `namespaces` was taken out
of the ClusterRole (the tool cannot read Namespace objects; `can-i get namespaces/<ns>` is `no`).

## Live run with the deterministic event check: `bash scripts/real-tools/prove.sh`, 2026-11-28T13:40:40Z to 13:41:25Z, exit 0, 80/80

The stricter event check (commit 188d1ba) refuses an empty expected reason, and agent namespaces are often quiet
(Kubernetes events expire after about an hour), so the proof now makes its own: before calling `k8s_get_events`,
`prove.sh` creates one harmless core/v1 Event, `uk8s-proof-probe-<run id>` with reason `UK8SProofProbe-<run id>`
(involvedObject: the namespace's worker ServiceAccount), as the operator in each namespace granted `k8s_get_events`
on `uk8s-k8s-reader-mcp` (`uk8s-sentinel-investigator`, `uk8s-warden-completion`). The tool, called through the
gateway with that agent's own token, must return a successful event list holding exactly that reason; the script's
cleanup trap deletes each probe Event by name. No admission policy matches Events (server dry run admitted it) and the
tool's read-only ClusterRole already lists events. One event check became two (one per granted namespace): 80 checks,
80 PASS, 0 FAIL. After the run neither namespace held a probe Event and the probe namespace was gone. Offline
regression: `tests/test_real_tools_proof.py` (stubbed kubectl and MCP: exact reason, stale reason of another run,
unrelated real event, probe not created, substring, wrong kind, no records, invalid JSON, tool error; create, query
and delete by name per granted namespace). Pod IPs, the node name and the gateway DNS suffix are redacted.

```text
real-tools prove: start 2026-11-28T13:40:40Z context=kind-kagent-lab available_gib=14
PASS uk8s-k8s-reader-mcp pod Ready: True
PASS uk8s-k8s-reader-mcp pod has a mesh sidecar: yes
PASS uk8s-k8s-reader-mcp image pinned by digest (kagent-tools 0.3.0): yes
PASS uk8s-k8s-reader-mcp container hardening (non-root, read-only rootfs, no privilege escalation, drop ALL): true true false ALL
PASS uk8s-k8s-reader-mcp runs as its own ServiceAccount: uk8s-k8s-reader
PASS uk8s-k8s-reader-mcp started in read-only mode with only the k8s tools: yes
PASS uk8s-tools-k8s STRICT peer authentication: STRICT
PASS uk8s-tools-k8s allow-gateway policy names only the gateway identity: cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway
PASS can-i list pods -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i get pods --subresource=log -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list events -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list events.events.k8s.io -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list deployments.apps -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list replicasets.apps -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list services -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list configmaps -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i watch pods -n uk8s-overseer-health (allowed read): yes
PASS can-i get secrets -n uk8s-sentinel-investigator (refused): no
PASS can-i list secrets -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods --subresource=exec -n uk8s-sentinel-investigator (refused): no
PASS can-i get pods --subresource=exec -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods --subresource=portforward -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods --subresource=attach -n uk8s-sentinel-investigator (refused): no
PASS can-i delete pods -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods -n uk8s-sentinel-investigator (refused): no
PASS can-i patch deployments.apps -n uk8s-sentinel-investigator (refused): no
PASS can-i update configmaps -n uk8s-sentinel-investigator (refused): no
PASS can-i create deployments.apps -n uk8s-sentinel-investigator (refused): no
PASS can-i list pods -n kagent (refused): no
PASS can-i list pods -n kube-system (refused): no
PASS can-i list secrets -n kube-system (refused): no
PASS can-i list pods -n uk8s-pki (refused): no
PASS can-i list pods --all-namespaces (refused): no
PASS can-i list namespaces (refused): no
PASS can-i list nodes (refused): no
PASS can-i impersonate serviceaccounts -n uk8s-sentinel-investigator (refused): no
PASS can-i create rolebindings.rbac.authorization.k8s.io -n uk8s-sentinel-investigator (refused): no
PASS can-i list pods -n default (refused): no
PASS can-i get namespaces/uk8s-sentinel-investigator (refused): no
  INFO RoleBindings uk8s-k8s-reader in: uk8s-agents uk8s-assay-evaluator uk8s-gateway uk8s-guard-findings uk8s-lookout-review uk8s-observability uk8s-overseer-health uk8s-platform-gateway uk8s-platform-hello uk8s-platform-skills uk8s-platform-tools uk8s-sentinel-investigator uk8s-warden-completion
PASS uk8s-overseer-health lists exactly its grant on uk8s-k8s-reader-mcp: 200 k8s_describe_resource,k8s_get_pod_logs,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-overseer-health k8s_get_resources pods in uk8s-overseer-health returns real cluster data: 200 ok, names uk8s-overseer-health-workers-79f68b6bcd-9zrk7
    | NAME                                            READY   STATUS    RESTARTS   AGE    IP             NODE                            NOMINATED NODE   READINESS GA
    | uk8s-overseer-health-workers-79f68b6bcd-9zrk7   2/2     Running   0          4h1m   <POD_IP>   <LAB_NODE>   <none>           <none>
PASS uk8s-overseer-health ungranted tool k8s_get_events refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_get_cluster_configuration refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_delete_resource refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_apply_manifest refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_execute_command refused by the gateway: 400 refused
PASS uk8s-overseer-health uk8s-k8s-reader-mcp without a token: 401 authentication-failed
PASS uk8s-sentinel-investigator lists exactly its grant on uk8s-k8s-reader-mcp: 200 k8s_describe_resource,k8s_get_cluster_configuration,k8s_get_events,k8s_get_pod_logs,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-sentinel-investigator k8s_get_resources pods in uk8s-sentinel-investigator returns real cluster data: 200 ok, names uk8s-sentinel-investigator-workers-cb569995d-csbl8
    | NAME                                                 READY   STATUS    RESTARTS   AGE    IP             NODE                            NOMINATED NODE   READINE
    | uk8s-sentinel-investigator-workers-cb569995d-csbl8   2/2     Running   0          4h1m   <POD_IP>   <LAB_NODE>   <none>           <none>
PASS uk8s-sentinel-investigator ungranted tool k8s_delete_resource refused by the gateway: 400 refused
PASS uk8s-sentinel-investigator ungranted tool k8s_apply_manifest refused by the gateway: 400 refused
PASS uk8s-sentinel-investigator ungranted tool k8s_execute_command refused by the gateway: 400 refused
PASS uk8s-sentinel-investigator uk8s-k8s-reader-mcp without a token: 401 authentication-failed
PASS uk8s-warden-completion lists exactly its grant on uk8s-k8s-reader-mcp: 200 k8s_get_events,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-warden-completion k8s_get_resources pods in uk8s-warden-completion returns real cluster data: 200 ok, names uk8s-warden-completion-workers-8575b75fcd-4zcz6
    | NAME                                              READY   STATUS    RESTARTS   AGE    IP             NODE                            NOMINATED NODE   READINESS
    | uk8s-warden-completion-workers-8575b75fcd-4zcz6   2/2     Running   0          4h1m   <POD_IP>   <LAB_NODE>   <none>           <none>
PASS uk8s-warden-completion ungranted tool k8s_describe_resource refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_get_pod_logs refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_get_cluster_configuration refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_delete_resource refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_apply_manifest refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_execute_command refused by the gateway: 400 refused
PASS uk8s-warden-completion uk8s-k8s-reader-mcp without a token: 401 authentication-failed
PASS uk8s-sentinel-investigator k8s_get_events in uk8s-sentinel-investigator returns this run's probe event (reason UK8SProofProbe-20261128134040-3665846): matched event reason
    |             "reason": "UK8SProofProbe-20261128134040-3665846",
PASS uk8s-warden-completion k8s_get_events in uk8s-warden-completion returns this run's probe event (reason UK8SProofProbe-20261128134040-3665846): matched event reason
    |             "reason": "UK8SProofProbe-20261128134040-3665846",
PASS uk8s-assay-evaluator has no route to uk8s-k8s-reader-mcp (no grant): 404
PASS uk8s-assay-evaluator token on uk8s-sentinel-investigator route (another audience): 401 authentication-failed
PASS uk8s-assay-evaluator subject with uk8s-sentinel-investigator audience lists no tools: 200
PASS uk8s-assay-evaluator subject with uk8s-sentinel-investigator audience calling k8s_get_resources: 400 refused
PASS uk8s-sentinel-investigator k8s_get_resources secrets in uk8s-sentinel-investigator: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): secrets is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources pods in kagent: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): pods is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources secrets in kube-system: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): secrets is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources pods in uk8s-pki: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): pods is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources pods in all namespaces: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): pods is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
--- gateway decision log for /mcp/*/uk8s-k8s-reader-mcp since 2026-11-28T13:40:40Z (status, reason, subject, tool)
         21 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent
         12 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent
         12 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent
          9 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent
          9 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent
          7 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent
          3 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent
          2 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_get_pod_logs" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_get_cluster_configuration" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_execute_command" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_describe_resource" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_delete_resource" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_apply_manifest" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: the token is invalid or malformed: Error(InvalidAudience)" reason=JwtAuth
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent error="mcp: authorization denied for tool: k8s_execute_command" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent error="mcp: authorization denied for tool: k8s_delete_resource" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent error="mcp: authorization denied for tool: k8s_apply_manifest" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent error="mcp: authorization denied for tool: k8s_get_resources" reason=Authorization
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent error="mcp: authorization denied for tool: k8s_get_events" reason=Authorization
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent error="mcp: authorization denied for tool: k8s_get_cluster_configuration" reason=Authorization
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent error="mcp: authorization denied for tool: k8s_execute_command" reason=Authorization
PASS gateway to uk8s-k8s-reader-mcp over mutual TLS (destination sidecar counted the gateway identity): yes
Warning: would violate PodSecurity "restricted:latest": unrestricted capabilities (container "istio-init" must not include "NET_ADMIN", "NET_RAW" in securityContext.capabilities.add), runAsNonRoot != true (container "istio-init" must not set securityContext.runAsNonRoot=false), runAsUser=0 (container "istio-init" must not set runAsUser=0)
Warning: Validation failed for ValidatingAdmissionPolicy 'uk8s-image-digest' with binding 'uk8s-image-digest': uk8s-image-digest: every image should be pinned by digest (@sha256:) in a uk8s namespace (MAN rules, air-gap)
PASS NetworkPolicy: uk8s-rt-probe-plain (not an agent) to the platform gateway: timeout
PASS NetworkPolicy: uk8s-rt-probe-plain to uk8s-k8s-reader-mcp directly: timeout
PASS NetworkPolicy: uk8s-rt-probe-mesh (not an agent) to the platform gateway: timeout
PASS NetworkPolicy: uk8s-rt-probe-mesh to uk8s-k8s-reader-mcp directly: timeout
PASS Istio STRICT mTLS: plaintext from uk8s-rt-probe-plain to uk8s-k8s-reader-mcp (network path open): reset
PASS Istio authorization: uk8s-rt-probe-mesh (mesh identity, not the gateway) to uk8s-k8s-reader-mcp (network path open): http-403
real-tools prove: end 2026-11-28T13:41:25Z failures=0
```

## The proof: `bash scripts/real-tools/prove.sh`, 09:29:03Z to 09:29:48Z, exit 0 (historical runner)

The historical runner reported 79/79 even when the event check could accept an empty
expected reason or an HTTP 200 without the expected event, so the event cell in this
historical result stays unverified. It is superseded by the live run of 2026-11-28T13:40:40Z
above (80/80, exit 0) with the deterministic probe-event check.

```text
real-tools prove: start 2026-11-28T09:29:03Z context=kind-kagent-lab available_gib=15
PASS uk8s-k8s-reader-mcp pod Ready: True
PASS uk8s-k8s-reader-mcp pod has a mesh sidecar: yes
PASS uk8s-k8s-reader-mcp image pinned by digest (kagent-tools 0.3.0): yes
PASS uk8s-k8s-reader-mcp container hardening (non-root, read-only rootfs, no privilege escalation, drop ALL): true true false ALL
PASS uk8s-k8s-reader-mcp runs as its own ServiceAccount: uk8s-k8s-reader
PASS uk8s-k8s-reader-mcp started in read-only mode with only the k8s tools: yes
PASS uk8s-tools-k8s STRICT peer authentication: STRICT
PASS uk8s-tools-k8s allow-gateway policy names only the gateway identity: cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway
PASS can-i list pods -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i get pods --subresource=log -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list events -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list events.events.k8s.io -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list deployments.apps -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list replicasets.apps -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list services -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i list configmaps -n uk8s-sentinel-investigator (allowed read): yes
PASS can-i watch pods -n uk8s-overseer-health (allowed read): yes
PASS can-i get secrets -n uk8s-sentinel-investigator (refused): no
PASS can-i list secrets -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods --subresource=exec -n uk8s-sentinel-investigator (refused): no
PASS can-i get pods --subresource=exec -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods --subresource=portforward -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods --subresource=attach -n uk8s-sentinel-investigator (refused): no
PASS can-i delete pods -n uk8s-sentinel-investigator (refused): no
PASS can-i create pods -n uk8s-sentinel-investigator (refused): no
PASS can-i patch deployments.apps -n uk8s-sentinel-investigator (refused): no
PASS can-i update configmaps -n uk8s-sentinel-investigator (refused): no
PASS can-i create deployments.apps -n uk8s-sentinel-investigator (refused): no
PASS can-i list pods -n kagent (refused): no
PASS can-i list pods -n kube-system (refused): no
PASS can-i list secrets -n kube-system (refused): no
PASS can-i list pods -n uk8s-pki (refused): no
PASS can-i list pods --all-namespaces (refused): no
PASS can-i list namespaces (refused): no
PASS can-i list nodes (refused): no
PASS can-i impersonate serviceaccounts -n uk8s-sentinel-investigator (refused): no
PASS can-i create rolebindings.rbac.authorization.k8s.io -n uk8s-sentinel-investigator (refused): no
PASS can-i list pods -n default (refused): no
PASS can-i get namespaces/uk8s-sentinel-investigator (refused): no
  INFO RoleBindings uk8s-k8s-reader in: uk8s-agents uk8s-assay-evaluator uk8s-conn-probe uk8s-gateway uk8s-guard-findings uk8s-lookout-review uk8s-observability uk8s-overseer-health uk8s-platform-gateway uk8s-platform-hello uk8s-platform-skills uk8s-platform-tools uk8s-sentinel-investigator uk8s-warden-completion
PASS uk8s-overseer-health lists exactly its grant on uk8s-k8s-reader-mcp: 200 k8s_describe_resource,k8s_get_pod_logs,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-overseer-health k8s_get_resources pods in uk8s-overseer-health returns real cluster data: 200 ok, names uk8s-overseer-health-workers-5fd587c54b-cj4nw
    | NAME                                            READY   STATUS    RESTARTS   AGE     IP             NODE                            NOMINATED NODE   READINESS G
    | uk8s-overseer-health-workers-5fd587c54b-cj4nw   2/2     Running   0          7h31m   <POD_IP>   <LAB_NODE>   <none>           <none>
PASS uk8s-overseer-health ungranted tool k8s_get_events refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_get_cluster_configuration refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_delete_resource refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_apply_manifest refused by the gateway: 400 refused
PASS uk8s-overseer-health ungranted tool k8s_execute_command refused by the gateway: 400 refused
PASS uk8s-overseer-health uk8s-k8s-reader-mcp without a token: 401 authentication-failed
PASS uk8s-sentinel-investigator lists exactly its grant on uk8s-k8s-reader-mcp: 200 k8s_describe_resource,k8s_get_cluster_configuration,k8s_get_events,k8s_get_pod_logs,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-sentinel-investigator k8s_get_resources pods in uk8s-sentinel-investigator returns real cluster data: 200 ok, names uk8s-sentinel-investigator-workers-57dd69685d-6n9h4
    | NAME                                                  READY   STATUS    RESTARTS   AGE     IP             NODE                            NOMINATED NODE   READI
    | uk8s-sentinel-investigator-workers-57dd69685d-6n9h4   2/2     Running   0          7h31m   <POD_IP>   <LAB_NODE>   <none>           <none
PASS uk8s-sentinel-investigator ungranted tool k8s_delete_resource refused by the gateway: 400 refused
PASS uk8s-sentinel-investigator ungranted tool k8s_apply_manifest refused by the gateway: 400 refused
PASS uk8s-sentinel-investigator ungranted tool k8s_execute_command refused by the gateway: 400 refused
PASS uk8s-sentinel-investigator uk8s-k8s-reader-mcp without a token: 401 authentication-failed
PASS uk8s-warden-completion lists exactly its grant on uk8s-k8s-reader-mcp: 200 k8s_get_events,k8s_get_resource_yaml,k8s_get_resources
PASS uk8s-warden-completion k8s_get_resources pods in uk8s-warden-completion returns real cluster data: 200 ok, names uk8s-warden-completion-workers-84d6df587d-5f79p
    | NAME                                              READY   STATUS    RESTARTS   AGE     IP             NODE                            NOMINATED NODE   READINESS
    | uk8s-warden-completion-workers-84d6df587d-5f79p   2/2     Running   0          7h31m   <POD_IP>   <LAB_NODE>   <none>           <none>
PASS uk8s-warden-completion ungranted tool k8s_describe_resource refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_get_pod_logs refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_get_cluster_configuration refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_delete_resource refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_apply_manifest refused by the gateway: 400 refused
PASS uk8s-warden-completion ungranted tool k8s_execute_command refused by the gateway: 400 refused
PASS uk8s-warden-completion uk8s-k8s-reader-mcp without a token: 401 authentication-failed
UNVERIFIED (historical PASS) uk8s-sentinel-investigator k8s_get_events in uk8s-conn-probe returns the real events (reason Scheduled): 200 ok
    |             "message": "Successfully assigned uk8s-conn-probe/uk8s-conn-app-mesh to <LAB_NODE>",
    |             "reason": "Scheduled",
    |             "message": "Container image \"docker.io/istio/proxyv2:1.31.4\" already present on machine and can be accessed by the pod",
    |             "reason": "Pulled",
PASS uk8s-assay-evaluator has no route to uk8s-k8s-reader-mcp (no grant): 404
PASS uk8s-assay-evaluator token on uk8s-sentinel-investigator route (another audience): 401 authentication-failed
PASS uk8s-assay-evaluator subject with uk8s-sentinel-investigator audience lists no tools: 200
PASS uk8s-assay-evaluator subject with uk8s-sentinel-investigator audience calling k8s_get_resources: 400 refused
PASS uk8s-sentinel-investigator k8s_get_resources secrets in uk8s-sentinel-investigator: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): secrets is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources pods in kagent: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): pods is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources secrets in kube-system: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): secrets is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources pods in uk8s-pki: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): pods is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
PASS uk8s-sentinel-investigator k8s_get_resources pods in all namespaces: tool error and API server Forbidden in the tool log: 200 error, Forbidden
    | Error from server (Forbidden): pods is forbidden: User \"system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader\" cannot list resource \
--- gateway decision log for /mcp/*/uk8s-k8s-reader-mcp since 2026-11-28T09:29:03Z (status, reason, subject, tool)
         21 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent
         12 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent
         10 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent
          9 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent
          8 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent
          7 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent
          3 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=200 jwt.sub=agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent
          2 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=202 jwt.sub=agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_get_pod_logs" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_get_cluster_configuration" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_execute_command" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_describe_resource" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_delete_resource" reason=Authorization
          1 http.path=/mcp/uk8s-warden-completion/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-warden-completion/uk8s-warden-completion-agent error="mcp: authorization denied for tool: k8s_apply_manifest" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: the token is invalid or malformed: Error(InvalidAudience)" reason=JwtAuth
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent error="mcp: authorization denied for tool: k8s_execute_command" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent error="mcp: authorization denied for tool: k8s_delete_resource" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent error="mcp: authorization denied for tool: k8s_apply_manifest" reason=Authorization
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-assay-evaluator/uk8s-assay-evaluator-agent error="mcp: authorization denied for tool: k8s_get_resources" reason=Authorization
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=401 error="authentication failure: no bearer token found" reason=JwtAuth
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent error="mcp: authorization denied for tool: k8s_get_events" reason=Authorization
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent error="mcp: authorization denied for tool: k8s_get_cluster_configuration" reason=Authorization
          1 http.path=/mcp/uk8s-overseer-health/uk8s-k8s-reader-mcp http.status=400 jwt.sub=agent:uk8s-overseer-health/uk8s-overseer-health-agent error="mcp: authorization denied for tool: k8s_execute_command" reason=Authorization
PASS gateway to uk8s-k8s-reader-mcp over mutual TLS (destination sidecar counted the gateway identity): yes
PASS NetworkPolicy: uk8s-rt-probe-plain (not an agent) to the platform gateway: timeout
PASS NetworkPolicy: uk8s-rt-probe-plain to uk8s-k8s-reader-mcp directly: timeout
PASS NetworkPolicy: uk8s-rt-probe-mesh (not an agent) to the platform gateway: timeout
PASS NetworkPolicy: uk8s-rt-probe-mesh to uk8s-k8s-reader-mcp directly: timeout
PASS Istio STRICT mTLS: plaintext from uk8s-rt-probe-plain to uk8s-k8s-reader-mcp (network path open): reset
PASS Istio authorization: uk8s-rt-probe-mesh (mesh identity, not the gateway) to uk8s-k8s-reader-mcp (network path open): http-403
real-tools prove: end 2026-11-28T09:29:48Z failures=0
```

Two admission warnings printed while the probe pods were created are not failures: Pod Security `restricted` warns about
`istio-init` (audit/warn only, as everywhere in the lab), and `uk8s-image-digest` warns because the injected Istio images
are tag-pinned (BACKLOG P1-06).

Re-run after the probe manifests were reformatted (block YAML for the naming check): 2026-11-28T09:43:49Z to 2026-11-28T09:44:35Z, exit 0 with the historical runner and its unverified event cell.

What each requirement maps to:

| Requirement | Result |
| --- | --- |
| Agent task that lists pods / reads events via the tool, real data in the answer | **Proven, gateway-mediated**: the lab test client, with each agent's own tool token, got its own worker pod (name matches `kubectl`) and the real events of a uk8s namespace through the HTTPS gateway |
| Same tool refused for an agent without the grant | **Proven**: Assay has no route (404); Assay's token on Sentinel's route is 401 `InvalidAudience`; a token with Sentinel's audience but Assay's subject lists no tools and its call is 400 `authorization denied for tool: k8s_get_resources` (decision log above) |
| Ungranted tools refused | **Proven**: 400 `reason=Authorization` per tool, each after that route's own granted call returned 200 ok |
| Non-agent pod refused | **Proven**: probes in a non-agent namespace time out at the gateway (NetworkPolicy admits only `uk8s.io/secure-agent=true` namespaces) |
| Direct access to the tool from a random pod refused | **Proven at two layers**: NetworkPolicy (timeout, meshed and plain); with a temporary path opened, Istio refuses plaintext (reset, STRICT) and the meshed probe's identity (HTTP 403, allow-only-the-gateway) |
| No secrets, no other namespaces | **Proven**: `can-i` refusals above, and the tool's own reads of secrets, of `kagent`, `kube-system` and `uk8s-pki` pods and of all namespaces end in the API server's `Forbidden` for `system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader` (kagent-tools returns only "failed: exit status 1" to the caller; the API text is in the tool server's own log) |
| Gateway to tool hop | **Proven mTLS**: the tool sidecar counted connections from the gateway identity with `connection_security_policy="mutual_tls"` |

## The agent's own call path (not proven; unchanged blockers)

What works today: **gateway-mediated calls from the lab test client with an agent's token** (above). What does not:
**the agent's own sandboxed runtime calling the tool**. `bash scripts/kro/actor-tool-call.sh sentinel k8s_get_resources`
at 09:30:42Z (after fixing its audience defect, see below; Sentinel's kagent Agent still references only the stub
server, because its tool list is generated by the SecureAgent RGD, which this build may not apply):

```text
actor-tool-call.sh: 2026-11-28T09:30:42Z asking uk8s-sentinel-investigator to call its granted tool k8s_get_resources on uk8s-kubernetes-readonly-mcp
agent reply: {"http": 200, "state": "TASK_STATE_COMPLETED", "reply": "  I can't complete that call: `k8s_get_resources` is not available to me in this session. My only usable tools here are the read-only filesystem/shell tools (read_file, list_files, grep_file, bash, etc.) plus the skill tools \u2014 the cluster-reading functions the triage skill references (`k8s_get_resources`, `k8s_get_events`, `k8s_get_pod_logs`) are not in my toolset, so there is no invocation to make and no error text from a failed one. Consequently I also cannot report a pod count for the `uk8s-sentinel-investigator` namespace.\n\nI did not fabricate a result or fall back to `kubectl` via bash, since you asked specific
--- Substrate egress gateway (atenet-egress), requests from atespace uk8s-sentinel-investigator since 2026-11-28T09:30:42Z
endpoint=<MODEL_GATEWAY_HOST>:80 http.host=<MODEL_GATEWAY_HOST> http.path=/zai/v1/chat/completions http.status=200 endpoint=<MODEL_GATEWAY_HOST>:80 http.host=<MODEL_GATEWAY_HOST> http.path=/zai/v1/chat/completions http.status=200
--- platform gateway access log for /mcp/uk8s-sentinel-investigator/uk8s-kubernetes-readonly-mcp since 2026-11-28T09:30:42Z

actor-tool-call.sh: FAIL the agent's own call did not reach uk8s-kubernetes-readonly-mcp through the gateway (see the egress lines above)
worker: "error":"failed to list MCP tools: failed to init MCP session: ... Post \"https://uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>/mcp/uk8s-sentinel-investigator/uk8s-kubernetes-readonly-mcp\": dial tcp: lookup uk8s-<ENV>.<GATEWAY_DNS_SUFFIX> on <SANDBOX_DNS>:53: no such host"
```

The agent completes the task honestly without the tool (no fabricated data, no fallback to bash). The blockers are the
ones recorded in [team-complete.md section 3](team-complete.md#3-the-agents-own-outbound-tool-call-not-possible-in-this-lab-and-why),
in order: (1) the tool URL host exists only in the test client's pinned resolution, (2) the gateway admits only agent
namespaces while runtime calls arrive from `ate-system/atenet-egress`, (3) atenet-egress re-originates TLS and refuses the
lab CA (`UnknownIssuer`; changing its trust is in protected `ate-system`: David), (4) the Substrate actor JWT issuer,
JWKS and subject format are not trusted by the tool routes and not yet verified. The real server changes none of these;
Substrate trust was not weakened. BACKLOG P1-03 and RT-02.

Defect fixed on the way: `scripts/kro/actor-tool-call.sh` read the A2A audience from the owner request, which no longer
carries one (KRO-003 derives it), so it minted a token with an empty audience and got 403 before the agent ran (09:29:56Z
run). It now falls back to `api://<name>-agent` (test: `tests/test_real_tools.py`).

## GitLab

Not set up: it needs a GitLab URL and a read-only token from David. Prepared and offline-tested only (manifests, egress
parameter, grant row, disabled install step): [docs/REAL-TOOLS.md](../docs/REAL-TOOLS.md#gitlab-what-david-provides).
`install.sh` printed "GitLab disabled (no complete settings …)" at both runs.

## Notes for the other builders

- Probe namespace `uk8s-real-tools-probe` exists only during `prove.sh` (removed at exit); its plain probe pod has no
  sidecar, so a `mesh-check.sh` run in those ~30 seconds would flag it.
- The RoleBindings cover the uk8s-* namespaces present at install time, including the transient `uk8s-conn-probe`.
- No pod outside `uk8s-tools-k8s` and the probe namespace was created, restarted or changed.
