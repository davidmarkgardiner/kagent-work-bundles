---
name: gap-analysis
description: Use when turning agent GitOps alignment findings into prioritized changes and explicit TEST evidence gaps.
---

# Gap analysis

1. Run [audit-alignment](../audit-alignment/SKILL.md) with the same scope and approved inputs.
   Read the rule index and the two generated reports. If the audit is incomplete, include the
   collection or input blocker in the analysis.
2. Group the findings by rule and severity and cite each rule's source and status in the bundle.
   List the affected declarations using the report's locations. For each group propose the
   smallest change consistent with the rule, including the relevant specialist.
3. For SEC-008 use the route and its direct JWT policy. For MSH-001 check the baseline and
   overrides together. For SEC-009 review additive sources and backend exposure. For SEC-002
   and SEC-003 reconcile the agent and backend with the approved matrix. Review any DRF-001
   change alongside related rule gaps. Route SEC-001 findings to the credential owner without
   quoting the discovered value.
4. Record what would verify each change. Use the offline checker for configured intent and an
   authorized TEST review for behavior that requires live evidence. Mark that evidence
   **work-unverified** until available.

Specialists: GitOps and naming, Kubernetes security and encryption, Istio and mesh, and kagent,
Substrate and agentgateway. Control sources and checked versions are in the
[drift tool instructions](../../tools/drift/README.md).
Skill format follows REP-001 and the [Agent Skills specification](https://agentskills.io/specification),
commit `83021e2be457`, checked 2026-11-27.
