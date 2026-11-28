# Encryption and transport rules

These rules say how to review and report transit encryption hop by hop, keep configured and observed evidence apart and
leave unknowns unknown. `ENC-001` to `ENC-006` govern a review, and `ENC-007` to `ENC-009` govern the hops. Nothing here is
shown on the work cluster. The `2026-11-27` date in each `Source` and lab citation is that of the planning read recorded in
`the task file`; the pages and receipts were not fetched
again when the rules were written.

## ENC-001: One row per actual connection

- **MUST:** An encryption review MUST report one row per actual connection and direction, callbacks included, covering the hop list H1 to H10 (H1 application or caller to load balancer or ingress; H2 ingress to gateway; H3 gateway to agent or controller; H4 agent to gateway (tool route); H5 gateway to MCP server; H6 MCP server to its backend (one row per backend); H7 agent to model gateway; H8 model gateway to model provider; H9 agent to agent (A2A); H10 identity, token and telemetry connections (one row per path)); a hop that does not exist is `NOT APPLICABLE`, never left out.
- **Why:** A review has to map the real path, with distinct outbound and callback paths getting their own rows.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("Complete one row per actual connection, including distinct outbound and callback paths when applicable.").
- **Lab evidence:** not proven: a review method, not a runtime control; no lab receipt applies.
- **Specialist:** Kubernetes security and encryption

## ENC-002: Configured and observed kept apart

- **MUST:** Each row MUST record effective configuration evidence and existing runtime observation in separate fields, each with its source and time; `OBSERVED` needs an attributable runtime observation, and configuration alone gives at most `CONFIGURED / EXPECTED`. Each status is one of `OBSERVED`, `CONFIGURED / EXPECTED`, `PLAINTEXT CONFIRMED`, `UNKNOWN` or `NOT APPLICABLE`.
- **Why:** Configuration that supports a claim is not the same as an attributable runtime observation of it.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("Use OBSERVED for an attributable runtime observation; CONFIGURED / EXPECTED where configuration supports the claim but no runtime observation was found; PLAINTEXT CONFIRMED only with affirmative evidence; UNKNOWN for insufficient evidence; and NOT APPLICABLE only when the path does not exist.").
- **Lab evidence:** not proven: a review method, not a runtime control; no lab receipt applies.
- **Specialist:** Kubernetes security and encryption

## ENC-003: Unknown stays unknown

- **MUST:** Missing or inaccessible evidence MUST be reported `UNKNOWN` with the exact access or observation that would close it; `PLAINTEXT CONFIRMED` needs affirmative evidence, and an application `http://` URL alone proves neither plaintext nor encryption.
- **Why:** Missing evidence does not show a connection is unencrypted, and an `http://` URL may or may not be protected between proxies.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** upstream-recommended, work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("Do not infer an unencrypted connection solely from missing evidence."; "An application `http://` URL may be protected between participating Istio proxies. It does not prove the network hop is plaintext."); Istio "Mutual TLS Migration", https://istio.io/latest/docs/tasks/security/authentication/mtls-migration/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("When `PERMISSIVE` mode is enabled, a service can accept both plaintext and mutual TLS traffic").
- **Lab evidence:** not proven: a review method, not a runtime control; no lab receipt applies.
- **Specialist:** Kubernetes security and encryption

## ENC-004: Encryption, peer validation and plaintext rejection are separate findings

- **MUST:** Each row MUST give separate statuses for encryption, peer and certificate validation, and plaintext rejection; a JWT, workload identity, NetworkPolicy, private endpoint, port 443, VirtualService, `Ready` status or successful authorization MUST NOT be counted as encryption evidence.
- **Why:** A connection may need each status separately, and access controls or a successful authorization do not independently prove transport encryption.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** upstream-recommended, work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("A connection may need separate statuses for encryption, peer validation and plaintext rejection."; "Private networking, NetworkPolicy, JWTs, OAuth, port 443 and successful authorisation do not independently prove transport encryption."); Istio "Mutual TLS Migration", https://istio.io/latest/docs/tasks/security/authentication/mtls-migration/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 ("no authentication or authorization checks will be performed for plaintext traffic by default.").
- **Lab evidence:** not proven: a review method, not a runtime control; no lab receipt applies.
- **Specialist:** Kubernetes security and encryption

## ENC-005: Termination points and plaintext exposure named

