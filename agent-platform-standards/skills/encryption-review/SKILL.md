---
name: encryption-review
description: "Use when you review or report how agent traffic is encrypted in transit"
---

# Encryption review

The rules are in [rules/encryption.md](../../rules/encryption.md). Nothing here is shown on the work cluster.

## Boundaries

This review is read-only.

- Never change, restart, deploy, port-forward or send traffic to any cluster.
- Never run packet captures or negative tests without separate authority. That authority covers only those two; every
  other boundary here still applies.
- Never read or print Secret data, tokens, prompts or tool results.
- If the target cannot be identified, stop and report `UNKNOWN` (ENC-003).
- Lab results are never work evidence (ENC-006).

## Steps

1. Map the real path, one row per actual connection and direction, and list every hop (ENC-001):
   - H1 application or caller to load balancer or ingress
   - H2 ingress to gateway
   - H3 gateway to agent or controller
   - H4 agent to gateway (tool route)
   - H5 gateway to MCP server
   - H6 MCP server to its backend (one row per backend)
   - H7 agent to model gateway
   - H8 model gateway to model provider
   - H9 agent to agent (A2A)
   - H10 identity, token and telemetry connections (one row per path)

2. Per hop, collect effective configuration and existing runtime observation separately, each with its source and time
   (ENC-002).

3. Give separate statuses for encryption, validation of the peer and its certificate, and plaintext rejection (ENC-004).

4. Name every termination and re-origination point and what plaintext is exposed there, including what telemetry can
   retain. Report storage encryption and retention apart from transit (ENC-005), including whether Secrets are
   encrypted at rest with a provider other than `identity` (ENC-010).

5. Apply the hop rules:
   - ENC-007: caller to gateway over HTTPS that the caller validates.
   - ENC-008: gateway to in-cluster backends over mesh mTLS to a STRICT destination (`MSH-001`), or validated TLS.
   - ENC-009: gateway-originated TLS validates the backend hostname and CA. Until proven, report the Substrate egress to
     model gateway hop as an open gap. A ModelConfig or RemoteMCPServer with `tls.disableVerify: true` fails it.

6. Set each status from this vocabulary, and leave gaps `UNKNOWN` with the next check that would close them (ENC-003):
   - `OBSERVED`: an attributable runtime observation.
   - `CONFIGURED / EXPECTED`: configuration supports the claim, but no runtime observation was found.
   - `PLAINTEXT CONFIRMED`: affirmative evidence of plaintext.
   - `UNKNOWN`: insufficient evidence.
   - `NOT APPLICABLE`: the path does not exist.

## Reading Istio evidence

- `PERMISSIVE` accepts plaintext.
- A `STRICT` policy is configuration, not an observation of a connection (MSH-001).

## Report

Fill in [REPORT-TEMPLATE.md](REPORT-TEMPLATE.md).
