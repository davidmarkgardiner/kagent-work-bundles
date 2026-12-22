#!/usr/bin/env bash
# Read-only inventory. Include only namespaces approved for this pilot.
set -euo pipefail
: "${KUBE_CONTEXT:?Set the explicit workplace context}"
if (($# == 0)); then echo 'Pass the namespaces to inventory.' >&2; exit 2; fi
for ns in "$@"; do
  kubectl --context "$KUBE_CONTEXT" -n "$ns" get     deployment,statefulset,daemonset,job,cronjob,pod -o json |
    jq -r '.items[] | . as $item |
      (.spec.jobTemplate.spec.template.spec // .spec.template.spec // .spec) |
      [.initContainers[]?.image, .containers[]?.image, .ephemeralContainers[]?.image][] |
      [$item.metadata.namespace,$item.kind,$item.metadata.name,.] | @tsv'
done
