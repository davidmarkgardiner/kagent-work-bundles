# Addendum: how the pipeline reaches the clusters

The home-lab proof of concept ran on local kind clusters, where every cluster was already in the
CI host's kubeconfig. That hid a question work has to answer: **how does a GitLab (or ADO) job
reach a private AKS cluster, and how much should it be allowed to do there?** This page says
what the proof of concept actually did, lists the options, and recommends one.

## What the proof of concept did

| Step | Runs where | How it reaches the cluster | Access it needs |
|---|---|---|---|
| Eval (on merge) | CI job | kubeconfig to a throwaway eval cluster. Creates a namespace, applies the release, then `kubectl port-forward svc/kagent-controller` and sends A2A requests to localhost (`reference-pipeline/ci/eval.sh`) | Write on the eval cluster: namespaces, apply, `pods/portforward` |
| Deploy to pre-prod and prod | Flux, in the cluster | Nothing from CI. Flux pulls the signed OCI artifact from Nexus | None from CI |
| Smoke test in pre-prod and prod | A Job in the cluster, applied by Flux | Nothing from CI. The Job calls the controller by Service DNS (`flux/smoke/job.yaml`) | Read-only service account `agent-smoke` |
| Promotion gate | CI job | kubeconfig. Reads the Flux Kustomizations, the ReleasedAgents, the Deployments and the smoke Job's logs. Annotates the OCIRepository and Kustomizations so Flux reconciles at once (`reference-pipeline/ci/promote.sh`) | Read in `flux-system` and `kagent`; patch annotations in `flux-system` |
| Rollback | CI job | Moves the Nexus tag back. Flux pulls the old release | Nexus only |

So the deploy and the post-deploy smoke test are already **pull-based**: CI never pushes to
pre-prod or prod. Two things in the proof of concept do touch the cluster API from CI:

1. **The eval**, which needs write access and a port-forward.
2. **The promotion gate**, which reads status and nudges Flux. The nudge is optional: without it,
   the gate waits for Flux's normal interval. Without the nudge, the gate needs read access only.

## The options

### 1. Kubeconfig from a service principal (CI pushes)

The CI job logs in to AKS and uses `kubectl`, as the proof of concept does.

- **Identity:** prefer GitLab OIDC federated to an Entra app or managed identity, so no secret is
  stored in CI. A service-principal secret works but has to be rotated. Use `kubelogin` with
  `-l workloadidentity` or `-l spn`.
- **Network:** a private AKS API server is reachable only from its VNet (or a peered one). The
  runner has to sit there. `az aks command invoke` works from anywhere but is slow, and awkward to
  script.
- **Reaching the agent:** `pods/portforward` is close to exec in power. A narrower alternative is
  the API server's service proxy:
  `kubectl get --raw /api/v1/namespaces/kagent/services/http:kagent-controller:8083/proxy/api/a2a/<ns>/<agent>/`.
  It needs `services/proxy`, which still reaches any Service in that namespace.
- **Good:** full visibility of skills-init exit codes, `discoveredTools`, ModelConfig `Accepted`,
  and Flux status. The scripts in this folder work unchanged.
- **Bad:** CI holds cluster credentials. It needs a network path to every cluster. The blast radius
  is real if prod is included.

### 2. Expose the agents over HTTPS (Istio VirtualService or agentgateway)

Route A2A through an HTTPS endpoint, and have the pipeline send requests to it.

- **Good:** CI needs no Kubernetes credentials. The test goes down the path real callers use,
  including mTLS, authorization and the gateway policies.
- **Bad:** it only sees answers. It cannot see skills-init, tool discovery or ModelConfig status,
  so it covers the PING and eval questions, but not the MODEL, SKILLS or TOOLS columns.
- **Bad:** it exposes the agents outside the cluster, so it needs Entra JWT authentication and a
  caller allowlist. It must go through agentgateway, never around it: the security merge request
  put the MCP servers behind agentgateway, and a side door for tests would undo that.

### 3. Run the checks in the cluster; CI only reads the result (pull)

This is what the proof of concept does for the pre-prod and prod smoke test. Flux applies the
Job with each release, and CI reads the outcome. There are three ways to read it:

- **a. Read-only kubeconfig:** check the `agent-checks` Kustomization's Ready condition and read
  the Job's logs (the last line is `REPORT <json>`). This still needs a network path to the API.
- **b. Through Azure, not the cluster API:** AKS GitOps (the Flux extension) reports each
  Kustomization's compliance state to Azure Resource Manager:
  `az k8s-configuration flux show -g <rg> -c <cluster> -t managedClusters -n <config>`. That needs
  Azure RBAC read on the cluster resource and no network path to the API server. **Check on your
  version** how quickly the status updates, and whether a Kustomization that depends on another
  shows separately.
- **c. Through Nexus:** the Job writes its report to the registry
  (`releases/<sha>/smoke-<env>.json`), and CI polls Nexus. The cluster already reaches Nexus to
  pull. It needs a Nexus credential in the cluster that can write to that one path.

- **Good:** no CI write access to pre-prod or prod. It works with private AKS. It fits AKS GitOps.
- **Bad:** feedback is slower without a nudge (the Flux interval). The logs stay in the cluster.

### 4. GitLab agent for Kubernetes (agentk)

An agent in the cluster opens an outbound tunnel to GitLab. CI jobs get a kube context through it,
and impersonation limits what they can do.

- **Good:** it solves the private-network problem without putting runners in the VNet.
- **Bad:** it is still a push model with cluster access from CI. The platform team must allow
  another in-cluster component. **Check** your GitLab version and tier for CI access and
  impersonation.

## Recommendation

| Stage | Use | Why |
|---|---|---|
| Pre-prod and prod smoke | **Option 3**, read through 3b (Azure) or 3a (read-only kubeconfig) | No CI write access to prod. It already works this way in the proof of concept |
| Promotion gate | Read-only, through the same route as the smoke test. Drop the Flux nudge, or allow only that one annotation patch | The gate only needs to read |
| Eval before release | **Option 1**, scoped to a non-prod eval cluster or dedicated eval namespace, using OIDC federation rather than a secret. Use option 4 if runners can't reach the API | Eval needs to create and delete a test copy of the release |
| A test of the real caller path | **Option 2**, through agentgateway, as an extra check, not a replacement | Only if external callers matter. It proves gateway authentication and policy, not agent health |

If eval cluster access is a blocker, the eval can also run pull-style: Flux on a dev cluster
tracks a `candidate` tag, and an eval Job writes its report to Nexus (as in 3c). CI then never
touches a cluster. The cost is a slower merge check.

## For the work agent: what to find out

Add a section to `COMPARISON.md` answering these. Read only, and don't change any access on this
pass without David's approval.

1. Where do the GitLab runners and ADO agents run? Can they reach each AKS API server?
2. Are the AKS API servers private? Is `az aks command invoke` allowed?
3. What identity do GitLab and ADO use for Azure and AKS today: a service-principal secret, a
   federated credential, or a managed identity? What Azure and Kubernetes roles does it have?
4. Does the ADO deploy stage use `az k8s-configuration flux`? Does it read the compliance status
   afterwards?
5. Is agentk (the GitLab agent) installed or allowed?
6. Is any agent's A2A endpoint already exposed through agentgateway or an Istio gateway? With
   what authentication?
7. Can a pod in the agent namespaces reach Nexus, and the kagent controller, under the new network
   policies?

Then propose which option each stage should use, with the reason, and wait for approval.
