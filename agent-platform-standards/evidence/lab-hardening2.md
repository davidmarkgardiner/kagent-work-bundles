# Lab hardening 2 (P1-21, ADM-IMP-01, ADM-HOST-01, the KRO duplicate-agent check)

Run on 2026-11-28 17:39Z to 21:45Z against the one lab cluster, context `kind-kagent-lab` (kagent 1.0.1, Substrate 1.0.1,
agentgateway v1.7.0, Istio 1.31.4 revision `1-31`, kro v0.10.0), from branch `direct/lab-hardening2`. Approval: David,
28 Nov: "make it as secure as you can but obviously without messing with the functionality", covering reversible changes
in the protected namespaces with recorded before-state, rollback and a function proof. Memory available before each
cluster step: 11 to 13 GiB (floor 5 GiB). Every kubectl call named `--context kind-kagent-lab`. The session stopped at
about 18:20Z (usage limit) and resumed at 21:31Z. The item-2 proof set was re-run in full after the resume; the claim was
renewed in the lab registry. No secret, token or key is in this file or in `evidence/lab-hardening2/`; Postgres
connection strings were read with passwords masked (there are none: `password-set: false`).

## Changes on the cluster

| When (UTC) | What | Where | Restart |
| --- | --- | --- | --- |
| 17:56:43 to 17:56:59 | `pg_hba.conf` line 1 `local all all trust` to `local all postgres peer` (ConfigMap patch, then `pg_reload_conf()`) | `kagent/kagent-postgresql` ConfigMap | none (Postgres 0 restarts) |
| 17:57:05 to 17:57:30 | **Rolling restart** of `ate-system/ate-api-server` (2 replicas): fresh Substrate connections under the new rules | `ate-system` | rolling |
| 17:57:31 to 17:58:00 | **Rolling restart** of `kagent/kagent-controller` (maxSurge): fresh kagent connections | `kagent` | rolling |
| 18:14:56 | ClusterRole and ClusterRoleBinding `uk8s-kagent-tools-least` applied; rules of the chart's `kagent-tools-cluster-admin-role` emptied (role and binding kept, Helm owns them) | cluster-scoped | none |

Temporary objects during probes, removed by name each time: namespace `uk8s-lab-hardening2-probe` with one probe pod, and
NetworkPolicy `kagent/uk8s-lab-hardening2-pg-probe` (admits only that pod, only to the Postgres pod on 5432). After the run
`kubectl get` finds neither, and the write-probe ConfigMap was never created.

## Item 0: the KRO duplicate-agent check

The request `uk8s-platform-hello-two` (same team and purpose as hello) is refused correctly by two policies:
`uk8s-secure-agent-identity` (name must be `uk8s-<team>-<purpose>`, KRO-003) and `uk8s-grant-matrix` (not a reviewed
agent). The API server reports whichever ValidatingAdmissionPolicy it evaluates first, and that changes: the 16:54Z
http-hops run and the 17:48Z baseline got the grant matrix; 12 manual dry runs at 17:40Z, the 18:06Z and the 21:37Z runs
got the identity policy. `scripts/kro/proof-checks.sh` gains `refuse_any`. Each expected text must start with its own
policy name. A refusal counts only if the output carries one expected text **and** the API server's attribution
`ValidatingAdmissionPolicy '<that policy>'`, after the matched positive control. Another policy, a mismatched attribution,
an unrelated error or an acceptance all FAIL (`tests/test_proof_checks.py`, 6 new tests). `scripts/kro/prove.sh`: 0
failed checks at 17:48Z ([before-kro](lab-hardening2/before-kro.txt)), 18:06Z and 21:37Z.

## P1-21: kagent Postgres authentication

**Finding: F5 was overstated.** It was inferred from `POSTGRES_HOST_AUTH_METHOD=trust`. That variable only shapes the
`pg_hba.conf` initdb writes, and `postgresql.conf` sets `hba_file = '/etc/postgresql/pg_hba.conf'` from the ConfigMap.
The live rules (`pg_hba_file_rules`, before):

| Line | Type | Database | User | Auth |
| --- | --- | --- | --- | --- |
| 1 | local (in-pod socket) | all | all | **trust** |
| 2 | hostssl | all | postgres | reject |
| 3 | hostssl | kagent | kagent_owner_user, kagent_readwrite_user, substrate_owner_user, substrate_readwrite_user | cert (`clientcert=verify-full`) |

There is no `host` (plaintext) rule. Both clients already use client certificates: `sslmode=verify-full` plus a
`podCertificate` from signer `postgres.podcert.ate.dev/identity`. The podcert controller binds usernames to identities
(`--postgres-client=kagent/kagent-controller=kagent_owner_user`, `...=kagent_readwrite_user`,
`--postgres-client-namespace=ate-system --postgres-client-service-account=ate-api-server`). `pg_stat_ssl` showed every
client connection on TLS 1.3 with `client_dn=/CN=<its user>`. Short-lived per-pod certificates are stronger than a
SCRAM password in a Secret, so no password was introduced; nothing generated, nothing to store.

