# Agent release checks for kagent

> **Work agent: start with `CLUSTER-GOAL.md`.** It is the goal for the current pass: one agent, on one
> cluster, with kubectl only. The GitLab pipeline comes in the next pass.

Checks that every agent in a release can use its **model config**, **skills** and **tools**,
before and after Flux deploys it. Built and tested on **kagent 0.10.7** (the Go runtime) with Flux.

Two layers, because they answer different questions:

| | Smoke (`smoke/agent_checks.py`) | Eval (`eval/agent_eval.py`) |
|---|---|---|
| Question | Is it wired up in this cluster? | Does it use its skills and tools well? |
| Per-agent setup | None | One checks file per agent (generated, then filled in) |
| When | Every environment, every release, as a Job Flux runs after the agents | Once per change, before the release reaches any environment |
| Model config | ModelConfig exists and is accepted; a live call answers | Optional exact or content checks |
| Skills | Every skill init container in the running pod exited 0 | A question only the working skill answers well |
| Tools | Each tool server accepted; each tool the agent names is one the server discovered; sub-agents Ready | A read-only question per tool; checks the agent **called** that tool |

## Files

```
smoke/agent_checks.py        generic smoke test, standard library only (runs in python:3.12-alpine)
eval/gen_checks.py           writes checks/<agent>.yaml for every agent, skills and tools filled in
eval/agent_eval.py           runs the checks files; enforces that every skill and tool has a case
checks/example-tools-agent.yaml   a filled-in example (skill + real tool call) that passed live
flux/cluster.yaml            OCIRepository (cosign-verified) + agents + agent-checks Kustomizations
flux/smoke/                  the Job, its kustomization (configMapGenerator), release.env
flux/platform/smoke-rbac.yaml    read-only identity for the Job; apply with the platform, not the release
tests/                       offline unit tests; the live test agent and tool-calling mock model
FRONT-SHEET.md               start here: the whole lifecycle on one page (front-sheet.html is the visual version)
AGENT-MONITORING.md          running the checks from GitLab and all the time: metrics, alerts, dashboard
AGENT-DOCTOR.md              a failure opens a GitLab ticket, and a second agent investigates it
monitor/incidents.py         opens, updates and closes those tickets
flux/doctor/                 the doctor agent, its runbook and read-only Kubernetes tools
flux/drill/                  an agent that fails on purpose, to test the whole chain
tests/doctor-lab/            lab stand-ins used to test the doctor
monitor/agent_monitor.py     the same checks on a timer, as Prometheus metrics
monitor/ask_metrics.py       lets a pipeline ask the metrics instead of the cluster
flux/monitor/                its Deployment, PodMonitor, alert rules and Grafana dashboard
ci/gitlab-agent-checks.yml   two GitLab jobs: run the checks, or ask the metrics
CLUSTER-ACCESS.md            how CI reaches the clusters: what the PoC did, options, recommendation
reference-pipeline/          the full CI flow these checks came from (eval, registry, signing,
                             promotion with rollback), proven on local kind clusters
```

## Use it

1. **Generate checks files** for the agents you deploy (from a cluster, or from your manifests):
   ```sh
   python3 eval/gen_checks.py --out checks/ --cluster -n kagent
   kubectl kustomize agents/overlays/prod | python3 eval/gen_checks.py --out checks/ --manifests -
   ```
   Each file lists the agent's skills and tools with `TODO` questions. Fill them in:
   one question per skill that needs the skill, one **read-only** question per tool with
   `expect_tool_call`. Rerun any time: existing files are kept, and it prints what is still missing.
2. **Run the eval** against a cluster where the release candidate runs (port-forward the controller):
   ```sh
   kubectl -n kagent port-forward svc/kagent-controller 8083:8083 &
   python3 eval/agent_eval.py --checks checks/ --controller http://localhost:8083 --report report.json
   ```
   Minimums come from the environment, not the checks files: `EVAL_MIN_THRESHOLD` (default 0.8),
   `EVAL_MIN_REPEATS` (default 3). A missing checks file, an uncovered skill or tool, or a `TODO`
   fails the agent.
3. **Ship the smoke test with the release.** CI copies `smoke/agent_checks.py` into the release's
   `smoke/` folder next to `flux/smoke/*`, and writes `release.env` with `RELEASE`, a unique
   `BUILD_ID` and `EXPECT_AGENTS` (comma-separated names of every agent the release ships).
   Apply `flux/platform/smoke-rbac.yaml` once per cluster, and wire Flux as in `flux/cluster.yaml`.
4. **Gate on it.** The `agent-checks` Kustomization is Ready only when the Job passed on that
   revision. See `reference-pipeline/ci/promote.sh` for a gate that waits for that, promotes, and
   rolls prod back to the last confirmed-good release on failure.

Run the smoke test by hand from a laptop at any time:
```sh
python3 smoke/agent_checks.py --selector kustomize.toolkit.fluxcd.io/name=agents \
  --controller http://localhost:8083
```

Per-agent smoke tuning is by annotation on the Agent:
`release-checks/ping-question`, `release-checks/ping-expect` (exact answer). Without them, any
completed, non-empty answer proves the model path works.

## What was proven, and how

On kind with kagent 0.10.7, Flux 2.9, kro 0.9.4 and kagent's built-in tool server:

- A test agent with one skill and one tool from `kagent-tool-server` passed every smoke column, and
  the eval (ping, skill, tool) at 1.0 over 3 runs each. The agent really called `k8s_get_resources`
  and the cluster's pod list came back.
- Failures caught: a tool the server doesn't offer (smoke names it); a skill version that doesn't
  exist (smoke fails instead of passing on the old pod, and names `skills-init CrashLoopBackOff`);
  an unfilled checks file; a removed skill (eval scored 0 and blocked the release).
- Pipeline (reference-pipeline/): eval-gated pre-prod, cosign-verified Flux sources (an unsigned
  artifact tagged by hand was refused), promotion, and automatic rollback of a prod-only break to the
  last confirmed-good release, with prod healthy again afterwards.

A mock model stood in for a real one in these tests, so the answers were fixed. Real answers vary:
that is why every question runs several times and scores a pass rate.

## kagent behaviour these checks rely on (0.10.7)

- Errors come back as HTTP 200 inside the A2A result (`kagent_error_code`, task state). Never trust
  the status code.
- A2A path needs the trailing slash: `/api/a2a/<ns>/<name>/`. Use a fresh `contextId` per call.
- Tool calls appear as `data` parts with `metadata.adk_type: function_call` in the task history.
- kagent rewrites `Accepted` and `status.observedGeneration` on every change, but the `Ready`
  condition only when it flips, so its own `observedGeneration` goes stale. Judge "current" from
  `status.observedGeneration`.
- Skills are fetched by a `skills-init` init container with a shallow `git clone`: the git server
  must support shallow clones (GitLab does), and `skills.gitRefs` may not be an empty list.

## Not covered yet

- How CI reaches a private AKS cluster: see `CLUSTER-ACCESS.md` (the PoC used local kubeconfigs).
- Not tested on a work cluster. Values to set are marked `WORK:` in `flux/`.
- Agents with git skills stay down after a node restarts in place (a kagent 0.10.7 fault): see
  `AGENT-MONITORING.md`.
- Tool questions must be read-only: the eval really calls the tools.
- No judge model for open-ended answers; checks are phrase-based.
- `reference-pipeline/` assumes kind for the eval cluster and a kro `ReleasedAgent` template; adapt
  the paths and contexts to your layout.
