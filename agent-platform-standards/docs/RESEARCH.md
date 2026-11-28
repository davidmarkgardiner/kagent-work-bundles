# Upstream research sweep, 2026-11-27

What the primary upstream sources say that applies to agents on kagent, Agent Substrate and agentgateway with an Istio
mesh, compared rule by rule with this bundle, and what changed as a result. Every source was read on 2026-11-27. Status
labels are those of [rules/README.md](../rules/README.md#status-labels): nothing here is claimed for the work cluster,
and a control that is only `upstream-recommended` is never described as working there. Specialist: Upstream researcher.

## Sources read

| Source | URL | Version or commit | What applies |
| --- | --- | --- | --- |
| Istio Security Best Practices | https://istio.io/latest/docs/ops/best-practices/security/ | `istio/istio.io` `release-1.32` commit `95dc19050591` | Proxies are permissive by default; default-deny with `ALLOW` positive matching; path normalization (`DECODE_AND_MERGE_SLASHES` strictest) with positive and negative tests; `REGISTRY_ONLY` is best-effort, use egress gateway plus NetworkPolicy; TLS origination must set `caCertificates` and `subjectAltNames`; restrict Gateway creation; stay on the latest patch |
| Istio RequestAuthentication and AuthorizationPolicy reference | https://istio.io/latest/docs/reference/config/security/request_authentication/ | `istio/api` `release-1.32` commit `97748e4cb005` | A request with no token is accepted unless an authorization rule requires `requestPrincipals`; CUSTOM, then DENY, then ALLOW; no ALLOW policy means allow |
| Istio supported releases and GitHub releases | https://istio.io/latest/docs/releases/supported-releases/ | newest stable 1.32.0 (2026-11-09); 1.31 end of life ~Mar 2027, 1.30 16 Dec 2026 | Patched with no known CVEs: 1.32.0+, 1.31.4+, 1.30.8+; the 1.31.4 pin is current for its minor |
| AKS Istio add-on overview | https://learn.microsoft.com/en-us/azure/aks/istio-about | page updated 2026-11-20 | No ambient; blocked CRs `ProxyConfig`, `WorkloadEntry`, `WorkloadGroup`, `IstioOperator`, `WasmPlugin`; no automatic upgrades |
| AKS Istio add-on support policy | https://learn.microsoft.com/en-us/azure/aks/istio-support-policy | page updated 2026-10-27 | asm-1-29 (~Dec 2026), asm-1-30 (~Jan 2027), asm-1-31 (~Mar 2027) supported; no asm-1-32 yet; MSH-006 still correct |
| AKS Istio MeshConfig | https://learn.microsoft.com/en-us/azure/aks/istio-meshconfig | page updated 2025-08-23 | `pathNormalization`, `meshMTLS`, `tlsDefaults` are "allowed" but not supported; unlisted fields blocked |
| AKS Istio Gateway API, egress, plug-in CA | https://learn.microsoft.com/en-us/azure/aks/istio-gateway-api, https://learn.microsoft.com/en-us/azure/aks/istio-deploy-egress, https://learn.microsoft.com/en-us/azure/aks/istio-plugin-ca | updated 2026-09-14, 2026-06-25, 2025-11-26 | Gateway API needs asm-1-26+; egress gateway not on Pod Subnet clusters; plug-in CA through Key Vault with an offline root |
| Kubernetes Pod Security Standards and Admission | https://kubernetes.io/docs/concepts/security/pod-security-standards/, https://kubernetes.io/docs/concepts/security/pod-security-admission/ | v1.37 docs, `kubernetes/website` commit `38552b318453` | Restricted: non-root, drop ALL but `NET_BIND_SERVICE`, explicit seccomp, `Unconfined` prohibited; `audit` and `warn` modes |
| Kubernetes Network Policies | https://kubernetes.io/docs/concepts/services-networking/network-policies/ | same commit | No policy means all allowed; no effect without an enforcing CNI; default-deny egress also blocks DNS |
| Kubernetes RBAC Good Practices | https://kubernetes.io/docs/concepts/security/rbac-good-practices/ | same commit | `list` and `watch` reveal Secrets; workload creation, `escalate`, `bind`, `impersonate`, `nodes/proxy`, `serviceaccounts/token`, CSR approval and webhook configuration are escalation paths |
| Kubernetes Secrets good practices, encryption at rest, KMS | https://kubernetes.io/docs/concepts/security/secrets-good-practices/, https://kubernetes.io/docs/tasks/administer-cluster/encrypt-data/ | same commit | Secrets unencrypted in etcd by default; `identity` gives no confidentiality; KMS v2 stable |
| Kubernetes Security Checklist and Application Security Checklist | https://kubernetes.io/docs/concepts/security/security-checklist/, https://kubernetes.io/docs/concepts/security/application-security-checklist/ | same commit | Default-deny policies per namespace; metadata API filtered; tokens not mounted unless needed; bound tokens; Secrets encrypted at rest; image signing; `readOnlyRootFilesystem` |
| Kubernetes Service Accounts, Securing a Cluster, Auditing | https://kubernetes.io/docs/concepts/security/service-accounts/, https://kubernetes.io/docs/tasks/administer-cluster/securing-a-cluster/ | same commit | `automountServiceAccountToken: false`; enable and protect audit logging |
| CIS Kubernetes Benchmark 1.12 section 5 (as encoded by kube-bench) | https://github.com/aquasecurity/kube-bench/blob/main/cfg/cis-1.12/policies.yaml | commit `f1807bb192d8` (kube-bench v0.16.0) | 5.1.1 to 5.1.13 RBAC and service accounts; 5.2 pod security; 5.3 NetworkPolicy; 5.4 secrets as files and external stores; 5.5 image provenance; 5.6 namespaces, seccomp, securityContext. The benchmark PDF itself was not read |
| NSA/CISA Kubernetes Hardening Guide v1.2 | https://media.defense.gov/2022/Aug/29/2003066362/-1/-1/0/CTR_KUBERNETES_HARDENING_GUIDANCE_1.2_20220829.PDF | v1.2, August 2022 | Not read: the PDF refused automated fetches (HTTP 403). No rule cites it; see BACKLOG |
| CNCF Cloud Native Security Whitepaper v2 | https://github.com/cncf/tag-security/blob/main/community/resources/security-whitepaper/v2/cloud-native-security-whitepaper.md | commit `991de0cbac72` | Architecture guidance only (workload integrity, segmentation); no numbered controls, so no rule cites it |
| Gateway API releases and security model | https://gateway-api.sigs.k8s.io/docs/concepts/security/ | v1.7.0 (2026-10-29) | BackendTLSPolicy standard since v1.4.0; frontend client-certificate validation standard since v1.5.0; ReferenceGrant guards cross-namespace references; role separation by RBAC |
| agentgateway JWT, authorization, MCP, TLS, rate limits, access logs | https://agentgateway.dev/docs/kubernetes/latest/documentation/security/ | v1.7.0 (2026-10-27), `agentgateway/website` commit `59af5f8b6e9e` | `Strict` JWT, `Optional` and `Permissive` fail open; remote JWKS recommended; `Deny` not recommended, prefer `Allow` or `Require`; MCP tool filtering; frontend TLS 1.2 or 1.3; local limits are per replica; token budgets; CEL-filtered access logs |
| agentgateway repository | https://github.com/agentgateway/agentgateway/tree/v1.7.0 | tag commit `26f5aebe99a3` | `rbac.go`: "prefer `Allow` or `Require`"; SECURITY.md: user-written CEL outcomes are the user's responsibility |
| kagent repository and docs | https://github.com/kagent-dev/kagent/tree/v1.0.1 | v1.0.1 (2026-11-12), tag commit `558e3d761d8e`; newer v0.10.7 is the 0.10 line | Controller auth default `insecure` with `NoopAuthorizer`; `trusted-proxy` does not verify signatures; credential injection covers ModelConfig API keys; `tokenPassthrough`; `requireApproval` per binding; `tls.disableVerify`. kagent.dev has no security page |
| Agent Substrate repository | https://github.com/agent-substrate/substrate/tree/v1.0.1 | v1.0.1 (2026-11-20), tag commit `20778a6dbb01` | gVisor or microVM sandbox mandatory; workers run as root with `SYS_ADMIN` and `NET_ADMIN` and `Unconfined` seccomp; images pinned by digest; default-deny ingress for ate-system and worker pools; bootstrap owners not `ate-client` outside development |
| OWASP Top 10 for LLM Applications 2025 | https://genai.owasp.org/llmrisk/llm062025-excessive-agency/ (and LLM01, 02, 03, 05, 07, 10) | 2025 edition | Least-privilege extensions, human approval for high-impact actions, downstream authorization, rate limiting, logging, supply-chain integrity |
| OWASP Top 10 for Agentic Applications 2026 | https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/ | published 2025-12-09 | ASI01 to ASI10 titles only; the mitigations PDF was not read |
| OWASP MCP Top 10 | https://owasp.org/www-project-mcp-top-10/ | beta | MCP01 token mismanagement, MCP02 scope creep, MCP08 lack of audit, MCP09 shadow servers (titles only) |
| OWASP AI Agent Security Cheat Sheet | https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html | no version shown | Minimum tools, approval for irreversible actions, log all tool calls, memory isolation, trust boundaries between agents |
| MCP specification 2026-07-28, authorization | https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations | `modelcontextprotocol/modelcontextprotocol` commit `bd5bc16fb0b4` | Servers accept only tokens issued for them; "MUST NOT pass through the token it received"; audience validation |

## Gap table: existing rules against upstream

Verdicts: agrees, stricter upstream (upstream asks for more; the rule was tightened), missing here (added as a new
rule), wrong here (corrected).

| Rule | Verdict | Upstream finding | Change |
| --- | --- | --- | --- |
| PUB-001 | agrees | Kubernetes Secrets good practices: do not share Secret manifests | none |
| REP-001 | agrees | Agent Skills specification unchanged | none |
| SEC-001 | agrees | Kubernetes: external stores, base64 is not encryption | Scope of what the checks see stated; at-rest moved to ENC-010 |
| SEC-002 | agrees | kagent: empty list exposes every tool; OWASP LLM06 | Reviewer compares with the review record |
| SEC-003 | stricter upstream | agentgateway 1.7.0 adds `Require` and recommends `Allow` or `Require` | `Require` allowed; `Deny` checked when the policy is in the set |
| SEC-004 | agrees | kagent: "ModelConfig API keys ... into pinned destination-scoped bindings" | Source extended |
| SEC-005 | agrees | agentgateway: inline key least secure | Inline `key` checked when the policy is in the set |
| SEC-006 | stricter upstream | Substrate T-01 default-deny ingress for worker pools; Kubernetes: default deny per namespace | Tool-server namespaces included; ingress and egress allow lists separated |
| SEC-007 | agrees | Substrate per-actor SPIFFE identity; kagent namespace sharing boundary | none; checkability gap in BACKLOG |
| SEC-008 | stricter upstream | agentgateway validates iss, aud, exp, nbf; `Optional` and `Permissive` fail open; remote JWKS recommended | Issuer, JWKS, time claims and modes added; modes checked |
| SEC-009 | agrees | kagent 1.0.1 documents the `insecure` default | Now also `upstream-recommended` with the kagent citation; authentication split out to SEC-017 |
| SEC-010 | wrong here | Substrate workers run as root with `SYS_ADMIN`, `NET_ADMIN` and `Unconfined` seccomp, which Restricted and Baseline reject | Exception made explicit with owner, expiry and compensating controls; the template conflict is in BACKLOG |
| SEC-011 | stricter upstream | RBAC good practices and CIS 5.1: Secret reads, token creation, `nodes/proxy`, exec, CSR approval, webhooks | Added to MUST and to the check; `cluster-admin` never |
| MSH-001 | agrees | Istio: proxies permissive by default; migrate to STRICT | none |
| MSH-002 | agrees | Istio: default deny, `ALLOW` with positive matching | none |
| MSH-003 | agrees | Istio: `principals` need mTLS | none |
| MSH-004 | agrees | AKS add-on still has no ambient (page 2026-11-20) | none |
| MSH-005 | agrees | AKS: revision label required | none |
| MSH-006 | agrees | asm-1-29 to asm-1-31 supported; no asm-1-32; Istio 1.31.4 is patched | none |
| MSH-007 | agrees | Istio: `REGISTRY_ONLY` best-effort | none |
| MSH-008 | agrees | Substrate workers are not mesh workloads | none |
| ENC-001 to ENC-006 | agrees | Review method; Kubernetes and Istio give no contrary guidance | none |
| ENC-007 | agrees | agentgateway frontend TLS accepts only 1.2 and 1.3; Gateway API client-cert validation standard | none |
| ENC-008 | agrees | Istio STRICT mTLS | none |
| ENC-009 | stricter upstream | kagent ModelConfig and RemoteMCPServer expose `tls.disableVerify`; Istio DestinationRule needs CA and SANs | `disableVerify` checked; Istio origination is MSH-010 |
| MAN-001 to MAN-003 | agrees | kagent and Substrate v1.0.1 still the newest stable pins | none |
| MAP-001 to MAP-005 | agrees | No upstream change | none |
| NAM-001 to NAM-011 | agrees | Bundle convention approved by David on 27 Nov 2026. This is a local standard | none |

## Rules added

| Rule | Subject | Check | Status |
| --- | --- | --- | --- |
| SEC-012 | No caller-token passthrough | `tools/check_manifests.py` | upstream-recommended, work-unverified |
| SEC-013 | Images pinned by digest | `tools/check_manifests.py`, `tools/check_schema.py` | upstream-recommended, work-unverified |
| SEC-014 | High-impact tools need human approval | Reviewer | upstream-recommended, work-unverified |
| SEC-015 | Request and token limits at the gateway | Reviewer | upstream-recommended, work-unverified |
| SEC-016 | Tool and model calls are logged | Reviewer | upstream-recommended, work-unverified |
| SEC-017 | The kagent controller authenticates callers | Reviewer | upstream-recommended, work-unverified |
| SEC-018 | Agents cannot change agent configuration | `tools/check_manifests.py` | upstream-recommended, work-unverified |
| MSH-009 | Request authentication is paired with a token requirement | `tools/check_manifests.py` | upstream-recommended, work-unverified |
| MSH-010 | Istio TLS origination verifies the server | `tools/check_manifests.py` | upstream-recommended, work-unverified |
| ENC-010 | Secrets at rest reported apart from transit | Reviewer | upstream-recommended, work-unverified |

None of the new rules is lab-proven. Each new check has a bad fixture under `tests/fixtures/manifests/bad/` and the
probes in `tests/test_check_manifests.py`.

## External review findings (Kimi), verified

Each finding was checked against the upstream source before it was accepted.

| Finding | Decision | Why |
| --- | --- | --- |
| SEC-004 lists `ModelConfig.apiKeySecret` without proof of gateway injection | Rejected | kagent v1.0.1 `credential-injection.md`: "The runtime compiler turns ModelConfig API keys ... into pinned destination-scoped bindings"; the quote is now in the source |
| SEC-003 and SEC-005 "no manifest check" is wrong | Accepted in part | `AgentgatewayPolicy` is a CR, so a set that holds one is now checked; the policy usually sits in the gateway namespace outside the agent set, so the reviewer keeps the rest |
| SEC-003 omits `Require` | Accepted | `rbac.go` at v1.7.0: "prefer `Allow` or `Require`" |
| SEC-006 and SEC-009 "lab-proven" overstates | Accepted in part | The label means a dated lab receipt (rules/README.md) and the evidence lines already name the older versions; the preamble now says so. A split status vocabulary would change every rule file and the check, so it is in BACKLOG |
| SEC-009 self-sourced insecure default | Accepted | Now cited to kagent v1.0.1 `oidc-proxy-authentication.md`; authentication is the new SEC-017 |
| SEC-001 claims more than the checks see | Accepted | Scope stated in the MUST |
| SEC-002 "needs" is judgement | Accepted in part | Reviewer compares with the review record; equality with a record needs a record format (BACKLOG) |
| SEC-007 untestable | Accepted as a gap | No two-agent identity check yet; recorded in BACKLOG |
| SEC-009 "listed platform callers" has no list | Accepted | The list is the controller namespace's NetworkPolicy and mesh ALLOW policy |
| SEC-010 exception has no register | Accepted | Owner, reason, expiry and compensating controls required; upstream confirms workers cannot meet Restricted |
| SEC-011 unbounded escape hatch | Accepted | `cluster-admin` never; other exceptions need reason, owner and expiry |
| SEC-006 `<GATEWAY_ORIGIN>` undefined | Rejected | Placeholders are defined in BUNDLE.md; the check accepts any placeholder by design |
| SEC-006 DNS listed under ingress | Accepted | Ingress and egress allow lists separated |
| Status vocabulary split (target versus prior) | Rejected for now | The `Lab evidence` field already carries the versions; BACKLOG |
| Missing: `tokenPassthrough` | Accepted | SEC-012 |
| Missing: CRD write RBAC | Accepted | SEC-018 |
| Missing: audit logging | Accepted | SEC-016 |
| Missing: admission enforcement on the cluster | Accepted as a gap | Needs the Kyverno policy set from the lab bundle ported and tested; BACKLOG |
| Missing: JWT hardening | Accepted | SEC-008 extended |
| Missing: rate limits, human approval | Accepted | SEC-015, SEC-014 |
| Missing: output filtering | Rejected as a rule | Guardrails inspect content but are not an authorization boundary; covered by SEC-003 and SEC-014 |
| Missing: supply chain | Accepted | SEC-013 |
| Missing: Secrets at rest and rotation | Accepted in part | ENC-010 for at rest; rotation cadence in BACKLOG |
| Missing: tool-server NetworkPolicy | Accepted | SEC-006 scope |
| Missing: egress origin TLS, `insecureSkipVerify` | Accepted | ENC-009 `disableVerify` check and MSH-010 |

The critique stopped at ENC-001. The ENC and MSH rules were reviewed against the same sources (rows above): ENC-009 and
the Istio TLS-origination and request-authentication gaps were the only changes needed.

## Upstream guidance not adopted as rules

- Istio path normalization and host matching for path-based authorization policies: no agent policy here matches paths;
  on the AKS add-on `pathNormalization` is allowed but not supported. BACKLOG.
- `automountServiceAccountToken: false`, `readOnlyRootFilesystem` and cloud metadata filtering: agent pods are created by
  kagent and Substrate, whose CRDs expose no pod spec; tool-server Deployments are not in the agent set. BACKLOG.
- Substrate `ateapi.authz.bootstrapOwners`: a platform install setting outside the agent set. BACKLOG.
