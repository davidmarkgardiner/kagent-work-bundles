# Prompt for the work agent: compare and improve (pass 2)

You are improving how we release kagent agents at work. The work clusters run kagent 0.10.7, and
the MCP servers sit behind agentgateway. A home-lab version of the same release flow was built and
tested end to end. Everything about it is in this folder: read `README.md` first, then
`reference-pipeline/`.

Your job on this pass: **compare what is deployed at work with the home-lab version, propose
improvements, and implement only the ones David approves.** Keep a written list of everything you
don't do, for the next pass.

## Scope of this pass

Focus on these three areas only:

1. **The GitLab pipeline:** build, release (the Nexus artifact), and the smoke tests it runs.
2. **The Azure DevOps (ADO) side:** how it deploys, and how it smoke-tests after deploying.
3. **Eval:** how agents are evaluated before release (questions, scoring, gating, where results
   are recorded).

Out of scope on this pass:

- **Naming and security hardening.** An existing merge request already covers naming, Istio
  network policies and agentgateway policies. Don't redo or reopen that work, and don't weaken
  it: new Jobs or pipelines must work inside those policies. If one blocks a check, report it and
  don't work around it.
- **Capabilities work doesn't have yet.** Some home-lab features have no counterpart at work, for
  example the kro `ReleasedAgent` template, signed artifacts and the registry entries. Don't build
  them on this pass. List each one under "Next pass" with a sentence on what it would take.

## Step 1: inventory what work has today (read-only)

Change nothing in this step. Record what you find in `COMPARISON.md`:

- **GitLab:** the CI files for the agent repos.
  - Stages and jobs.
  - What gets built and pushed to Nexus, and how it is tagged (commit SHA, branch, `latest`).
  - Any test or smoke step.
- **ADO:** the pipelines that deploy to the clusters.
  - How a release is picked up: a tag, a digest, a manual version input.
  - The environment and approval gates.
  - What runs after the deploy.
  - How a failure is detected and rolled back.
- **Flux:** the source and Kustomization objects on each cluster: tag or digest, `wait`,
  health checks, and `dependsOn`.
- **Eval:** any eval questions, scripts, thresholds or reports, and whether a failing eval
  blocks anything.
- **Smoke:** what the current smoke test checks per agent, and how it reports.
- **Cluster access:** how GitLab and ADO jobs reach each cluster today. Answer the questions at
  the end of `CLUSTER-ACCESS.md`, and propose an access option per stage from that page.
- **Monitoring:** whether anything checks the agents between releases, and where metrics, alert
  rules and dashboards live. Then follow "For the work agent" in `AGENT-MONITORING.md`.
- **Investigation:** whether anything opens tickets or investigates when an agent fails, and which
  Kubernetes, Grafana and GitLab MCP servers exist. Then follow "For the work agent" in
  `AGENT-DOCTOR.md`.
- **Versions:** kagent, Flux, the agentgateway version, and the tool servers in use.

## Step 2: compare against the home lab

For each row below, fill in what work does today. Rows marked `[S]` are smoke, `[E]` eval,
`[P]` pipeline.

| # | Home-lab behaviour | Where it is in this folder |
|---|---|---|
| P1 | One immutable artifact per commit, never re-pushed; everything downstream uses its **digest** | `reference-pipeline/ci/merge.sh`, `lib.sh` |
| P2 | Cheap checks before push: server dry-run of every environment's overlay | `merge.sh` |
| P3 | Promotion requires: eval passed for this digest, and the pre-prod smoke passed on it | `promote.sh` |
| P4 | Prod smoke after deploy, a short watch window, then automatic rollback to the **last release confirmed healthy in prod** | `promote.sh` |
| P5 | One promotion at a time (GitLab `resource_group`) | `gitlab-ci.example.yml` |
| P6 | Smoke Job reruns on every build (build ID in a hashed ConfigMap, Flux `force: true`) | `flux/smoke/` |
| P7 | Flux health checks wait for agents on their **current** spec | `flux/cluster.yaml` |
| S1 | Model config: ModelConfig accepted, and a live A2A call gets a completed answer | `smoke/agent_checks.py` |
| S2 | Agent accepted and ready, judged on `status.observedGeneration` | same |
| S3 | Rollout finished (no old replica answering for a failed new one) | same |
| S4 | Skills: every `skills-init` init container exited 0 | same |
| S5 | Tools: tool server accepted, each named tool is in `discoveredTools`, sub-agents ready | same |
| S6 | Every agent the release ships was checked (`EXPECT_AGENTS`) | same |
| S7 | Errors inside HTTP 200 are failures; only the final answer counts | same |
| E1 | A checks file per agent, generated from its spec | `eval/gen_checks.py` |
| E2 | Coverage: every declared skill and tool has a question; TODO fails | `eval/agent_eval.py` |
| E3 | Tool questions assert the tool was **called** (`expect_tool_call`) | same |
| E4 | Each question asked 3+ times, scored as a pass rate; minimums set outside the checks files | same |
| E5 | The eval result is tied to the exact artifact and blocks promotion | `merge.sh`, `register.sh` |

**ADO has no home-lab counterpart.** Map P3, P4 and P6 onto the ADO deployment stage: environment
checks or approvals, a post-deploy smoke gate, and redeploying the previous good version on failure.
Say which ADO features you'd use, and why.

For each gap, record in `COMPARISON.md`:

- what work does today
- what the home lab does
- the proposed change
- the files it touches
- the effort (S/M/L)
- the risk
- how you'll prove it works

## Step 3: stop and ask

Present the proposals to David as a numbered list, ranked by value for effort. **Don't change any
pipeline, cluster or repo until he approves specific numbers.** Approval for one item doesn't
cover another.

## Step 4: implement what was approved

- One merge request per item or small group, each with a short description and its evidence.
- Pre-prod first. Nothing touches prod without David's explicit go-ahead for that change.
- Evidence for each item:
  - the pipeline run or Job log showing it pass;
  - where you can, a deliberate failure showing it block (for example an agent pointed at a tool
    its server doesn't offer, or a checks file with a TODO left in).
- Eval tool questions must be **read-only**: the eval really calls the tools.
- If work's kagent behaves differently from the README's "kagent behaviour" section, note exactly
  how in `COMPARISON.md`.

## Step 5: keep the list for next time

Keep `NEXT-PASS.md` up to date:

- proposals not approved, or deferred;
- capabilities work doesn't have yet (see "Out of scope");
- problems found along the way that you didn't fix.

Give each entry one line on why it matters and one on what it would take.

## Ground rules

- Don't put credentials, internal hostnames, cluster names or ticket numbers in files that leave
  the work environment.
- Read-only access is enough for steps 1 to 3.
- When unsure whether something is in scope, ask rather than expand the pass.
