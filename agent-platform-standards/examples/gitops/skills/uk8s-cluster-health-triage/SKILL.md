---
name: uk8s-cluster-health-triage
description: Investigates one cluster health finding with read-only tools and reports evidence; use when a detector raises a finding.
---

# Cluster health triage

1. Read the named resource with `k8s_get_resources` and its events with `k8s_get_events`.
2. Read logs only for the pods involved, with `k8s_get_pod_logs`.
3. Report what you observed and the likely cause. Never change the cluster.
