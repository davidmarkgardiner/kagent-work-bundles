# Pinned CRD schemas

The OpenAPI v3 schemas of the kagent 1.0.1 and Agent Substrate 1.0.1 custom resources, committed so that
[`tools/check_schema.py`](../tools/check_schema.py) can validate manifests offline (rule
[MAN-001](../rules/manifests.md#man-001-manifests-validate-against-the-pinned-crd-schemas)). Specialists: Upstream
researcher; kagent, Substrate and agentgateway.

## Provenance

Both files were checked 2026-11-27.

| File | Upstream | Tag and commit | Source path |
| --- | --- | --- | --- |
| [`kagent-v1.0.1.json`](kagent-v1.0.1.json) | `https://github.com/kagent-dev/kagent`, release https://github.com/kagent-dev/kagent/releases/tag/v1.0.1 | `v1.0.1`, `558e3d761d8ed2b0d23bfef1867a9d1915210121` | `helm/kagent-crds/templates/` (the source of the released `kagent-crds` chart) |
| [`substrate-v1.0.1.json`](substrate-v1.0.1.json) | `https://github.com/agent-substrate/substrate`, release https://github.com/agent-substrate/substrate/releases/tag/v1.0.1 | `v1.0.1`, `20778a6dbb01f13024642851bb592bf67c9fec05` | `manifests/ate-install/generated/` (the upstream repository has no Helm chart at the tag) |

Each file also records every source file with its SHA-256 and size.

## Transform

Both files name it in their `transform` field:

> openAPIV3Schema of each CRD version, every schema-node 'description' key removed; nothing else changed

Descriptions were dropped because validation does not use them, and one holds a
cloud-provider example hostname that the public-safety check refuses. A property that is itself named `description` is
kept.

## Why there is no SandboxAgent

kagent 1.0.1 has no `SandboxAgent` CRD. An `Agent` runs in a Substrate actor through its `Harness`.

## Refreshing a pin

A new release means a new file and a new entry in [`versions.lock.json`](../versions.lock.json), never an edit in place.
Then point `SCHEMA_FILES` in `tools/check_schema.py` at the new file and run `bash scripts/verify.sh`: a test fails when a
schema uses a keyword or format the validator does not know.

The `kagent-v0.9.0-projection.json` is a deliberately narrow structural projection of the
[Agent](https://github.com/kagent-dev/kagent/blob/v0.9.0/go/api/v1alpha2/agent_types.go),
[ModelConfig](https://github.com/kagent-dev/kagent/blob/v0.9.0/go/api/v1alpha2/modelconfig_types.go)
and [RemoteMCPServer](https://github.com/kagent-dev/kagent/blob/v0.9.0/go/api/v1alpha2/remotemcpserver_types.go)
types, tag v0.9.0, checked 2026-11-27. It covers only the fields used by the 0.9 reference;
unknown relevant fields are rejected. It is not a full CRD schema and evaluates no CEL.
