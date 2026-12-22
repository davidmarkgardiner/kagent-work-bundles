# Work-agent start here

For the **MCP Events integration**, start with [the focused Sentinel guide](docs/mcp-events.md). The broader run below also covers the separate Grafana webhook proof.

Goal: prove that a single firing Grafana alert and a single MCP Events finding can invoke the existing read-only Sentinel agent on a named non-production cluster. Preserve the sanctioned agent entry point, network boundaries, model route and tool policy.

1. **Inventory first.** Follow [Air-gap import](docs/airgap.md). Return the context, installed release/API versions, named agent and A2A card, evidence MCP tools, Grafana datasource query, auth ownership and image/digest delta. Render Helm dependencies only if something must be installed. Keep private mappings and receipts inside work.
2. **Stage the two gateway routes.** Follow [Deploy and configure](docs/setup.md). Render private YAML. Run server dry-run, confirm admission and review the exact delta before applying through the approved deployment path. If the existing front door enforces a facade, adapt the route to it.
3. **Prove the simplest route first.** Reject missing and wrong credentials on each path, check valid caller access to the fixed agent, and prove one Grafana alert gives a submitted A2A task and a later terminal report. Check the actual evidence tool calls.
4. **Prove MCP Events separately.** Import the built optional bridge image and run the one-shot Job on one detector finding. Show delivery, filtering and a terminal Sentinel receipt. Reuse the installed read-only evidence MCP. If the workplace has its own Events-capable application service, identify its supported delivery method and test it explicitly before replacing the stdio pilot.
5. **Wrap up.** Record the [acceptance checks](docs/verify.md), pause the pilot rule and leave the temporary workload stopped. Provide the reviewed commit, rendered-delta summary, image transfer checks, negative cases, terminal A2A state, tool traces, and what still requires an owner decision.

Use the [Proxmox evidence](docs/evidence.md) as a comparison. It exercised a lab gateway directly. It grants no authority to install a replacement runtime, alter model egress, send tickets, or promote to production.
