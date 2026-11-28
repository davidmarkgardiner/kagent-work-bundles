# GitLab tool: live proof on the lab cluster (2026-11-28)

The real read-only GitLab MCP server `uk8s-gitlab-reader-mcp` in `uk8s-tools-gitlab`, against gitlab.com, behind the
platform gateway with Lookout's grant. Direct single-builder run on kind-kagent-lab. How it is built and wired:
[docs/REAL-TOOLS.md](../docs/REAL-TOOLS.md#gitlab); why this server: [PROVENANCE](../docs/PROVENANCE.md#gitlab-tool-server-2026-11-28).

**Redaction.** The project and merge request are one of the token owner's gitlab.com projects with merge requests,
recorded here only as `<GITLAB_PROVE_PROJECT>` and `<GITLAB_PROVE_MR>` (they come from the private settings file).
Tool answers are recorded as counts only (fields, entries, bytes); no repository content, title, description or diff
text is in this file or the run's output. No token, bearer or JWT appears anywhere: the GitLab token went from a
mode-600 file over stdin into the Secret, the bearer was generated into Secrets over stdin, agent tokens were minted
into a private temporary directory.

## Result

`bash scripts/real-tools/prove.sh` 2026-11-28T15:44:34Z to 15:47:19Z: **exit 0, 146 PASS, 0 FAIL** (80 Kubernetes-server
checks as before, 65 GitLab checks from `scripts/real-tools/prove-gitlab.sh`, and the aggregate line). Two earlier runs
(15:30:59Z, 15:35:45Z) also ended exit 0 with the same counts; the run below is the one after the last script edit.

| What was asked | Result |
| --- | --- |
| Lookout lists its tools on the GitLab server through the gateway | exactly its four granted read tools |
| Lookout reads one merge request (read-only) | 200, the merge request with the requested iid (35 fields), its diffs (1 file) and the repository tree (1 entry) |
| An ungranted read tool (4 tried) or a write tool (8 tried, including `create_merge_request_note`, `merge_merge_request`, `push_files`) | 400 refused by the gateway's MCP authorization (decision log `reason=Authorization`) |
| No token, another audience, another agent's own token | 401 at the gateway (`reason=JwtAuth`) |
| Another agent's subject with Lookout's audience | lists no tools; its call refused 400 |
| Agents without the grant (Sentinel, Assay) | no route (404) |
| A pod that is not an agent (meshed and plain) to the gateway or the tool | NetworkPolicy timeout; with the path opened: plaintext reset (STRICT mTLS), other mesh identity 403 |
| Direct access to the tool without the gateway's bearer, or with a wrong one | 401 from the server itself |
| Egress to anything but gitlab.com | refused by the NetworkPolicy (timeouts), and with the NetworkPolicy opened, by the sidecar (`REGISTRY_ONLY`, BlackHoleCluster) |
| The server's own tool list | 30 tools, all `readOnlyHint: true`, no write tool, each labelled `read` in `catalog/tool-access.json` |

## What was set up (cluster changes)

- Image: `docker.io/uk8s-local/gitlab-mcp@sha256:17b17ced…cf8cf`, built by `scripts/real-tools/gitlab-image/build.sh` from the
  committed lockfile (`@zereight/mcp-gitlab` 3.0.0, sha512 checked) and loaded into the kind node; never pushed.
- `uk8s-tools-gitlab` (new, labelled `app.kubernetes.io/part-of=uk8s-real-tools`): ServiceAccount, Deployment, Service,
  STRICT PeerAuthentication, allow-nothing and allow-gateway AuthorizationPolicies, default-deny and tool-flow
  NetworkPolicies (egress: DNS, istiod, and the gitlab.com address on 443, from the private settings), `ServiceEntry` for gitlab.com,
  `Sidecar` with `REGISTRY_ONLY`, Secrets `uk8s-gitlab-reader-token` and `uk8s-gitlab-reader-mcp-bearer`.
- `uk8s-lookout-review`: the SecureAgent re-applied with the gitlab grant (`spec.tools`, `namespace: uk8s-tools-gitlab`);
  kro generated `AgentgatewayBackend`, `HTTPRoute`, the `-auth` and `-tools` policies and a `RemoteMCPServer` named
  `uk8s-gitlab-reader-mcp*`; `install.sh` added Secret and AgentgatewayPolicy `uk8s-gitlab-reader-mcp-backend-auth`
  (all policies Accepted and Attached). The Lookout worker pod was not restarted.
- `uk8s-platform-gateway`: one additive NetworkPolicy `uk8s-gateway-real-tools-gitlab` (gateway egress to the new
  namespace). The existing `uk8s-gateway-real-tools` is unchanged.
- Nothing in a protected namespace was touched. The GitLab Deployment was rolled once during the build (Host allow-list
  fix below); no other pod was restarted.

Lab findings fixed during the build: version 3 of the server refuses `GITLAB_READ_ONLY_MODE` (the prepared manifests
used it) and refuses streamable HTTP with server-side credentials unless a bearer is set; its DNS-rebinding guard
answered 403 to the gateway because agentgateway forwards the client's Host, so the gateway's public name is allowed;
re-applying `uk8s-gateway-real-tools` with only GitLab would have dropped the Kubernetes server's egress entry, so the
GitLab entry has its own policy name.

## Run output (prove-gitlab.sh section, verbatim apart from the placeholders it prints itself; the run printed the
resolved github.com address, shown here as the current script prints it)

