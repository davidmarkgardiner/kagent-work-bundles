# Agent Platform Standards

Use this folder as the golden standard for comparing a work branch's declared kagent, Agent Substrate and Istio configuration. Record the target branch and exact commit alongside the bundle revision when you report gaps.

| Read in order | What it gives you |
| --- | --- |
| [Human prerequisites](HUMAN-PREREQUISITES.md) | Facts and evidence owners supply privately |
| [AGENTS.md](AGENTS.md) and [BUNDLE.md](BUNDLE.md) | Bundle instructions and where to find each standard |
| [Rule index](rules/README.md) | Standards, reviewers and evidence labels |
| [kagent 0.9 profile](profiles/kagent-0.9/README.md) | Applicability for the first work comparison |
| [Production readiness](skills/production-readiness/SKILL.md) and [work-agent prompt](WORK-AGENT-PROMPT.md) | The comparison, gap report and handoff |

## Check the bundle offline

From this folder, run `./verify-bundle.sh` with Bash, Python 3.11 or newer, and local Git. It checks the file inventory and SHA-256 hashes, scans the shipped text, runs the bundle checker and exercises the offline readiness and bundle tests. No credentials or cluster access are needed.

## First comparison

Use the current work kagent 0.9 branch first. Confirm its actual pin and record the committed GitOps path, branch and HEAD. Follow the work-agent prompt to compare and scan that subtree offline. Keep the report in a private directory outside the target. Record gaps by rule and severity with evidence, an owner and the next check. Mark missing facts as unknown and report them alongside the gap closure plan.

**Lab-proven** applies to the specific lab receipt and versions linked by the rule. **Upstream-recommended** cites guidance for the named component and version. **Work-unverified** stays in effect until there is attributable evidence from the work environment. The local [lab evidence](evidence/) and [version pins](versions.lock.json) establish what can be compared.

## Open lab gaps

- The platform gateway reaches the kagent controller over HTTP, and the agentgateway controller fetches JWKS over HTTP. The Substrate model route also has a plaintext hop. [Transport gaps](docs/PRODUCTION-READINESS.md)
- The lab kagent fence closed the tested F1/F2 paths. F3 still has six controller-bypass cells through Substrate egress. [Connectivity evidence](evidence/connectivity-matrix.md)
- Native agent MCP calls failed before gateway authorization. Actor JWT allow and deny remain unverified. [Native tool gap](docs/PRODUCTION-READINESS.md)

## Lab rebuild

On a separately authorized disposable lab host, prepare the [cluster prerequisites](docs/CLUSTER.md#prerequisites) and run `cluster/rebuild.sh` to build the pinned kind lab. See the [run record](docs/CLUSTER.md#run-record) for the evidence available for the full rebuild.

The offline checks and work comparison leave the work cluster untouched. Keep all cluster commands in this folder confined to the separately authorized lab. Work verification and any rollout require their own authorization.