**Proof: Postgres itself refuses, from inside the fence.** `scripts/lab-hardening2/pg_auth_probe.py`: a probe pod with no
token and no mesh identity. Without the temporary policy, the fence drops it (`timed out`). With the policy, an SSLRequest
is answered `S` (positive control). pg_hba matches any address (`all`), so this is the controller's network position as
far as Postgres is concerned. Before (17:56Z) and after (17:58Z) the change, identical:

| Case | Postgres or TLS answer |
| --- | --- |
| plaintext StartupMessage as kagent_owner_user | `no pg_hba.conf entry ... no encryption` |
| TLS, no client certificate, each of the four client users | `connection requires a valid client certificate` (4/4) |
| TLS as postgres | `pg_hba.conf rejects connection` |
| TLS with a self-signed certificate CN=kagent_owner_user | TLS alert `unknown ca` |

Packets: [pg-auth-before.json](lab-hardening2/pg-auth-before.json), [pg-auth-after.json](lab-hardening2/pg-auth-after.json)
(probe address redacted).

**The change: the last trust rule.** Line 1 is now `local all postgres peer`: only the OS user postgres (uid 70, the
tls-reloader sidecar's own `psql`) may use the socket, as postgres. After the reload: root in the postgres container
gets `Peer authentication failed for user "postgres"`; `kagent_owner_user` over the socket gets `no pg_hba.conf entry`;
the tls-reloader's `psql` still works (certificate rotation reloads keep working). After both rolling restarts, every
client connection was new (`backend_start` after the change): kagent_readwrite_user 7, substrate_owner_user 2,
substrate_readwrite_user 22, all TLS 1.3 with the matching `client_dn`. ate-api-server logged
`PostgreSQL migrations ready`, and the controller came up Ready (it runs its owner-user migration at start).
`POSTGRES_HOST_AUTH_METHOD=trust` stays in the Deployment: it has no effect on an initialised data directory, and removing
it would mean a non-rolling restart (Recreate strategy).

## ADM-IMP-01: kagent-tools without cluster-admin

What kagent-tools needs: nothing on the lab calls it. No Agent references the `kagent-tool-server` RemoteMCPServer (the
controller only lists its tools), its log has 5 lines since install and no tool call, and the fence admits only the
controller. It serves 120 tools including `shell`, `k8s_execute_command`, `k8s_apply_manifest`, `helm_upgrade` and
`k8s_delete_resource`, to any MCP session with no caller token (F2). With cluster-admin, reaching it meant controlling
the cluster.

The new role `uk8s-kagent-tools-least` (`scripts/lab-hardening2/kagent-tools-least.yaml`) is get, list and watch only.
In the core group it lists resources explicitly with no Secrets and no exec, attach, portforward, proxy, binding or token
subresource. It reads the other 32 API groups in use. It grants no non-resource URLs beyond the defaults. The read tools
keep working; write and exec tools are refused by the API server. A future agent that needs writes should get
namespaced Roles, not this role widened.

`scripts/lab-hardening2/kagent_tools_probe.py`, after (18:15Z, [packet](lab-hardening2/kagent-tools-after.json); before:
all yes under cluster-admin, [packet](lab-hardening2/kagent-tools-before.json)):

- `kubectl auth can-i --as system:serviceaccount:kagent:kagent-tools`. **No** for impersonate on users, groups,
  serviceaccounts, userextras/scopes and uids; escalate and bind clusterroles; create clusterrolebindings and rolebindings
  in kube-system; approve CSRs; serviceaccounts `--subresource=token`; get and list secrets; create pods in kube-system;
  pods `--subresource=exec` and `portforward`; services and nodes `--subresource=proxy`; delete deployments; patch
  ValidatingAdmissionPolicies. **Yes** for pods, logs, deployments, events, kagent Agents, Istio AuthorizationPolicies and
  nodes.
- Real MCP calls through a host port-forward: `k8s_get_resources`, `k8s_get_pod_logs`, `k8s_get_events` and
  `k8s_describe_resource` returned cluster data. `k8s_create_resource` (a ConfigMap) failed; the tool server logged
  `configmaps is forbidden: User "system:serviceaccount:kagent:kagent-tools" cannot create resource "configmaps"`, and the
  object does not exist.
- Two probe defects were found and fixed before the result counted. `kubectl auth can-i get nodes/proxy` asks about a node
  *named* proxy (it answered yes; `pods/foo` answers yes too), so subresources now use `--subresource`. The write tool
  hides kubectl's stderr, so its refusal is proven by the server log line and the object's absence.

`scripts/admission/who-can-impersonate.py`: before, 4 bindings (system:masters, kubeadm:cluster-admins,
kro-system/kro, kagent/kagent-tools); after, **3**, without kagent-tools
([before](lab-hardening2/who-can-impersonate-before.txt), [after](lab-hardening2/who-can-impersonate-after.txt)). The
remaining ones are the cluster administrators and kro (`kro-cluster-role`). Scoping kro is the next step (BACKLOG).
A `helm upgrade` of the kagent release restores the chart role; re-run the apply after one.

## ADM-HOST-01: shared /var/lib/ate (Substrate 1.0.1, read-only research)

At tag v1.0.1, `internal/nodepath/nodepath.go` declares `const BasePath = "/var/lib/ate"`, shared by atelet and the
workers. `cmd/atecontroller/internal/controllers/workerpool_apply.go` gives every worker pod volume `ate-base` as a
`hostPath` `DirectoryOrCreate` of that path, mounted read-write with `HostToContainer` propagation and no
`subPath`. `WorkerPoolPodTemplate` offers labels, annotations, scheduling, resources and the service account, nothing
for volumes. Workers run as uid 0 with SYS_ADMIN, DAC_OVERRIDE, FOWNER and CHOWN (gVisor class). atelet relies on the
shared layout (per-worker directories, per-actor directories, shared image and asset caches with hard links, node
sockets), so a per-pool subPath would break it. The source itself notes the writable mount and says it is "tracked
separately"; no such issue exists. **Not supported in 1.0.1, so nothing was applied.** Filed upstream after a duplicate
search of issues and PRs (`/var/lib/ate`, ate-base, hostPath, BasePath, isolation, tenant, per-pool, worker-support,
security): [kagent-dev/substrate#197](https://github.com/kagent-dev/substrate/issues/197) (public-safe text, no lab
details). Interim control: one node pool per trust domain (`spec.template.nodeSelector` and `tolerations`).

## Function proof after each item

| Proof | Baseline (17:42 to 17:55Z) | After P1-21 (17:58 to 18:14Z) | After ADM-IMP-01 (21:31 to 21:44Z) |
| --- | --- | --- | --- |
| `tests/function/run.py` | 7 PASS, 5 FAIL | 7 PASS, 5 FAIL | 7 PASS, 5 FAIL |
| `scripts/real-tools/prove.sh` (incl. GitLab) | exit 0, failures=0 | exit 0, failures=0 | exit 0, failures=0 |
| `scripts/kro/prove.sh` | 0 failed | 0 failed | 0 failed |
| `tests/connectivity/run.py` | 362 / 10 / 54 / 2 | 376 / 12 / 38 / 2 | 370 / 10 / 46 / 2 |

All seven agents completed their task (`TASK_STATE_COMPLETED`) in every function run. Those runs exercise Substrate
end to end, and with it the API server's database. The 5 function FAILs are the agents' own tool calls (P1-03,
`not-at-gateway`). Connectivity columns are PASS / FAIL / INCONCLUSIVE / SKIPPED of 428. Its FAILs are the same classes
in every run: own tool calls (`403 egress-denied` and `not-at-gateway`, P1-03; 8 to 10 depending on which cells time
out as INCONCLUSIVE instead), `P5-egress-to-model` (unchanged), and `P5-gateway-to-controller` in the baseline and after
P1-21. In that cell the controller sidecar's mTLS counter did not move within the runner's window (6 to 6, then 2 to 2),
while plaintext A2A was still refused `403 RBAC: access denied`. The cell passed again in the last run, so it is
measurement timing, not the hop (BACKLOG). Outputs: `evidence/lab-hardening2/{before,item1,item2}-*.txt`.

## Rollback (not needed; both changes held)

- P1-21: `scripts/lab-hardening2/pg-auth-rollback.sh kind-kagent-lab` patches `pg_hba.conf` back from
  [before-kagent-postgresql-pg_hba.json](lab-hardening2/before-kagent-postgresql-pg_hba.json) and reloads (no restart).
- ADM-IMP-01: `scripts/lab-hardening2/kagent-tools-rollback.sh kind-kagent-lab` restores the chart role's rules from
  [before-kagent-tools-clusterrole.json](lab-hardening2/before-kagent-tools-clusterrole.json), then removes
  `uk8s-kagent-tools-least` (binding and role) by name.
- Both are plain kubectl with the explicit context, no `rm`, no `bash -c`. The repo step: `LAB_HARDENING2=pg,tools
  cluster/rebuild.sh --only lab-hardening2` (off by default; before-state per cluster under `HARDEN2_BEFORE`).
  Offline tests: `tests/test_lab_hardening2.py`.
