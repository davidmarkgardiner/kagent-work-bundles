# Addendum: testing agents from GitLab, and watching them all the time

The same checks (`smoke/agent_checks.py`) now run in three places, so "healthy" means the same
thing everywhere:

| When | What runs | How it starts | What a failure does |
|---|---|---|---|
| Each release, on each cluster | Job `agent-checks` (`flux/smoke/`) | Flux, after the agents are applied | The Kustomization is not Ready, so promotion stops |
| On demand: before and after a kagent upgrade, or on a schedule | A GitLab job (`ci/gitlab-agent-checks.yml`) | Pipeline | The job fails |
| **All the time, on each cluster** | Deployment `agent-monitor` (`flux/monitor/`) | Flux | Metrics go to Prometheus or Mimir, and Grafana alerts |

Release tests catch a bad release. The monitor catches what breaks afterwards: an expired model
key, a tool server that drops a tool, a node restart, a kagent upgrade, a deleted agent.

## Which test belongs at which pipeline step

| Step | Test | Why there |
|---|---|---|
| Register an agent (before any environment) | Eval, `eval/agent_eval.py` | Does it use its skills and tools well? Record the score with the release |
| Promote to pre-prod, then prod | The release Job, gated as in `reference-pipeline/ci/promote.sh` | Is this release wired up on this cluster? |
| After that | The monitor | Is it still working? |

## The monitor

`monitor/agent_monitor.py` is one small pod per cluster, Python standard library only. It uses the
same read-only service account as the release Job.

- **Every 60 s, free:** model config, agent status, pod, skills, tools.
- **Every 15 min, costs tokens:** a real question to each agent. It also asks straight away when an
  agent is new or its spec or Deployment changes, and every 60 s while an agent is failing.
  Cost: 96 short questions per healthy agent per day. Change it with `--ping-interval`.
- **It finds agents by itself.** New agents need no setup.

Why a Deployment and not a CronJob: a CronJob's pod is gone before Prometheus can read per-agent
results, so it would need a Pushgateway. Kubernetes metrics alone would only say "a job failed",
not which agent.

### Metrics

| Metric | Meaning |
|---|---|
| `agent_healthy{agent_namespace,agent}` | 1 if every check passed, else 0 |
| `agent_check_ok{agent_namespace,agent,check}` | per check: `model`, `status`, `pod`, `skills`, `tools`, `ping`. Checks stop at the first failure |
| `agent_ping_seconds{agent_namespace,agent}` | time taken by the last successful answer |
| `agent_checks_agents` | agents looked at in the last run |
| `agent_checks_last_run_timestamp_seconds` | when the last run completed |

The reason for a failure is in the pod's log, one JSON line each (so Loki can search it):
`{"event": "agent_check", "agent": "kagent/x", "healthy": false, "failed_check": "tools", "error": "..."}`

### Alerts (`flux/monitor/rules.yaml`)

| Alert | Fires when | Severity |
|---|---|---|
| `AgentDown` | an agent has failed every run for 5 minutes | critical |
| `AgentFlapping` | an agent switched between healthy and failing 6 or more times in an hour | warning |
| `AgentMonitorStale` | no completed run for 15 minutes (+5), including when the monitor itself is gone | critical |
| `AgentMonitorFindsNothing` | the monitor runs but there are no agents | critical |

All are grouped by `cluster`. That label has to come from your collector (Alloy).

### Install

1. Apply `flux/platform/smoke-rbac.yaml` once per cluster (already there if the release Job runs).
2. When CI builds the release artifact, copy `flux/monitor/*` to `monitor/`, and copy
   `smoke/agent_checks.py`, `monitor/agent_monitor.py` and `monitor/incidents.py` in beside them. Write
   `EXPECT_AGENTS=a,b,c` to `monitor.env`: without it, a deleted agent just vanishes from the
   metrics and nothing alerts.
3. Add the `agent-monitor` Kustomization from `flux/cluster.yaml`. It has no `dependsOn`, so it
   keeps reporting when a release is broken.
4. Set the `WORK:` values: the image, the controller address, and the labels your collector and
   Grafana look for.
5. Send `severity=critical` to the right channel in your existing Alertmanager or Grafana contact
   points. Nothing here configures who gets notified.

Check these before installing at work:

- **PodMonitor and PrometheusRule CRDs** must exist, and Alloy or the Prometheus operator must
  discover them in the `kagent` namespace. If rules are managed centrally (the Mimir ruler or
  Grafana-managed alerts), copy the four expressions there and drop `rules.yaml`.
- **Network policies** must allow: the monitor to the kagent controller (8083) and the Kubernetes
  API, and the collector to the monitor (8080). With strict Istio mTLS the collector's scrape may
  need an exception for that port. Agree it with the owner of the security merge request; don't
  loosen a policy to make this work.

