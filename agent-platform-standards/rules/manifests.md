# Manifest rules

These rules cover the Kubernetes manifests of an agent set. Nothing here is shown on the work cluster. The offline schema
check is described in [`docs/FACTORY.md`](../docs/FACTORY.md#schema-check), and the pinned schemas in
[`schemas/README.md`](../schemas/README.md).

## MAN-001: Manifests validate against the pinned CRD schemas

- **MUST:** Every manifest document in group `api.kagent.dev` or `ate.dev` MUST use a kind and version that exist in kagent v1.0.1 or Substrate v1.0.1 and MUST validate against that CRD's OpenAPI v3 schema, with no field the schema does not declare.
- **Why:** The API server prunes or, under strict field validation, refuses unknown fields, so a misspelt security field would otherwise be silently dropped. CEL rules are not evaluated offline and stay with the reviewer.
- **Check:** `tools/check_schema.py` (the `schema` check in `tools/check_bundle.py`); CEL rules: Reviewer: kagent, Substrate and agentgateway
- **Status:** upstream-recommended, work-unverified
- **Source:** kagent v1.0.1 `kagent-crds` chart source, https://github.com/kagent-dev/kagent/tree/v1.0.1/helm/kagent-crds/templates, tag commit `558e3d761d8e`, checked 2026-11-27. Agent Substrate v1.0.1 install manifests, https://github.com/agent-substrate/substrate/tree/v1.0.1/manifests/ate-install/generated, tag commit `20778a6dbb01`, checked 2026-11-27. Kubernetes "Extend the Kubernetes API with CustomResourceDefinitions", https://kubernetes.io/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions/, Kubernetes v1.37 documentation, checked 2026-11-27 (paraphrase: custom resources are validated by the CRD's OpenAPI v3 schema; unknown fields are pruned before being persisted unless `x-kubernetes-preserve-unknown-fields` is set; validation rules are written in CEL). Kubernetes "Kubernetes API Concepts", field validation, https://kubernetes.io/docs/reference/using-api/api-concepts/, `kubernetes/website` commit `f530cacdc1e6`, checked 2026-11-27 (paraphrase: `Strict` rejects a request with unknown or duplicate fields with 400 Bad Request, and kubectl's default `--validate=true` means strict server-side field validation).
- **Specialist:** kagent, Substrate and agentgateway; Upstream researcher

## MAN-002: Required metadata and labels

- **MUST:** Every manifest document MUST have a non-empty `metadata.name`, a namespaced document MUST have a non-empty `metadata.namespace`, and every document MUST carry non-empty labels `app.kubernetes.io/name` and `app.kubernetes.io/part-of`.
- **Why:** The recommended labels let tools other than kubectl group and manage an application's objects. The agent map (M3) groups an agent's objects by `app.kubernetes.io/part-of`.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: GitOps and naming for what it cannot see
- **Status:** upstream-recommended, work-unverified
- **Source:** Kubernetes "Recommended Labels", https://kubernetes.io/docs/concepts/overview/working-with-objects/common-labels/, Kubernetes v1.37 documentation, `kubernetes/website` commit `4e973d44ba65`, checked 2026-11-27 (paraphrase: the `app.kubernetes.io` labels are recommended, not required by core tooling, and help tools other than kubectl manage applications; `name` is the application's name and `part-of` the higher-level application it belongs to).
- **Specialist:** GitOps and naming

## MAN-003: An agent set is complete and its references resolve

- **MUST:** An agent directory MUST hold exactly one `Namespace`, with every namespaced document in that namespace, and every Agent `harnessRef`, inline `modelConfig`, `tools[].mcp.server` and `egressPolicyRefs[]` entry, and every Harness `substrate.workerPoolRef`, MUST name a document of the right kind in the same directory.
- **Why:** `harnessRef` and inline template references are namespace-local, and a missing WorkerPool stops the agent's revision being prepared.
- **Check:** `tools/check_manifests.py` (the `manifests` check in `tools/check_bundle.py`); Reviewer: GitOps and naming for what it cannot see
- **Status:** upstream-recommended, work-unverified
- **Source:** kagent v1.0.1, https://github.com/kagent-dev/kagent/tree/v1.0.1, tag commit `558e3d761d8e`, checked 2026-11-27 (`docs/architecture/cross-namespace-references.md`: "Inline templates use the Agent namespace." "Agent-to-Harness and Agent-to-AgentTemplate references remain local"; `docs/architecture/configuration-and-compilation.md`: "the controller resolves `spec.substrate.workerPoolRef` in the Agent namespace", "A missing WorkerPool reports `WorkerPoolNotFound`"; "`harnessRef` is namespace-local").
- **Specialist:** kagent, Substrate and agentgateway; GitOps and naming
