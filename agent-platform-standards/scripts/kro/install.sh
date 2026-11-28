#!/usr/bin/env bash
# Lab-proven 2026-11-27 on kind (kro v0.10.0, kagent 1.0.1, Substrate v1.0.1): evidence/kro-prove.md.
#
# Install kro v0.10.0 into namespace kro-system and apply the bundle's SecureAgent RGDs (rules/kro.md).
# Idempotent: helm upgrade --install and server-side apply. Additive: it creates nothing outside kro-system except
# the two cluster-scoped RGDs, the CRDs kro generates from them and the uk8s-secure-agent-identity
# ValidatingAdmissionPolicy and binding (policies/kro/); it never deletes or uninstalls anything. It installs the kro
# chart, then applies no policy and no RGD unless the worker admission gate passes (scripts/admission/gate.py;
# WORKER_IMAGE and TRUST_DOMAIN settings).
#
# Settings: KEY=VALUE lines in $KRO_SETTINGS (default ~/.config/agent-platform-standards/kro-settings.env), one per
# <PLACEHOLDER> in rgd/*.yaml, plus KRO_CONTEXT, the kubeconfig context to use. Keep that file out of git.
# Exit codes: 0 installed, 1 a command failed, 2 missing settings.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

KRO_VERSION=0.10.0
SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
if [ ! -f "$SETTINGS" ]; then
  echo "install.sh: settings file not found: $SETTINGS" >&2
  exit 2
fi

# Fill the placeholders of one RGD from the settings, refusing any that stay unset.
fill() {
  python3 -B -I - "$SETTINGS" "$1" <<'PY'
import re, sys
settings = {}
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        key, _, value = line.partition("=")
        settings[key.strip()] = value.strip()
# Comment lines are kept as written: they may name placeholders without being settings.
lines = open(sys.argv[2], encoding="utf-8").read().splitlines(keepends=True)
live = "".join(line for line in lines if not line.lstrip().startswith("#"))
missing = sorted({key for key in re.findall(r"<([A-Z][A-Z0-9_]*)>", live) if not settings.get(key) or re.search(r"<[A-Z][A-Z0-9_]*>", settings[key])})
if missing or not settings.get("KRO_CONTEXT"):
    print("install.sh: missing settings: " + ", ".join(missing or ["KRO_CONTEXT"]), file=sys.stderr)
    sys.exit(2)
sys.stdout.write("".join(line if line.lstrip().startswith("#")
                         else re.sub(r"<([A-Z][A-Z0-9_]*)>", lambda m: settings[m.group(1)], line) for line in lines))
PY
}
context=$(sed -n 's/^KRO_CONTEXT=//p' "$SETTINGS" | tail -n 1)
[[ -n "$context" && "$context" != '<KRO_CONTEXT>' ]] || { echo "install.sh: KRO_CONTEXT is required" >&2; exit 2; }

# Refuse to start on a host short of memory: the cluster is shared with other work.
available=$(free -g | awk '/^Mem:/ {print $7}')
if [[ ! "$available" =~ ^[0-9]+$ ]] || (( available < 6 )); then
  echo "install.sh: only ${available:-unknown} GiB of memory available, need 6 GiB" >&2
  exit 1
fi

# The classic RGD needs kagent 0.9's kagent.dev/v1alpha2 API; kro refuses an RGD whose kinds are not served
# ("cannot resolve group version"), so it is applied only where that API exists (lab finding 2026-11-27).
rgds=(rgd/uk8s-secure-agent.yaml)
names=(uk8s-secure-agent)
if kubectl --context "$context" api-resources --api-group=kagent.dev -o name 2>/dev/null | grep -q '^agents\.kagent\.dev$'; then
  rgds+=(rgd/uk8s-secure-agent-09.yaml)
  names+=(uk8s-secure-agent-classic)
else
  echo "install.sh: kagent.dev/v1alpha2 is not served; skipping the ClassicSecureAgent RGD"
fi

filled=()
for rgd in "${rgds[@]}"; do
  out=$(fill "$rgd") || exit 2
  filled+=("$out")
done

# kro itself first: the gate's namespace pair dry-runs as kro's ServiceAccount, which has no RBAC until the chart is
# installed (the first cold proof on a fresh cluster, 2026-11-28, failed here). kro without RGDs reconciles nothing.
helm upgrade --install kro oci://registry.k8s.io/kro/charts/kro --namespace kro-system --create-namespace \
  --version "$KRO_VERSION" --wait --kube-context "$context"

# Worker admission gate (second review A1): the RGDs make worker-capable (privileged) agent namespaces, so they are
# activated only when the expected Deny bindings exist and matched server-side dry runs show them enforcing (a good
# worker pod admitted as the replicaset-controller and refused for the caller; a worker-capable namespace refused
# for the caller and admitted for kro). Fails closed: no gate, no kro. scripts/admission/up.sh must have run first.
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
python3 -B -I scripts/admission/gate.py --context "$context" --worker-image "$(setting WORKER_IMAGE)" \
  --trust-domain "$(setting TRUST_DOMAIN)" || { echo "install.sh: worker admission gate failed; RGDs not activated" >&2; exit 1; }

# KRO-003 and the cross-kind rule: the identity policy is in place before any SecureAgent kind exists.
kubectl --context "$context" apply --server-side --field-manager uk8s-kro -f policies/kro/uk8s-secure-agent-identity.yaml

# Sol 1 (scan-fixes 2026-11-28): grants come only from the reviewed grant matrix. The matrix becomes the ConfigMap
# uk8s-platform-policy/uk8s-grant-matrix (tools/kro/grant_matrix.py) and policies/kro/uk8s-grant-matrix.yaml refuses
# every SecureAgent CREATE or UPDATE whose team, owner, callers or tools are not in it; with the ConfigMap missing it
# refuses every SecureAgent write (parameterNotFoundAction Deny). The ConfigMap goes first so live agents keep working.
printf '%s
' '{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"uk8s-platform-policy","labels":{"app.kubernetes.io/part-of":"uk8s-kro","uk8s.io/mesh":"enabled","pod-security.kubernetes.io/enforce":"restricted","pod-security.kubernetes.io/audit":"restricted","pod-security.kubernetes.io/warn":"restricted"}}}' \
  | kubectl --context "$context" apply --server-side --field-manager uk8s-kro -f -
python3 -B -I tools/kro/grant_matrix.py configmap --settings "$SETTINGS" \
  | kubectl --context "$context" apply --server-side --field-manager uk8s-kro -f -
kubectl --context "$context" apply --server-side --field-manager uk8s-kro -f policies/kro/uk8s-grant-matrix.yaml


# The optional lab step http-hops (scripts/http-hops) transforms the live RGDs; keep that on a re-install, or the live
# policies would point at a JWKS backend the plain RGD removes (render.py keep is a no-op without the step).
i=0
for text in "${filled[@]}"; do
  live=$(kubectl --context "$context" get rgd "${names[$i]}" -o json 2>/dev/null || echo '{}')
  printf '%s\n' "$text" | python3 -B -I scripts/http-hops/render.py keep "$live" \
    | kubectl --context "$context" apply --server-side --field-manager uk8s-kro -f -
  i=$((i + 1))
done
for name in "${names[@]}"; do
  kubectl --context "$context" wait --for=condition=Ready "resourcegraphdefinition/$name" --timeout=120s
done
echo "install.sh: kro $KRO_VERSION and ${names[*]} applied to context $context"
