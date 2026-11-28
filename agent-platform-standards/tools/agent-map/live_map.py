#!/usr/bin/env python3
"""Live agent map: read the agent resources of one cluster with kubectl and compare them with the declared map.

Usage: live_map.py --context CONTEXT --gitops GITOPS_DIR --out OUT_DIR [--kubectl PATH] [--refresh SECONDS]
                   [--every SECONDS] [--collected-at TIME]
Python 3.11 or later, standard library only. It runs only "kubectl get ... -o json", never a write verb.
Writes OUT_DIR/live-map.json and OUT_DIR/live.html. Exit codes: 0 written and no difference, 1 written with at least
one difference (missing, extra or drifted), 2 usage error, failed kubectl call, declared map with findings or
unwritable output. See README.md here; the rule is MAP-006 in rules/map.md.

UNTESTED LIVE MODE: this has only been run against the stub kubectl in tests/fixtures/agent-map/live/, never a cluster.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
for path in (TOOLS, HERE):
    if path not in sys.path:
        sys.path.insert(0, path)

import agent_map  # noqa: E402
import check_bundle  # noqa: E402

SCHEMA = "agent-live-map/v1"
USAGE = ("live_map.py --context CONTEXT --gitops GITOPS_DIR --out OUT_DIR [--kubectl PATH] [--refresh SECONDS] "
         "[--every SECONDS] [--collected-at TIME]")
UNTESTED = "Live mode is untested: this collector has run only against stubbed kubectl output, never a cluster."
TIMEOUT = 60  # seconds for one kubectl call; kubectl's own --request-timeout is shorter
# key -> (resource for kubectl get, required). An optional resource that the cluster does not serve is recorded as such.
RESOURCES = {
    "agents": ("agents.api.kagent.dev", True),
    "sandboxAgents": ("sandboxagents.api.kagent.dev", False),
    "agentTemplates": ("agenttemplates.api.kagent.dev", True),
    "modelConfigs": ("modelconfigs.api.kagent.dev", True),
    "toolServers": ("remotemcpservers.api.kagent.dev", True),
    "routes": ("httproutes.gateway.networking.k8s.io", True),
    "gatewayPolicies": ("agentgatewaypolicies.agentgateway.dev", False),
    "authorizationPolicies": ("authorizationpolicies.security.istio.io", False),
    "requestAuthentications": ("requestauthentications.security.istio.io", False),
}
NOT_SERVED = "the server doesn't have a resource type"  # kubectl's message for a kind the API server does not serve


class Failed(Exception):
    pass


# ----------------------------------------------------------------------- collect


def kubectl_get(kubectl, context, resource):
    """The items of "kubectl get RESOURCE -A -o json", or None when the API server does not serve the resource."""
    command = [kubectl, "--context", context, "get", resource, "--all-namespaces", "--output", "json",
               "--request-timeout", "30s"]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Failed(f"kubectl get {resource} failed ({type(error).__name__})") from None
    if done.returncode != 0:
        if NOT_SERVED in done.stderr.decode("utf-8", errors="replace"):
            return None
        raise Failed(f"kubectl get {resource} failed (exit code {done.returncode})")
    try:
        data = json.loads(done.stdout)
        items = data["items"]
    except (ValueError, KeyError, TypeError):
        raise Failed(f"kubectl get {resource} returned no item list") from None
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise Failed(f"kubectl get {resource} returned no item list")
    return items


def collect(kubectl, context):
    """{key: items or None (not served)}. A required resource that is not served is an error."""
    found = {}
    for key, (resource, required) in RESOURCES.items():
        items = kubectl_get(kubectl, context, resource)
        if items is None and required:
            raise Failed(f"the cluster does not serve {resource}")
        found[key] = items
    return found


# ----------------------------------------------------------------------- shape


def _get(node, *keys):
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def _list(node):
    return node if isinstance(node, list) else []


def _str(node):
    return node if isinstance(node, str) else ""


def _meta(item):
    return _str(_get(item, "metadata", "name")), _str(_get(item, "metadata", "namespace"))


def _strings(node):
    return sorted({item for item in _list(node) if isinstance(item, str) and item})


def _ready(item):
    """The status of the Ready condition, else of Accepted, else Unknown."""
    conditions = {_str(_get(c, "type")): _str(_get(c, "status")) for c in _list(_get(item, "status", "conditions"))}
    return conditions.get("Ready") or conditions.get("Accepted") or "Unknown"


def _kro(item):
    """"<kind> <namespace>/<name>" of the KRO instance that generated the object, from kro's instance labels, or None."""
    labels = _get(item, "metadata", "labels")
    name = _str(_get(labels, "kro.run/instance-name"))
    if not name:
        return None
    namespace = _str(_get(labels, "kro.run/instance-namespace"))
    return f'{_str(_get(labels, "kro.run/instance-kind")) or "Instance"} {namespace + "/" if namespace else ""}{name}'


