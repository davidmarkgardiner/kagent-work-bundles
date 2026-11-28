#!/usr/bin/env bash
# Undo pg-auth-apply.sh: kagent-postgresql's pg_hba.conf back to the recorded before-state, then a configuration
# reload (no restart).   pg-auth-rollback.sh <kind-context>
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
need_context "${1:-}"
before="$BEFORE/before-kagent-postgresql-pg_hba.json"
[[ -s "$before" ]] || die "no recorded before-state ($before)"
"${K[@]}" -n kagent patch configmap kagent-postgresql --type merge --patch-file "$before"
want=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["data"]["pg_hba.conf"].splitlines()[0])' "$before")
for _ in $(seq 1 36); do
  if "${K[@]}" -n kagent exec deploy/kagent-postgresql -c tls-reloader -- grep -qxF "$want" /etc/postgresql/pg_hba.conf; then
    "${K[@]}" -n kagent exec deploy/kagent-postgresql -c tls-reloader -- psql -U postgres -d postgres -Atc 'SELECT pg_reload_conf()'
    say "rolled back"
    exit 0
  fi
  sleep 5
done
die "pg_hba.conf did not return in the pod within 3 minutes (the ConfigMap is patched back; the tls-reloader reloads when it does)"
