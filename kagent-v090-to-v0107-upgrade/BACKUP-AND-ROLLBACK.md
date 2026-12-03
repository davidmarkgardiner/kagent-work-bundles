# PostgreSQL backup and rollback | kagent v0.9.0 to v0.10.7

Use the same approved nonproduction context, namespace and release names as [the rehearsal](REHEARSE.md). Run the examples in Bash. Save the actual pre-upgrade revisions and a tested recovery point before starting either upgrade.

## 1. Capture Helm, Kubernetes and database state

Create a private evidence directory and use the approved encrypted workplace backup location for retention. Helm values, database data and resource manifests may contain restricted information.

```bash
umask 077
BACKUP_DIR=$(mktemp -d)
helm --kube-context "$CTX" -n "$NS" history "$APP_RELEASE" -o json > "$BACKUP_DIR/app-history.json"
helm --kube-context "$CTX" -n "$NS" history "$CRD_RELEASE" -o json > "$BACKUP_DIR/crd-history.json"
PRE_APP_REV=$(jq -er '[.[] | select(.status=="deployed")][-1].revision' "$BACKUP_DIR/app-history.json")
PRE_CRD_REV=$(jq -er '[.[] | select(.status=="deployed")][-1].revision' "$BACKUP_DIR/crd-history.json")

for release in "$APP_RELEASE" "$CRD_RELEASE"; do
  helm --kube-context "$CTX" -n "$NS" get values "$release" -o yaml > "$BACKUP_DIR/$release-values.yaml"
  helm --kube-context "$CTX" -n "$NS" get manifest "$release" > "$BACKUP_DIR/$release-manifest.yaml"
done
kubectl --context "$CTX" -n "$NS" get agent,modelconfig,modelproviderconfig,remotemcpserver,sandboxagent,toolserver,memory -o yaml \
  > "$BACKUP_DIR/kagent-resources.yaml"
kubectl --context "$CTX" get crd agents.kagent.dev modelconfigs.kagent.dev -o yaml \
  > "$BACKUP_DIR/core-crds.yaml"
printf 'App revision %s\nCRD revision %s\n' "$PRE_APP_REV" "$PRE_CRD_REV"
```

Adjust the resource list to match the installed APIs and repeat the export for any additional watched namespaces. Retain the GitOps revision, previous approved chart and image digests, Secret references and the approved recovery method for their values. Use the existing credential store for Secrets.

**External or managed PostgreSQL.** Prefer the approved managed snapshot or point-in-time recovery mechanism. Record the restore point, retention, region and access owner. For a portable logical copy, use an approved PostgreSQL client matching the server major version, a read-capable backup identity, and an approved libpq service configuration. Supply credentials through the workplace credential mechanism.

```bash
SOURCE_DB_SERVICE=approved-kagent-source
DUMP="$BACKUP_DIR/kagent-pre-upgrade.dump"
PGSERVICE="$SOURCE_DB_SERVICE" psql -X -v ON_ERROR_STOP=1 \
  -c 'SELECT version, dirty FROM schema_migrations;'
PGSERVICE="$SOURCE_DB_SERVICE" pg_dump --format=custom --file="$DUMP"
test -s "$DUMP" && pg_restore --list "$DUMP" > "$BACKUP_DIR/archive-contents.txt"
```

**Bundled PostgreSQL in a disposable lab.** This is the path used for the v0.9.0 rehearsal. Run it instead of the external dump command when the named PostgreSQL Deployment and database match the lab configuration. The exec stream uses no TTY so the binary archive stays intact.

```bash
DUMP="$BACKUP_DIR/kagent-pre-upgrade.dump"
kubectl --context "$CTX" -n "$NS" exec deploy/kagent-postgresql -- \
  pg_dump --format=custom --username=kagent --dbname=kagent > "$DUMP"
test -s "$DUMP" &&
  kubectl --context "$CTX" -n "$NS" exec -i deploy/kagent-postgresql -- pg_restore --list \
    < "$DUMP" > "$BACKUP_DIR/archive-contents.txt"
```

### Prove the restore path before upgrading

Restore to a separate, empty approved database. Provision required roles and extensions there first. For managed PostgreSQL, use the platform's restore-to-new-instance procedure and run the same validation queries. An archive listing confirms readability. A test restore confirms that the database can actually be recovered.

```bash
RESTORE_CHECK_SERVICE=approved-empty-kagent-restore-check
test "$RESTORE_CHECK_SERVICE" != "$SOURCE_DB_SERVICE" || exit 1
PGSERVICE="$RESTORE_CHECK_SERVICE" psql -X -v ON_ERROR_STOP=1 \
  -c 'SELECT current_database(), inet_server_addr(), current_user;'
```

Confirm that the output identifies the approved empty restore target. Then run the restore and compare the results with the source baseline.