### 1. The server pod

```text
PASS uk8s-gitlab-reader-mcp pod Ready: True
PASS uk8s-gitlab-reader-mcp pod has a mesh sidecar: yes
PASS uk8s-gitlab-reader-mcp image is the configured digest-pinned build: docker.io/uk8s-local/gitlab-mcp@sha256:17b17cedb95bcacc303b1f1b6438c20461dc1f2626c436b7274e52c46fbcf8cf
PASS uk8s-gitlab-reader-mcp image pinned by digest: yes
PASS uk8s-gitlab-reader-mcp container hardening (non-root, read-only rootfs, no privilege escalation, drop ALL, seccomp): true true false ALL RuntimeDefault
PASS uk8s-gitlab-reader-mcp ServiceAccount, and Kubernetes credentials automounted: uk8s-gitlab-reader-mcp false
PASS uk8s-gitlab-reader-mcp limits: 500m 384Mi
PASS uk8s-gitlab-reader-mcp permission mode: value readonly
PASS uk8s-gitlab-reader-mcp toolsets (core only) and no runtime toolset discovery: value core value ^(discover_tools|help)$
PASS uk8s-gitlab-reader-mcp GitLab credential only by secretKeyRef: secretKeyRef uk8s-gitlab-reader-token/token
PASS uk8s-gitlab-reader-mcp gateway bearer only by secretKeyRef: secretKeyRef uk8s-gitlab-reader-mcp-bearer/bearer
PASS uk8s-gitlab-reader-mcp GitLab API URL: value https://gitlab.com/api/v4
PASS uk8s-gitlab-reader-mcp started (configuration validation passed, streamable HTTP): yes
PASS uk8s-tools-gitlab STRICT peer authentication: STRICT
PASS uk8s-tools-gitlab allow-gateway policy names only the gateway identity: cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway
PASS uk8s-tools-gitlab sidecar outbound policy: REGISTRY_ONLY
PASS uk8s-tools-gitlab ServiceEntry names only the GitLab host: gitlab.com
```

### 2. Inside the pod (loopback): bearer guard and the server's own tool list

