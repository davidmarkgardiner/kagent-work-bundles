# Shared guard for teardown of cluster-wide resources. Sourced by down.sh scripts.
disposable() { # cluster: refuse unless the context, the node names and the marker all name this throwaway cluster
  local cluster=$1 context=$2 nodes marker node
  [[ "$cluster" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || { echo "down.sh: bad cluster name" >&2; return 1; }
  [ "$context" = "kind-$cluster" ] || { echo "down.sh: refusing: context $context is not kind-$cluster" >&2; return 1; }
  nodes=$(kubectl --context "$context" get nodes -o jsonpath='{.items[*].metadata.name}') || return 1
  [ -n "$nodes" ] || { echo "down.sh: refusing: no nodes listed" >&2; return 1; }
  for node in $nodes; do
    [[ "$node" == "$cluster"-* ]] || { echo "down.sh: refusing: node $node is not part of kind cluster $cluster" >&2; return 1; }
  done
  marker=$(kubectl --context "$context" -n kube-system get configmap uk8s-disposable-cluster -o jsonpath='{.data.cluster}' 2>/dev/null || true)
  [ "$marker" = "$cluster" ] || {
    echo "down.sh: refusing: kube-system/uk8s-disposable-cluster does not name $cluster; this cluster is not marked disposable" >&2
    return 1
  }
}