def _ref(node, own_namespace):
    """(namespace, name) of a kagent reference: its namespace when set, else the referring object's."""
    return _str(_get(node, "namespace")) or own_namespace, _str(_get(node, "name"))


def _index(items):
    return {_meta(item)[::-1]: item for item in items or []}


def _tool_server(item):
    name, namespace = _meta(item)
    discovered = sorted({_str(_get(tool, "name")) for tool in _list(_get(item, "status", "discoveredTools"))} - {""})
    return {"name": name, "namespace": namespace, "ready": _ready(item), "discoveredTools": discovered,
            "audiences": _strings(_get(item, "spec", "actorJwt", "audiences")), "kroInstance": _kro(item)}


def _agent(kind, item, templates, models, servers):
    """One live Agent (or SandboxAgent, read with the Agent shape) with its model route, grants and audiences."""
    name, namespace = _meta(item)
    template = _get(item, "spec", "template", "inline")
    template_ref = _get(item, "spec", "template", "ref")
    mapped_template = None
    if isinstance(template_ref, dict):
        key = _ref(template_ref, namespace)
        mapped_template = f"{key[0]}/{key[1]}"
        template = _get(templates.get(key), "spec")
    model = None
    model_ref = _get(template, "modelConfig")
    if isinstance(model_ref, dict):
        key = _ref(model_ref, namespace)
        model = {"namespace": key[0], "name": key[1], "found": key in models,
                 "audiences": _strings(_get(models.get(key), "spec", "actorJwt", "audiences"))}
    grants = []
    for tool in _list(_get(template, "tools")):
        server = _get(tool, "mcp", "server")
        if not isinstance(server, dict):
            continue
        key = _ref(server, namespace)
        live = servers.get(key)
        grants.append({"namespace": key[0], "server": key[1], "found": live is not None,
                       "tools": sorted({_str(t) for t in _list(_get(tool, "mcp", "tools"))} - {""}),
                       "audiences": live["audiences"] if live else []})
    return {"kind": kind, "name": name, "namespace": namespace, "ready": _ready(item), "template": mapped_template,
            "kroInstance": _kro(item), "model": model, "grants": sorted(grants, key=lambda g: (g["namespace"], g["server"]))}


def _route(item):
    name, namespace = _meta(item)
    parents = sorted({f'{_str(_get(p, "namespace")) or namespace}/{_str(_get(p, "name"))}'
                      for p in _list(_get(item, "spec", "parentRefs"))})
    backends = sorted({f'{_str(_get(b, "kind")) or "Service"} {_str(_get(b, "namespace")) or namespace}/'
                       f'{_str(_get(b, "name"))}'
                       for rule in _list(_get(item, "spec", "rules")) for b in _list(_get(rule, "backendRefs"))})
    return {"name": name, "namespace": namespace, "parents": parents, "backends": backends}


