# Agent lifecycle: front sheet

Every agent is checked three times, each answering a different question. A failed eval or smoke
test stops the release. A failed monitor check raises an alert.

| Check | Question | Where it runs | When |
|---|---|---|---|
| **Eval** | Does it use its skills and tools well? | GitLab, against a temporary copy on a non-prod cluster | Every change, before release |
| **Smoke test** | Is it wired up on this cluster? | A Job inside the cluster, started by Flux | Every release, on every cluster |
| **Monitor** | Is it still working? | A small pod inside the cluster | Every minute, plus a real question every 15 minutes |

The smoke test and the monitor run the same checks: model config, agent status, pod, skills, tools,
and a live answer.

## How a change reaches prod

1. **Build (GitLab).** A merge builds one artifact for that commit and stores it in Nexus.
2. **Eval (GitLab).** Each agent is asked set questions, several times over. *Fails: nothing is
   released.*
3. **Register (Nexus).** The score is recorded against that exact artifact, which is then signed.
4. **Pre-prod (Flux).** The cluster pulls the artifact and runs the smoke test. *Fails: it can't be
   promoted.*
5. **Prod (Flux).** The same artifact is promoted, not rebuilt, and smoke-tested again. *Fails: prod
   goes back to the last good release.*
6. **Monitor (Grafana).** Checks carry on from there. *Fails for 5 minutes: an alert and a
   GitLab ticket, which a second agent, the agent doctor, investigates.*

## What happens on the clusters

| Event | What gives us feedback |
|---|---|
| **New cluster** | Flux installs the agents and the smoke test runs by itself. The cluster is ready for use when that passes. The monitor starts at the same time |
| **Cluster or kagent upgrade** | Run the GitLab health job before, to get a baseline, and again after. The release smoke test does not rerun by itself, because the release hasn't changed. The monitor questions any agent whose deployment changed within about a minute |
| **An ordinary day** | The monitor catches expired model keys, missing tools, deleted agents and restarts that went wrong |

## Touchpoints

| System | Its part |
|---|---|
| GitLab | Builds, runs the eval, promotes, and runs health checks on demand |
| Nexus | Holds the artifacts and the eval scores |
| Flux | Deploys from Nexus and starts the smoke test. GitLab never pushes to prod |
| Azure DevOps | Its part in deployment at work still has to be mapped to this flow |
| Grafana | Dashboard and alerts |

## Where it stands

- **Proven in the home lab (kagent 0.10.7):** eval blocking a bad change, smoke tests, promotion,
  prod rollback, the monitor, the dashboard, and the agent-down alert.
- **Partly proven:** the agent doctor. On a small real model it found the right cause in 11 of 15 runs; 3
  gave no answer in time.
- **Not proven yet:** the GitLab jobs on a real runner, the work cluster with its network policies,
  an alert reaching a person, and the agent doctor on your own model.

## Decisions needed

1. How GitLab reaches the non-prod cluster for the eval. Suggested: a federated login, no stored secret.
2. Which non-prod cluster gets the monitor first.
3. Who receives the alerts, and where.
4. Who writes the eval questions for each agent. Suggested: the team that owns the agent.

Detail: the `agent-release-checks` bundle (`README.md`, `CLUSTER-ACCESS.md`, `AGENT-MONITORING.md`).
