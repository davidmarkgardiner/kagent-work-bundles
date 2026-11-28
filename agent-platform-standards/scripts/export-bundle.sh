#!/usr/bin/env bash
# Dry export:  scripts/export-bundle.sh OUT_DIR             (allowed without PUBLIC_SAFETY_DENYLIST, with a warning)
# Publication: scripts/export-bundle.sh --publish REVIEW_RECORD OUT_DIR
#              (refused unless PUBLIC_SAFETY_DENYLIST has effective terms and REVIEW_RECORD, kept outside the source
#              tree, names the reviewer, the date and the SHA-256 of every shipped screenshot; docs/EXPORT.md)
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
if [[ $# == 3 && $1 == --publish && -n $2 && -n $3 ]]; then
  exec python3 -B -I "$root/tools/export_bundle.py" publish "$3" --screenshot-review "$2"
fi
if [[ $# != 1 || -z $1 ]]; then
  printf 'Usage: %s OUT_DIR | --publish REVIEW_RECORD OUT_DIR\n' "${0##*/}" >&2
  exit 2
fi
exec python3 -B -I "$root/tools/export_bundle.py" build "$1"
