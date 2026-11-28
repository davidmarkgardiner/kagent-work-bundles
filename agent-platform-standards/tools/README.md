# Tools

`check_bundle.py` checks this bundle offline, with Python 3.11 or later and the standard library only. Its checks are
`links`, `rules`, `skills`, `public-safety`, `layout`, `versions`, `naming`, `schema`, `manifests`, `agent-map` and `kro`. It exits 0
when clean, 1 on findings and 2 on a usage or internal error.

[`agent-map/agent_map.py`](agent-map/README.md) `GITOPS_DIR [--out OUT_DIR]` checks that the references of the agents in a
GitOps directory resolve (rules MAP-001 to MAP-003) and renders `agent-map.json` and a static, escaped `index.html` in light and dark. The `agent-map` check runs it over
[`examples/gitops/`](../examples/gitops/README.md) and `templates/`, and compares the committed
[`docs/agent-map/agent-map.json` and `index.html`](../docs/agent-map/README.md) with a fresh generation (MAP-004) and the
screenshot record with the page (MAP-005, in [`rules/map.md`](../rules/map.md)). It exits 0 when clean, 1 on findings and 2 on a usage error, unreadable file or
unsupported YAML. [`agent-map/screenshot.py`](agent-map/README.md#screenshots) `PAGE OUT_DIR` takes the page's light
and dark screenshots with headless Chromium (`AGENT_MAP_CHROMIUM`), and `agent-map/png.py` reads them for the tests.

[`agent-map/live_map.py`](agent-map/README.md#live-map) `--context CONTEXT --gitops GITOPS_DIR --out OUT_DIR` reads the
agent, tool server, route and policy objects of one cluster with `kubectl get` only, compares them with the declared map
and writes `live-map.json` and a self-reloading `live.html` that marks missing, extra and drifted agents (rule MAP-006).
It exits 0 when all match, 1 on a difference and 2 on an error. Live mode is untested: it has run only against a stub
kubectl.

[`agent-map/graph.py`](agent-map/README.md#connection-graph) `GITOPS_DIR --out OUT_DIR [--live FILE] [--traffic FILE]`
draws the interactive connection graph (`graph.html`, `graph.json`) and exits 1 on a dangling reference (rule MAP-008).

[`site/build_site.py`](site/README.md) `[--gitops DIR] [--site-dir DIR]` builds the docs site with MkDocs 1.6.1 and
Material for MkDocs 9.8.2 from [`mkdocs.yml`](../mkdocs.yml), [`docs-site/`](../docs-site/index.md) and the repository's
Markdown, with generated indexes, the agent map and strict mode. It exits 0 when built, 1 on a failed generation or build
and 2 when MkDocs is missing or the wrong version.

[`site/screenshot_site.py`](site/README.md#screenshots) `SITE_DIR OUT_DIR` serves the built site on 127.0.0.1 while it
takes the home page's light and dark screenshots with headless Chromium; the committed ones are in
[`docs/screenshots/`](../docs/screenshots/README.md). It exits 0 when written and 2 otherwise.

`check_naming.py` checks the names in manifests (rules NAM-001 to NAM-011), reading the YAML subset in `naming_yaml.py`.
It exits 0 when clean, 1 on findings and 2 on a usage error, unreadable file or unsupported YAML.

`check_schema.py` validates kagent and Agent Substrate manifests against the pinned CRD schemas in
[`schemas/`](../schemas/README.md) (rule MAN-001); CEL rules are not evaluated. The `schema` check runs it over the YAML
under `templates/`. It exits 0 when clean, 1 on findings and 2 on a usage error, unreadable file or unsupported YAML.

`check_manifests.py DIR...` checks each directory as one agent set. The `manifests` check runs it over each directory under
`templates/`. A finding is `manifests: <path>:<line>: <RULE-ID>: <kind> <metadata.name>: <reason>`. It exits 0 when clean,
1 on findings and 2 on a usage error, unreadable file or unsupported YAML. The rules it checks and how to add a case are
in [the manifest check](../docs/FACTORY.md#manifest-check).

`.github/workflows/docs.yml` and `.gitlab-ci.yml` install
[`requirements-docs.txt`](../requirements-docs.txt) with hashes, run the checker, regenerate the agent map, fail on drift
and build the site. They publish nothing and have not run on either platform (`work-unverified`); see
[CI on merge](../docs/FACTORY.md#ci-on-merge).

[`drift/drift.py`](drift/README.md) checks rendered agent GitOps against bundle rules and an approved
tool grant matrix. The optional, cluster-untested TEST mode compares the same scope with read-only
API declarations. It writes Markdown and JSON, with exit 0 for aligned input, 1 for gaps and 2 for
incomplete input, collection or output.

How to run them, what each check does and how to add a fixture are in [docs/FACTORY.md](../docs/FACTORY.md).

[`kro/render.py`](kro/README.md) `RGD INSTANCE [--out DIR]` validates a SecureAgent owner request against one of the
RGDs in [`rgd/`](../rgd/) and renders the resources kro would create, offline (rules [KRO](../rules/kro.md)). The `kro`
check renders every owner request under `examples/` and runs the naming, schema and manifest checks on the result. It
exits 0 when rendered, 1 for a rejected request and 2 on a usage error, unreadable file or an RGD outside its subset.

[`review/review.py`](../docs/REVIEW-GATE.md) `BASE HEAD [--out DIR] [--matrix PATH]`, run as
`scripts/review-agent-change.sh`, reviews the agent files changed between two commits with the checks above (rules
[REV](../rules/review.md)) and writes `review.md` and `review.json`. It exits 0 when nothing blocks, 1 on a blocking
finding and 2 on a usage error. `review/ask_reviewer.py` asks a reviewer agent for an advisory review when
`REVIEW_AGENT_URL` is set and always exits 0 unless `--strict`.
