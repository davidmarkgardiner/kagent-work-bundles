#!/usr/bin/env bash
# Undo kagent-tools-apply.sh: the chart role's rules back from the recorded before-state, then the least-privilege
# binding and role removed by name.   kagent-tools-rollback.sh <kind-context>
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
need_context "${1:-}"
before="$BEFORE/before-kagent-tools-clusterrole.json"
[[ -s "$before" ]] || die "no recorded before-state ($before)"
"${K[@]}" patch clusterrole kagent-tools-cluster-admin-role --type merge --patch-file "$before"
"${K[@]}" delete clusterrolebinding uk8s-kagent-tools-least --ignore-not-found
"${K[@]}" delete clusterrole uk8s-kagent-tools-least --ignore-not-found
say "rolled back"