def _policy(kind, item):
    name, namespace = _meta(item)
    spec = _get(item, "spec")
    targets = sorted({f'{_str(_get(t, "kind"))} {_str(_get(t, "name"))}' for t in _list(_get(spec, "targetRefs"))})
    if kind == "RequestAuthentication":
        audiences = [a for rule in _list(_get(spec, "jwtRules")) for a in _strings(_get(rule, "audiences"))]
    elif kind == "AgentgatewayPolicy":
        audiences = [a for provider in _list(_get(spec, "traffic", "jwtAuthentication", "providers"))
                     for a in _strings(_get(provider, "audiences"))]
    else:
        audiences = []
    return {"kind": kind, "name": name, "namespace": namespace, "targets": targets, "audiences": sorted(set(audiences))}


def shape(found):
    """The live part of live-map.json from the collected items."""
    templates, models = _index(found["agentTemplates"]), _index(found["modelConfigs"])
    servers = {(s["namespace"], s["name"]): s for s in map(_tool_server, found["toolServers"])}
    agents = [_agent("Agent", item, templates, models, servers) for item in found["agents"]]
    agents += [_agent("SandboxAgent", item, templates, models, servers) for item in found["sandboxAgents"] or []]
    policies = [_policy(kind, item) for key, kind in (("gatewayPolicies", "AgentgatewayPolicy"),
                                                      ("authorizationPolicies", "AuthorizationPolicy"),
                                                      ("requestAuthentications", "RequestAuthentication"))
                for item in found[key] or []]
    order = lambda entry: (entry["namespace"], entry["name"])  # noqa: E731
    return {
        "resources": {key: {"resource": resource, "served": found[key] is not None,
                            "count": len(found[key] or [])} for key, (resource, _) in RESOURCES.items()},
        "agents": sorted(agents, key=lambda a: (a["namespace"], a["name"], a["kind"])),
        "toolServers": sorted(servers.values(), key=order),
        "routes": sorted(map(_route, found["routes"]), key=order),
        "policies": sorted(policies, key=lambda p: (p["namespace"], p["name"], p["kind"])),
    }


# ----------------------------------------------------------------------- compare


PLACEHOLDER = re.compile(r"^<[A-Z][A-Z0-9_]*>$")  # an environment value the bundle writes as <UPPER_SNAKE_CASE>


def _set_diff(what, declared, live):
    """Sentences for the names declared and not live, and live and not declared. A declared <PLACEHOLDER> stands for
    one environment value, so it is satisfied by one concrete (not placeholder) live value that no other declared
    name explains (found on the real cluster on 2026-11-27: every kro agent's model audience is <MODEL_ROUTE_AUDIENCE>
    in the GitOps files and uk8s-model-gateway live)."""
    declared, live = set(declared), set(live)
    holders = sorted(name for name in declared - live if PLACEHOLDER.match(name))
    unexplained = sorted(live - declared)
    concrete = [name for name in unexplained if not PLACEHOLDER.match(name)]
    while holders and concrete:
        holders.pop(0)
        unexplained.remove(concrete.pop(0))
    missing = sorted([name for name in declared - live if not PLACEHOLDER.match(name)] + holders)
    lines = [f"{what}: {name} declared, not live" for name in missing]
    return lines + [f"{what}: {name} live, not declared" for name in unexplained]


def _compare_agent(declared, live):
    """The differences between one declared and one live agent, as sentences."""
    diffs = []
    want, have = declared["model"], live["model"]
    want_route = f'{want["namespace"]}/{want["name"]}' if want else "none"
    have_route = f'{have["namespace"]}/{have["name"]}' if have else "none"
    if want_route != have_route:
        diffs.append(f"model route: declared {want_route}, live {have_route}")
    elif have and not have["found"]:
        diffs.append(f"model route: ModelConfig {have_route} not found live")
    elif want and have:
        diffs += _set_diff(f"model route {have_route} JWT audience", want["audiences"], have["audiences"])
    declared_grants = {f'{g["namespace"]}/{g["server"]}': g for g in declared["grants"]}
    live_grants = {f'{g["namespace"]}/{g["server"]}': g for g in live["grants"]}
    diffs += _set_diff("tool server grant", declared_grants, live_grants)
    for server in sorted(set(declared_grants) & set(live_grants)):
        want, have = declared_grants[server], live_grants[server]
        diffs += _set_diff(f"grant on {server}, tool", want["tools"], have["tools"])
        if not have["found"]:
            diffs.append(f"grant on {server}: RemoteMCPServer not found live")
        else:
            diffs += _set_diff(f"grant on {server}, JWT audience", want["audiences"], have["audiences"])
    return diffs


