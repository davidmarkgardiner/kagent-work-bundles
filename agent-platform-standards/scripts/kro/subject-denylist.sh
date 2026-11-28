#!/usr/bin/env bash
# Emergency subject disable for the platform Gateway (policies/gateway/uk8s-subject-denylist.yaml, Sol 6).
# Usage: bash scripts/kro/subject-denylist.sh apply | list | disable <SUBJECT> | enable <SUBJECT> | render
#   apply    create the policy with only the sentinel entry if it does not exist (never clears a live list)
#   disable  add the JWT subject: the gateway refuses it on every route (403) within seconds
#   enable   remove it again; list prints the disabled subjects
# Settings: KRO_CONTEXT, GATEWAY_NAME and GATEWAY_NAMESPACE from $KRO_SETTINGS (the file scripts/kro/install.sh reads).
# Only kind contexts in the lab; production runs the same change through GitOps with an incident record.
# Exit codes: 0 done, 1 a command failed, 2 bad usage or settings.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[[ -f "$SETTINGS" ]] || { echo "subject-denylist: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT) gw=$(setting GATEWAY_NAME) ns=$(setting GATEWAY_NAMESPACE)
[[ "$context" == kind-* && -n "$gw" && -n "$ns" ]] || { echo "subject-denylist: needs a kind KRO_CONTEXT, GATEWAY_NAME, GATEWAY_NAMESPACE" >&2; exit 2; }
SENTINEL=uk8s:disabled:none
k() { kubectl --context "$context" "$@"; }

current() { # the disabled subjects, one per line, from the live expression
  k -n "$ns" get agentgatewaypolicy uk8s-subject-denylist -o json \
    | python3 -I -c 'import json,re,sys; e=json.load(sys.stdin)["spec"]["traffic"]["authorization"]["policy"]["matchExpressions"][0]; print("\n".join(json.loads(re.search(r"in (\[.*\])\)$", e).group(1))))'
}
render() { # subjects... -> the policy manifest
  python3 -I - "$gw" "$ns" "$@" <<'PY'
import json, re, sys
gw, ns, subjects = sys.argv[1], sys.argv[2], sorted(set(sys.argv[3:]) | {"uk8s:disabled:none"})
for s in subjects:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:._@/-]{0,252}", s):
        sys.exit("subject-denylist: not a plain JWT subject: %r" % s)
text = open("policies/gateway/uk8s-subject-denylist.yaml", encoding="utf-8").read()
text = text.replace("<GATEWAY_NAMESPACE>", ns).replace("<GATEWAY_NAME>", gw)
text = text.replace('["uk8s:disabled:none"]', json.dumps(subjects))
print(text)
PY
}
case "${1:-}" in
  render) shift; render "$@" ;;
  apply)
    if k -n "$ns" get agentgatewaypolicy uk8s-subject-denylist >/dev/null 2>&1; then echo "subject-denylist: already present"; exit 0; fi
    render | k apply --server-side --field-manager uk8s-kro -f - ;;
  list) current | grep -vx "$SENTINEL" || true ;;
  disable|enable)
    [[ $# -eq 2 ]] || { echo "usage: $0 disable|enable <SUBJECT>" >&2; exit 2; }
    mapfile -t subjects < <(current)
    if [[ "$1" == disable ]]; then subjects+=("$2"); else mapfile -t subjects < <(printf '%s\n' "${subjects[@]}" | grep -vxF -- "$2"); fi
    render "${subjects[@]}" | k apply --server-side --field-manager uk8s-kro -f -
    echo "subject-denylist: $1d $2" ;;
  *) echo "usage: $0 apply | list | disable <SUBJECT> | enable <SUBJECT> | render" >&2; exit 2 ;;
esac