- **MUST:** Every TLS termination and re-origination point MUST be named, with what can read plaintext there and whether telemetry there can retain prompts, tool output or tokens; transit encryption is reported apart from storage encryption and retention.
- **Why:** A terminating component can access plaintext, and tool output can reach a scope that exports more content.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("TLS termination means the terminating component can access plaintext."); Bundle `agentgateway-1-7-upgrade` release changes, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agentgateway-1-7-upgrade/RELEASE-CHANGES.md, commit `7a0401b6d676` (directory last changed `a3fe4ec2972c`), checked 2026-11-27 ("Tool output joins default vendor guardrail scope, potentially exporting more content.").
- **Lab evidence:** not proven: a review method, not a runtime control; no lab receipt applies.
- **Specialist:** Kubernetes security and encryption

## ENC-006: Lab results never stand in for work evidence

- **MUST:** A lab receipt, diagram, documentation page, `Ready` status or authenticated response MUST NOT be reported as evidence for a work-cluster hop; any lab result quoted is labelled with the lab and its versions.
- **Why:** None of these is workplace transport evidence, and a lab covers only what it tested.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("Never substitute a lab result, documentation, a `Ready` status or an authenticated response for workplace transport evidence."); Bundle `agent-security-lab` receipt, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit `7a0401b6d676`, receipt dated 2026-11-25, checked 2026-11-27 (lab scope limits: no MCP call, ingress test, certificate rotation or controller plaintext denial was tested).
- **Lab evidence:** not proven: a review method, not a runtime control; no lab receipt applies.
- **Specialist:** Kubernetes security and encryption

## ENC-007: Caller to gateway over validated TLS

- **MUST:** The caller to gateway hop (H2 or H3) MUST use HTTPS where the caller validates the gateway certificate chain and hostname, so an unrelated CA fails.
- **Why:** Peer validation is a finding of its own, so HTTPS has to come with the caller checking the gateway certificate.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** lab-proven, work-unverified
- **Source:** Bundle `agent-traffic-encryption-review`, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-traffic-encryption-review/WORK-AGENT-REVIEW.md, commit `7a0401b6d676` (directory last changed `0acdb6fe0ff8`), checked 2026-11-27 ("A connection may need separate statuses for encryption, peer validation and plaintext rejection."); Bundle `agent-security-lab` receipt, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit `7a0401b6d676`, receipt dated 2026-11-25, checked 2026-11-27 (caller to gateway HTTPS with a validated lab certificate, and an unrelated CA failing).
- **Lab evidence:** proven: on 2026-11-27 again, on the factory lab (evidence/mesh-tls.md), both lab gateways serve HTTPS from a lab CA kept only as an in-cluster Secret; `curl --cacert` verified TLS 1.3 and the name, a wrong CA and a wrong name failed (`curl-60`), plain HTTP to the HTTPS port was refused and the HTTP listener only redirected. Earlier: a caller validated the gateway's lab certificate and hostname, and a client trusting an unrelated CA failed verification (kind, Kubernetes 1.37.0, kagent 1.0.1, agentgateway 1.7.0). (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Specialist:** Kubernetes security and encryption

## ENC-008: Gateway to in-cluster backends over STRICT mesh mTLS

