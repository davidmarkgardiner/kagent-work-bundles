# MCP Events for Sentinel

**Build and import one image for the pilot.** It contains a small MCP Events publisher and subscriber. Run it as a one-shot Kubernetes Job. Reuse the existing Sentinel agent, agentgateway, and Sentinel's read-only Kubernetes MCP server.

```text
Sentinel detector finds a broken workload and writes a report
                            ↓
Publisher exposes the finding as cluster.certification.failed
                            ↓  MCP Events push over stdio, inside one Job
Subscriber receives the finding and calls /sentinel on agentgateway
                            ↓  A2A
Existing sentinel-investigator runs
                            ↓  Tool calls
Existing Kubernetes MCP returns live evidence
```

The first MCP **carries the event**. The second MCP **answers the agent's questions**. Sentinel's detector and investigator are separate pieces. The detector produces the report. The existing investigator wakes up when the subscriber sends the finding over A2A.

## What to build and deploy

1. Start from [the publisher Dockerfile](files/bridge/Dockerfile). Build it once on the connected side and transfer the **finished image** by digest into the internal registry. The image includes the MCP SDK. The Job pulls that image at runtime. [Exact build and import command](airgap.md#optional-bridge-image)
2. Point the existing gateway at the approved Sentinel A2A endpoint through **`/sentinel`**, or stage the bundled gateway configuration if a route is needed. Get one real finding from the existing detector and put its scoped report into the Job's input. [Gateway setup](setup.md#3-create-separate-ingress-credentials-and-stage-the-gateway) · [Run one publisher job](setup.md#5-run-one-mcp-events-publisher-job)
3. Check that the subscriber reports one match, that A2A completes on `sentinel-investigator`, and that the task records live Kubernetes MCP calls. [Acceptance checks](verify.md#acceptance-checks)

The Job starts both processes together, uses the finding supplied to it, and exits after dispatch and completion. This is the shape we rehearsed with a real detector finding on Proxmox. To subscribe continuously, run a publisher alongside the source or use a source that already offers MCP Events. Then run a long-lived subscriber that can resume delivery and track task IDs. That continuous deployment is a follow-on from the one-shot Job.

## Where Grafana fits

**Grafana is optional for this Sentinel MCP Events path.** The source here is the Sentinel detector's report. The separate lab Grafana route used a normal alert webhook on `/lgtm`; agentgateway changed it into A2A and started the same agent.

If you want **Grafana alerts themselves to arrive as MCP Events**, add an adapter that receives the Grafana webhook and publishes an event such as `alert.firing`. The subscriber would then listen to that MCP event and call Sentinel as above. That Grafana-to-MCP adapter is a separate step from the direct webhook we proved.

If you want Sentinel to **look up Grafana evidence** during an investigation, give it an approved read-only Grafana MCP tool connection. That is an evidence tool on the agent side. The proved run used the existing Kubernetes MCP for its evidence. [Recorded lab evidence](evidence.md)
