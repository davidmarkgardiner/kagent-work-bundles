#!/usr/bin/env bash
# Print every object (kind, namespace, name, uid) in the namespaces the kro install must never touch, sorted, so two
# snapshots can be diffed. Leases, Events, EndpointSlices and Endpoints are left out: they churn on their own.
# Usage: snapshot.sh <context>
set -euo pipefail
context=${1:?usage: snapshot.sh <context>}
kinds=$(kubectl --context "$context" api-resources --namespaced --verbs=list -o name \
  | grep -vE '^(events|leases|endpoints|endpointslices)(\.|$)' | paste -sd, -)
for ns in default kagent ate-system agentgateway-system podcertificate-controller-system local-path-storage kube-system; do
  kubectl --context "$context" -n "$ns" get "$kinds" -o json 2>/dev/null \
    | jq -r '.items[] | [.kind, .metadata.namespace, .metadata.name, .metadata.uid] | @tsv'
done | sort
