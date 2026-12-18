# Goal for the work agent: get the checks working on one cluster

You have one non-prod cluster, admin on it, and freedom to run any `kubectl` command there. Flux is off
for this pass, so apply things directly. Work through the goals in order, work out the details yourself,
and keep going until every box is ticked.

**The goal:** one agent, with one skill and one tool, passes the smoke test and the eval, is checked all
the time, and its health metrics reach Grafana's data source.

Keep it to one agent. Once it works, the same setup is the template for the others.

## Desired state

Tick a box only when you have seen the proof yourself. Save the output as you go in `PROGRESS.md`.

- [ ] **1. One agent is running.** It has a working ModelConfig, one skill and one read-only tool.
  *Proof:* `Accepted` and `Ready` are both True, and the agent's pod is running.
- [ ] **2. The smoke test passes as a Job on the cluster.**
  *Proof:* the Job completed, and its log shows PASS for model, agent, pod, skills, tools and ping.
- [ ] **3. The eval passes against the same agent.** It has a ping question, one that needs the skill, and
  one that needs the tool, each asked 3 times.
  *Proof:* the eval prints PASS, with no coverage gaps and no `TODO` left.
- [ ] **4. The monitor is running.**
  *Proof:* its `/metrics` page shows `agent_healthy{...,agent="<your agent>"} 1`.
- [ ] **5. The metrics reach Grafana's data source through Alloy.**
  *Proof:* a query for `agent_healthy` against that data source (Mimir or Prometheus) returns your agent,
  and `agent_checks_last_run_timestamp_seconds` is less than 5 minutes old.
- [ ] **6. A real failure shows up.** Add a tool name that doesn't exist to the agent, then put it back.
  *Proof:* the smoke test fails and names the tool; `agent_healthy` goes to 0 in the data source, then
  back to 1 after the fix.
