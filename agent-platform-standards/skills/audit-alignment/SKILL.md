---
name: audit-alignment
description: Use when auditing rendered agent GitOps declarations for TEST alignment against bundle rules and an approved tool grant matrix.
---

# Audit alignment

1. Read [the drift tool instructions](../../tools/drift/README.md), the [rule index](../../rules/README.md)
   and the approved scope and grant matrix. Apply SEC-001, SEC-002, SEC-003, SEC-008, SEC-009,
   MSH-001, the naming rules (approved by David on 27 Nov 2026) and DRF-001.
2. Run the same check used by the fixtures, substituting the approved rendered manifests and matrix.
   Choose a fresh output directory outside the input directory.

   ```bash
   python3 -B tools/drift/drift.py '<RENDERED_GITOPS_DIR>' \
     --matrix '<APPROVED_MATRIX_JSON>' --out '<FRESH_REPORT_DIR>'
   ```

3. Read both `drift.json` and `drift.md`. Record the result, input scope and evidence limits. For
   every finding list the rule ID, severity, source, location and suggested change. Report exit 2
   as incomplete, including when earlier findings exist.
4. If an authorized TEST lab becomes available, follow the tool instructions for the read-only
   mode with a dedicated TEST-only kubeconfig and explicit approved context. Label the evidence
   **work-unverified**. Keep credential values and environment identifiers out of the summary.

Specialists: GitOps and naming, Kubernetes security and encryption, Istio and mesh, and kagent,
Substrate and agentgateway. Control sources and checked versions are in the tool's control table.
Skill format follows REP-001 and the [Agent Skills specification](https://agentskills.io/specification),
commit `83021e2be457`, checked 2026-11-27.