### Tickets and diagnosis

The monitor can also open a GitLab ticket and have another agent investigate: see `AGENT-DOCTOR.md`.

## Running the tests from GitLab

`ci/gitlab-agent-checks.yml` has two jobs. Start either from "Run pipeline" or a schedule, with the
variable `RUN_AGENT_CHECKS`:

| `RUN_AGENT_CHECKS` | Job | Needs | Tells you |
|---|---|---|---|
| `direct` | `agent-checks` runs the smoke test from the runner | A route to the cluster's API and a kubeconfig; `flux/platform/ci-checks-rbac.yaml` | Full result with reasons, tested now |
| `metrics` | `agent-health` asks Prometheus or Mimir | Only HTTPS to the metrics endpoint. **No cluster access** | Pass or fail per agent, as of the last run. Fails if the data is stale |

If runners can't reach private AKS API servers (see `CLUSTER-ACCESS.md`), use `metrics`. Don't use
it to gate a release: it says how the agents are, not which release they run. The release Job does
that.

## What was tested

On kind with kagent 0.10.7, Flux, and Prometheus, Alertmanager and Grafana (kube-prometheus-stack).
The monitor was delivered as an OCI artifact from Nexus through Flux.

| Case | Result |
|---|---|
| Model provider rejects the key (401, which kagent returns inside an HTTP 200) | `ping` failed, `AgentDown` fired and reached Alertmanager |
| Skills can't load after a node restart | `status` failed, naming `skills-init`; `AgentDown` fired |
| An agent names a tool its server doesn't offer | `tools` failed on the next run, naming the tool; healthy on the next run after the fix |
| An expected agent doesn't exist | `status` failed: "expected agent not found in the cluster" |
| Broken agent fixed by a new rollout | Healthy on the next run; its alert cleared |
| Monitor scaled to zero | `AgentMonitorStale` fired about 20 minutes later, reached Alertmanager, and cleared within a minute of the monitor coming back |
| Dashboard | Loaded by Grafana's sidecar and checked by eye |
| Alert rules | `tests/run_rules_test.sh` (promtool): all four alerts, plus a rollout blip that must stay quiet |
| Alloy to Mimir and Loki (`tests/lgtm-lab/`) | Metrics arrived through both opt-ins: the label `shipto.lgtm: "true"` on the PodMonitor, and the `prometheus.io/scrape` annotation on the pod. Alloy synced the alert rules to Mimir's ruler and `AgentDown` fired there. Failure reasons arrived in Loki. The dashboard worked on a Mimir data source |
| Monitor logic | Unit tests in `tests/test_checks.py` |
| `ask_metrics.py` and the smoke script from outside the cluster | Run by hand from a laptop: pass, fail and stale cases |

**Not tested:**

- The two GitLab jobs have not run on a GitLab runner. Their commands were run by hand, and the CI
  identity's permissions were checked with `kubectl auth can-i`, not by logging in as it.
- Istio, network policies and a work cluster.
- Delivery of a notification to a person (Teams, email, ServiceNow).
- Real models: two of the agents used a mock.

## Found while testing: agents with git skills don't survive a node restart (kagent 0.10.7)

When a node restarts, Kubernetes restarts the pod in place and keeps its `emptyDir`. kagent's
`skills-init` container then clones into a folder that already exists and fails every time:

```
fatal: destination path '/skills/fleet-health' already exists and is not an empty directory.
```

The agent stays down until its pod is replaced (`kubectl -n <ns> rollout restart deploy/<agent>`).
Draining a node, as a normal AKS upgrade does, creates new pods and is not affected. A reboot in
place is. The monitor reports it as `status` failing with `skills-init CrashLoopBackOff`.

## Good to know

- Each question creates a chat session in kagent. The checks send `X-User-Id: release-checks`, so
  these stay out of people's history, and delete the session after a pass. kagent only marks it as
  deleted: the rows stay in its database, so include them in any database clean-up. If
  authentication sits in front of the controller, check how it treats that header.
- `AgentDown` waits 5 minutes so that a normal rollout doesn't alert. Raise `for:` if your rollouts
  take longer.
- A healthy result proves the agent is wired up and answering, not that its answers are good. That
  is the eval's job.

## For the work agent

1. Read this page and `flux/monitor/`. Record in `COMPARISON.md` what work already has: the
   collector, where alert rules live, how dashboards are delivered, and the contact points.
2. Propose the install for **one non-prod cluster**, with the `WORK:` values filled in and the
   daily ping cost for the number of agents there. Wait for David's approval.
3. After installing, prove it: break a test agent (name a tool that doesn't exist), and show the
   alert arriving where people will see it. Then fix it and show it clear.
4. Check whether any agent with git skills is exposed to the node-restart fault above.
