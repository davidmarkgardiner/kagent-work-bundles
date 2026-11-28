#!/usr/bin/env bash
# cluster/smoke.sh: base smoke test of the rebuilt cluster, ported from the kagent lab's smoke test (docs/PROVENANCE.md).
# 1. The kagent, kagent-crds, substrate, substrate-crds and agentgateway releases are deployed at the
#    versions.lock.json pins (otherwise "FAIL versions: ...", exit 1).
# 2. The hello-substrate agent answers an A2A v1 SendMessage through the kagent controller ("completed"), and the call
#    shows in the ai-gateway proxy's metrics: its token-usage count for MODEL_NAME rises ("FAIL gateway: ...", exit 1).
# Every kubectl and helm call names context kind-$CLUSTER. Usage: CLUSTER=<name> [CLUSTER_SETTINGS=<file>] cluster/smoke.sh
set -euo pipefail
HERE=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(CDPATH='' cd -- "$HERE/.." && pwd -P)
HELP="$HERE/lib/helpers.py"
[[ -n "${CLUSTER:-}" ]] || { echo "smoke: set CLUSTER (the kind cluster name)" >&2; exit 2; }
CTX="kind-$CLUSTER"
SETTINGS=${CLUSTER_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/cluster-settings.env}
pin() { python3 -I "$HELP" pin "$ROOT/versions.lock.json" "$@"; }
model=$(python3 -I "$HELP" setting "$SETTINGS" MODEL_NAME)
[[ -n "$model" && "$model" != "<"* ]] || { echo "smoke: MODEL_NAME is not set in $SETTINGS" >&2; exit 2; }
K=(kubectl --context "$CTX")
H=(helm --kube-context "$CTX")
k=$(pin kagent); s=$(pin substrate); a=$(pin agentgateway)
ports=${SMOKE_PORTS:-18083 18084}
read -r controller_port metrics_port <<<"$ports"

versions_fail() { echo "FAIL versions: $*"; exit 1; }
releases=$("${H[@]}" list -A -o json) || versions_fail "cannot list releases on $CTX"
differs=$(jq -r --arg k "${k#v}" --arg s "${s#v}" --arg a "$a" '
  . as $have
  | [["kagent", "kagent-\($k)"], ["kagent-crds", "kagent-crds-\($k)"],
     ["substrate", "substrate-\($s)"], ["substrate-crds", "substrate-crds-\($s)"],
     ["agentgateway", "agentgateway-\($a)"]]
  | map(. as [$name, $chart]
      | select(any($have[]; .chart == $chart and .status == "deployed") | not)
      | "want \($chart) deployed, found "
        + ([$have[] | select(.name == $name) | "\(.chart) \(.status)"] | if length == 0 then "none" else join(", ") end))
  | join("; ")' <<<"$releases") || versions_fail "cannot read the release list of $CTX"
[[ -z "$differs" ]] || versions_fail "$differs"
echo "PASS versions: releases at the versions.lock.json pins"

source "$HERE/lib/port-forward.sh"
work=$(mktemp -d)
chmod 700 "$work"
cleanup() {
  stop_port_forwards
  rm -rf -- "$work"
}
trap cleanup EXIT
start_port_forward "$work/controller.log" controller_port 8083 "${K[@]}" -n kagent port-forward svc/kagent-controller \
  || { echo "FAIL agent: controller port-forward"; exit 1; }
# The proxy's metrics port is not on its Service, so forward to the Deployment.
start_port_forward "$work/metrics.log" metrics_port 15020 "${K[@]}" -n agentgateway-system port-forward deploy/ai-gateway \
  || { echo "FAIL gateway: metrics port-forward"; exit 1; }

gateway_fail() { echo "FAIL gateway: no model call through agentgateway"; exit 1; }
# Sum of the token-usage count for the model: only a model response with usage raises it.
gateway_calls() {
  local metrics
  metrics=$(curl --noproxy '*' -sf -m 10 "http://127.0.0.1:$metrics_port/metrics") || return 1
  jq -Rn --arg m "$model" '[inputs
      | select(startswith("agentgateway_gen_ai_client_token_usage_count{")
               and contains("gen_ai_request_model=\"" + $m + "\""))
      | capture(".*\\} (?<v>[^ ]+)").v | tonumber] | add // 0' <<<"$metrics"
}
before=$(gateway_calls) || gateway_fail

# A2A v1: no contextId (the server creates the session); a messageId that is new for every run.
body=$(jq -cn --arg id "smoke-$(date +%s)-$$" '{jsonrpc: "2.0", id: "1", method: "SendMessage",
  params: {message: {role: "ROLE_USER", messageId: $id, parts: [{text: "Who are you? One sentence."}]}}}')
state=$(curl --noproxy '*' -s -m 240 -X POST "http://127.0.0.1:$controller_port/agents/kagent/hello-substrate/" \
  -H 'Content-Type: application/json' -H 'A2A-Version: 1.0' -d "$body" \
  | jq -r '(.result.task // .result // {}) as $t
           | ($t.status.state // empty | ltrimstr("TASK_STATE_") | ascii_downcase) // .error.message // "no task state"')
after=$(gateway_calls) || gateway_fail
jq -en --argjson b "$before" --argjson a "$after" '$a > $b' >/dev/null || gateway_fail
echo "PASS gateway: token-usage count for $model rose ($before -> $after)"
[[ "$state" == completed ]] || { echo "FAIL agent: hello-substrate task state: $state"; exit 1; }
echo "PASS agent: hello-substrate completed"
