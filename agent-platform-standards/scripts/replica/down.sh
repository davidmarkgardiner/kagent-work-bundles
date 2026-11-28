#!/usr/bin/env bash
# Removes only what up.sh added: the uk8s-* namespaces and istio-system (each
# only when it carries the replica label), the two Istio Helm releases and the
# CRDs of the istio-base release only on an explicitly confirmed disposable cluster.
# Usage: REPLICA_CONTEXT=<KIND_CONTEXT> bash scripts/replica/down.sh [--confirm-disposable <cluster>]
set -euo pipefail
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

source "$repo_root/scripts/disposable-cluster.sh"

if (( $# )) && [[ $# != 2 || $1 != --confirm-disposable ]]; then
  die "usage: down.sh [--confirm-disposable <cluster>]"
fi
preflight
if (( $# )); then
  disposable "$2" "$REPLICA_CONTEXT" || exit 2
fi
for ns in istio-system "${REPLICA_NAMESPACES[@]}"; do
  owned_or_absent "$ns" || die "namespace $ns exists and was not created by the replica; nothing removed"
done

crds=()
# Capture ownership before deleting the namespace. The chart keeps its CRDs.
if (( $# )) && owned istio-system; then
  crd_names=$(replica_crds) || die "cannot list replica Istio CRDs"
  if [[ -n "$crd_names" ]]; then
    mapfile -t crds <<<"$crd_names"
  fi
elif (( $# )); then
  say "skipping Istio CRD deletion: replica-owned istio-system is absent"
else
  say "skipping Istio CRD deletion: requires --confirm-disposable <cluster>"
fi

for ns in "${REPLICA_NAMESPACES[@]}"; do
  if owned "$ns"; then
    say "deleting namespace $ns"
    "${K[@]}" delete namespace "$ns" --wait=true --timeout=300s
  fi
done
if owned istio-system; then
  for release in "istiod-$ISTIO_REVISION" istio-base; do
    if "${H[@]}" status "$release" --namespace istio-system >/dev/null 2>&1; then
      say "uninstalling $release"
      "${H[@]}" uninstall "$release" --namespace istio-system --wait
    fi
  done
  if (( ${#crds[@]} )); then
    say "deleting ${#crds[@]} Istio CRDs from the istio-base release"
    "${K[@]}" delete crd "${crds[@]}"
  fi
  say "deleting namespace istio-system"
  "${K[@]}" delete namespace istio-system --wait=true --timeout=300s
fi
say "removed"
