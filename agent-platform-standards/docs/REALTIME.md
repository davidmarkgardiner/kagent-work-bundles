# Docs and map in step with the code, in real time

Three layers, so the docs and the map cannot lag the code:

| Layer | What happens | Speed |
| --- | --- | --- |
| Commit | `.githooks/pre-commit` runs `scripts/sync.sh`, regenerates `docs/agent-map/` (map, live map example, connection graph) and stages every generated file. Install once with `scripts/install-hooks.sh`. | at commit |
| Review | The review gate's `scripts/sync.sh --check` blocks a change whose generated docs are stale (REV-006), in `.githooks/pre-push` and in CI; see [REVIEW-GATE.md](REVIEW-GATE.md). | at push and merge |
| Merge | CI (`.github/workflows/docs.yml`, `.gitlab-ci.yml`) fails when the committed map differs from a fresh generation (MAP-004), then rebuilds the site. | seconds to minutes |
| Live | `tools/site/serve.py` watches a git ref, rebuilds and swaps the site within about a second of a new commit, re-runs a cluster collector every few seconds with `--live-cmd`, and reloads every open browser tab. A failed build keeps the last good site and shows the error. | about 1 to 5 seconds |

```bash
python3 tools/site/serve.py --repo . --ref main --port 8088
python3 tools/site/serve.py --repo . --live-cmd "python3 tools/agent-map/live_map.py --context CTX --gitops examples/gitops --out {out} || test \$? -eq 1" --live-every 5
```

`GET /__status` shows the built revision, the last live refresh and any error. The server binds to 127.0.0.1, reads the repository and
never writes to it, and touches a cluster only through the `--live-cmd` you give it (read-only `kubectl get`).

## Adding an agent updates the docs

Adding one owner request is one file and one commit; nothing else is edited by hand:

```bash
bash scripts/install-hooks.sh                                    # once per clone
cp tests/fixtures/review/good/examples/gitops/secure-agents/linkcheck.yaml examples/gitops/secure-agents/
# add its reviewed row to examples/grant-matrix.json (the grant approval, REV-005)
git add -A && git commit -m "Add the linkcheck agent"
```

The pre-commit hook regenerates and stages, in the same commit:

| Generated output | Gains the new agent as |
| --- | --- |
| `docs/agent-map/agent-map.json` and `index.html` | an agent row, "Installed by" its owner request |
| `docs/agent-map/graph/graph.json` and `graph.html` | an agent node with its tool server and routes |
| `docs/agent-map/live/live-map.json` and `live.html` | a declared agent the stub cluster does not have yet (missing) |
| The site pages (`tools/site/build_site.py`, at build time) | the map and connection pages, generated from the same GitOps files |

`tests/test_review_gate.py` (`DocsFollowAgentsTests`) proves it: in a temporary copy it commits that owner request
with the hooks installed, checks that the commit contains all six generated files, that each now names the agent, that
the working tree is clean, and that the site's generated pages name it. Screenshots need Chromium and stay a manual
refresh (`tools/agent-map/screenshot.py`).

Status of each control: `serve.py` is lab-proven on the build host (tests in `tests/test_site_serve.py`, run for real against a git ref); the
CI jobs are work-unverified; the live collector ran read-only against the lab cluster through `serve.py` on 2026-11-27 (see [OBSERVABILITY.md](OBSERVABILITY.md#the-live-map-live)); exit 1 means differences, so the command accepts it.