- [ ] **7. Ready for David to add the dashboard.**
  *Proof:* `PROGRESS.md` gives the name of the Grafana data source that holds the metrics, and the value
  of the `cluster` label on them (or says there isn't one).

## How it works at home

Built and tested on kind with kagent 0.10.7.

| Part | Files | What it does |
|---|---|---|
| Smoke test | `smoke/agent_checks.py`, `flux/smoke/` | A Job checks the wiring, then asks the agent one real question |
| Eval | `eval/agent_eval.py`, `eval/gen_checks.py` | Asks set questions and scores the answers. At home it runs from outside the cluster, through a port-forward |
| Monitor | `monitor/`, `flux/monitor/` | A small pod repeats the smoke checks every minute and serves them as metrics. It asks a real question every 15 minutes |
| Dashboard | `flux/monitor/dashboard.json` | David imports this by hand |
| Permissions | `flux/platform/smoke-rbac.yaml` | A read-only service account that the Job and the monitor share |

At home, CI copied the Python files next to the manifests and Flux applied them. Here you do both by hand.
The metrics path was tested with real Alloy, Mimir, Loki and Grafana (`tests/lgtm-lab/`), by following the
commands below: both opt-ins worked, a broken agent showed as failing in Mimir after about a minute, and it
showed healthy again about 20 seconds after the fix. At home the agent's model was a mock, and the lab has
no network policies, Istio or agentgateway.

`AGENT-MONITORING.md` and `README.md` have more detail. Values to change for work are marked `WORK:`.

## Example commands

Starting points, to adapt to your cluster.

**Look around first**

```sh
kubectl config current-context        # make sure it's the right cluster
kubectl -n kagent get agents,modelconfigs,remotemcpservers,deploy,svc
kubectl get pods -A | grep -i alloy
kubectl get crd | grep -E 'podmonitors|prometheusrules'
kubectl get kustomizations -A         # Flux must not be managing what you're about to change
```

If an agent with one skill and one read-only tool already exists, use it. If not, create one:
`tests/live-test-agent.yaml` is an example. Copy the skill, model and tool settings from agents that
already work on the cluster.

**Smoke test**

```sh
kubectl apply -f flux/platform/smoke-rbac.yaml
mkdir -p build && cp -r flux/smoke build/smoke && cp smoke/agent_checks.py build/smoke/
# in build/smoke/job.yaml: set the image, and change args to ["--agent", "kagent/<your agent>"]
kubectl apply -k build/smoke
kubectl -n kagent logs -f job/agent-checks
```

A Job can't be changed once created, so delete it before running it again.

**Eval** (needs Python with PyYAML)

```sh
kubectl -n kagent port-forward svc/kagent-controller 8083:8083 &
kubectl -n kagent get agent <your agent> -o yaml | python3 eval/gen_checks.py --out build/checks --manifests -
# fill in the TODO questions in build/checks/<your agent>.yaml
python3 eval/agent_eval.py --checks build/checks --controller http://localhost:8083 --report build/eval.json
```

Pick a skill question the model can't answer without the skill, such as a detail found only in that
skill's text. The tool question must be read-only, because the eval really calls the tool.
`checks/example-tools-agent.yaml` is a filled-in example.

**Monitor**

```sh
cp -r flux/monitor build/monitor
cp smoke/agent_checks.py monitor/agent_monitor.py monitor/incidents.py build/monitor/
# in build/monitor:
#   deployment.yaml     set the image, and add "--selector", "agent-checks=enabled" to args
#   monitor.env         set EXPECT_AGENTS=<your agent>
#   kustomization.yaml  remove rules.yaml and the agent-monitor-dashboard block (not needed on this pass);
#                       remove podmonitor.yaml too if the cluster has no PodMonitor CRD
kubectl -n kagent label agent <your agent> agent-checks=enabled
kubectl apply -k build/monitor
kubectl -n kagent port-forward deploy/agent-monitor 8080:8080 &
curl -s localhost:8080/metrics | grep agent_
```

Without the selector, the monitor checks every agent on the cluster, and each one costs about 96 short
model questions a day. With it, you add another agent later just by labelling it.

**Alloy**

The monitor already opts in, both ways we use:

| If your Alloy finds | The opt-in | Where it's set |
|---|---|---|
| PodMonitors | label `shipto.lgtm: "true"` on the PodMonitor | `flux/monitor/podmonitor.yaml` |
| Annotated pods | annotation `prometheus.io/scrape: "true"`, with the port and path | `flux/monitor/deployment.yaml` |

So there may be nothing to do. Read Alloy's running config to see what it really selects on, and which
namespaces it covers:

```sh
kubectl get configmaps -A | grep -i alloy
kubectl -n <alloy namespace> get configmap <name> -o yaml | grep -nE 'podmonitors|match_labels|shipto|annotation_|namespaces|remote_write'
```

If it looks for a different label or annotation, change the monitor to match and leave Alloy alone. Only if
Alloy has neither kind of discovery, add one: `tests/lgtm-lab/alloy.yaml` is the config that worked at home.

If Alloy does both, the metrics arrive twice under different `job` labels. That's harmless: the dashboard
and alerts allow for it. If several Alloy pods scrape the same target without clustering, Mimir may reject
the duplicates.

**Check the metrics arrived**

```sh
# for Mimir, the query URL ends in /prometheus
PROM_URL=<the data source's query URL> PROM_ORG_ID=<tenant, if any> python3 monitor/ask_metrics.py
```

The reason for each failure is in the monitor's log. If Alloy collects pod logs, it's in Loki too:
`{namespace="kagent"} |= "agent_check"`.

## Ground rules

- **This cluster only.** Never prod, and no GitLab, Azure DevOps or Flux changes on this pass.
- **Alloy is shared.** Save its config before you change it, only add to it, and check afterwards that it's
  healthy and other metrics still arrive. If not, put the old config back.
- **Network, mesh and security policies:** don't delete or weaken existing ones. If one blocks you, you may
  add a narrow rule for these checks only. Write it down.
- **Don't make a check pass by weakening it.** Fix the cause, or report it.
- **Stuck on one goal?** Write down what you tried and the exact error, then carry on with any goals that
  don't depend on it.
- Keep secrets, internal hostnames and cluster names out of anything that leaves the work environment.

## When you finish

Leave `PROGRESS.md` with:

- each goal: done or not, and its proof;
- everything you created or changed on the cluster, and how to undo it. With Flux off, this is what has to
  go into Git later;
- anything that worked differently from home;
- the steps for adding the next agent.

## For David: the dashboard

In Grafana: **Dashboards > New > Import**, upload `flux/monitor/dashboard.json`, then choose the data source
named in `PROGRESS.md` at the top of the dashboard. You should see one agent, healthy, with a dip from
goal 6. The alerts panel stays empty, because alert rules aren't part of this pass.

## Next pass, not now

- **GitLab pipeline:** run the eval before a release, ship the smoke test and monitor with it, and stop a
  promotion when they fail. See `WORK-AGENT-PROMPT-PASS-2.md`.
- Turn Flux back on and put this pass's changes in Git, or Flux may undo them.
- Alert rules and who receives them. `flux/monitor/rules.yaml` carries `shipto.lgtm: "true"`, so Alloy can
  sync it to Mimir. At home `AgentDown` fired there.
- The rest of the agents.
- The agent doctor (`AGENT-DOCTOR.md`).
