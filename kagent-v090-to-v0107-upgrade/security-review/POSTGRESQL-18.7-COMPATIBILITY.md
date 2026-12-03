# PostgreSQL 18.7 compatibility and scan

**Result.** The official `postgres:18.7-alpine3.23` image is available. A fresh, isolated Kind deployment with kagent v0.10.7 completed its database migrations and a real Go-agent A2A request against a synthetic model. PostgreSQL reported 18.7, the kagent database migration record was version 7 and clean, and the agent returned the expected reply. [Official PostgreSQL images](https://hub.docker.com/_/postgres) · [PostgreSQL 18.7 release notes](https://www.postgresql.org/docs/18/release-18-7.html)

| Public Linux amd64 database image | Critical | High | High PostgreSQL package matches |
|---|---:|---:|---:|
| `18.6-alpine3.23` | 1 | 67 | 38 |
| `18.7-alpine3.23` | 0 | 17 | 0 |

The 17 High matches for the 18.7 image are base-package findings. Nine are in OpenSSL, seven in libxml2 and one in BusyBox. Verify the enabled TLS, XML and utility paths and use a patched base or seek an approved exception where needed. The separate kagent controller ordered-JSON finding, CVE-2026-93450, stays open until its input path is verified or the controller is patched. [Controller advisory](https://github.com/go-openapi/swag/security/advisories/GHSA-xh24-9qpg-8w28)

**Exact scan.** Grype 0.122.1, database built 3 December 2026 06:27 UTC. The public Linux amd64 manifest for `docker.io/library/postgres:18.7-alpine3.23` was `sha256:e3e4bb0e8e79a27c00ae2e3c9af7893fab214df6d98b145ad8e3623fe060496e`. The Kind run was a fresh install on local arm64. The workplace still needs its exact mirrored image scan, existing-data upgrade rehearsal and controls review. The [database backup and rollback plan](../BACKUP-AND-ROLLBACK.md) applies to that rehearsal.
