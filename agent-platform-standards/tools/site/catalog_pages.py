"""The agent catalog pages of the docs site: one overview, one page per agent, and the tools with what each can do.

Generated on every site build from the same GitOps copy as the agent map, so an engineer who merges an agent gets its
page without writing docs. Standard library only; no network, no cluster.

    pages(gitops_dir, map_dict, graph, terms) -> {relative page path: Markdown text}

Raises Missing when a tool an agent can see has no access label (read, write or destructive) in
catalog/tool-access.json or in the agent-map/tool-access annotation of its RemoteMCPServer. See README.md here.
"""

from __future__ import annotations

import html
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.path.realpath(__file__)).parents[2]
for extra in (ROOT / "tools", ROOT / "tools" / "agent-map", ROOT / "tools" / "kro"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import agent_map  # noqa: E402
import render as kro  # noqa: E402
from check_manifests import load_file  # noqa: E402
from check_naming import safe  # noqa: E402

ACCESS_FILE = ROOT / "catalog" / "tool-access.json"
MODELS_FILE = ROOT / "catalog" / "models.json"
ANNOTATION = "agent-map/tool-access"
ACCESS = ("read", "write", "destructive")
ACCESS_TEXT = {"read": "Read", "write": "Write", "destructive": "Destructive"}
ACCESS_MEANING = {
    "read": "changes nothing (MCP readOnlyHint true)",
    "write": "changes something, deletes or overwrites nothing (readOnlyHint false, destructiveHint false)",
    "destructive": "can delete or overwrite (destructiveHint true)",
}
NOTE = "*Generated from the GitOps files by `tools/site/build_site.py` on every build. Do not edit.*"
INDEX = "agents/index.md"
TOOLS = "agents/tools.md"


class Missing(Exception):
    """Tools without an access label, one 'server/tool' per item."""


def esc(text):
    return html.escape(str(text), quote=True)


# ------------------------------------------------------------------------- reading the files


def _plain_docs(root, terms):
    """Every document in the GitOps directory as a plain dict, with KRO owner requests rendered as kro would.

    Yields (document, owner request or None). Requests that do not render are skipped here: the map reports them.
    """
    manifests, _ = agent_map._files(root)
    rgds = None
    for relative, full in manifests:
        try:
            found_all = list(load_file(full, relative))
        except Exception:  # the map has already read every file; anything it refused it reported
            continue
        for found in found_all:
            plain = kro.plain(found.root)
            if not isinstance(plain, dict):
                continue
            yield plain, None
            if found.group == kro.GROUP:
                rgds = agent_map._rgds() if rgds is None else rgds
                rgd = kro.rgd_for(rgds, plain)
                if rgd is None:
                    continue
                try:
                    rendered = kro.render(rgd, plain)
                except Exception:
                    continue
                for doc in rendered:
                    if isinstance(doc, dict):
                        yield doc, plain


def _meta(doc, key):
    value = (doc.get("metadata") or {}).get(key)
    return value if isinstance(value, (str, dict)) else ""


def _labels(notes):
    """{tool: access} from an agent-map/tool-access annotation such as 'get_ticket=read,add_ticket_note=write'."""
    text = notes.get(ANNOTATION) if isinstance(notes, dict) else None
    labels = {}
    for item in str(text or "").split(","):
        tool, _, access = item.strip().partition("=")
        if tool.strip() and access.strip() in ACCESS:
            labels[tool.strip()] = access.strip()
    return labels


def runtime(root, terms):
    """Per-namespace facts the map does not carry: workers, mesh, network policy, callers, owner, tool access."""
    spaces, annotated = {}, {}

    def space(namespace):
        return spaces.setdefault(namespace, {"workers": [], "mtls": None, "netpol": 0, "authz": 0, "callers": [],
                                             "owner": "", "purpose": "", "team": ""})

    for doc, request in _plain_docs(root, terms):
        kind, namespace = doc.get("kind"), _meta(doc, "namespace") or ""
        spec = doc.get("spec") if isinstance(doc.get("spec"), dict) else {}
        if kind == "SecureAgent" and request is None:
            ns = f"uk8s-{spec.get('team', '')}-{spec.get('purpose', '')}"
            entry = space(_meta(doc, "name") or ns)
            entry["callers"] = [safe(str(c), terms, 200) for c in spec.get("callers") or []]
            entry["owner"] = safe(str(spec.get("ownerContact") or ""), terms, 200)
            entry["purpose"], entry["team"] = str(spec.get("purpose") or ""), str(spec.get("team") or "")
            # An owner request may label its own tools in the same file: one annotation, every server it lists.
            labels = _labels(_meta(doc, "annotations"))
            for item in spec.get("tools") or []:
                if labels and isinstance(item, dict) and item.get("server"):
                    annotated.setdefault((_meta(doc, "name"), str(item["server"])), {}).update(labels)
            continue
        if not namespace:
            continue
        if kind == "WorkerPool":
            template = spec.get("template") if isinstance(spec.get("template"), dict) else {}
            resources = template.get("resources") if isinstance(template.get("resources"), dict) else {}
            space(namespace)["workers"].append({
                "name": _meta(doc, "name"), "replicas": spec.get("replicas"),
                "requests": resources.get("requests") or {}, "limits": resources.get("limits") or {},
                "sandbox": ", ".join(str(c.get("name")) for c in spec.get("sandboxClasses") or [] if isinstance(c, dict)),
            })
        elif kind == "PeerAuthentication":
            mode = ((spec.get("mtls") or {}) if isinstance(spec.get("mtls"), dict) else {}).get("mode")
            if mode:
                space(namespace)["mtls"] = str(mode)
        elif kind == "NetworkPolicy":
            space(namespace)["netpol"] += 1
        elif kind == "AuthorizationPolicy":
            space(namespace)["authz"] += 1
        elif kind == "RemoteMCPServer":
            labels = _labels(_meta(doc, "annotations"))
            if labels:
                annotated.setdefault((namespace, _meta(doc, "name")), {}).update(labels)
    return spaces, annotated


def _json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------------- the model


def collect(gitops_dir, map_dict, graph, terms):
    """One record per agent, plus every tool server, ready to render. Raises Missing."""
    root = os.path.realpath(gitops_dir)
    spaces, annotated = runtime(root, terms)
    catalog_access = (_json(ACCESS_FILE).get("servers") or {})
    models = _json(MODELS_FILE)
    strict = set(graph.get("strictNamespaces") or [])
    routes = {}
    for node in graph.get("nodes", []):
        if node.get("kind") == "route" and node.get("inDeclared"):
            details = dict(node.get("details") or [])
            routes.setdefault(node["namespace"], []).append(
                {"name": node["label"], "mode": details.get("JWT mode", ""), "audiences": details.get("JWT audiences", "")})

    def access_of(namespace, server, tool):
        labels = annotated.get((namespace, server))
        if labels and tool in labels:
            return labels[tool]
        value = (catalog_access.get(server) or {}).get(tool)
        return value if value in ACCESS else None

    missing, agents = set(), []
    for agent in map_dict.get("agents", []):
        ns = agent["namespace"]
        facts = spaces.get(ns) or {}
        instance = agent.get("instance") or {}
        if instance.get("name") in spaces:
            for key, value in spaces[instance["name"]].items():
                if value and not facts.get(key):
                    facts = {**facts, key: value}
        tools = []
        for grant in agent.get("grants", []):
            granted = list(grant.get("tools") or [])
            for tool in granted + [t for t in grant.get("declaredTools") or [] if t not in granted]:
                access = access_of(grant["namespace"], grant["server"], tool)
                if access is None:
                    missing.add(f'{grant["server"]}/{tool}')
                tools.append({"tool": tool, "server": grant["server"], "access": access, "granted": tool in granted})
        model = dict(agent.get("model") or {})
        alias = models.get(model.get("model")) if isinstance(models, dict) else None
        if isinstance(alias, dict):
            model.update(alias=model.get("model"), provider=alias.get("provider", model.get("provider")),
                         model=alias.get("model", model.get("model")), limits=alias.get("limits") or {})
        team = facts.get("team") or ns.removeprefix("uk8s-").split("-")[0]
        agents.append({
            "slug": ns, "name": agent["name"], "namespace": ns, "team": team,
            "title": " ".join(part.capitalize() for part in ns.removeprefix("uk8s-").split("-")),
            "description": agent.get("description") or "", "source": agent.get("source"),
            "instance": instance, "model": model, "skills": agent.get("skills") or [],
            "subAgents": agent.get("subAgents") or [], "tools": tools,
            "workers": facts.get("workers") or [], "mtls": facts.get("mtls") or ("STRICT" if ns in strict else None),
            "netpol": facts.get("netpol", 0), "authz": facts.get("authz", 0), "callers": facts.get("callers") or [],
            "owner": facts.get("owner") or "", "routes": routes.get(ns, []),
        })
    if missing:
        raise Missing(sorted(missing))
    servers = []
    for server in map_dict.get("toolServers", []):
        servers.append({"name": server["name"], "namespace": server["namespace"], "usedBy": server.get("usedBy") or [],
                        "source": server.get("source"),
                        "tools": [{"tool": t, "access": access_of(server["namespace"], server["name"], t)}
                                  for t in server.get("declaredTools") or []]})
    return agents, servers, map_dict.get("skills", [])


# ------------------------------------------------------------------------- pieces


def badge(access, granted=True):
    if access is None:
        return '<span class="aps-badge aps-badge--none">Unlabelled</span>'
    extra = "" if granted else " aps-badge--off"
    return f'<span class="aps-badge aps-badge--{access}{extra}">{ACCESS_TEXT[access]}</span>'


def counts(tools):
    granted = [t for t in tools if t["granted"]]
    return {a: sum(1 for t in granted if t["access"] == a) for a in ACCESS}, len(granted)


def workers(n):
    return "? workers" if n is None else f"{n} worker" + ("" if n == 1 else "s")


def replicas(agent):
    total = [w["replicas"] for w in agent["workers"] if isinstance(w["replicas"], int)]
    return sum(total) if total else None


def link(source, prefix):
    if not source:
        return "not in the files"
    path = f'{source["path"]}:{source["line"]}'
    return f'<a href="{esc(prefix + "gitops/" + source["path"])}"><code>{esc(path)}</code></a>'


def _clip(text, size):
    text = str(text)
    return text if len(text) <= size else text[: size - 1] + "…"


# ------------------------------------------------------------------------- the diagram (inline SVG, no script)


def diagram(agent):
    """Left to right: callers, gateway route, the agent, its tool servers with each tool coloured by access; the model
    route below the agent. Static SVG, so it prints, works without JavaScript and loads nothing."""
    by_server = {}
    for tool in agent["tools"]:
        by_server.setdefault(tool["server"], []).append(tool)
    pill, gap, head = 26, 8, 34
    blocks, y = [], 20
    for server, tools in by_server.items():
        height = head + len(tools) * (pill + 4) + 6
        blocks.append((server, tools, y, height))
        y += height + gap
    height = max(y + 10, 300)
    width = 900
    mid = 20 + 92
    agent_box = (360, mid - 50, 200, 100)
    model_box = (360, mid + 90, 200, 64)
    out = [f'<svg class="aps-diagram" viewBox="0 0 {width} {height}" role="img" '
           f'aria-label="How {esc(agent["name"])} connects: callers, gateway route, agent, tools and model">']
    out.append('<defs><marker id="aps-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
               'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="aps-d-arrow"/></marker></defs>')

    def box(x, yy, w, h, title, sub, cls):
        out.append(f'<rect x="{x}" y="{yy}" width="{w}" height="{h}" rx="10" class="aps-d-box {cls}"/>')
        out.append(f'<text x="{x + 14}" y="{yy + 24}" class="aps-d-title">{esc(_clip(title, 26))}</text>')
        for i, line in enumerate(sub):
            out.append(f'<text x="{x + 14}" y="{yy + 44 + i * 17}" class="aps-d-sub">{esc(_clip(line, 30))}</text>')

    def wire(x1, y1, x2, y2, cls=""):
        cx = (x1 + x2) / 2
        out.append(f'<path d="M{x1},{y1} C{cx},{y1} {cx},{y2} {x2},{y2}" class="aps-d-wire {cls}" '
                   'marker-end="url(#aps-arrow)"/>')

    callers = agent["callers"] or ["callers with a valid JWT"]
    box(20, mid - 40, 150, 80, "Callers", [_clip(callers[0].split(":")[-1], 22)] + ([f"+{len(callers) - 1} more"] if len(callers) > 1 else []), "aps-d-muted")
    route = agent["routes"][0] if agent["routes"] else None
    box(190, mid - 40, 150, 80, "Gateway route", [f'JWT {route["mode"]}' if route else "no route in the files",
                                                   "agentgateway"], "aps-d-gate")
    wire(170, mid, 190, mid)
    x, yy, w, h = agent_box
    box(x, yy, w, h, agent["title"], [f'{len(agent["skills"])} skill' + ("" if len(agent["skills"]) == 1 else "s"),
                                      f'mTLS {agent["mtls"] or "not set"}',
                                      workers(replicas(agent))], "aps-d-agent")
    wire(340, mid, x, mid)
    mx, my, mw, mh = model_box
    model = agent["model"]
    box(mx, my, mw, mh, "Model", [f'{model.get("provider", "")} · {model.get("alias") or model.get("model", "")}'], "aps-d-model")
    out.append(f'<path d="M{x + w / 2},{yy + h} L{mx + mw / 2},{my}" class="aps-d-wire" marker-end="url(#aps-arrow)"/>')
    for server, tools, top, bh in blocks:
        sx, sw = 620, 260
        out.append(f'<rect x="{sx}" y="{top}" width="{sw}" height="{bh}" rx="10" class="aps-d-box aps-d-server"/>')
        out.append(f'<text x="{sx + 14}" y="{top + 22}" class="aps-d-title">{esc(_clip(server, 30))}</text>')
        wire(x + w, mid, sx, top + bh / 2)
        for i, tool in enumerate(tools):
            py = top + head + i * (pill + 4)
            cls = f'aps-d-pill--{tool["access"] or "none"}' + ("" if tool["granted"] else " aps-d-pill--off")
            out.append(f'<rect x="{sx + 10}" y="{py}" width="{sw - 20}" height="{pill}" rx="13" class="aps-d-pill {cls}"/>')
            out.append(f'<text x="{sx + 24}" y="{py + 17}" class="aps-d-tool">{esc(_clip(tool["tool"], 24))}</text>')
            label = ACCESS_TEXT.get(tool["access"], "?") if tool["granted"] else "not granted"
            out.append(f'<text x="{sx + sw - 20}" y="{py + 17}" text-anchor="end" class="aps-d-access">{esc(label)}</text>')
    if not blocks:
        out.append(f'<text x="620" y="{mid + 4}" class="aps-d-sub">No tools: this agent only talks to its model.</text>')
    out.append("</svg>")
    return "".join(out)


# ------------------------------------------------------------------------- pages


def overview(agents, servers, skills):
    tool_total = {(s["name"], t["tool"]) for s in servers for t in s["tools"]}
    writes = {(t["server"], t["tool"]) for a in agents for t in a["tools"] if t["granted"] and t["access"] != "read"}
    lines = ["---", "hide:", "  - toc", "---", "", "# Agent catalog", "",
             '<p class="aps-lead">Every agent on <code>main</code>, generated from the GitOps files on each merge. '
             "Find one that already does what you need, see exactly what it can touch, then copy it.</p>", "",
             '<div class="aps-stats">',
             f'<div class="aps-stat"><span class="aps-stat__n">{len(agents)}</span><span class="aps-stat__l">agents</span></div>',
             f'<div class="aps-stat"><span class="aps-stat__n">{len(servers)}</span><span class="aps-stat__l">tool servers</span></div>',
             f'<div class="aps-stat"><span class="aps-stat__n">{len(tool_total)}</span><span class="aps-stat__l">tools</span></div>',
             f'<div class="aps-stat aps-stat--warn"><span class="aps-stat__n">{len(writes)}</span><span class="aps-stat__l">tools granted that write</span></div>',
             f'<div class="aps-stat"><span class="aps-stat__n">{len(skills)}</span><span class="aps-stat__l">skills</span></div>',
             "</div>", "", '<div class="aps-cards">']
    for agent in sorted(agents, key=lambda a: a["title"]):
        by, granted = counts(agent["tools"])
        chips = [f'<span class="aps-chip">{esc(agent["model"].get("alias") or agent["model"].get("model") or "no model")}</span>',
                 f'<span class="aps-chip">{workers(replicas(agent))}</span>']
        if agent["mtls"] == "STRICT":
            chips.append('<span class="aps-chip aps-chip--ok">mTLS strict</span>')
        access = (f'<span class="aps-badge aps-badge--read">{by["read"]} read</span>'
                  + (f' <span class="aps-badge aps-badge--write">{by["write"]} write</span>' if by["write"] else "")
                  + (f' <span class="aps-badge aps-badge--destructive">{by["destructive"]} destructive</span>' if by["destructive"] else "")
                  ) if granted else '<span class="aps-badge aps-badge--off">no tools</span>'
        lines += [f'<a class="aps-card" href="{esc(agent["slug"])}.html">',
                  f'<span class="aps-card__team">{esc(agent["team"])}</span>',
                  f'<span class="aps-card__title">{esc(agent["title"])}</span>',
                  f'<span class="aps-card__desc">{esc(_clip(agent["description"], 150))}</span>',
                  f'<span class="aps-card__access">{access}</span>',
                  f'<span class="aps-card__chips">{"".join(chips)}</span>', "</a>"]
    lines += ["</div>", "", "## What the access labels mean", "",
              "| Label | Meaning |", "| --- | --- |"]
    lines += [f"| {badge(a)} | The tool {ACCESS_MEANING[a]}. |" for a in ACCESS]
    lines += ["", "Labels come from [`catalog/tool-access.json`](tools.md) or the `agent-map/tool-access` annotation on a "
              "RemoteMCPServer. The build fails if any tool an agent can see has no label, so a new write tool can't "
              "reach the catalog unnoticed.", "", NOTE, ""]
    return "\n".join(lines)


def tile(label, value, sub=""):
    return (f'<div class="aps-tile"><span class="aps-tile__l">{esc(label)}</span>'
            f'<span class="aps-tile__v">{value}</span><span class="aps-tile__s">{sub}</span></div>')


def agent_page(agent):
    by, granted = counts(agent["tools"])
    model = agent["model"]
    reps = replicas(agent)
    write_note = (f'{by["write"]} write' + (f', {by["destructive"]} destructive' if by["destructive"] else "")) if (by["write"] or by["destructive"]) else "read only"
    lines = ["---", "hide:", "  - toc", "---", "",
             f'<p class="aps-crumb"><a href="index.html">Agent catalog</a> / {esc(agent["team"])}</p>', "",
             f'# {esc(agent["title"])}', "",
             f'<p class="aps-lead">{esc(agent["description"])}</p>',
             f'<p class="aps-ident"><code>{esc(agent["namespace"])}/{esc(agent["name"])}</code></p>', "",
             '<div class="aps-tiles">',
             tile("Model", esc(model.get("alias") or model.get("model") or "none"),
                  esc(f'{model.get("provider", "")} · {model.get("name", "")}')),
             tile("Scale", workers(reps),
                  esc(", ".join(w["sandbox"] for w in agent["workers"] if w["sandbox"]) or "sandbox not set")),
             tile("Tools", f'{granted} granted', esc(write_note)),
             tile("Security", esc(f'mTLS {agent["mtls"] or "not set"}'),
                  esc(f'JWT {agent["routes"][0]["mode"]}' if agent["routes"] else "no gateway route")),
             "</div>", "", "## How it connects", "", diagram(agent), "",
             '<p class="aps-legend">' + " ".join(badge(a) for a in ACCESS)
             + ' <span class="aps-badge aps-badge--off">not granted</span></p>', ""]
    lines += ["## Tools", ""]
    if agent["tools"]:
        lines += ["| Tool | Server | Access | Granted |", "| --- | --- | --- | --- |"]
        for tool in sorted(agent["tools"], key=lambda t: (not t["granted"], t["server"], t["tool"])):
            lines.append(f'| `{tool["tool"]}` | `{tool["server"]}` | {badge(tool["access"], tool["granted"])} | '
                         f'{"Yes" if tool["granted"] else "No, the server has it but this agent cannot call it"} |')
    else:
        lines.append("This agent has no tools. It only talks to its model.")
    lines += ["", "## Model", "", "| Setting | Value |", "| --- | --- |",
              f'| ModelConfig | `{model.get("name", "")}` |', f'| Provider | {esc(model.get("provider", ""))} |',
              f'| Model | `{model.get("model", "")}` |']
    if model.get("alias"):
        lines.append(f'| Catalog entry | `{model["alias"]}` (from `catalog/models.json`) |')
    for key, value in (model.get("limits") or {}).items():
        lines.append(f"| Limit: {esc(key)} | {esc(value)} |")
    if model.get("audiences"):
        lines.append(f'| Token audience | `{", ".join(model["audiences"])}` |')
    lines += ["", "## Scale and runtime", ""]
    if agent["workers"]:
        lines += ["| Worker pool | Replicas | CPU request | Memory request | Memory limit | Sandbox |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for w in agent["workers"]:
            lines.append(f'| `{w["name"]}` | {esc(w["replicas"])} | {esc(w["requests"].get("cpu", "-"))} | '
                         f'{esc(w["requests"].get("memory", "-"))} | {esc(w["limits"].get("memory", "-"))} | '
                         f'{esc(w["sandbox"] or "-")} |')
    else:
        lines.append("No worker pool in the files.")
    lines += ["", "## Security", "", "| Control | In the files |", "| --- | --- |",
              f'| Mesh mTLS | {esc(agent["mtls"] or "not set")} |',
              f'| Gateway route | {esc(", ".join(r["name"] + " (JWT " + r["mode"] + ")" for r in agent["routes"]) or "none")} |',
              f'| Allowed callers | {esc(", ".join(agent["callers"]) or "any caller with a valid JWT for the route")} |',
              f'| Network policies | {agent["netpol"]} |', f'| Istio authorization policies | {agent["authz"]} |']
    if agent["owner"]:
        lines.append(f'| Owner | {esc(agent["owner"])} |')
    lines += ["", "## Skills", ""]
    if agent["skills"]:
        lines += [f'- **{esc(s["name"])}**: {esc(s.get("description", ""))}' for s in agent["skills"]]
    else:
        lines.append("No skills.")
    lines += ["", "## Reuse this agent", "",
              '<ol class="aps-steps">',
              f'<li>Copy its source: {link(agent["instance"].get("source") or agent["source"], "../")}.</li>',
              "<li>Rename the team and purpose to yours (naming convention: <code>uk8s-&lt;team&gt;-&lt;purpose&gt;</code>).</li>",
              "<li>Keep only the tools you need. Each must already be in the tool catalog with an access label.</li>",
              "<li>Open a merge request. When it merges to <code>main</code>, your agent gets a page here automatically.</li>",
              "</ol>", "", NOTE, ""]
    return "\n".join(lines)


def tools_page(servers):
    lines = ["---", "hide:", "  - toc", "---", "", "# Tools and what they can do", "",
             '<p class="aps-lead">Every MCP tool server in the files, each tool labelled read, write or destructive, '
             "and the agents that use it.</p>", ""]
    for server in sorted(servers, key=lambda s: s["name"]):
        users = ", ".join(f'[{u.split("/")[0].removeprefix("uk8s-")}]({u.split("/")[0]}.md)' for u in server["usedBy"]) or "no agent"
        lines += [f'## `{server["name"]}`', "", f"Used by: {users}", "",
                  "| Tool | Access |", "| --- | --- |"]
        lines += [f'| `{t["tool"]}` | {badge(t["access"])} |' for t in server["tools"]]
        lines.append("")
    lines += [NOTE, ""]
    return "\n".join(lines)


def pages(gitops_dir, map_dict, graph, terms):
    agents, servers, skills = collect(gitops_dir, map_dict, graph, terms)
    out = {INDEX: overview(agents, servers, skills), TOOLS: tools_page(servers)}
    for agent in agents:
        out[f'agents/{agent["slug"]}.md'] = agent_page(agent)
    return out, sorted(agents, key=lambda a: a["title"])
