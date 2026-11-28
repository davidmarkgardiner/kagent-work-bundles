# Live map of the example, from stubbed kubectl output

[`live.html`](live.html) and [`live-map.json`](live-map.json) are what
[`tools/agent-map/live_map.py`](../../../tools/agent-map/README.md#live-map) writes when the stub kubectl in
`tests/fixtures/agent-map/live/` stands in for a cluster. The stub output has deliberate differences from
[`examples/gitops/`](../../../examples/gitops/README.md), so the page shows each kind:

| Object | Status | Difference |
| --- | --- | --- |
| `uk8s-release-notes-agent` | missing | declared, not found live |
| `uk8s-warden-completion-agent` and its `uk8s-kubernetes-readonly-mcp` | missing | the kro owner request is committed but kro has not reconciled it |
| `uk8s-support-scratch-agent` | extra | found live, not declared |
| `uk8s-support-triage-agent` | drifted | live grant adds `close_ticket` |
| `uk8s-release-changes-mcp` | drifted | `list_merged_changes` declared, not discovered live |
| `uk8s-kubernetes-readonly-mcp` of sentinel | drifted | the server now also offers `k8s_delete_resource`, which no annotation declares |
| the assay, hello, lookout, sentinel, overseer and guard agents, the assay, lookout and overseer tool servers, `uk8s-support-tickets-mcp` | match | none |

The objects of the six reconciled kro owner requests (`examples/gitops/secure-agents/`) are what
`tools/kro/render.py` renders for them, with the `kro.run/instance-kind` and `kro.run/instance-name` labels kro v0.10.0 sets
(see [the lineage decision](../../DECISIONS.md#s10-live-map-and-gateway-dashboard)); SecureAgent is cluster-scoped, so there is no instance namespace label. The overseer and guard objects (2026-11-28) were derived from the assay and hello objects with their names and grants changed; their prompts and descriptions are not compared.
`tests/fixtures/agent-map/live/warden-reconciled/` holds the warden objects the tests add when they need everything to match.

**Live mode is untested.** Nothing here was read from a cluster; `tests/test_live_map.py` regenerates both files and
fails when they differ.

## Light

![The live map in light: the untested-mode note, then a missing and an extra agent with declared and live side by side](agent-map-light.png)

## Dark

![The live map in dark: the same cards on dark surfaces](agent-map-dark.png)

## Regenerating

```bash
python3 tools/agent-map/live_map.py --context '<CLUSTER_CONTEXT>' --gitops examples/gitops --out docs/agent-map/live \
  --kubectl tests/fixtures/agent-map/live/kubectl --collected-at 2026-11-27T00:00:00Z
python3 tools/agent-map/screenshot.py docs/agent-map/live/live.html docs/agent-map/live
```

The first command exits 1 because the stub output differs on purpose.