def _compare_server(declared, live):
    diffs = _set_diff("tool", declared["declaredTools"], live["discoveredTools"])
    return [diff.replace("live, not declared", "discovered live, not declared").replace(
        "declared, not live", "declared, not discovered live") for diff in diffs]


def _row(kind, key, declared, live, compare):
    if live is None:
        status, diffs = "missing", [f"{kind} declared, not found live"]
    elif declared is None:
        status, diffs = "extra", [f"{kind} found live, not declared"]
    else:
        diffs = compare(declared, live)
        status = "drifted" if diffs else "match"
    return {"key": key, "status": status, "differences": diffs, "declared": declared, "live": live}


STATUSES = ("match", "missing", "extra", "drifted")


def compare(declared_map, live):
    """{"agents": rows, "toolServers": rows}: every object on either side, each match, missing, extra or drifted."""
    def key(entry):
        return f'{entry["namespace"]}/{entry["name"]}'

    def rows(kind, declared, found, compare_one):
        declared, found = {key(e): e for e in declared}, {key(e): e for e in found}
        return [_row(kind, k, declared.get(k), found.get(k), compare_one) for k in sorted(set(declared) | set(found))]

    return {"agents": rows("agent", declared_map["agents"], live["agents"], _compare_agent),
            "toolServers": rows("tool server", declared_map["toolServers"], live["toolServers"], _compare_server)}


def build_live_map(declared_map, found, collected_at):
    """(live-map.json content, comparison rows with both sides for the page)."""
    live = shape(found)
    rows = compare(declared_map, live)
    every = rows["agents"] + rows["toolServers"]
    comparison = {"summary": {status: sum(row["status"] == status for row in every) for status in STATUSES},
                  **{part: [{k: row[k] for k in ("key", "status", "differences")} for row in found_rows]
                     for part, found_rows in rows.items()}}
    return {"schema": SCHEMA, "collectedAt": collected_at, "liveModeTested": False, **live,
            "comparison": comparison}, rows


# ----------------------------------------------------------------------- page (MAP-005, MAP-006)

LIVE_STYLE = """\
.status { display: inline-block; vertical-align: middle; margin-left: 8px; padding: 2px 10px; border-radius: 10px; font-size: 13px; font-weight: 700; letter-spacing: 0.04em; }
.status-match { background: var(--panel); color: var(--text); border: 1px solid var(--border); }
.status-diff { background: var(--accent-dark); color: var(--on-accent); border: 1px solid var(--accent-dark); }
.agent.match { border-left-color: var(--border); }
.note { border-left: 4px solid var(--accent); padding-left: 10px; color: var(--text); font-weight: 600; }
.pair { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; margin-top: 12px; }
main > h2 { margin: 24px 0 12px; }
.side dl { grid-template-columns: 140px minmax(0, 1fr); }
.side { background: var(--panel); border: 1px solid var(--border); border-radius: 6px; padding: 10px 14px; }
.diffs { margin: 10px 0 0; padding-left: 0; }
.diffs li { color: var(--text); }
.diffs li::before { content: "\\2260  "; color: var(--accent); font-weight: 700; }
@media (max-width: 640px) {
  .pair { grid-template-columns: minmax(0, 1fr); }
}
"""
_text, _codes, NONE = agent_map._text, agent_map._codes, agent_map.NONE


def _items(items):
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>" if items else NONE


def _codes_or_none(names):
    return _codes(names) or NONE


