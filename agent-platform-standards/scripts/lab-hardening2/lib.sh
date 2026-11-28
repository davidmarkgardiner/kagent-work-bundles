# Shared settings for the optional lab step lab-hardening2 (sourced by its apply and rollback scripts).
# shellcheck shell=bash
set -euo pipefail
HARDEN=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(CDPATH='' cd -- "$HARDEN/../.." && pwd -P)
BEFORE=${HARDEN2_BEFORE:-$ROOT/evidence/lab-hardening2}
say() { echo "lab-hardening2: $*"; }
die() { echo "lab-hardening2: $*" >&2; exit 2; }
# need_context <context>: a kind context only, and at least 5 GiB of memory available before any cluster step.
need_context() {
  [[ "${1:-}" == kind-* ]] || die "usage: <script> <kind-context> ... (refusing context '${1:-}')"
  CONTEXT=$1
  K=(kubectl --context "$CONTEXT")
  local avail
  avail=$(awk '/^MemAvailable:/ {print int($2 / 1048576)}' /proc/meminfo)
  (( avail >= 5 )) || die "only $avail GiB of memory available, need 5 GiB"
}