```text
PASS uk8s-gitlab-reader-mcp refuses a request without the gateway bearer: 401
PASS uk8s-gitlab-reader-mcp refuses a wrong bearer: 401
PASS uk8s-gitlab-reader-mcp tools/list with the bearer: 200
  INFO uk8s-gitlab-reader-mcp lists 30 tools: get_branch,get_commit,get_commit_diff,get_file_blame,get_file_contents,get_issue,get_merge_request,get_merge_request_approval_state,get_merge_request_diffs,get_merge_request_discussion,get_merge_request_file_diff,get_merge_request_note,get_merge_request_notes,get_project,get_repository_tree,health_check,list_branches,list_commits,list_issue_discussions,list_issues,list_labels,list_merge_request_changed_files,list_merge_request_diffs,list_merge_requests,list_project_members,list_projects,mr_discussions,my_issues,search_repositories,whoami
PASS uk8s-gitlab-reader-mcp every listed tool annotated readOnlyHint true: true
PASS uk8s-gitlab-reader-mcp lists no write tool: 
PASS every listed tool labelled read in catalog/tool-access.json: 
```

### 3. Through the gateway with Lookout's token

```text
PASS uk8s-lookout-review lists exactly its grant on uk8s-gitlab-reader-mcp: 200 get_file_contents,get_merge_request,get_merge_request_diffs,get_repository_tree
PASS uk8s-lookout-review get_merge_request on <GITLAB_PROVE_PROJECT> !<GITLAB_PROVE_MR>: 200 ok iid=<GITLAB_PROVE_MR> (redacted 28 Nov 2026; the script now prints only iid-match)
    | merge request: shape=dict entries=35 bytes=1913
PASS uk8s-lookout-review get_merge_request_diffs on the same merge request: 200 ok
    | diffs: shape=list entries=1 bytes=891
PASS uk8s-lookout-review get_repository_tree on <GITLAB_PROVE_PROJECT>: 200 ok
    | tree: shape=list entries=1 bytes=119
PASS uk8s-lookout-review ungranted read tool list_projects refused by the gateway: 400 refused
PASS uk8s-lookout-review ungranted read tool list_merge_requests refused by the gateway: 400 refused
PASS uk8s-lookout-review ungranted read tool get_project refused by the gateway: 400 refused
PASS uk8s-lookout-review ungranted read tool whoami refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool create_merge_request_note refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool create_merge_request refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool update_merge_request refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool merge_merge_request refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool approve_merge_request refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool push_files refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool create_or_update_file refused by the gateway: 400 refused
PASS uk8s-lookout-review write tool delete_merge_request_note refused by the gateway: 400 refused
PASS uk8s-lookout-review uk8s-gitlab-reader-mcp without a token: 401 authentication-failed
PASS uk8s-lookout-review token for another audience (its stub server) on uk8s-gitlab-reader-mcp: 401 authentication-failed
PASS uk8s-sentinel-investigator subject with uk8s-lookout-review audience lists no tools: 200 
PASS uk8s-sentinel-investigator subject with uk8s-lookout-review audience calling get_merge_request: 400 refused
PASS uk8s-sentinel-investigator own token (its Kubernetes tool audience) on uk8s-lookout-review's uk8s-gitlab-reader-mcp route: 401 authentication-failed
PASS uk8s-sentinel-investigator has no route to uk8s-gitlab-reader-mcp (no grant): 404
PASS uk8s-assay-evaluator has no route to uk8s-gitlab-reader-mcp (no grant): 404
--- gateway decision log for /mcp/*/uk8s-gitlab-reader-mcp since 2026-11-28T15:45:19Z (status, reason, subject, method, tool)
         16 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=202 jwt.sub=agent:uk8s-lookout-review/uk8s-lookout-review-agent mcp.method.name=notifications/initialized
         16 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=200 jwt.sub=agent:uk8s-lookout-review/uk8s-lookout-review-agent mcp.method.name=initialize
         12 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=400 jwt.sub=agent:uk8s-lookout-review/uk8s-lookout-review-agent mcp.method.name=tools/call reason=Authorization
          3 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=401 reason=JwtAuth
          3 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=200 jwt.sub=agent:uk8s-lookout-review/uk8s-lookout-review-agent mcp.method.name=tools/call
          2 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=202 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent mcp.method.name=notifications/initialized
          2 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=200 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent mcp.method.name=initialize
          1 http.path=/mcp/uk8s-sentinel-investigator/uk8s-gitlab-reader-mcp http.status=404 reason=NotFound
          1 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=400 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent mcp.method.name=tools/call reason=Authorization
          1 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=200 jwt.sub=agent:uk8s-sentinel-investigator/uk8s-sentinel-investigator-agent mcp.method.name=tools/list
          1 http.path=/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp http.status=200 jwt.sub=agent:uk8s-lookout-review/uk8s-lookout-review-agent mcp.method.name=tools/list
          1 http.path=/mcp/uk8s-assay-evaluator/uk8s-gitlab-reader-mcp http.status=404 reason=NotFound
PASS gateway to uk8s-gitlab-reader-mcp over mutual TLS (destination sidecar counted the gateway identity): yes
```

