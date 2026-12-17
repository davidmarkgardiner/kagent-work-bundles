#!/usr/bin/env bash
# Make sure the eval cluster is up and runs the current platform layer.
# Each eval then gets its own namespace there (see eval.sh), so runs don't
# share agents and a crashed run can't block the next one.
set -euo pipefail
cd "$(dirname "$0")/.."
. ci/lib.sh
CLUSTER="${EVAL_CTX#kind-}"
case "$EVAL_CTX" in "$PREPROD"|"$PROD") die "REFUSED: eval would apply and delete agents in $EVAL_CTX, a real environment";; esac

trap release_locks EXIT
lock eval-cluster
if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" >/dev/null
  docker update --restart=no "$CLUSTER-control-plane" >/dev/null
elif [ "$(docker inspect -f '{{.State.Running}}' "$CLUSTER-control-plane")" != true ]; then
  docker start "$CLUSTER-control-plane" >/dev/null           # stopped by teardown.sh stop
fi
until kubectl --context "$EVAL_CTX" get --raw /readyz >/dev/null 2>&1; do sleep 2; done

# Reinstall when platform/ changed since the last install on this cluster.
WANT="$( (cd platform && find . -type f ! -name '*.pyc' | LC_ALL=C sort | xargs shasum) | shasum | cut -c1-16)"
HAVE="$(kubectl --context "$EVAL_CTX" -n kube-system get configmap platform-version -o jsonpath='{.data.hash}' 2>/dev/null || true)"
if [ "$WANT" != "$HAVE" ]; then
  echo "eval cluster: installing platform $WANT"
  ENV=preprod CTX="$EVAL_CTX" ./platform/install.sh >/dev/null
  kubectl --context "$EVAL_CTX" -n kube-system create configmap platform-version \
    --from-literal=hash="$WANT" --dry-run=client -o yaml | kubectl --context "$EVAL_CTX" apply -f - >/dev/null
fi
