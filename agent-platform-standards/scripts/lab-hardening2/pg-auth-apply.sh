#!/usr/bin/env bash
# P1-21 (lab-hardening2, optional step): remove the last trust rule from kagent's Postgres.
#
#   pg-auth-apply.sh <kind-context>
#
# kagent-postgresql already authenticates every TCP client with a client certificate (hostssl ... cert,
# clientcert=verify-full; certificates from the podcert signer postgres.podcert.ate.dev/identity, which binds
# kagent/kagent-controller to kagent_* and ate-system/ate-api-server to substrate_*) and has no plain "host" rule,
# so unencrypted TCP is refused. POSTGRES_HOST_AUTH_METHOD=trust only shapes initdb's default file, which hba_file
# replaces. The one trust rule left is "local all all trust" on the in-pod Unix socket. This step changes it to
# "local all postgres peer": only the OS user postgres (uid 70, the tls-reloader sidecar's own psql) may use the
# socket, as the database user postgres. No restart: the ConfigMap is patched, the projected file updates, and
# Postgres reloads its configuration (the tls-reloader does this within a minute; we ask once ourselves).
# Before-state: evidence/lab-hardening2/before-kagent-postgresql-pg_hba.json. Undo: pg-auth-rollback.sh.
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
need_context "${1:-}"
before="$BEFORE/before-kagent-postgresql-pg_hba.json"
if [[ ! -s "$before" ]]; then   # first apply on this cluster: record the before-state (pg_hba.conf only, no secrets)
  mkdir -p "$BEFORE"
  "${K[@]}" -n kagent get configmap kagent-postgresql -o json |
    python3 -I -c 'import json,sys; print(json.dumps({"data": {"pg_hba.conf": json.load(sys.stdin)["data"]["pg_hba.conf"]}}, indent=2))' > "$before"
  say "recorded the before-state in $before"
fi
"${K[@]}" -n kagent patch configmap kagent-postgresql --type merge --patch-file "$HARDEN/pg-hba-hardened.json"
say "waiting for the projected pg_hba.conf to update in the pod (kubelet sync, up to 3 minutes)"
for _ in $(seq 1 36); do
  if "${K[@]}" -n kagent exec deploy/kagent-postgresql -c tls-reloader -- grep -qx 'local all postgres peer' /etc/postgresql/pg_hba.conf; then
    "${K[@]}" -n kagent exec deploy/kagent-postgresql -c tls-reloader -- psql -U postgres -d postgres -Atc 'SELECT pg_reload_conf()'
    "${K[@]}" -n kagent exec deploy/kagent-postgresql -c tls-reloader -- psql -U postgres -d postgres -Atc \
      'SELECT line_number, type, user_name, auth_method FROM pg_hba_file_rules'
    say "applied"
    exit 0
  fi
  sleep 5
done
die "pg_hba.conf did not update in the pod within 3 minutes; run pg-auth-rollback.sh $CONTEXT"