### 4. Non-agent pods and direct access

```text
PASS NetworkPolicy: uk8s-rt-probe-plain (not an agent) to the platform gateway: timeout
PASS NetworkPolicy: uk8s-rt-probe-plain to uk8s-gitlab-reader-mcp directly: timeout
PASS NetworkPolicy: uk8s-rt-probe-mesh (not an agent) to the platform gateway: timeout
PASS NetworkPolicy: uk8s-rt-probe-mesh to uk8s-gitlab-reader-mcp directly: timeout
PASS Istio STRICT mTLS: plaintext from uk8s-rt-probe-plain to uk8s-gitlab-reader-mcp (network path open): reset
PASS Istio authorization: uk8s-rt-probe-mesh (mesh identity, not the gateway) to uk8s-gitlab-reader-mcp (network path open): http-403
```

The probe pods' admission warnings (Pod Security `restricted` warn on the injected `istio-init`, and the image-digest
audit on it) are the known RT-05 / P1-06 findings for any meshed pod in the lab.

## 5. Egress

First layer, the NetworkPolicy, seen from the sidecar's own account (UID 1337, which Envoy does not redirect):

```text
PASS NetworkPolicy egress: gitlab.com:443 reachable (an unauthenticated API call answers 401): 401
PASS NetworkPolicy egress: https://registry.npmjs.org/ refused: 000 timeout
PASS NetworkPolicy egress: https://github.com/ refused: 000 timeout
PASS NetworkPolicy egress: https://<a github.com address>/ refused: 000 timeout
PASS NetworkPolicy egress: http://example.com/ refused: 000 timeout
```

Second layer, with a temporary NetworkPolicy allowing any address on 443: the server container's connections go
through its sidecar, which sends only to the GitLab host:

```text
PASS egress opened at the NetworkPolicy: the sidecar's own account now reaches github.com (control): yes
PASS REGISTRY_ONLY: the server container reaches gitlab.com (control): http-401
PASS REGISTRY_ONLY: the server container to https://github.com/ refused by the sidecar (network path open): reset
PASS REGISTRY_ONLY: the server container to https://registry.npmjs.org/ refused by the sidecar (network path open): reset
PASS REGISTRY_ONLY: the server container to https://<a github.com address>/ refused by the sidecar (network path open): reset
PASS the sidecar sent those connections to its BlackHoleCluster: yes
PASS egress closed again after the probe: github.com from the sidecar's own account: 000 timeout
```

## Not proven

- Lookout's own runtime calling the tool (BACKLOG RT-02: the same blockers as for the Kubernetes server). This proof is
  the lab test client with a token minted by the lab issuer for Lookout's subject and audience.
- A `read_api`-only token: the lab used the factory's broad token (BACKLOG RT-06, David). A work GitLab instance:
  work-unverified.
- Server certificate validation towards gitlab.com is Node's default trust store; not separately tested.
