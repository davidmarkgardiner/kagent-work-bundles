# Naming convention (APPROVED)

**Approval: APPROVED.** David approved this convention on 27 Nov 2026.
It records names for new resources and renames nothing that is already deployed.

Specialist perspectives it needed: Upstream researcher; GitOps and naming; kagent, Substrate and agentgateway;
Kubernetes security and encryption; Agent-friendly repository.

A name grants nothing: it does not enforce authorisation, isolation or TLS.

Every platform name starts with `uk8s-` and a purpose: `uk8s-<purpose>`, or `uk8s-<team>-<purpose>` where a team is
needed to tell two names apart ([NAM-010](#nam-010-resource-prefix)). There is no team registry, and hyphens do not
say who owns a name.

| Surface | Shape | Rule |
| --- | --- | --- |
| Agent | `uk8s-{purpose}-agent` | [NAM-003](#nam-003-agent-names) |
| Skill | `uk8s-{purpose}` | [NAM-004](#nam-004-skill-names) |
| Tool server | `uk8s-{purpose}-mcp` | [NAM-005](#nam-005-tool-server-names) |
| MCP tool | The server's exact name: 1 to 128 of `A-Z a-z 0-9 _ . -` | [NAM-006](#nam-006-mcp-tool-names-in-grants) |
| Namespace | `uk8s-{purpose}`, never `default` or `kube-*` | [NAM-007](#nam-007-namespaces) |
| Secret reference | `{consumer}-{purpose}`; the consumer already carries the prefix | [NAM-008](#nam-008-secret-reference-names) |
| Gateway route | `{backend}-route` or `{backend}-{purpose}-route` for one backend, else `uk8s-{purpose}-route` | [NAM-009](#nam-009-gateway-route-names) |
| Any other object, policies included | `uk8s-{purpose}` | [NAM-010](#nam-010-resource-prefix) |
| Declared gateway hostname | The literal `uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>` | [NAM-011](#nam-011-gateway-dns-name) |

Every name also follows [NAM-001](#nam-001-name-syntax),
[NAM-002](#nam-002-no-environment-version-or-vague-words-in-names) and [NAM-010](#nam-010-resource-prefix), except MCP
tool names, which follow NAM-006 only. GitOps skill files follow NAM-001 and NAM-010 only. Tool names, schema and API
literals, runtime identifiers such as `gvisor-default` and upstream-owned references such as the `kube-system` DNS
selector are never renamed.

Good example manifests are in [naming/examples/](examples/).

To check manifests, from the repository root:

```bash
python3 tools/check_naming.py PATH...
```

Each finding is one line, `naming: <path>:<line>: <RULE-ID>: <kind> <field> "<name>": <reason>`. Exit code 0 means clean,
1 findings, and 2 a usage error, unreadable file or unsupported YAML. Documents without `apiVersion` and `kind` are
skipped, block scalars are never checked, and the kagent and Gateway API groups and kinds are matched at any version.
A manifest value that is exactly an `<UPPER_SNAKE_CASE>` placeholder is skipped by every name rule, and so is an empty
or absent value, except that NAM-007 reports a missing or empty namespace; NAM-011 is different and accepts only its
literal. For a GitOps skill's directory and front-matter `name` only an empty or absent value is skipped, and a
placeholder-shaped value fails NAM-001. See [docs/FACTORY.md](../docs/FACTORY.md#naming-check).

Starting draft: S7, `WORK-AGENT-PLAN.md` and `agent-platform-naming/SKILL.md` in
<https://example.org/source-bundles/tree/main/agent-platform-naming-plan>, last changed in commit
`385716a18a31` (2026-11-25), checked 2026-11-27. It is a draft for review, so rules resting on it alone are
`work-unverified`. Its skill draft says: "Never claim that a name enforces authorisation, isolation or TLS".

## NAM-001: Name syntax

- **MUST:** Every `metadata.name` and `metadata.namespace` of a document with `apiVersion` and `kind`, every skill name, tool server binding name and namespace and secret reference name that NAM-004, NAM-005, NAM-007 and NAM-008 check, the name and any set namespace of each typed reference, and the front-matter `name` and directory of each GitOps skill (`examples/gitops/skills/<dir>/SKILL.md`) MUST fully match `^[a-z]([a-z0-9]*(-[a-z0-9]+)*)?$` and be at most 63 characters. The typed references are: kagent `Agent` `spec.harnessRef` and `spec.template.ref`; `Harness` `spec.substrate.workerPoolRef`; `modelConfig` and `tools[].subAgent.templateRef` of an inline template or an `AgentTemplate`; `HTTPRoute` `spec.rules[].backendRefs[]` of kind `Service` in the core group (both the defaults) or of any kind in group `api.kagent.dev`, and `spec.parentRefs[]` of kind `Gateway` in group `gateway.networking.k8s.io` (both the defaults); and `Gateway` `spec.listeners[].tls.certificateRefs[]` of kind `Secret` in the core group (both the defaults). A reference of another group or kind is not checked. A manifest value that is exactly an `<UPPER_SNAKE_CASE>` placeholder, empty or a block scalar is skipped; for a GitOps skill's directory and front-matter `name` only an empty or absent value is skipped, and a placeholder-shaped value fails this rule. A value that fails this rule gets no NAM-002, NAM-003, NAM-004, NAM-005, NAM-007, NAM-008, NAM-009 or NAM-010 finding, and MCP tool names are left to NAM-006.
- **Good:** `uk8s-grafana-evidence-agent`
- **Bad:** `Uk8s-Grafana-Evidence-Agent` (uppercase), `uk8s_grafana_mcp` (underscores), `uk8s.agents` (a dot), `1-evidence-worker` (leading digit), `uk8s--evidence-worker` (two hyphens), `uk8s-` (nothing after the hyphen).
- **Why:** Names stay valid as Kubernetes labels, Service DNS labels and skill names alike. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-001
- **Status:** upstream-recommended, work-unverified
- **Source:** S1 Kubernetes "Object Names and IDs", https://kubernetes.io/docs/concepts/overview/working-with-objects/names/ (Kubernetes v1.37 documentation, `kubernetes/website` commit `61712ddb6196`, checked 2026-11-27): RFC 1123 label names "contain at most 63 characters", "contain only lowercase alphanumeric characters or '-'", "start with an alphabetic character" and "end with an alphanumeric character", while DNS subdomain names allow up to 253 characters and `.`; S4 Agent Skills specification, https://agentskills.io/specification (`agentskills/agentskills` commit `83021e2be457`, checked 2026-11-27): "Must not contain consecutive hyphens (`--`)", and a skill name is lowercase alphanumerics and hyphens matching its parent directory, so placeholder syntax is not a skill name; kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): the reference fields; Gateway API `v1.7.0` types, https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/gateway_types.go and https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/httproute_types.go (tag `v1.7.0`, checked 2026-11-27): the route and Gateway reference fields and their default groups and kinds.
- **Specialist:** GitOps and naming
- **Approval:** APPROVED

## NAM-002: No environment, version or vague words in names

- **MUST:** A manifest name that NAM-001 checks MUST NOT have a hyphen-separated segment equal to `dev`, `development`, `test`, `testing`, `qa`, `uat`, `stage`, `staging`, `preprod`, `prod`, `production`, `live`, `tmp`, `temp`, `new` or `old`, or matching `^v[0-9]+$`, or contain, in any letter case, a term from the local denylist; placeholders are skipped, a value that fails NAM-001 is not tested, and neither MCP tool names nor GitOps skill files are checked.
- **Good:** `uk8s-grafana-evidence-agent`
- **Bad:** `uk8s-grafana-evidence-prod-agent` (environment), `uk8s-grafana-observability-v2-mcp` (version), `uk8s-new-evidence-agent` (vague word).
- **Why:** Dev and production apply the same manifests, so environment lives in the cluster and labels, not the name. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-002
- **Status:** work-unverified
- **Source:** S7 naming plan draft, https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan (commit `385716a18a31`, 2026-11-25, checked 2026-11-27): "Avoid internal hostnames, secrets, personal names, temporary version numbers and vague values such as `test` or `new` in durable names" and "Use labels/catalog metadata for ownership, environment, capability and lifecycle rather than stuffing all attributes into every name".
- **Specialist:** GitOps and naming
- **Approval:** APPROVED

## NAM-003: Agent names

- **MUST:** The `metadata.name` of a kind `Agent` in group `api.kagent.dev` MUST have at least three hyphen-separated segments with `agent` last (`uk8s-{purpose}-agent` with NAM-010; `uk8s-agent` has no purpose); a placeholder is skipped and a value that fails NAM-001 is not tested.
- **Good:** `uk8s-grafana-evidence-agent`
- **Bad:** `uk8s-grafana-evidence` (no `agent` suffix), `uk8s-agent` (no purpose).
- **Why:** The shape shows that the name refers to an agent, and for which domain and purpose. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-003
- **Status:** work-unverified
- **Source:** S7 naming plan draft, https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan (commit `385716a18a31`, 2026-11-25, checked 2026-11-27): Agent object `{domain}-{purpose}-agent`, example `grafana-evidence-agent`; S5 kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): kind `Agent`, group `api.kagent.dev`.
- **Specialist:** kagent, Substrate and agentgateway
- **Approval:** APPROVED

## NAM-004: Skill names

- **MUST:** In kagent (`api.kagent.dev`) manifests, each `spec.template.inline.skills[].name` and `spec.template.inline.plugins[].skills[]` of an `Agent`, and each `spec.skills[].name` and `spec.plugins[].skills[]` of an `AgentTemplate`, MUST have at least two hyphen-separated segments (`uk8s-{purpose}` with NAM-010), not end in `agent` or `mcp`, and appear only once among those fields of one object (the later occurrence of a well-shaped name is reported); placeholders are skipped, a value that fails NAM-001 is not tested, and the bundle's own skills under `skills/` are named by REP-001 (Agent Skills name rule, name equals directory), not by NAM-004.
- **Good:** `uk8s-grafana-incident-evidence`, `uk8s-grafana-alert-triage`
- **Bad:** `evidence` (one segment), `uk8s-grafana-evidence-agent` as a skill name, `uk8s-incident-mcp`.
- **Why:** The suffix rule keeps a skill from being mistaken for an agent or a tool server. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-004
- **Status:** upstream-recommended, work-unverified
- **Source:** S4 Agent Skills specification, https://agentskills.io/specification (`agentskills/agentskills` commit `83021e2be457`, checked 2026-11-27): `name` "Must be 1-64 characters", "Must not start or end with a hyphen" and "Must not contain consecutive hyphens (`--`)"; S5 kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): `skills[].name` and `plugins[].skills[]`; S7 naming plan draft, https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan (commit `385716a18a31`, 2026-11-25, checked 2026-11-27): reusable skill `{domain}-{purpose}`.
- **Specialist:** Agent-friendly repository
- **Approval:** APPROVED

## NAM-005: Tool server names

- **MUST:** The `metadata.name` of a kind `RemoteMCPServer` in group `api.kagent.dev`, and each `server.name` in a `tools[].mcp` binding of an `Agent` inline template (`spec.template.inline.tools[]`) or an `AgentTemplate` (`spec.tools[]`), MUST have at least three hyphen-separated segments with `mcp` last (`uk8s-{purpose}-mcp` with NAM-010; `uk8s-mcp` has no purpose); placeholders are skipped and a value that fails NAM-001 is not tested.
- **Good:** `uk8s-grafana-observability-mcp`
- **Bad:** `uk8s-grafana-observability` (no `mcp` suffix), `uk8s-grafana-server`, `uk8s-mcp` (no purpose).
- **Why:** The shape shows that the name refers to a tool server, and for which domain and purpose. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-005
- **Status:** work-unverified
- **Source:** S7 naming plan draft, https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan (commit `385716a18a31`, 2026-11-25, checked 2026-11-27): `{domain}-{purpose}-mcp`, example `grafana-observability-mcp`; S5 kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): `mcp.server.kind` must be `RemoteMCPServer`.
- **Specialist:** kagent, Substrate and agentgateway
- **Approval:** APPROVED

## NAM-006: MCP tool names in grants

- **MUST:** Each string in `tools[].mcp.tools` of an `Agent` inline template or an `AgentTemplate` in group `api.kagent.dev` MUST fully match `^[A-Za-z0-9_.-]{1,128}$` and appear only once, compared case-sensitively, in that binding's list; placeholders and empty values are skipped, and NAM-001 and NAM-002 do not apply to tool names.
- **Good:** `list_datasources`, `query_loki_logs`, `admin.tools.list`
- **Bad:** `get workload` (a space), `list_datasources` listed twice in one binding.
- **Why:** Tool names belong to the server, so the convention checks only what the protocol requires and never renames them. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-006
- **Status:** upstream-recommended, work-unverified
- **Source:** S6 Model Context Protocol specification 2026-07-28, "Tool Names", https://modelcontextprotocol.io/specification/2026-07-28/server/tools (version `2026-07-28`, checked 2026-11-27): tool names "SHOULD be between 1 and 128 characters", "SHOULD be considered case-sensitive", use "A-Z, a-z", "0-9", underscore, hyphen and dot, "SHOULD NOT contain spaces, commas, or other special characters" and "SHOULD be unique within a server"; S7 naming plan draft, https://example.org/source-bundles/tree/main/agent-platform-naming-plan (commit `385716a18a31`, 2026-11-25, checked 2026-11-27): "Preserve exact upstream/server-exposed names".
- **Specialist:** kagent, Substrate and agentgateway
- **Approval:** APPROVED

## NAM-007: Namespaces

- **MUST:** A `v1` `Namespace` name, the `metadata.namespace` of every object in group `api.kagent.dev` and of every `HTTPRoute` in group `gateway.networking.k8s.io`, a `server.namespace` set in a `tools[].mcp` binding of an `Agent` inline template or an `AgentTemplate`, and a namespace set on a typed reference listed in NAM-001 MUST NOT be `default` or start with `kube-`; a missing or empty `metadata.namespace` on those kagent objects and HTTPRoutes is a break, reported at the `metadata:` line (the document's first line without one) with an empty name; placeholders are skipped, a value that fails NAM-001 is not tested, and other kinds, `Gateway` included, are not required to set a namespace.
- **Good:** `uk8s-observability-agents`
- **Bad:** `default`, `kube-agents`, `kube-system` as a binding namespace.
- **Why:** An explicit, non-default namespace keeps each agent's resources apart. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-007
- **Status:** upstream-recommended, work-unverified
- **Source:** S2 Kubernetes "Namespaces", https://kubernetes.io/docs/concepts/overview/working-with-objects/namespaces/ (Kubernetes v1.37 documentation, `kubernetes/website` commit `61712ddb6196`, checked 2026-11-27): "Avoid creating namespaces with the prefix `kube-`, since it is reserved for Kubernetes system namespaces", and namespace names are RFC 1123 DNS labels; S5 kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): references resolve in the object's namespace; Gateway API `v1.7.0` types, https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/gateway_types.go and https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/httproute_types.go (tag `v1.7.0`, checked 2026-11-27): reference `namespace` fields.
- **Specialist:** Kubernetes security and encryption
- **Approval:** APPROVED

## NAM-008: Secret reference names

- **MUST:** A referenced secret name, meaning `name` inside a `secretKeyRef` or `secretRef` mapping, `secretName` inside a `secret` mapping or `name` of a mapping that also has `type: Secret` (each at any depth), `spec.apiKeySecret` of a kind `ModelConfig` in group `api.kagent.dev`, or a `spec.listeners[].tls.certificateRefs[]` name of kind `Secret` (the default) on a `Gateway`, whose consumer is the Gateway, MUST start with the consumer (the document's `metadata.name`) and a hyphen, followed by at least one more segment (`{consumer}-{purpose}`); placeholders are skipped, a value that fails NAM-001 is not tested, and nothing is reported when the consumer is missing, empty or a placeholder.
- **Good:** `uk8s-grafana-observability-mcp-token` for `uk8s-grafana-observability-mcp`, `uk8s-model-gateway-general-api-key` for `uk8s-model-gateway-general`, `uk8s-agent-gateway-tls` for `uk8s-agent-gateway`.
- **Bad:** `uk8s-openai-key` for `uk8s-model-gateway-general`, `uk8s-shared-token` and `uk8s-tls-cert` for `uk8s-grafana-evidence-worker`, `uk8s-mcp-token` for `uk8s-grafana-observability-mcp`.
- **Why:** Naming a secret after its one consumer shows who owns it and discourages sharing one secret across agents. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-008
- **Status:** work-unverified
- **Source:** S3 Kubernetes "Good practices for Kubernetes Secrets", https://kubernetes.io/docs/concepts/security/secrets-good-practices/ (Kubernetes v1.37 documentation, `kubernetes/website` commit `61712ddb6196`, checked 2026-11-27): "Configure least-privilege access to Secrets" and "Restrict Secret access to specific containers"; S5 kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): `apiKeySecret` "Must be a reference to the name of a secret in the same namespace", and `valueFrom` has type `Secret`; Gateway API `v1.7.0` types, https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/gateway_types.go and https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/httproute_types.go (tag `v1.7.0`, checked 2026-11-27): listener TLS `certificateRefs` default to kind `Secret`.
- **Specialist:** Kubernetes security and encryption
- **Approval:** APPROVED

## NAM-009: Gateway route names

- **MUST:** The `metadata.name` of an `HTTPRoute` in group `gateway.networking.k8s.io` MUST have at least two hyphen-separated segments with `route` last, MUST NOT be `uk8s-route` (no purpose), and, when the distinct non-empty `spec.rules[].backendRefs[].name` values are exactly one name `B` that is not a placeholder, MUST start with `B-` (`{backend}-route` or `{backend}-{purpose}-route`, without a second `uk8s-`); with two or more distinct backends no prefix is required, a placeholder route name is skipped and a value that fails NAM-001 is not tested.
- **Good:** `uk8s-grafana-evidence-agent-route`, `uk8s-observability-route` (two backends).
- **Bad:** `uk8s-billing-route` when the only backend is `uk8s-grafana-evidence-agent`, `uk8s-grafana-evidence-agent` as a route name, `uk8s-route`.
- **Why:** The shape shows that the name refers to a route and, with a single backend, which backend it serves. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-009
- **Status:** work-unverified
- **Source:** S8 Gateway API HTTPRoute, https://gateway-api.sigs.k8s.io/api-types/httproute/ and https://github.com/kubernetes-sigs/gateway-api/releases/tag/v1.7.0 (`v1.7.0`, tag commit `e26d183dbbc1`, checked 2026-11-27): `gateway.networking.k8s.io/v1`, `HTTPRoute`, `spec.rules[].backendRefs[].name`; S7 naming plan draft, https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan (commit `385716a18a31`, 2026-11-25, checked 2026-11-27): Agent Gateway HTTPRoute `{subject}-{purpose}-route`, example `grafana-evidence-agent-route`; Gateway API `v1.7.0` types, https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/gateway_types.go and https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/httproute_types.go (tag `v1.7.0`, checked 2026-11-27): `HTTPRoute` rules and backend references.
- **Specialist:** kagent, Substrate and agentgateway
- **Approval:** APPROVED

## NAM-010: Resource prefix

- **MUST:** Every name that NAM-001 checks, GitOps skill names and directories included, MUST start with exact lowercase `uk8s-` followed by at least one more character; the rule applies to each secret reference even when its consumer is a placeholder, empty or absent, it applies in addition to the other name rules, placeholders are skipped, a value that fails NAM-001 is not tested, and MCP tool names are not checked. Bare `uk8s-agent`, `uk8s-mcp` and `uk8s-route` carry the prefix but no purpose, and are reported by NAM-003, NAM-005 and NAM-009 in those roles.
- **Good:** `uk8s-grafana-evidence-agent`, `uk8s-default-deny`, `uk8s-observability-agents`
- **Bad:** `grafana-evidence-agent` (no prefix), `uk8s` (no purpose), `uk8sevidence` (no hyphen), `default` as a policy name.
- **Why:** One prefix marks the names this platform owns, apart from vendor and upstream names. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-010
- **Status:** work-unverified
- **Source:** David's s7 direction of 2026-11-27 chooses the prefix: a local decision, which no source below requires; it builds on the prior naming draft, https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan (commit `385716a18a31`, checked 2026-11-27); Kubernetes "Object Names and IDs", https://kubernetes.io/docs/concepts/overview/working-with-objects/names/ (Kubernetes v1.37 documentation, `kubernetes/website` commit `61712ddb6196`, checked 2026-11-27): label syntax and the 63 character limit that a prefixed name still has to meet; Agent Skills specification, https://agentskills.io/specification (`agentskills/agentskills` commit `83021e2be457`, checked 2026-11-27): a skill name is lowercase with hyphens and matches its directory; kagent API, https://github.com/kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3 (tag `v1.0.1`, commit `558e3d761d8e`, checked 2026-11-27): the object and reference fields.
- **Specialist:** GitOps and naming
- **Approval:** APPROVED

## NAM-011: Gateway DNS name

- **MUST:** In group `gateway.networking.k8s.io` at any version, each set `spec.listeners[].hostname` of a `Gateway` and each `spec.hostnames[]` entry of an `HTTPRoute` MUST be the exact literal `uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>`, plain or quoted. A present empty value, a mapping, a sequence, a block scalar, a `hostnames` that is not a list, a wildcard, a whole-value placeholder and a concrete environment label all break it. Omitting these optional fields adds no finding and changes nothing about route matching, and `hostnames: []` has no entry to check. A rejected value is only previewed in the output.
- **Good:** `uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>`
- **Bad:** `<HOSTNAME>`, `*.<GATEWAY_DNS_SUFFIX>`, `<ENV>.<GATEWAY_DNS_SUFFIX>` (no prefix), `uk8s-<ENV>` (no suffix), `uk8s-dev.<GATEWAY_DNS_SUFFIX>` (a concrete environment).
- **Why:** The environment appears only in this one DNS label, supplied at deployment, while resource names stay the same everywhere. The literal is source text for the offline check, not a deployable hostname. A name grants nothing: it does not enforce authorisation, isolation or TLS.
- **Check:** `tools/check_naming.py` rule NAM-011
- **Status:** work-unverified
- **Source:** David's s7 direction of 2026-11-27 chooses the template: a local decision, which Gateway API does not require; Gateway API `v1.7.0` types, https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/gateway_types.go and https://github.com/kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/httproute_types.go (tag `v1.7.0`, checked 2026-11-27): listener `hostname` and route `hostnames` are optional; RFC 1123 section 2.1, https://www.rfc-editor.org/rfc/rfc1123#section-2.1 (October 1989, checked 2026-11-27): host name syntax, which applies to the value after the placeholders are substituted.
- **Specialist:** kagent, Substrate and agentgateway
- **Approval:** APPROVED