- **MUST:** Gateway to agent, controller or in-cluster tool and model hops MUST be mesh mTLS to a STRICT destination (`MSH-001`) whose `ALLOW` policy names the gateway identity (`MSH-003`), or TLS with validation per ENC-009.
- **Why:** Under `STRICT` the connection is an mTLS tunnel in which a client certificate must be presented.
- **Check:** Reviewer: Istio and mesh
- **Status:** upstream-recommended, lab-proven, work-unverified
- **Source:** Istio API PeerAuthentication reference, https://istio.io/latest/docs/reference/config/security/peer_authentication/, `istio/api` `release-1.32`, commit `97748e4cb005`, checked 2026-11-27 (`STRICT` "Connection is an mTLS tunnel (TLS with client cert must be presented)"); Bundle `agent-security-lab` receipt, https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit `7a0401b6d676`, receipt dated 2026-11-25, checked 2026-11-27 (mTLS telemetry for gateway to controller and gateway to fixture under STRICT).
- **Lab evidence:** proven: on 2026-11-27 again, on the factory lab (evidence/mesh-tls.md), for gateway to agent (`uk8s-hello`) and gateway to both MCP tool servers: destination sidecar counters showed `mutual_tls` for the gateway identity; not for gateway to kagent controller (the controller is outside the mesh there, plain HTTP) or the JWKS fetch by the agentgateway controller (plain HTTP). Earlier: destination-side telemetry showed mTLS for the exact gateway and destination identities on the gateway to controller and gateway to test model hops, under STRICT (kind, Kubernetes 1.37.0, kagent 1.0.1, agentgateway 1.7.0, open-source Istio 1.31.4). (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Specialist:** Istio and mesh

## ENC-009: Gateway-originated TLS validates the backend

- **MUST:** When the gateway or the Substrate egress gateway originates TLS to a backend outside the mesh (model provider, external MCP server, model gateway), it MUST validate the backend hostname and CA (`BackendTLSPolicy` `validation.hostname` and `validation.caCertificateRefs`, or `AgentgatewayPolicy` `tls.caCertificateRefs`); until proven, the Substrate egress to model gateway hop is reported as an open gap. A `ModelConfig` or `RemoteMCPServer` MUST NOT set `tls.disableVerify: true`, and Istio TLS origination follows `MSH-010`.
- **Why:** A component that originates TLS has to be configured to verify the backend it connects to.
- **Check:** `tools/check_manifests.py` (`tls.disableVerify` on ModelConfig and RemoteMCPServer); Reviewer: kagent, Substrate and agentgateway for the gateway's validation settings
- **Status:** upstream-recommended, work-unverified
- **Source:** agentgateway docs, https://agentgateway.dev/docs/kubernetes/latest/documentation/security/backendtls/, version 1.7.x, `agentgateway/website` commit `59af5f8b6e9e`, Gateway API pin v1.7.0 (`versions.lock.json`), checked 2026-11-27 (BackendTLSPolicy "is generally available in the standard channel of the Kubernetes Gateway API since version 1.4.0"; "In a BackendTLSPolicy, the CA certificate that verifies the backend must come from a Kubernetes ConfigMap"; CA certificates in Secrets use the AgentgatewayPolicy `tls.caCertificateRefs` instead); Istio "Security Best Practices", https://istio.io/latest/docs/ops/best-practices/security/, `istio/istio.io` `release-1.32`, commit `95dc19050591`, checked 2026-11-27 (section heading "Configure TLS verification in Destination Rule when using TLS origination"); kagent v1.0.1, https://github.com/kagent-dev/kagent/tree/v1.0.1, tag commit `558e3d761d8e`, checked 2026-11-27 (`docs/architecture/credential-injection.md`: "ModelConfig and RemoteMCPServer TLS settings currently expose only `disableVerify`, supported by the kagent compiler.").
- **Lab evidence:** not proven: in the lab the Substrate egress to model gateway hop used HTTP, and no lab tested gateway to provider or MCP server to backend TLS validation. (https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-security-lab/evidence/2026-11-25-home-lab.md, commit 7a0401b6d676, receipt dated 2026-11-25, checked 2026-11-27)
- **Specialist:** kagent, Substrate and agentgateway

## ENC-010: Secrets at rest reported apart from transit

- **MUST:** A review MUST report, as its own finding apart from the hop rows, whether the cluster encrypts Secrets at rest with a provider other than `identity` (for example KMS v2) and where gateway-injected credentials are stored; without evidence it is `UNKNOWN` (`ENC-003`), never assumed.
- **Why:** Secrets are stored unencrypted in etcd by default, and a gateway that injects credentials (`SEC-004`) concentrates them in Secrets it can read.
- **Check:** Reviewer: Kubernetes security and encryption
- **Status:** upstream-recommended, work-unverified
- **Source:** Kubernetes "Good practices for Kubernetes Secrets", https://kubernetes.io/docs/concepts/security/secrets-good-practices/, v1.37 documentation, `kubernetes/website` commit `38552b318453`, checked 2026-11-27 ("By default, Secret objects are stored unencrypted in etcd."); Kubernetes "Encrypting Confidential Data at Rest", https://kubernetes.io/docs/tasks/administer-cluster/encrypt-data/, same commit, checked 2026-11-27 ("the default `identity` provider does not provide any confidentiality protection."); Kubernetes "Security Checklist", https://kubernetes.io/docs/concepts/security/security-checklist/, same commit, checked 2026-11-27 (Secrets "encrypted at rest").
- **Lab evidence:** not proven: a review method; no lab receipt checked encryption at rest.
- **Specialist:** Kubernetes security and encryption
