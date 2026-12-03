# Work-agent handoff | kagent v0.9.0 to v0.10.7

**Objective.** Reproduce the in-place upgrade in an approved nonproduction workplace cluster and confirm the CRDs, existing Go agent, database and session survive. This is the conventional v0.x deployment without Agent Substrate.

1. Read [LAB-RESULT.md](LAB-RESULT.md) for the successful rehearsal and CRD comparison. Confirm that the source really is v0.9.0 and the approved target is v0.10.7. Record actual chart releases, mirrored images, database, namespace and matching AKS context.
2. Follow [REHEARSE.md](REHEARSE.md). Use an existing approved Go test agent and model route. The synthetic fixture is optional and only supplies a predictable model response for a fresh rehearsal. Follow [BACKUP-AND-ROLLBACK.md](BACKUP-AND-ROLLBACK.md) to back up PostgreSQL, prove the restore path and capture the rollback revisions. Establish an existing session before changing either Helm release.
3. Render both chart versions against the target's reviewed values. Run server-side dry-run for workload manifests and inspect the actual cluster's APIs first. Apply the v0.10.7 CRD release before the v0.10.7 application release. Preserve the database, source records and original Agent object.
4. Verify the old controller has gone, the new controller and agent are Ready, and the original session replies on the upgraded controller. Check stored session data, API identity and image digests. Verify that Substrate is absent and the approved UI/tool policy is effective.
5. Return a short **Passed, Failed or Unverified** evidence table covering release versions, Agent and ModelConfig API versions, runtime default, preserved object identity, database migration state, session replay, image provenance, startup disruption and rollback readiness. Keep workplace manifests, backups and endpoints inside the workplace.

**Security approval.** Use the [v0.10.7 board review and workbook](security-review/README.md) for the outstanding controller finding, exact digest checks and PostgreSQL review.

**Lab outcome.** The direct upgrade passed. The database schema moved from 3 to 7, the same agent and session worked after the old controller exited, and the runtime default changed from Python to Go. Workplace AKS, continuous availability and rollback remain to be verified. [Lab record](LAB-RESULT.md)
