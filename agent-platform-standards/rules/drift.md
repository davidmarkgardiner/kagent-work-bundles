# Drift analysis

## DRF-001: Scoped GitOps declarations match the TEST inventory

- **MUST:** An audit that claims TEST declaration alignment MUST compare the rendered GitOps resources against a complete read of the watched APIs under the approved scope, and flag missing, unexpected and changed declarations.
- **Check:** `tools/drift/drift.py` with approved inputs and an authorized TEST-only context.
- **Status:** work-unverified
- **Source:** Kubernetes API concepts, https://kubernetes.io/docs/reference/using-api/api-concepts/ (v1.37, checked 2026-11-27), list responses and continuation; Kubernetes object spec and status, https://kubernetes.io/docs/concepts/overview/working-with-objects/ (v1.37, checked 2026-11-27), desired spec versus controller-reported status. The reconciliation scope and nonzero gap result are bundle decisions.
- **Specialist:** GitOps and naming
