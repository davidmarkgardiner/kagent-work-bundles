#!/usr/bin/env bash
# Roll back kagent-fence: delete exactly the NetworkPolicies policies/network/kagent-fence.yaml adds, by name, and
# nothing else (substrate-kagent-default, owned by Substrate, is never touched). Safe to run twice.
# Usage: scripts/kagent-fence/rollback.sh [CONTEXT]   (default kind-kagent-lab)
set -euo pipefail
ctx=${1:-kind-kagent-lab}
[[ "$ctx" == kind-* ]] || { echo "kagent-fence rollback: refusing context '$ctx' (lab kind clusters only)" >&2; exit 2; }
kubectl --context "$ctx" -n kagent delete networkpolicy uk8s-kagent-fence-controller --ignore-not-found
kubectl --context "$ctx" -n kagent delete networkpolicy uk8s-kagent-fence-tools --ignore-not-found
kubectl --context "$ctx" -n kagent delete networkpolicy uk8s-kagent-fence-postgresql --ignore-not-found
kubectl --context "$ctx" -n kagent delete networkpolicy uk8s-kagent-fence-default-deny --ignore-not-found
kubectl --context "$ctx" -n kagent get networkpolicy
