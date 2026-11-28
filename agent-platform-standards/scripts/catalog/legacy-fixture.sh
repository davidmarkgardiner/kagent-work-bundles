#!/usr/bin/env bash
# scripts/catalog/legacy-fixture.sh: the migration fixture for STACK-08 on a stack built by scripts/stack/up.sh and
# catalog-up.sh (steps settings to skills): install the LEGACY SecureAgent graph (rgd/uk8s-secure-agent.yaml through
# scripts/kro/install.sh) and the seven legacy example agents (examples/gitops/secure-agents), so that
# scripts/catalog/migrate.sh can move them to the catalog graph on a cluster whose model route and app listener let
# their self-tests pass. Test scaffolding only: a new installation requests catalog agents directly (catalog-up.sh agent).
#
# Usage: scripts/catalog/legacy-fixture.sh --cluster NAME [--apply]   (without --apply: the plan only)
# The target must be a disposable kind cluster built by scripts/stack/up.sh (scripts/stack/guard.sh kind_target and
# the uk8s-stack-owner marker). Writes the legacy settings beside the catalog settings (no secrets).
set -euo pipefail
ROOT=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
cluster='' apply=false
while (($#)); do
  case $1 in
    --cluster) cluster=${2-}; shift 2 || exit 2 ;;
    --apply) apply=true; shift ;;
    *) echo "usage: legacy-fixture.sh --cluster NAME [--apply]" >&2; exit 2 ;;
  esac
done
[[ "$cluster" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ && "$cluster" != kagent-lab ]] || { echo "legacy-fixture: --cluster NAME" >&2; exit 2; }
CTX="kind-$cluster"
# shellcheck source=scripts/stack/guard.sh
. "$ROOT/scripts/stack/guard.sh"
kind_target "$cluster" "$CTX" || { echo "legacy-fixture: $CTX is not a verified disposable kind cluster; nothing changed" >&2; exit 1; }
K=(kubectl --context "$CTX")
[[ "$("${K[@]}" -n uk8s-stack-system get configmap uk8s-stack-owner -o jsonpath='{.data.createdBy}' 2>/dev/null)" == scripts/stack/up.sh ]] \
  || { echo "legacy-fixture: $CTX was not built by scripts/stack/up.sh; nothing changed" >&2; exit 1; }
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/stack/$cluster
catalog_settings="$STATE/catalog.env" legacy_settings="$STATE/legacy.env"
[[ -f "$catalog_settings" ]] || { echo "legacy-fixture: run catalog-up.sh --only settings first" >&2; exit 1; }
setting() { python3 -I "$ROOT/cluster/lib/helpers.py" setting "$catalog_settings" "$@"; }
if "${K[@]}" get resourcegraphdefinition uk8s-secure-agent -o jsonpath='{.metadata.annotations.uk8s\.dev/rollout-revision}' 2>/dev/null | grep -q .; then
  echo "legacy-fixture: a catalog graph is already installed; the fixture needs a cluster without one" >&2; exit 1
fi
agents=()
for f in "$ROOT"/examples/gitops/secure-agents/*.yaml; do agents+=("$(sed -n 's/^  name: //p' "$f" | head -n 1)"); done
if ! $apply; then
  echo "legacy-fixture: plan for $CTX (verified disposable kind cluster); nothing changed, re-run with --apply:"
  echo "  install the legacy graph rgd/uk8s-secure-agent.yaml with $legacy_settings (catalog settings + SKILLS_OCI_REF)"
  echo "  apply and wait for GraphResolved: ${agents[*]}"
  exit 0
fi
digest=$(python3 -I "$ROOT/scripts/kro/lab/skills_oci.py" digest "$ROOT/examples/gitops/skills")
(umask 077; { grep -v '^SKILLS_OCI_REF=' "$catalog_settings"; printf 'SKILLS_OCI_REF=%s:5000/uk8s-skills@%s\n' "$(setting SKILLS_REGISTRY_IP)" "$digest"; } >"$legacy_settings")
KRO_SETTINGS="$legacy_settings" bash "$ROOT/scripts/kro/install.sh" >/dev/null || { echo "legacy-fixture: scripts/kro/install.sh failed" >&2; exit 1; }
for f in "$ROOT"/examples/gitops/secure-agents/*.yaml; do
  python3 -I "$ROOT/cluster/lib/helpers.py" render "$f" "$legacy_settings" \
    | "${K[@]}" apply --server-side --field-manager uk8s-legacy-fixture -f - >/dev/null || { echo "legacy-fixture: cannot apply $f" >&2; exit 1; }
done
names=(); for a in "${agents[@]}"; do names+=("secureagent/$a"); done
"${K[@]}" wait --for=condition=GraphResolved "${names[@]}" --timeout=10m >/dev/null || { echo "legacy-fixture: legacy agents did not resolve" >&2; exit 1; }
for a in "${agents[@]}"; do
  printf 'legacy-fixture: %s state=%s workers=%s\n' "$a" "$("${K[@]}" get "secureagent/$a" -o jsonpath='{.status.state}')" \
    "$("${K[@]}" -n "$a" get pods -o jsonpath='{range .items[*]}{.metadata.name}={.metadata.uid}{" "}{end}' 2>/dev/null)"
done
