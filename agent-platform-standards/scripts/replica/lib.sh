# Shared settings and guards for up.sh, down.sh and smoke.sh. Sourced, not run.
# shellcheck shell=bash

replica_dir=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo_root=$(CDPATH='' cd -- "$replica_dir/../.." && pwd -P)

ISTIO_REVISION=1-31
ISTIO_CHARTS=https://blob.istio.io/istio-release/charts
JWT_ISSUER=https://uk8s-jwt-issuer.uk8s-gateway.svc.cluster.local
# The replica gateway's TLS name (its serving certificate, scripts/replica/tls.sh) and HTTPS port.
GATEWAY_HOST=uk8s-replica-gateway.uk8s-gateway.svc.cluster.local
GATEWAY_HTTPS_PORT=8443
PYTHON_IMAGE=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8
GRAFANA_DIGEST=sha256:81556409ba48b2b922e0adb69a2511337d8ba7578f11962eefa6149a2d815101
OWNER_LABEL=app.kubernetes.io/part-of=uk8s-replica
REPLICA_NAMESPACES=(uk8s-gateway uk8s-agents uk8s-observability)
MIN_AVAILABLE_GIB=6

die() { printf 'replica: %s\n' "$*" >&2; exit 1; }
say() { printf 'replica: %s\n' "$*"; }

pin() { jq -er --arg c "$1" '.components[$c].version' "$repo_root/versions.lock.json"; }

# The target is named explicitly and must be a local kind context.
preflight() {
  local tool
  for tool in kubectl helm jq openssl python3 free; do
    command -v "$tool" >/dev/null || die "missing tool: $tool"
  done
  [[ -n "${REPLICA_CONTEXT:-}" ]] || die "set REPLICA_CONTEXT to the local kind context"
  [[ "$REPLICA_CONTEXT" == kind-* ]] || die "refusing context $REPLICA_CONTEXT: not a kind context"
  K=(kubectl --context "$REPLICA_CONTEXT")
  H=(helm --kube-context "$REPLICA_CONTEXT")
  "${K[@]}" get --raw=/readyz >/dev/null || die "cluster in $REPLICA_CONTEXT is not ready"
}

memory_guard() {
  local available
  available=$(free -g | awk '/^Mem:/ {print $7}')
  [[ "$available" =~ ^[0-9]+$ ]] || die "cannot read available memory"
  (( available >= MIN_AVAILABLE_GIB )) || die "only ${available} GiB available, need ${MIN_AVAILABLE_GIB} GiB"
}

# A namespace the replica may touch either does not exist or carries its label.
owned_or_absent() {
  local ns=$1 label
  "${K[@]}" get namespace "$ns" >/dev/null 2>&1 || return 0
  label=$("${K[@]}" get namespace "$ns" -o jsonpath='{.metadata.labels.app\.kubernetes\.io/part-of}')
  [[ "$label" == uk8s-replica ]]
}

owned() { "${K[@]}" get namespace "$1" >/dev/null 2>&1 && owned_or_absent "$1"; }

# Istio CRDs installed by the replica's istio-base release.
replica_crds() {
  "${K[@]}" get crd -l app.kubernetes.io/instance=istio-base -o json | jq -r '.items[]
    | select(.metadata.annotations["meta.helm.sh/release-name"] == "istio-base"
         and .metadata.annotations["meta.helm.sh/release-namespace"] == "istio-system"
         and (.metadata.name | endswith(".istio.io"))) | .metadata.name'
}

# Istio CRDs that some other install created.
foreign_istio_crds() {
  "${K[@]}" get crd -o json | jq -r '.items[] | select(.metadata.name | endswith(".istio.io"))
    | select((.metadata.annotations["meta.helm.sh/release-name"] // "") != "istio-base"
         or (.metadata.annotations["meta.helm.sh/release-namespace"] // "") != "istio-system") | .metadata.name'
}
