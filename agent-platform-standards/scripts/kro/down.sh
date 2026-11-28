#!/usr/bin/env bash
# Remove what the kro install added, scoped to what this project owns (Sol A8).
#   down.sh <instance> ...   delete those SecureAgent instances; kro deletes everything each one generated (its
#                            uk8s-<team>-<purpose> namespace and the objects in it); waits until the namespace is gone.
#   down.sh --project        the SecureAgent and LabPlatform instances this project owns (Sol A6, second review): named
#                            uk8s-* AND labelled app.kubernetes.io/part-of=uk8s-kro (the label every example and lab.sh
#                            apply). Any other instance is listed and left alone. Then this project's RGDs and the
#                            uk8s-secure-agent-identity policy, but only when no instance of any kind is left (an RGD
#                            with someone else's instances stays, exit 1). CRDs are never deleted here: kro's generated
#                            CRDs and kro itself (Helm release, RGD CRD, kro-system) go only with --uninstall-kro on a
#                            verified disposable cluster.
#   down.sh --uninstall-kro --confirm-disposable <cluster>
#                            --project, then the generated CRDs, the kro Helm release, kro's CRD and kro-system. Refused unless the
#                            context is kind-<cluster>, every node is named <cluster>-*, and kube-system holds the
#                            ConfigMap uk8s-disposable-cluster with data.cluster=<cluster> (written only by whoever made
#                            a throwaway cluster; the shared lab cluster has none, so kro is never removed there).
#   --all                    refused: the old full uninstall from any context is gone; use one of the above.
# Only instances labelled app.kubernetes.io/part-of=uk8s-kro and named uk8s-*, their uk8s-* namespaces (a wait that
# fails is exit 1), this project's labelled RGDs and policy, and on a disposable uninstall kro's CRDs and kro-system are touched. Same
# settings file as install.sh. Exit codes: 0 removed, 1 a command failed, 2 usage, missing settings or refused.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

source scripts/disposable-cluster.sh

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[ -f "$SETTINGS" ] || { echo "down.sh: settings file not found: $SETTINGS" >&2; exit 2; }
context=$(sed -n 's/^KRO_CONTEXT=//p' "$SETTINGS" | tail -n 1)
[ -n "$context" ] || { echo "down.sh: KRO_CONTEXT is required" >&2; exit 2; }
usage="usage: down.sh <secureagent-name> ... | --project | --uninstall-kro --confirm-disposable <cluster>"
[ $# -gt 0 ] || { echo "$usage" >&2; exit 2; }
k() { kubectl --context "$context" "$@"; }

remove_instance() { # kind name: delete one kro instance and wait for its generated namespace(s) to go
  local kind=$1 name=$2 namespaces ns
  case "$name" in uk8s-*) ;; *) echo "down.sh: refusing $name: not a uk8s- name" >&2; exit 2;; esac
  if [ -n "$(k get "$kind.kro.run" "$name" --ignore-not-found -o name)" ] && [ "$(owner "$kind.kro.run" "$name")" != uk8s-kro ]; then
    echo "down.sh: refusing $kind $name: not labelled app.kubernetes.io/part-of=uk8s-kro (not owned by this project)" >&2; exit 2
  fi
  namespaces=$(k get namespace -l "kro.run/owned=true,kro.run/instance-kind=$kind,kro.run/instance-name=$name" -o name) || return 1
  for ns in $namespaces; do
    case "$ns" in namespace/uk8s-*) ;; *) echo "down.sh: $kind $name generated $ns, which is not uk8s-*: deletion refused" >&2; return 1;; esac
  done
  k delete "$kind.kro.run" "$name" --ignore-not-found --wait=true --timeout=300s || return 1
  for ns in $namespaces; do
    # A namespace that is still there after the wait is a failed cleanup (Sol A6): exit 1, never ignored.
    k wait --for=delete "$ns" --timeout=300s || { echo "down.sh: $ns still present after deleting $kind $name" >&2; return 1; }
  done
  echo "down.sh: removed $kind $name${namespaces:+ and }$(tr '\n' ' ' <<<"$namespaces")"
}

OWNER=app.kubernetes.io/part-of=uk8s-kro
owner() { # type name: the object's app.kubernetes.io/part-of label, empty when absent or not found
  k get "$1" "$2" --ignore-not-found -o jsonpath='{.metadata.labels.app\.kubernetes\.io/part-of}' 2>/dev/null || true
}

remove_project() { # owned instances only; RGDs only once nothing is left; never CRDs
  local kind plural owned all name left=0
  for kind in SecureAgent LabPlatform; do
    plural="$(tr '[:upper:]' '[:lower:]' <<<"$kind")s.kro.run"
    k get crd "$plural" >/dev/null 2>&1 || continue
    owned=$(k get "$plural" -l "$OWNER" -o jsonpath='{.items[*].metadata.name}')
    for name in $owned; do
      case "$name" in uk8s-*) remove_instance "$kind" "$name" || return 1 ;;
        *) echo "down.sh: keeping $kind $name: labelled but not a uk8s- name" >&2 ;; esac
    done
    all=$(k get "$plural" -o jsonpath='{.items[*].metadata.name}')
    for name in $all; do
      echo "down.sh: keeping $kind $name: not owned by this project (no $OWNER label, or not uk8s-*)" >&2
      left=1
    done
  done
  if (( left )); then
    echo "down.sh: instances not owned by this project remain; RGDs, CRDs and the identity policy kept" >&2
    return 1
  fi
  for rgd in uk8s-secure-agent uk8s-secure-agent-classic uk8s-lab-platform; do
    [ "$(owner resourcegraphdefinition.kro.run "$rgd")" = uk8s-kro ] || continue
    k delete resourcegraphdefinition.kro.run "$rgd" --ignore-not-found --wait=true || return 1
  done
  k delete validatingadmissionpolicybinding uk8s-secure-agent-identity --ignore-not-found
  k delete validatingadmissionpolicy uk8s-secure-agent-identity --ignore-not-found
  echo "down.sh: this project's owned kro instances, RGDs and identity policy removed from $context (CRDs and kro kept)"
}

case "$1" in
  --all)
    echo "down.sh: --all is refused; use --project (keeps kro) or --uninstall-kro --confirm-disposable <cluster>" >&2
    exit 2 ;;
  --project)
    [ $# -eq 1 ] || { echo "$usage" >&2; exit 2; }
    remove_project ;;
  --uninstall-kro)
    [ $# -eq 3 ] && [ "$2" = "--confirm-disposable" ] || { echo "$usage" >&2; exit 2; }
    disposable "$3" "$context" || exit 2
    remove_project
    for crd in secureagents.kro.run classicsecureagents.kro.run labplatforms.kro.run; do
      k delete crd "$crd" --ignore-not-found
    done
    helm uninstall kro --namespace kro-system --kube-context "$context" --wait 2>/dev/null || true
    k delete crd resourcegraphdefinitions.kro.run --ignore-not-found
    k delete namespace kro-system --ignore-not-found --wait=true --timeout=300s
    echo "down.sh: kro and everything it generated removed from disposable cluster $3" ;;
  -*)
    echo "$usage" >&2; exit 2 ;;
  *)
    for name in "$@"; do remove_instance SecureAgent "$name" || exit 1; done ;;
esac
