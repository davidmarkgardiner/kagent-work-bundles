# Connection graph of the example

[`graph.html`](graph.html) and [`graph.json`](graph.json) are what
[`tools/agent-map/graph.py`](../../../tools/agent-map/README.md#connection-graph) draws for
[`examples/gitops/`](../../../examples/gitops/README.md), with the [live map from stubbed kubectl output](../live/README.md)
and a made-up sample traffic file. It opens in the Live view, so the deliberate differences show on the graph: a MISSING
agent, an EXTRA agent, a CHANGED agent whose live grant adds `close_ticket`, a CHANGED tool server whose
`list_merged_changes` is MISSING live, and a CHANGED tool server with an EXTRA `k8s_delete_resource`. The four reconciled
kro SecureAgent instances appear with lineage edges to what they generated; the warden instance is MISSING live.

**The live data is stubbed and the traffic is a sample**; the header says so. Nothing here was read from a cluster.
`tests/test_agent_map_graph.py` regenerates both files and fails when they differ.

## Light

![The connection graph in light: columns from callers to external models, with MISSING, EXTRA and CHANGED tags](agent-map-light.png)

## Dark

![The connection graph in dark: the same graph on dark surfaces](agent-map-dark.png)

## Regenerating

```bash
python3 tools/agent-map/graph.py examples/gitops --out docs/agent-map/graph --live docs/agent-map/live/live-map.json \
  --traffic tests/fixtures/agent-map/live/traffic-sample.json
python3 tools/agent-map/screenshot.py docs/agent-map/graph/graph.html docs/agent-map/graph
```

Regenerate after any change to the example, the live map or `graph.py`, then look at both PNGs.
