#!/usr/bin/env bash
# cluster/destroy.sh: delete one named kind cluster and nothing else.
# Usage: cluster/destroy.sh --cluster NAME --yes      (CLUSTER=NAME also names it; there is no default)
# Refuses without --yes. Refuses when context kind-NAME points at another cluster (after a context swap, kind would
# remove the wrong kubeconfig entry). Never lists, stops or deletes any other cluster or container.
# Exit codes: 0 deleted or already absent, 1 refused or failed, 2 usage.
set -euo pipefail
name=${CLUSTER:-} yes=0
while (($#)); do
  case $1 in
    --cluster) name=${2-}; shift 2 || { echo "destroy: --cluster needs a name" >&2; exit 2; } ;;
    --yes) yes=1; shift ;;
    -h|--help) sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "destroy: unknown argument: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$name" ]] || { echo "destroy: name the cluster: --cluster NAME (there is no default)" >&2; exit 2; }
[[ "$name" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ ]] || { echo "destroy: bad cluster name: $name" >&2; exit 2; }
(( yes )) || { echo "destroy: refusing to delete kind cluster $name without --yes" >&2; exit 1; }
if ! kind get clusters 2>/dev/null | grep -qxF -- "$name"; then
  echo "destroy: kind cluster $name does not exist; nothing to do"
  exit 0
fi
# The kubeconfig entry kind-NAME must reach this cluster (same server and CA as "kind get kubeconfig"): kind removes
# kubeconfig entries by name, so after a context swap it would remove the wrong one.
q='jsonpath={.clusters[0].cluster.server}{" "}{.clusters[0].cluster.certificate-authority-data}'
expected=$(kind get kubeconfig --name "$name" 2>/dev/null | kubectl config view --raw --kubeconfig /dev/stdin --context "kind-$name" --minify -o "$q" 2>/dev/null || true)
actual=$(kubectl config view --raw --context "kind-$name" --minify -o "$q" 2>/dev/null || true)
if [[ -n "$actual" && "$actual" != "$expected" ]]; then
  echo "destroy: refusing: context kind-$name does not point at kind cluster $name; fix the kubeconfig first" >&2
  exit 1
fi
kind delete cluster --name "$name"
echo "destroy: deleted kind cluster $name"
