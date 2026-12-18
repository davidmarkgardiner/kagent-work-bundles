#!/usr/bin/env bash
# Fire drill. Usage: drill.sh break|fix   (KUBE_CONTEXT picks the cluster; never prod)
set -euo pipefail
cd "$(dirname "$0")"
: "${KUBE_CONTEXT:?set KUBE_CONTEXT to a non-prod cluster}"
case "${1:-}" in
  break) kubectl --context "$KUBE_CONTEXT" apply -f agent.yaml
         echo "expect: the tools check fails within a minute, then a ticket and an alert after about 5" ;;
  fix)   sed 's/, tool_that_does_not_exist//' agent.yaml | kubectl --context "$KUBE_CONTEXT" apply -f -
         echo "expect: healthy within about a minute, and the ticket closed. Remove the agent when you are done" ;;
  *)     echo "usage: $0 break|fix"; exit 1 ;;
esac
