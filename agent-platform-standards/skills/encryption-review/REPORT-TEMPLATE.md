# Encryption review report

Blank template for the [`encryption-review` skill](SKILL.md). The rules are in
[rules/encryption.md](../../rules/encryption.md).

## Header

- Target: `<TARGET>`
- Collection time: `<COLLECTION_TIME>`
- Scope: `<SCOPE>`
- Versions: `<COMPONENT_VERSIONS>`
- Access limits: `<ACCESS_LIMITS>`

## Executive summary

- Observed encrypted: Pending
- Configured or expected: Pending
- Plaintext confirmed: Pending
- Unknowns: Pending

## Connections

The rows below are a blank template, not observations. Add one row per actual connection and direction, callbacks
included, one per backend for H6 and one per path for H10. Mark a hop that does not exist `NOT APPLICABLE`; never remove
it. Statuses: `OBSERVED`, `CONFIGURED / EXPECTED`, `PLAINTEXT CONFIRMED`, `UNKNOWN`, `NOT APPLICABLE`.

| Hop | Source to destination | Purpose and port | App protocol | TLS termination and re-origination | Encryption status | Peer validation status | Plaintext rejection status | Effective configuration evidence | Runtime observation and time | Owner and next check |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H1 | application or caller to load balancer or ingress | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H2 | ingress to gateway | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H3 | gateway to agent or controller | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H4 | agent to gateway (tool route) | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H5 | gateway to MCP server | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H6 | MCP server to its backend (one row per backend) | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H7 | agent to model gateway | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H8 | model gateway to model provider | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H9 | agent to agent (A2A) | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
| H10 | identity, token and telemetry connections (one row per path) | Pending | Pending | Pending | UNKNOWN | UNKNOWN | UNKNOWN | Pending | Pending | Pending |
