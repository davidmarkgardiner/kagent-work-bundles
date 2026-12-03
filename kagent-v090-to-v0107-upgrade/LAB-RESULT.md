# kagent v0.9.0 to v0.10.7 upgrade rehearsal

**Result.** The in-place lab upgrade succeeded in the dedicated Kind cluster on 3 December 2026. Both Helm releases are on v0.10.7. The Go agent continued an A2A session first opened on v0.9.0 and returned the expected synthetic reply. Substrate, UI, bundled tools and Python agents were outside this deployment.

## What was verified

- Created an explicit Go Agent on v0.9.0 and ran one A2A request through the controller. Captured its stored session and two events.
- Backed up the lab PostgreSQL database and reused the same PVC. Pinned PostgreSQL at the v0.9.0 chart's 18.3 Alpine image for both stages to isolate the application upgrade. That tag describes the lab setup and is not a production recommendation.
- Upgraded the existing `kagent-crds` Helm release to 0.10.7 before upgrading the existing `kagent` release. The controller migrated the PostgreSQL schema from version 3 to 7. The resulting migration record was clean.
- Confirmed the existing Agent, legacy ModelConfig read and Agent CRD kept their Kubernetes UIDs. The same stored session and two existing events survived the upgrade. A follow-up using the original A2A context succeeded and increased its stored event count to four. A second continuation passed after the last v0.9.0 controller pod was gone.
- Saw the bundled PostgreSQL Deployment roll and the new controller initially retry during its startup. Continuous availability was outside this rehearsal. No rollback or workplace AKS test was performed.

## CRD and values changes

| Area | Outcome |
|---|---|
| API group | `kagent.dev` on both sides. No CRD in the rendered core set was removed and no existing served or storage version changed. |
| Agent and ModelConfig | Both charts serve `v1alpha1` and `v1alpha2` and store `v1alpha2`. Confirmed legacy `v1alpha1` reads before and after. |
| Other existing resources | `RemoteMCPServer`, `ModelProviderConfig` and `SandboxAgent` remain `v1alpha2`. `Memory` and `ToolServer` remain `v1alpha1` in the tested CRD charts. |
| Added resource | `AgentHarness` was absent from v0.9.0 and is served and stored as `kagent.dev/v1alpha2` in v0.10.7. The existing Go Agent required no Harness object to continue. |
| Runtime default | Server dry-run with runtime omitted gave `python` on v0.9.0 and `go` on v0.10.7. Existing explicit `runtime: go` persisted. Explicitly pin runtime in workload manifests so newly applied resources use the intended runtime. |
| Schema examples | The new schemas add Foundry model configuration, RemoteMCPServer TLS fields and a default timeout of 30s. Some agent type and tool-type fields now validate against explicit enums. Server-dry-run actual workplace manifests before rollout. |
| Registry and chart values | For private registries set `controller.goAgentImage` explicitly alongside the controller image. Reconcile values against v0.10.7 and remove old Substrate settings. Disable unwanted subcharts using the dependency keys for the version being rendered. |

For a workplace rollout, snapshot PostgreSQL and export Helm values and custom resources first. Render and compare both exact charts, upgrade CRDs first, then the application. Allow for database startup and repeat the existing-session and runtime checks before approving the cutover. [Upstream 0.x upgrade guide](https://www.kagent.dev/docs/kagent/0.x/operations/upgrade/) · [v0.9.0 release](https://github.com/kagent-dev/kagent/releases/tag/v0.9.0) · [v0.10.7 release](https://github.com/kagent-dev/kagent/releases/tag/v0.10.7)
