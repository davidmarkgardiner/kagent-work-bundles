#!/usr/bin/env bash
# Apply policies/network/uk8s-tool-egress.yaml (Sol P4, Kimi 8) to the tool namespace with the cluster's own CIDRs:
# the pod CIDR from kube-controller-manager --cluster-cidr and the Service CIDR from kube-apiserver
# --service-cluster-ip-range (read only, from their static pods in kube-system), link-local (RFC 3927) and loopback
# (RFC 1122) computed by Python's ipaddress module. Usage: bash scripts/kro/tool-egress.sh [--render]
# Settings: KRO_CONTEXT and TOOL_NAMESPACE from $KRO_SETTINGS. Exit codes: 0 applied, 1 failed, 2 settings.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[[ -f "$SETTINGS" ]] || { echo "tool-egress: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT) ns=$(setting TOOL_NAMESPACE)
[[ "$context" == kind-* && -n "$ns" ]] || { echo "tool-egress: needs a kind KRO_CONTEXT and TOOL_NAMESPACE" >&2; exit 2; }
flag() { # component flag -> value from the static pod's command line
  kubectl --context "$context" -n kube-system get pods -l "component=$1" -o json \
    | python3 -I -c 'import json,sys; f=sys.argv[1]; print(next(a.split("=",1)[1] for p in json.load(sys.stdin)["items"] for c in p["spec"]["containers"] for a in c.get("command",[]) if a.startswith(f+"=")))' "$2"
}
pod_cidr=$(flag kube-controller-manager --cluster-cidr)
service_cidr=$(flag kube-apiserver --service-cluster-ip-range)
read -r link_local loopback < <(python3 -I -c 'import ipaddress as i; print(i.IPv4Network((0xA9FE0000, 16)), i.IPv4Network((0x7F000000, 8)))')
rendered=$(sed -e "s|<LINK_LOCAL_CIDR>|$link_local|" -e "s|<LOOPBACK_CIDR>|$loopback|" -e "s|<POD_CIDR>|$pod_cidr|" \
  -e "s|<SERVICE_CIDR>|$service_cidr|" -e "s|namespace: uk8s-platform-tools|namespace: $ns|" policies/network/uk8s-tool-egress.yaml)
if [[ "${1:-}" == --render ]]; then printf '%s\n' "$rendered"; exit 0; fi
printf '%s\n' "$rendered" | kubectl --context "$context" apply --server-side --field-manager uk8s-kro -f -
