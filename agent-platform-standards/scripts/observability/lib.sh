# Shared settings and guards for scripts/observability/up.sh, down.sh and traffic.sh. Sourced, not run.
# shellcheck shell=bash

obs_dir=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo_root=$(CDPATH='' cd -- "$obs_dir/../.." && pwd -P)

OBS_NAMESPACE=uk8s-observability
OWNER_LABEL=app.kubernetes.io/part-of=uk8s-observability-stack
ISTIO_REVISION=1-31
MESH_PROVIDER=uk8s-otel
MIN_AVAILABLE_GIB=5
# Pinned on 2026-11-27 (newest stable releases; digests of the multi-arch indexes): see versions.lock.json.
PROMETHEUS_IMAGE=quay.io/prometheus/prometheus:v3.16.0@sha256:9332054523223e2ddc18d8101799d54a4a8d823b030c53216f063a6c117773cd
OTEL_IMAGE=docker.io/otel/opentelemetry-collector-contrib:0.166.0@sha256:3e18fe04181de50bdd72e23ad4a4d6214b54351e63d496f1c58127cc4541ad7f
TEMPO_IMAGE=docker.io/grafana/tempo:3.1.1@sha256:64e2fbd56d9c2b3412a4b430a58ea59e91a670b1e75f920a0c702213ad145044
# Never touched, whatever a label says (the namespaces that existed before the replica).
PROTECTED_NAMESPACES=(default kagent ate-system agentgateway-system podcertificate-controller-system local-path-storage kube-system)
GRAFANA_VOLUMES=(uk8s-obs-datasources uk8s-obs-dashboard-provider uk8s-obs-dashboards)

die() { printf 'observability: %s\n' "$*" >&2; exit 1; }
say() { printf 'observability: %s\n' "$*"; }

preflight() {
  local tool
  for tool in kubectl helm jq free; do
    command -v "$tool" >/dev/null || die "missing tool: $tool"
  done
  [[ -n "${OBS_CONTEXT:-}" ]] || die "set OBS_CONTEXT to the local kind context"
  [[ "$OBS_CONTEXT" == kind-* ]] || die "refusing context $OBS_CONTEXT: not a kind context"
  K=(kubectl --context "$OBS_CONTEXT")
  H=(helm --kube-context "$OBS_CONTEXT")
  "${K[@]}" get --raw=/readyz >/dev/null || die "cluster in $OBS_CONTEXT is not ready"
}

memory_guard() {
  local available
  available=$(free -g | awk '/^Mem:/ {print $7}')
  [[ "$available" =~ ^[0-9]+$ ]] || die "cannot read available memory"
  (( available >= MIN_AVAILABLE_GIB )) || die "only ${available} GiB available, need ${MIN_AVAILABLE_GIB} GiB"
}

protected() { local ns; for ns in "${PROTECTED_NAMESPACES[@]}"; do [[ "$1" == "$ns" ]] && return 0; done; return 1; }

# The uk8s-* namespaces, never a protected one.
uk8s_namespaces() {
  local ns
  for ns in $("${K[@]}" get namespaces -o name | sed -n 's|^namespace/||p'); do
    [[ "$ns" == uk8s-* ]] || continue
    protected "$ns" && continue
    printf '%s\n' "$ns"
  done
}

# "<namespace> <name>" of every agentgateway Gateway in a uk8s-* namespace.
uk8s_gateways() {
  "${K[@]}" get gateways.gateway.networking.k8s.io --all-namespaces -o json \
    | jq -r '.items[] | select(.spec.gatewayClassName == "agentgateway") | "\(.metadata.namespace) \(.metadata.name)"' \
    | while read -r ns name; do [[ "$ns" == uk8s-* ]] && ! protected "$ns" && printf '%s %s\n' "$ns" "$name"; done
}

# "Ingress", "Egress", both or neither: the policy types for which every pod of the namespace is already isolated by a
# NetworkPolicy with an empty podSelector. A new allow policy is only added for those types: adding the first policy of
# a type to a namespace would isolate every selected pod and cut traffic that worked before (see docs/OBSERVABILITY.md).
isolated_types() {
  "${K[@]}" -n "$1" get networkpolicies -o json | jq -r '[.items[] | select((.spec.podSelector // {}) == {})
    | (.spec.policyTypes // ["Ingress"])[]] | unique | join(" ")'
}

# The worker identity of every SecureAgent namespace (label uk8s.io/secure-agent=true), one principal per line.
agent_principals() {
  "${K[@]}" get namespaces -l uk8s.io/secure-agent=true -o name | sed -n 's|^namespace/||p' | sort \
    | while read -r ns; do
        [[ "$ns" == uk8s-* ]] && ! protected "$ns" && printf '              - cluster.local/ns/%s/sa/%s-agent\n' "$ns" "$ns"
      done
}

# The collector's AuthorizationPolicy with the agent principals filled in (MS-06: an explicit sender list, no wildcard).
collector_policy() {
  local entries
  entries=$(agent_principals)
  render authorization.yaml | awk -v entries="$entries" '/^ *# AGENT_PRINCIPALS$/ {if (entries != "") print entries; next} {print}'
}

render() { # manifest file, then sed pairs as KEY=VALUE
  local file=$1 args=() pair
  shift
  args+=(-e "s|<PROMETHEUS_IMAGE>|$PROMETHEUS_IMAGE|g" -e "s|<OTEL_IMAGE>|$OTEL_IMAGE|g" -e "s|<TEMPO_IMAGE>|$TEMPO_IMAGE|g")
  args+=(-e "s|<PROMETHEUS_VERSION>|v3.16.0|g" -e "s|<OTEL_VERSION>|0.166.0|g" -e "s|<TEMPO_VERSION>|3.1.1|g")
  for pair in "$@"; do args+=(-e "s|<${pair%%=*}>|${pair#*=}|g"); done
  sed "${args[@]}" "$obs_dir/manifests/$file"
}
