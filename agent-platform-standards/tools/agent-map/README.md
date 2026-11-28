# Agent map generator

`agent_map.py` reads the committed manifests and skills of one GitOps directory, checks that their references resolve
(rules [MAP-001 to MAP-003](../../rules/map.md)) and renders `agent-map.json` and the page `index.html`. It is offline:
Python 3.11 or later, standard library only, no git, no network, no cluster.

```bash
python3 tools/agent-map/agent_map.py GITOPS_DIR                 # validate only, writes nothing
python3 tools/agent-map/agent_map.py GITOPS_DIR --out OUT_DIR   # also write agent-map.json and index.html
```

From Python, `build_map(gitops_dir)` returns `(map_dict, findings)`, and `render_page(map_dict, gitops_dir, out_dir)`
returns the page.

## What is read

Every `*.yaml` and `*.yml` under `GITOPS_DIR`, recursively, in sorted path order, skipping directories whose name starts
with `.`, in the [YAML subset](../../docs/FACTORY.md#yaml-subset). Only group `api.kagent.dev` kinds `Agent`,
`AgentTemplate`, `ModelConfig` and `RemoteMCPServer` are used. Objects are keyed by kind, namespace and name; a reference
resolves in its own `namespace` when set, otherwise in the referring object's. Of duplicates, the first path wins.
An Agent's effective template is `spec.template.inline`, or the AgentTemplate named by `spec.template.ref.name`.

A `kro.run` owner request whose kind an RGD in the repository's [`rgd/`](../../rgd/uk8s-secure-agent.yaml) defines is
rendered offline with [`tools/kro/render.py`](../kro/README.md), and the kagent objects it creates are read as above, each
with the request's path and line. A request the RGD rejects is a `KRO-007` finding ([rules/kro.md](../../rules/kro.md)).

Directory links are not followed. A YAML link that leaves `GITOPS_DIR`, is broken or is not to a regular file is
unreadable (exit 2). A `SKILL.md` outside `GITOPS_DIR` is never opened; a reference to it is "not found".

## Exit codes

| Exit code | Meaning |
| --- | --- |
| 0 | Clean. With `--out`, the output is written |
| 1 | At least one finding. Nothing is written or changed |
| 2 | Usage error, missing directory, unreadable file, unsupported YAML or unwritable output. Nothing is changed |

## Findings

One line each on stderr, sorted by path then line:

```text
agent-map: <path>:<line>: <RULE-ID>: <kind> <namespace>/<name>: <reason>
```

`<path>` is relative to `GITOPS_DIR`, and the object is the referring one. A broken reference inside an AgentTemplate is
reported once, on the AgentTemplate. Echoed values are redacted like the other checks' output.

| Rule | Reference checked | Reasons |
| --- | --- | --- |
| MAP-001 | `spec.template.ref.name` | `AgentTemplate <ns>/<name> not found` |
| MAP-001 | `modelConfig.name` | `ModelConfig <ns>/<name> not found`, `no model route` |
| MAP-001 | `tools[].mcp.server.name` | `RemoteMCPServer <ns>/<name> not found` |
| MAP-001 | `tools[].subAgent.templateRef.name` | `AgentTemplate <ns>/<name> not found` |
| MAP-002 | `skills[].source.path` | `skill <name>: source.path missing, the skill is not committed in the GitOps path`, `skill <name>: source.path must be relative without ..`, `skill <name>: <path>/SKILL.md not found` |
| MAP-002 | `skills[].name` against the SKILL.md front matter | `skill <name>: SKILL.md name is <other>` |
| MAP-002 | `plugins[]` | `plugins are not mapped: commit each skill and reference it in skills` |
| MAP-003 | RemoteMCPServer annotation | `annotation agent-map/tools missing`, `annotation agent-map/tools invalid: <item>` |
| MAP-003 | `tools[].mcp.tools[]` | `tool <tool> not declared by RemoteMCPServer <ns>/<server>` |
| KRO-007 | a `kro.run` owner request | `owner request rejected: <first problem>` |

MAP-004 (the committed output is current) and the screenshot part of MAP-005 are the [`agent-map` check](../../docs/FACTORY.md#agent-map).

## The `agent-map/tools` annotation

The CRD declares no tool names outside `status`, so every RemoteMCPServer lists them in an annotation: comma-separated,
each item matching `^[A-Za-z0-9_.-]{1,128}$` after trimming spaces, at least one item, no duplicates (case-sensitive).

```yaml
metadata:
  name: uk8s-support-tickets-mcp
  namespace: uk8s-support-triage
  annotations:
    agent-map/tools: add_ticket_note,close_ticket,get_ticket
```

## JSON shape

`json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False)` and a newline. No timestamp. Paths are POSIX and relative
to `GITOPS_DIR`; manifest values are copied as written. Every `source` and `ref` is `{"path", "line"}`; an object's line
is its `apiVersion` line.

| Key | Content |
| --- | --- |
| `schema` | `agent-map/v1` |
| `agents[]` | By namespace, name: `name`, `namespace`, `description`, `source`, `template` (`{name, namespace, source}`, or `null` when inline), `model`, `skills`, `toolServers`, `grants`, `subAgents` |
| `agents[].model` | `name`, `namespace`, `provider`, `model`, `audiences` (sorted `spec.actorJwt.audiences` of the ModelConfig), `source`, `ref` |
| `agents[]` | By namespace, name: `name`, `namespace`, `description`, `source`, `instance` (`{kind, name, source}` of the owner request it was rendered from, or `null`), `template` (`{name, namespace, source}`, or `null` when inline), `model`, `skills`, `toolServers`, `grants`, `subAgents` |
| `agents[].model` | `name`, `namespace`, `provider`, `model`, `source`, `ref` |
| `agents[].skills[]` | By name: `name`, `description`, `path`, `ref` |
| `agents[].toolServers[]` | `<namespace>/<server>`, unique, by namespace and server |
| `agents[].grants[]` | By namespace, server: `server`, `namespace`, `tools` (manifest order), `declaredTools` (sorted), `audiences` (sorted `spec.actorJwt.audiences` of the RemoteMCPServer), `serverSource`, `ref` |
| `agents[].subAgents[]` | By name: `name`, `template` (`<namespace>/<name>`), `source` |
| `skills[]` | Every SKILL.md, by name and path: `name`, `description`, `path`, `usedBy` |
| `toolServers[]` | Every RemoteMCPServer, by namespace, name: `name`, `namespace`, `declaredTools`, `source`, `usedBy` |

`usedBy` holds sorted `<namespace>/<agent>` values; an empty list means unused.

## The page

`index.html` is rendered from the same map as the JSON ([MAP-005](../../rules/map.md)). It is deterministic and static:
one inline style, a `default-src 'none'` CSP meta, no script, image, web font or URL. Every manifest and SKILL.md value
is HTML-escaped, and `://` in a value is written as `&#58;//`. It shows one card per agent (model route, template,
skills, tool servers and grants, sub-agents), then every skill and tool server with who uses it. The colours are the
`:root` tokens only, light by default and dark under `prefers-color-scheme: dark`
([reasons](../../docs/DECISIONS.md)).

Each item links to its source file by a relative path from `OUT_DIR` to `GITOPS_DIR`, showing `path:line`. The page is
therefore free of home and temporary directory names only when the two share a root below them, such as this repository
for the committed `docs/agent-map/`, or one temporary root. With unrelated directories the links name the path between
them.

## Screenshots

```bash
python3 tools/agent-map/screenshot.py PAGE OUT_DIR
```

It writes `agent-map-light.png`, `agent-map-dark.png` (1280x900, dark with `--force-dark-mode`) and `screenshots.json`
(page, its SHA-256, Chromium version, window, flags, image names; no absolute path). Chromium is `$AGENT_MAP_CHROMIUM`
when set, else `chromium` on `PATH`; the committed screenshots were made with Chromium 155.0.8059.84 (S13). Each run has
a fresh profile and 60 seconds. It runs with `--no-sandbox`, so give it only a page generated from reviewed input.

Exit 0 when written, otherwise 2 with a `screenshot: ` message; a missing browser is
`screenshot: chromium not found (set AGENT_MAP_CHROMIUM)`. Once Chromium answers `--version`, old results in `OUT_DIR`
are removed before the runs, so a failure leaves no `screenshots.json`. `png.py` reads the PNGs for the tests
(`read_png(path)` returns width, height and a `pixel(x, y)` function).

## Regenerating the committed map

```bash
python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map
python3 tools/agent-map/screenshot.py docs/agent-map/index.html docs/agent-map
```

Then open both PNGs and check them: light is red, white and black; dark has neutral dark surfaces with red marks; the
text is readable and nothing in the header is clipped. Commit the page, PNGs and `screenshots.json` together. The PNGs
show the first 900 pixels only, so open `index.html` to review the rest.

## Live map

`live_map.py` reads the same kinds from a cluster and compares them with the declared map
([MAP-006](../../rules/map.md#map-006-the-live-map-is-read-only-and-marks-every-difference)). **Live mode is untested**:
it has run only against the stub kubectl in `tests/fixtures/agent-map/live/`, never a cluster.

```bash
python3 tools/agent-map/live_map.py --context <CLUSTER_CONTEXT> --gitops GITOPS_DIR --out OUT_DIR \
  [--kubectl PATH] [--refresh SECONDS] [--every SECONDS] [--collected-at TIME]
```

It runs `kubectl --context <CLUSTER_CONTEXT> get <resource> --all-namespaces --output json --request-timeout 30s` once per
resource below and nothing else. `--context` is required, so it never reads whichever context is current. It writes
`live-map.json` and `live.html` through temporary files, prints one summary line, and exits 0 when everything matches, 1
when anything is missing, extra or drifted, and 2 on a usage error, a failed or unparsable kubectl call, a required
resource that is not served, a declared map with findings, or unwritable output (nothing is written then).
`--every SECONDS` collects again until interrupted; `--refresh` (default 60, 0 for none) sets the page's reload.

| Key | Resource | Required | Read |
| --- | --- | --- | --- |
| `agents` | `agents.api.kagent.dev` | yes | template (inline or `ref`), model route, `tools[].mcp` grants, Ready |
| `sandboxAgents` | `sandboxagents.api.kagent.dev` | no | kagent v1.0.1 serves no SandboxAgent ([schemas](../../schemas/README.md#why-there-is-no-sandboxagent)); if a later release does, it is read with the Agent shape, which is unverified |
| `agentTemplates` | `agenttemplates.api.kagent.dev` | yes | the template an Agent names |
| `modelConfigs` | `modelconfigs.api.kagent.dev` | yes | `spec.actorJwt.audiences` |
| `toolServers` | `remotemcpservers.api.kagent.dev` | yes | `status.discoveredTools[].name`, `spec.actorJwt.audiences`, Ready |
| `routes` | `httproutes.gateway.networking.k8s.io` | yes | parents and backends |
| `gatewayPolicies` | `agentgatewaypolicies.agentgateway.dev` | no | `targetRefs`, `spec.traffic.jwtAuthentication.providers[].audiences` |
| `authorizationPolicies` | `authorizationpolicies.security.istio.io` | no | `targetRefs` |
| `requestAuthentications` | `requestauthentications.security.istio.io` | no | `targetRefs`, `spec.jwtRules[].audiences` |

kagent v1.0.1 has no separate grant kind; the grants are the `tools[].mcp.tools` of an Agent's template. A resource is
"not served" when kubectl says `the server doesn't have a resource type` (kubectl v1.37.3,
`staging/src/k8s.io/kubectl/pkg/cmd/util/helpers.go` lines 198-204, commit `f81a9c5f9591`, checked 2026-11-27). Ready is
the `Ready` condition, else `Accepted`, else `Unknown`.

### Comparison

Agents and tool servers are matched by `<namespace>/<name>`. Each is `match`, `missing` (declared, not live), `extra`
(live, not declared) or `drifted`, with one sentence per difference:

- agent: a different model route, a ModelConfig not found live, a model JWT audience on one side only, a tool server
  grant on one side only, a granted tool on one side only, a granted RemoteMCPServer not found live, or a grant JWT
  audience on one side only;
- tool server: a tool in the `agent-map/tools` annotation but not in `status.discoveredTools`, or the reverse.

`live-map.json` (`"schema": "agent-live-map/v1"`) has `collectedAt`, `liveModeTested` (`false`), `resources` (each with
`resource`, `served`, `count`), `agents`, `toolServers`, `routes`, `policies`, and `comparison` (`summary` counts and
the `agents` and `toolServers` rows with `key`, `status` and `differences`). It is sorted; only `collectedAt` changes
between runs, and `--collected-at` fixes it.

### The live page

`live.html` follows [MAP-005](../../rules/map.md#map-005-the-map-page-is-static-escaped-and-uses-the-deck-palette-in-light-and-dark):
the same style, CSP and escaping, no script, and its added rules use the palette tokens only. One card per agent and tool
server shows declared and live side by side, with the tool grants and JWT audiences, a status label in words (never
colour alone) and the differences. Then the live routes, policies and the resources read. It reloads itself with a
`<meta http-equiv="refresh">` ([HTML Living Standard, Refresh state](https://html.spec.whatwg.org/multipage/semantics.html#attr-meta-http-equiv-refresh),
checked 2026-11-27), so no script is needed. WCAG technique
[F41](https://www.w3.org/WAI/WCAG22/Techniques/failures/F41) (checked 2026-11-27) counts a meta refresh reload as a
failure of SC 2.2.1 unless the user can turn it off: `--refresh 0` turns it off, and the interval is shown in the header.

### Read-only role

Give the collector's identity get and list only, on these resources (Kubernetes
[RBAC good practices](https://kubernetes.io/docs/concepts/security/rbac-good-practices/), "Least privilege", v1.37
documentation, checked 2026-11-27). A sketch, **work-unverified**:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: uk8s-live-map-reader
rules:
  - apiGroups: ["api.kagent.dev"]
    resources: ["agents", "sandboxagents", "agenttemplates", "modelconfigs", "remotemcpservers"]
    verbs: ["get", "list"]
  - apiGroups: ["gateway.networking.k8s.io"]
    resources: ["httproutes"]
    verbs: ["get", "list"]
  - apiGroups: ["agentgateway.dev"]
    resources: ["agentgatewaypolicies"]
    verbs: ["get", "list"]
  - apiGroups: ["security.istio.io"]
    resources: ["authorizationpolicies", "requestauthentications"]
    verbs: ["get", "list"]
```

The committed example, generated from the stub, is in [`docs/agent-map/live/`](../../docs/agent-map/live/README.md).

## Connection graph

`graph.py` draws how everything is connected, as one self-contained `graph.html` and its data `graph.json`
([MAP-008](../../rules/map.md#map-008-the-connection-graph-is-self-contained-fails-on-a-dangling-reference-and-never-relies-on-colour-alone)).

```bash
python3 tools/agent-map/graph.py GITOPS_DIR --out OUT_DIR [--live LIVE_MAP_JSON] [--traffic TRAFFIC_JSON]
```

Exit 0 when written, 1 on a dangling reference (any MAP-001 to MAP-003 finding of `agent_map.py`, or an
AgentgatewayPolicy whose `targetRefs` names an HTTPRoute that is not in the files: `MAP-008`), with nothing written,
and 2 on bad arguments, an unreadable input or unwritable output. A finding is `graph: <path>:<line>: <RULE-ID>: ...` on stderr.

### What it shows

Columns, left to right: callers and the JWT issuer; agentgateway; the HTTPRoutes with the JWT policy on each (mode and
audiences) and, in the live view, KRO instances; agents grouped by team (namespace); skills; MCP tool servers; each tool
as its own node beside its server; model routes; external models. A dashed boundary surrounds the namespaces with a
STRICT PeerAuthentication.

| Edge | Drawn as | Means |
| --- | --- | --- |
| granted | solid line | the files grant it: route to agent under Strict JWT, agent to skill, tool server, tool or model route |
| denied | dashed red line | a tool the server declares but the agent is not granted |
| unverified | grey dashed line | not checkable offline: callers to the gateway, the issuer's JWKS, provider egress, a route without a Strict JWT policy |
| declares | thin grey line | a tool in the server's `agent-map/tools` annotation, or discovered live |
| lineage | grey dotted line | an object generated by a KRO instance, from the `kro.run/instance-*` labels (live only) |

A padlock on an edge means mTLS is configured: the agent's namespace has a STRICT PeerAuthentication. That is
configuration, not observed traffic.

A route fronts the agents in its own namespace: that is this bundle's convention, because a route's backend is a
Service name that the Agent object does not carry. A route whose every backend is an AgentgatewayBackend in the files with an `mcp` or
`ai` spec fronts a tool server or a model, not an agent, so it gets no route-to-agent edge. Routes, AgentgatewayPolicies and PeerAuthentications
come from the GitOps files and from what each kro owner request renders to (`agent_map.rendered_nodes`, the renderer the
map uses); a rendered object cites the owner request's file and line.

### Declared and live

The Declared view is the committed files. With `--live` (the `live-map.json` from `live_map.py`) the page opens in the
Live view: missing, extra and changed agents, tool servers, tools and grants carry a MISSING, EXTRA or CHANGED tag, a
dashed or heavier outline, and a "+ extra" or "- missing" mark on edges. Live-only objects are hidden in the Declared view.
Without `--live` the Live view is disabled. The header says whether the live data comes from the untested collector.

### Traffic overlay

`--traffic` takes `{"mode": "sample" | "live", "window": "...", "agents": {"<ns>/<name>": {"requests", "denied401",
"denied403"}}, "routes": {...}}`. Counts appear on agents and routes and moving dots run along their granted edges in
the Live view, still under `prefers-reduced-motion`. The mode is printed in the header, so sample numbers are never
shown as live. Nothing in this bundle writes a live traffic file yet; the committed one is a made-up sample.

### Interaction

Select a node or an edge, with the mouse or with Tab and Enter, to see its source file and line, the rules it satisfies
or breaks, its status and its details in the side panel. Filter by team, namespace or rule, and search by name. The
fragment `#view=declared|live&select=<id>&q=<text>` opens a view, a selection or a search directly. Without
JavaScript the static SVG still shows the graph.

The page has one inline style, a JSON data block and one inline script allowed by its SHA-256 in the CSP
(`default-src 'none'`); there is no URL, image or external file, so it opens offline and inside MkDocs. Values are
HTML-escaped, and the JSON block escapes `<`, `>` and `&`. Colours are the `:root` tokens in light and dark. Below 1720
pixels the side panel sits under the graph; the graph scrolls sideways on a phone.

The committed example is in [`docs/agent-map/graph/`](../../docs/agent-map/graph/README.md).

## Adding a map case

See [Adding a map case](../../docs/FACTORY.md#adding-a-map-case).
