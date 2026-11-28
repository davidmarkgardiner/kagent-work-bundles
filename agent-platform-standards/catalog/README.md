# Reviewed catalog

The platform Git repository is the source of truth. `skills.json`, `tools.json` and `models.json` define
SkillEntry, ToolEntry and ModelConfigEntry. The renderer emits a ConfigMap per entry for inventory and one
flattened ConfigMap for admission. Kubernetes ValidatingAdmissionPolicy CEL reads the named parameter
ConfigMap. Exact name lookups and exact comma-separated tool membership need no JSON parsing or API calls.

```bash
python3 tools/catalog/render.py check
python3 tools/catalog/render.py helm-values
python3 tools/catalog/render.py objects --settings "$KRO_SETTINGS"
python3 tools/catalog/render.py graph --settings "$KRO_SETTINGS"
python3 tools/catalog/render.py request catalog/examples/overseer-health.json --settings "$KRO_SETTINGS"
```

A reviewed GitLab skill includes a `gitlab` object with `repository` and full `revision`. Publish its reviewed
files to the digest-pinned `source.oci` at the given `source.path`. Substrate pulls that artifact outside
the sandbox. The pinned GitLab reference records where to review or rebuild the skill. See the recorded
egress limitation in [real tool and skill evidence](../evidence/team-complete.md).

The renderer compiles the catalog maps into the existing hardened kro graph as CEL constants. Owner requests
carry the names only. Grant admission joins each specified tool entry to the organization's independent
grant matrix for that agent and checks the requested tool is in both. Catalog, compiled policy, graph and
their GitOps write access are platform-owned. Treat a new catalog revision as a platform release. The
installer fingerprints the catalog, grant matrix and rendered graph settings together. It refuses to apply
a changed rollout over an existing graph, including the legacy unannotated graph. During a coordinated deployment pause, the explicit
`--replace-empty-catalog` option permits a new revision if no SecureAgents exist. An in-place
migration of running agents still needs a rollout procedure.

Active entries are read-only. Every catalog SecureAgent with tools explicitly requests `kubernetes-readonly:k8s_get_resources`. The admission
matrix must grant it, and the self-test reads its challenge with that tool. A toolless agent (`"tools": []`: hello,
Guard, and Assay until its reviewed-server grant is approved) takes the model-only self-test instead: the challenge goes in
the prompt and the completed A2A task must return it upper-cased, which proves the route, the agent's authentication and
its own model call but no tool call. Admission refuses an agent that has tools but not the probe tool.

Every example agent has a catalog request in [examples](examples) (STACK-08): hello, Assay, Warden (model config
`reasoning`), Sentinel (skill `uk8s-cluster-health-triage`), Overseer, Lookout (skill `uk8s-merge-request-review`) and
Guard. Assay is toolless in the catalog for now: its only grant is on the legacy stub server, and the grant matrix
deliberately keeps it without a reviewed-server row (it is the real-tools proof's negative control) until the platform
owner approves one.
Lookout reads GitLab through the reviewed entry `gitlab-readonly` (the read-only GitLab server, its four read tools) and
holds the self-test probe. The entry declares `requiresSettings: gitlab`: it is readiness-tested and deployed only where
the GitLab settings exist, and elsewhere the chart path drops the grant from Lookout's request with a `SKIP` line (STACK-14).
An agent with two entries calls each on its own gateway host, `<server>.uk8s-<ENV>.<suffix>` on the app listener's port,
because kagent holds one actor credential per host. The two model
configs share one reviewed route and upstream model today, with different request limits; a second upstream model
needs its own reviewed route. The skills entries pin the digest that `scripts/kro/skills.sh` publishes from
`examples/gitops/skills`; on the chart path `scripts/stack/catalog-up.sh` (step `skills`) publishes it and refuses a
catalog whose skill references differ (STACK-11).
The graph binds its real service account to list ConfigMaps in the new agent namespace so it can retrieve the
ephemeral challenge. That is namespace-wide ConfigMap visibility to the shared server identity. Do not store
secrets in ConfigMaps. On the chart path, `scripts/stack/catalog-up.sh` step `bindings` gives the catalog Kubernetes tool read access (no
secrets, no writes) in exactly the namespaces of agents granted an entry it serves (STACK-13); on the legacy path the
[role-binding procedure](../docs/REAL-TOOLS.md) does the same. The proof Job's own identity can patch only
the challenge ConfigMap. Its service account token for A2A is audience-bound and short lived. The verifier
generates a fresh random challenge, keeps it out of the prompt and logs, and requires the completed A2A task
to carry it back.

The checks namespace runs the Job under restricted pod security. Run `scripts/catalog/install.sh` after the
stack, kro and worker admission on the explicitly named proof context. The script retains the existing
worker-admission gate. See [the stack proof plan](../docs/STACK-PROOF.md) for trust, DNS and token settings.
