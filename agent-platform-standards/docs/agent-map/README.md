# Agent map of the example

The map of [`examples/gitops/`](../../examples/gitops/README.md): the [page](index.html) and its
[data](agent-map.json). The `agent-map` check keeps both current ([MAP-004 and MAP-005](../../rules/map.md)). It is built
from committed files only and says nothing about a running cluster. Download or clone the repository to open the page in
a browser.

## Light

![The agent map in light: a red top bar, a white header and white agent cards](agent-map-light.png)

## Dark

![The agent map in dark: a red top bar, dark header and agent cards with light text](agent-map-dark.png)

## Regenerating

From the repository root, with Chromium on `PATH` or named by `AGENT_MAP_CHROMIUM`:

```bash
python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map
python3 tools/agent-map/screenshot.py docs/agent-map/index.html docs/agent-map
```

Then [review both screenshots](../../tools/agent-map/README.md#regenerating-the-committed-map).