def _side_agent(agent, live):
    if agent is None:
        return f'<p class="muted">{"Not found live" if live else "Not declared"}</p>'
    model = agent["model"]
    route = (f'<code>{_text(model["namespace"])}/{_text(model["name"])}</code>' if model else NONE)
    rows = [("Model route", route), ("Model JWT audiences", _codes_or_none(model["audiences"]) if model else NONE)]
    if live:
        rows.insert(0, ("Kind, Ready", f'{_text(agent["kind"])}, {_text(agent["ready"])}'))
    grants = [f'<code>{_text(g["namespace"])}/{_text(g["server"])}</code>'
              f'<p>Tools: {_codes_or_none(sorted(dict.fromkeys(g["tools"])))}</p>'
              f'<p>JWT audiences: {_codes_or_none(g["audiences"])}</p>' for g in agent["grants"]]
    rows.append(("Tool grants", _items(grants)))
    return _dl(rows)


def _side_server(server, live):
    if server is None:
        return f'<p class="muted">{"Not found live" if live else "Not declared"}</p>'
    tools = server["discoveredTools"] if live else server["declaredTools"]
    rows = [("Discovered tools" if live else "Declared tools", _codes_or_none(tools))]
    if live:
        rows += [("Ready", _text(server["ready"])), ("JWT audiences", _codes_or_none(server["audiences"]))]
    return _dl(rows)


def _dl(rows):
    return "<dl>" + "".join(f"<dt>{term}</dt><dd>{detail}</dd>" for term, detail in rows) + "</dl>"


def _card(row, side):
    namespace, _, name = row["key"].partition("/")
    match = row["status"] == "match"
    label = "status-match" if match else "status-diff"
    diffs = ('<ul class="diffs">' + "".join(f"<li>{_text(d)}</li>" for d in row["differences"]) + "</ul>"
             if row["differences"] else '<p class="muted">Declared and live agree.</p>')
    return "\n".join([
        f'<section class="agent{" match" if match else ""}">',
        f'<h2>{_text(name)} <span class="badge">{_text(namespace)}</span> '
        f'<span class="status {label}">{row["status"].upper()}</span></h2>',
        diffs,
        '<div class="pair">',
        f'<div class="side"><h3>Declared</h3>{side(row["declared"], False)}</div>',
        f'<div class="side"><h3>Live</h3>{side(row["live"], True)}</div>',
        "</div>",
        "</section>"])


def render_live_page(live_map, rows, refresh):
    """The static live page: declared and live side by side. It reloads itself every refresh seconds (0: never)."""
    summary = live_map["comparison"]["summary"]
    counts = " &middot; ".join(f"{summary[status]} {status}" for status in STATUSES)
    routes = [f'<code>{_text(r["namespace"])}/{_text(r["name"])}</code>'
              f'<p>Parents: {_codes_or_none(r["parents"])}</p><p>Backends: {_codes_or_none(r["backends"])}</p>'
              for r in live_map["routes"]]
    policies = [f'{_text(p["kind"])} <code>{_text(p["namespace"])}/{_text(p["name"])}</code>'
                f'<p>Targets: {_codes_or_none(p["targets"])}</p><p>JWT audiences: {_codes_or_none(p["audiences"])}</p>'
                for p in live_map["policies"]]
    resources = [f'<code>{_text(r["resource"])}</code> '
                 + (f'{r["count"]} objects' if r["served"] else '<span class="muted">not served</span>')
                 for r in live_map["resources"].values()]
    meta_refresh = [f'<meta http-equiv="refresh" content="{int(refresh)}">'] if refresh > 0 else []
    reload_note = f"Reloads every {int(refresh)} seconds." if refresh > 0 else "Does not reload."
    return "\n".join([
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
        *meta_refresh,
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        "<title>Live agent map</title>",
        f"<style>\n{agent_map.STYLE}{LIVE_STYLE}</style>",
        "</head>",
        "<body>",
        "<header>",
        '<div class="masthead">',
        "<h1>Live agent map</h1>",
        f"<p>{counts}</p>",
        f'<p class="muted">Collected {_text(live_map["collectedAt"])} with <code>kubectl get</code>. {reload_note}</p>',
        "</div>",
        "</header>",
        "<main>",
        f'<p class="note">{UNTESTED}</p>',
        "<h2>Agents</h2>",
        *([_card(row, _side_agent) for row in rows["agents"]] or [f"<p>{NONE}</p>"]),
        "<h2>Tool servers</h2>",
        *([_card(row, _side_server) for row in rows["toolServers"]] or [f"<p>{NONE}</p>"]),
        "<section>",
        "<h2>Live routes and policies</h2>",
        f'<div class="box"><h3>Routes</h3>{_items(routes)}</div>',
        f'<div class="box"><h3>Policies</h3>{_items(policies)}</div>',
        f'<div class="box"><h3>Resources read</h3>{_items(resources)}</div>',
        "</section>",
        "</main>",
        "</body>",
        "</html>",
        ""])