```bash
PGSERVICE="$RESTORE_CHECK_SERVICE" pg_restore --exit-on-error --single-transaction \
  --dbname="service=$RESTORE_CHECK_SERVICE" "$DUMP"
PGSERVICE="$RESTORE_CHECK_SERVICE" psql -X -v ON_ERROR_STOP=1 \
  -c 'SELECT version, dirty FROM schema_migrations;' \
  -c 'SELECT count(*) AS sessions FROM session;' \
  -c 'SELECT count(*) AS events FROM event;'
```

Compare migration status and expected data with the captured baseline. Record the recovery point and restoration time. A logical dump covers one database. The database owner must account for global roles, extensions, tablespaces and permissions separately. [PostgreSQL pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html) · [PostgreSQL pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html)

## 2. Choose the rollback path

Stop the rollout if the controller or agent stays unhealthy beyond the agreed window, the migration is dirty, an existing session cannot continue, the expected API is unusable, or the effective security controls fail. Pause automated reconciliation and remove the upgraded service from user traffic through the approved change process. Record the failed release state, recent events and logs, database migration status and any writes since the recovery point. Preserve the failed database and PVC for diagnosis.

| Condition | First action |
|---|---|
| App upgrade failed or app/session/API checks failed, and PostgreSQL is healthy with a clean schema | Roll back the application and then the CRD release using the previous revisions. The upstream 0.x guide documents compatibility with a clean schema one minor version ahead. Verify that behavior on the exact workplace release pair. |
| Only the CRD release changed | The app stays on its existing revision. Review the CRD rollback gate below, then revert the CRD release and recheck the baseline APIs and Go agent. |
| Migration is dirty, data is missing, or the old app cannot use the current database | Use the verified pre-upgrade recovery point to restore to a separate database. Keep writes paused while the database owner decides how to account for changes after that recovery point. |

### Clean database and application rollback

Use the saved revision numbers and the same Helm ownership established before the upgrade. Check `helm history` again if this is a new shell. Where GitOps owns the releases, revert the pinned releases and reviewed values through GitOps in the same order.

```bash
test -n "${CONTROLLER_DEPLOYMENT:?Set the Helm-owned controller Deployment name}" || exit 1
helm --kube-context "$CTX" -n "$NS" rollback "$APP_RELEASE" "$PRE_APP_REV" --wait --timeout 10m
kubectl --context "$CTX" -n "$NS" rollout status "deployment/$CONTROLLER_DEPLOYMENT" --timeout=5m
```

Set `CONTROLLER_DEPLOYMENT` to the actual Helm-owned controller Deployment before running the block. Verify the v0.9.0 image and check the original session before proceeding to the CRD step.

**CRD rollback gate.** v0.10.7 introduces `AgentHarness`. Rolling a Helm-managed CRD release back to an older revision can remove CRDs introduced during the upgrade and thereby delete their custom resources. Inventory v0.10.7-only resources cluster-wide. If any exist, export them and stop before CRD rollback until the owner has approved how to preserve or retire them. Compare the two rendered CRD manifests and check all workloads sharing those CRDs.

```bash
kubectl --context "$CTX" get agentharnesses.kagent.dev -A
# Run the next command only after the CRD rollback gate is cleared.
helm --kube-context "$CTX" -n "$NS" rollback "$CRD_RELEASE" "$PRE_CRD_REV" --wait --timeout 5m
```

A clean upgrade can leave the database at schema 7 after application rollback. Verify the old application accepts it. Use the recovery branch if it does not. Avoid ad hoc schema edits or force-setting the migration record. [Upstream rollback guidance](https://www.kagent.dev/docs/kagent/0.x/operations/upgrade/#roll-back-kagent)

### Dirty or unusable database

1. Ask the database owner to restore the approved recovery point to a **new database or instance**. Use the restore procedure above and validate the baseline schema, sessions, events, permissions and connection.
2. Revert to the previous approved controller chart and values, but configure it to use the restored database **before starting it**. Keep the original migrated database isolated and available for recovery or reconciliation. Roll back CRDs only after the gate above is cleared.
3. Record the cutoff time. Sessions or events written after the recovery point may be absent from the restored service. Get the service owner's decision on how to reconcile that gap before restoring traffic.

## 3. Verify recovery

Check Helm revisions and actual app/agent image digests. Confirm controller readiness, legacy API reads, the existing Agent UID and intended PostgreSQL/PVC connection. Continue the same pre-upgrade A2A session and verify stored records and approved access paths. Resume traffic and automation only after these checks pass. Record the final migration version, any write gap and how long recovery took.

The Kind upgrade rehearsal created a readable PostgreSQL dump and verified the forward migration. This plan follows the upstream rollback sequence. The application rollback and full restore have yet to be rehearsed on the target.
