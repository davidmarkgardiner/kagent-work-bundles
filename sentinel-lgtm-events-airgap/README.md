# Sentinel and LGTM events · air-gap work bundle

**MCP Events with Sentinel:** [Start with the focused guide](docs/mcp-events.md) for the one-image pilot, the A2A handoff, and where Grafana fits.

**Start with [the work-agent front sheet](WORK-AGENT-START.md).** Read [the setup guide](docs/setup.md), [the air-gap import list](docs/airgap.md), and [the verification plan](docs/verify.md). [Open the interactive walkthrough](docs/visual.html) in a browser after downloading the folder.

Start with Grafana → Istio → agentgateway → the existing read-only Sentinel investigator. The optional publisher job shows how an application-side MCP Events feed can start the same agent. Sentinel uses its separately configured Kubernetes MCP tools for evidence. These pilot paths use neither Kafka nor Argo.

The Proxmox gateway, real Grafana firing notification, terminal A2A tasks and read-only MCP calls are recorded in [lab evidence](docs/evidence.md). The workplace templates add an internal registry, Secret-backed ingress credentials and an optional Istio front door. Verify these against the installed workplace versions before promotion.

## Build and preview the guide

Run from this folder with Python and the pinned MkDocs requirements. Install from your approved package mirror or the transferred wheelhouse.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m mkdocs build --strict
python -m mkdocs serve --dev-addr 127.0.0.1:8000
```

For browser-only offline reading, copy the generated `site/` from the connected build machine through the approved route. Serve it from an internal or loopback HTTP server for search. The standalone visual also works as a local file. The editable documentation lives in `docs/`, and the deployable artifacts are under `docs/files/`.