# ---------------------------------------------------------------------------- CLI


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse's text echoes raw arguments
        raise check_bundle.UsageError(f"bad arguments; usage: {USAGE}")


def _seconds(text):
    number = float(text)
    if not number >= 0:
        raise ValueError(text)
    return number


def run_once(args, declared_map):
    """Collect, compare and write once. 0 when everything matches, 1 on a difference."""
    collected_at = args.collected_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    live_map, rows = build_live_map(declared_map, collect(args.kubectl, args.context), collected_at)
    outputs = [("live-map.json", agent_map.render_json(live_map)),
               ("live.html", render_live_page(live_map, rows, args.refresh))]
    try:
        os.makedirs(args.out, exist_ok=True)
        agent_map._write(args.out, outputs)
    except (OSError, ValueError) as error:
        raise Failed(f"cannot write the output ({type(error).__name__})") from None
    summary = live_map["comparison"]["summary"]
    print("live-map: " + ", ".join(f"{summary[status]} {status}" for status in STATUSES))
    return 0 if summary["match"] == sum(summary.values()) else 1


def main(argv=None, cycles=None):
    """cycles bounds the --every loop, for tests; None runs until interrupted."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        parser = _Parser(prog="live_map.py", usage=USAGE, allow_abbrev=False, description=__doc__.splitlines()[0])
        parser.add_argument("--context", required=True, help="kubeconfig context; never the current one by default")
        parser.add_argument("--gitops", required=True, metavar="GITOPS_DIR", help="the declared manifests")
        parser.add_argument("--out", required=True, metavar="OUT_DIR", help="where live-map.json and live.html go")
        parser.add_argument("--kubectl", default="kubectl", help="kubectl binary (a stub in tests)")
        parser.add_argument("--refresh", type=_seconds, default=60, help="page reload interval, 0 for none")
        parser.add_argument("--every", type=_seconds, default=0, help="collect again every SECONDS, 0 for once")
        parser.add_argument("--collected-at", help="timestamp to record instead of now (reproducible output)")
        args = parser.parse_args(argv)
        if not args.context:
            raise check_bundle.UsageError("--context must name a context")
        terms = check_bundle.load_denylist(None) or []
        declared_map, findings = agent_map.build_map(args.gitops, terms)
        if findings:
            raise Failed(f"the declared map has {len(findings)} findings; run tools/agent-map/agent_map.py first")
        done = 0
        while True:
            code = run_once(args, declared_map)
            done += 1
            if not args.every or (cycles is not None and done >= cycles):
                return code
            time.sleep(args.every)
    except KeyboardInterrupt:
        return 0
    except (check_bundle.UsageError, Failed) as error:
        message = f"error: {error}"
    except agent_map.NotADirectory:
        message = "error: GITOPS_DIR is not a directory"
    except (agent_map.Unreadable, agent_map.UnsupportedYaml):
        message = "error: the declared manifests cannot be read; run tools/agent-map/agent_map.py for details"
    except Exception as error:  # never echo content from an unexpected failure
        message = f"internal error: {type(error).__name__}"
    print(f"live-map: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
