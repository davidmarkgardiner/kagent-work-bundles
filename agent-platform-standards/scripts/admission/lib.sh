# Shared settings and guards for scripts/admission/up.sh and down.sh. Sourced, not run.
# shellcheck shell=bash

admission_dir=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo_root=$(CDPATH='' cd -- "$admission_dir/../.." && pwd -P)
POLICY_FILE="$repo_root/policies/admission/uk8s-admission.yaml"
OWNER_LABEL=app.kubernetes.io/part-of=uk8s-admission
MIN_AVAILABLE_GIB=5
# The Istio sidecar image the revision injects (versions.lock.json: Istio 1.31.4), matched exactly: the tag istiod
# renders and the digest the lab node resolved it to (2026-11-28). Digest-pinning the injected sidecar itself is
# BACKLOG (it needs the istiod image values changed); the worker image must be digest-pinned (WORKER_IMAGE).
PROXY_IMAGES="'docker.io/istio/proxyv2:1.31.4', 'docker.io/istio/proxyv2@sha256:04f0f4a8d494f17ae6c67ee400194f646f90460a220811acaaedafb0c332dd1d'"
KRO_USERNAME=system:serviceaccount:kro-system:kro
# Substrate v1.0.1's controller (Deployment ate-system/ate-controller, serviceAccountName ate-controller).
ATE_CONTROLLER_USERNAME=system:serviceaccount:ate-system:ate-controller
SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}

die() { printf 'admission: %s\n' "$*" >&2; exit 1; }
say() { printf 'admission: %s\n' "$*"; }
usage() { printf 'usage: ADMISSION_CONTEXT=<KIND_CONTEXT> %s [--mode audit|deny] [--render] [--check]\n' "$0" >&2; exit 2; }

setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }

load_settings() {
  [[ -f "$SETTINGS" ]] || { printf 'admission: settings file not found: %s\n' "$SETTINGS" >&2; exit 2; }
  local key
  for key in WORKER_IMAGE TRUST_DOMAIN GATEWAY_NAMESPACE GATEWAY_SERVICE_ACCOUNT; do
    [[ -n "$(setting "$key")" ]] || { printf 'admission: missing setting %s\n' "$key" >&2; exit 2; }
  done
  WORKER_IMAGE=$(setting WORKER_IMAGE)
  [[ "$WORKER_IMAGE" =~ @sha256:[0-9a-f]{64}$ ]] || {
    printf 'admission: WORKER_IMAGE must be pinned by digest (<repository>[:tag]@sha256:<64 hex>), got %s\n' "$WORKER_IMAGE" >&2; exit 2; }
  TRUST_DOMAIN=$(setting TRUST_DOMAIN)
  GATEWAY_PRINCIPAL="$(setting TRUST_DOMAIN)/ns/$(setting GATEWAY_NAMESPACE)/sa/$(setting GATEWAY_SERVICE_ACCOUNT)"
  # The break-glass group of uk8s-agent-pod-connect (exec, attach, port-forward in agent namespaces). Not system:masters:
  # cluster admins must name the group explicitly (kubectl --as-group) so a break-glass session is deliberate and audited.
  BREAK_GLASS_GROUP=$(setting BREAK_GLASS_GROUP)
  BREAK_GLASS_GROUP=${BREAK_GLASS_GROUP:-uk8s:break-glass}
  [[ "$BREAK_GLASS_GROUP" =~ ^[a-z0-9:.-]+$ && "$BREAK_GLASS_GROUP" != system:masters ]] || {
    printf 'admission: BREAK_GLASS_GROUP must be a plain group name other than system:masters, got %s\n' "$BREAK_GLASS_GROUP" >&2; exit 2; }
}

# An image reference without its digest or tag (a registry port is kept).
worker_repository() {
  local ref=${1%%@*}
  if [[ "${ref##*/}" == *:* ]]; then ref=${ref%:*}; fi
  printf '%s' "$ref"
}

preflight() {
  local tool
  for tool in kubectl jq free; do command -v "$tool" >/dev/null || die "missing tool: $tool"; done
  [[ -n "${ADMISSION_CONTEXT:-}" ]] || die "set ADMISSION_CONTEXT to the local kind context"
  [[ "$ADMISSION_CONTEXT" == kind-* ]] || die "refusing context $ADMISSION_CONTEXT: not a kind context"
  K=(kubectl --context "$ADMISSION_CONTEXT")
  "${K[@]}" get --raw=/readyz >/dev/null || die "cluster in $ADMISSION_CONTEXT is not ready"
}

memory_guard() {
  local available
  available=$(free -g | awk '/^Mem:/ {print $7}')
  [[ "$available" =~ ^[0-9]+$ ]] || die "cannot read available memory"
  (( available >= MIN_AVAILABLE_GIB )) || die "only ${available} GiB available, need ${MIN_AVAILABLE_GIB} GiB"
}

# The template is Deny as written; only an explicit --mode audit turns the Deny bindings into Warn and Audit.
render_policies() { # mode
  local audit_sed=()
  [[ "$1" == audit ]] && audit_sed=(-e "s|validationActions: \[Deny\]|validationActions: [Warn, Audit]|g")
  sed -e "s|<WORKER_IMAGE>|$WORKER_IMAGE|g" -e "s|<PROXY_IMAGES>|$PROXY_IMAGES|g" -e "s|<TRUST_DOMAIN>|$TRUST_DOMAIN|g" \
      -e "s|<GATEWAY_PRINCIPAL>|$GATEWAY_PRINCIPAL|g" -e "s|<KRO_USERNAME>|$KRO_USERNAME|g" \
      -e "s|<ATE_CONTROLLER_USERNAME>|$ATE_CONTROLLER_USERNAME|g" -e "s|<BREAK_GLASS_GROUP>|$BREAK_GLASS_GROUP|g" "${audit_sed[@]}" "$POLICY_FILE" \
    | awk '!/^#/ || /^---/'
}
