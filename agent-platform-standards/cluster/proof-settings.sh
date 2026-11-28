#!/usr/bin/env bash
# Print the settings template for a named kind proof cluster.
set -euo pipefail
name=${1:-}
if [[ $# != 1 || ! "$name" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ ]]; then
  echo "usage: cluster/proof-settings.sh NAME" >&2
  exit 2
fi
here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
sed "s/^KRO_CONTEXT=<KRO_CONTEXT>$/KRO_CONTEXT=kind-$name/" "$here/settings.example.env"
