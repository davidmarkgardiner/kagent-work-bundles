#!/usr/bin/env python3
"""Offline agent map of a GitOps directory: agent-map.json, index.html, and rules MAP-001 to MAP-003.

Usage: agent_map.py GITOPS_DIR [--out OUT_DIR]
Python 3.11 or later, standard library only. Never uses git or the network.
Exit codes: 0 clean, 1 findings, 2 usage error, missing directory, unreadable file or unsupported YAML.
Output is written only on exit 0 and only with --out. See README.md here. The rule texts live in rules/map.md.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import posixpath
import stat
import sys
import tempfile
from typing import NamedTuple
from urllib.parse import quote

sys.dont_write_bytecode = True  # leave no tools/__pycache__ behind
TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import check_bundle  # noqa: E402
import naming_yaml  # noqa: E402
from check_manifests import is_null, listed, load_file, nonempty, value  # noqa: E402
from check_naming import KAGENT, TOOL_NAME, Unreadable, UnsupportedYaml, get, safe, safe_name  # noqa: E402
from naming_yaml import Mapping, Scalar, Sequence  # noqa: E402

sys.path.insert(0, os.path.join(TOOLS, "kro"))
import render as kro  # noqa: E402

RGD_DIR = os.path.join(os.path.dirname(TOOLS), "rgd")

SCHEMA = "agent-map/v1"
KINDS = ("Agent", "AgentTemplate", "ModelConfig", "RemoteMCPServer")
ANNOTATION = "agent-map/tools"
USAGE = "agent_map.py GITOPS_DIR [--out OUT_DIR]"


class NotADirectory(Exception):
    pass


class Finding(NamedTuple):
    path: str  # relative to GITOPS_DIR; every field is already safe to print
    line: int
    rule_id: str
    obj: str  # "<kind> <namespace>/<name>"
    reason: str

    @property
    def message(self):
        return f"{self.rule_id}: {self.obj}: {self.reason}"


# ------------------------------------------------------------------------- files


def _files(root):
    """(relative path, full path) of every manifest, and of every SKILL.md, each sorted by path."""
    def fail(error):
        raise Unreadable(os.path.relpath(error.filename or root, root), error)

    manifests, skills = [], []
    for folder, dirs, names in os.walk(root, onerror=fail):  # directory links are not followed
        linked = [name for name in dirs if os.path.islink(os.path.join(folder, name))]
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        # A link to a directory is looked at only as a file name, so a "*.yaml" link is not silently lost.
        for name in names + [name for name in linked if not name.startswith(".")]:
            is_manifest = name.endswith((".yaml", ".yml"))
            if not is_manifest and name != "SKILL.md":
                continue
            full = os.path.join(folder, name)
            relative = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                relative.encode("utf-8")
            except UnicodeError as error:
                raise Unreadable(relative, error) from None
            (manifests if is_manifest else skills).append((relative, full))
    return sorted(manifests), sorted(skills)


def _regular_inside(full, root):
    """The real path when it is a regular file inside the root, else None. Opens nothing."""
    try:
        real = os.path.realpath(full)
        if check_bundle._inside(real, root) and stat.S_ISREG(os.stat(real).st_mode):
            return real
    except (OSError, ValueError):
        pass
    return None


class Doc(NamedTuple):
    path: str
    line: int  # of the apiVersion key
    kind: str
    namespace: str
    name: str
    root: Mapping
    instance: dict | None = None  # the owner request a rendered document came from

    @property
    def key(self):
        return self.kind, self.namespace, self.name

    @property
    def source(self):
        return {"path": self.path, "line": self.line}


def _at_line(node, line):
    """The node with every line set to one line: rendered documents point at their owner request."""
    if isinstance(node, Mapping):
        return Mapping({key: (line, _at_line(value, line)) for key, (_, value) in node.entries.items()}, line)
    if isinstance(node, Sequence):
        return Sequence([_at_line(item, line) for item in node.items], line)
    return node._replace(line=line)


def _rgds():
    """The bundle's ResourceGraphDefinitions, as plain values (rules/kro.md)."""
    if not os.path.isdir(RGD_DIR):
        return []
    return [doc for name in sorted(os.listdir(RGD_DIR)) if name.endswith(".yaml")
            for doc in kro.load_documents(os.path.join(RGD_DIR, name))]


def rendered_nodes(found, rgd):
    """Every document kro would create for one owner request, parsed, each at the request's line.

    Raises kro.Rejected for a bad request and one of kro.ERRORS for an RGD outside the renderable subset.
    """
    output = kro.render(rgd, kro.plain(found.root))
    return [_at_line(node, found.root.line) for node in naming_yaml.parse(kro.dump_documents(output))]


def _rendered(relative, found, rgd, rejected):
    """The kagent documents one owner request renders to; one that does not render adds a KRO-007 finding."""
    line = found.root.line
    try:
        nodes = rendered_nodes(found, rgd)
    except kro.Rejected as error:
        rejected.append((relative, line, found.kind, found.name, "owner request rejected: " + error.problems[0]))
        return []
    except kro.ERRORS as error:  # the RGD itself is outside the renderable subset (KRO-008)
        rejected.append((relative, line, found.kind, found.name, f"not renderable: {type(error).__name__}"))
        return []
    info = {"kind": found.kind, "name": found.name, "source": {"path": relative, "line": line}}
    docs = []
    for node in nodes:
        item = _identity(node)
        if item and item[0] == KAGENT and item[1] in KINDS:
            docs.append(Doc(relative, line, item[1], item[2], item[3], node, info))
    return docs


def _identity(node):
    """(group, kind, namespace, name) of one parsed document, or None without apiVersion and kind."""
    api_version, kind = nonempty(get(node, "apiVersion")), nonempty(get(node, "kind"))
    if not api_version or not kind:
        return None
    group = api_version.split("/")[0] if "/" in api_version else ""
    return group, kind, nonempty(get(node, "metadata", "namespace")), nonempty(get(node, "metadata", "name"))


def _documents(root, manifests):
    """(documents, owner requests that did not render as (path, line, kind, name, reason))."""
    docs, rejected, rgds = [], [], None
    for relative, full in manifests:
        real = _regular_inside(full, root)
        if real is None:
            raise Unreadable(relative, OSError("not a regular file inside the directory"))
        for found in load_file(real, relative):
            if found.group == KAGENT and found.kind in KINDS:
                docs.append(Doc(relative, found.root.entries["apiVersion"][0], found.kind, found.namespace,
                                found.name, found.root))
            elif found.group == kro.GROUP:
                rgds = _rgds() if rgds is None else rgds
                rgd = kro.rgd_for(rgds, kro.plain(found.root))
                if rgd is not None:
                    docs.extend(_rendered(relative, found, rgd, rejected))
    return docs, rejected


class Skill(NamedTuple):
    name: str  # front matter, "" when not readable
    description: str


def _read_skill(real, display):
    try:
        with open(real, "rb") as handle:
            text = handle.read().decode("utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise Unreadable(display, error) from None
    parsed = check_bundle.front_matter(check_bundle._to_lines(text))
    values = {} if isinstance(parsed, str) else parsed[0]
    return Skill(values.get("name", (0, ""))[1], values.get("description", (0, ""))[1])


# ------------------------------------------------------------------------- nodes


def _line(node, *keys, default=None):
    """The line of the deepest key on the path that exists, else the default or the node's line."""
    line = node.line if default is None else default
    for key in keys:
        if not isinstance(node, Mapping) or key not in node.entries:
            break
        line, node = node.entries[key]
    return line


def _entries(node):
    """The items of a list. A value of the wrong type is one (unresolvable) item, never ignored."""
    if node is None or is_null(node):
        return []
    return node.items if isinstance(node, Sequence) else [node]


def _present(node):
    return node is not None and not is_null(node)


def _audiences(spec):
    """The sorted, unique spec.actorJwt.audiences of a ModelConfig or RemoteMCPServer: the JWT audiences it asks for."""
    return sorted({value(item) for item in _entries(get(spec, "actorJwt", "audiences"))} - {""})


# ------------------------------------------------------------------------- build


class _Builder:
    def __init__(self, root, docs, terms):
        self.root, self.docs, self.terms = root, docs, terms
        self.index = {}
        for doc in docs:
            if doc.name:
                self.index.setdefault(doc.key, doc)  # the first in sorted path order resolves
        self.found = []  # (path, line, Finding)
        self.skills = {}  # real path -> Skill
        self.analyses = {}  # id(owner document) -> analysis of its template
        self.declared = {}  # id(server document) -> sorted declared tools

    def echo(self, text):
        return safe_name(text, self.terms) if text else "-"

    def report(self, rule_id, doc, line, reason):
        obj = f"{self.echo(doc.kind)} {self.echo(doc.namespace)}/{self.echo(doc.name)}"
        finding = Finding(safe(doc.path, self.terms, sys.maxsize), line, rule_id, obj, reason)
        self.found.append((doc.path, line, finding))

    def skill(self, real, display):
        if real not in self.skills:
            self.skills[real] = _read_skill(real, display)
        return self.skills[real]

    def resolve(self, kind, ref, own_namespace):
        """(namespace, name, target document or None)."""
        name, node = nonempty(get(ref, "name")), get(ref, "namespace")
        if not _present(node) or isinstance(node, Scalar) and not node.text:
            namespace = own_namespace
        else:
            namespace = nonempty(node)
            if not namespace:
                return "", name, None
        return namespace, name, self.index.get((kind, namespace, name)) if name else None

    def missing(self, doc, line, kind, namespace, name):
        self.report("MAP-001", doc, line, f"{kind} {self.echo(namespace)}/{self.echo(name)} not found")

    # MAP-003

    def server(self, doc):
        """The declared tools of one RemoteMCPServer, checking its annotation."""
        annotations = get(doc.root, "metadata", "annotations")
        node = get(annotations, ANNOTATION)
        line = _line(doc.root, "metadata", "annotations", ANNOTATION, default=doc.line)
        valid = set()
        if not _present(node):
            self.report("MAP-003", doc, line, f"annotation {ANNOTATION} missing")
        else:
            bad = None
            for item in (part.strip(" ") for part in value(node).split(",")):
                if TOOL_NAME.fullmatch(item) and item not in valid:
                    valid.add(item)
                elif bad is None:
                    bad = item
            if bad is not None:
                self.report("MAP-003", doc, line, f"annotation {ANNOTATION} invalid: {self.echo(bad)}")
        self.declared[id(doc)] = sorted(valid)

    # MAP-001 to MAP-003 for one template: an inline one or an AgentTemplate's spec

    def analyse(self, doc, template):
        if id(doc) in self.analyses:
            return self.analyses[id(doc)]
        result = {"description": value(get(template, "description")), "model": None, "has_model": False,
                  "skills": [], "grants": [], "subAgents": []}
        self.analyses[id(doc)] = result
        self.model(doc, template, result)
        for tool in _entries(get(template, "tools")):
            self.tool(doc, tool, result)
        for entry in _entries(get(template, "skills")):
            self.check_skill(doc, entry, result)
        plugins = get(template, "plugins")
        for plugin in _entries(plugins):
            self.report("MAP-002", doc, plugin.line,
                        "plugins are not mapped: commit each skill and reference it in skills")
        return result

    def model(self, doc, template, result):
        ref = get(template, "modelConfig")
        if not _present(ref):
            return
        result["has_model"] = True
        line = _line(template, "modelConfig")
        namespace, name, target = self.resolve("ModelConfig", ref, doc.namespace)
        if target is None:
            self.missing(doc, _line(ref, "name", default=line), "ModelConfig", namespace, name)
            return
        spec = get(target.root, "spec")
        result["model"] = {"name": name, "namespace": namespace, "provider": value(get(spec, "provider")),
                           "model": value(get(spec, "model")), "audiences": _audiences(spec),
                           "source": target.source, "ref": {"path": doc.path, "line": line}}

    def tool(self, doc, tool, result):
        if not isinstance(tool, Mapping):
            self.missing(doc, tool.line, "RemoteMCPServer", doc.namespace, "")
            return
        if "mcp" in tool.entries:
            self.grant(doc, tool, result)
        if "subAgent" in tool.entries:
            sub = get(tool, "subAgent")
            ref = get(sub, "templateRef")
            namespace, name, target = self.resolve("AgentTemplate", ref, doc.namespace)
            if target is None:
                self.missing(doc, _line(tool, "subAgent", "templateRef", "name"), "AgentTemplate", namespace, name)
                return
            result["subAgents"].append({"name": value(get(sub, "name")), "template": f"{namespace}/{name}",
                                        "source": target.source})

    def grant(self, doc, tool, result):
        mcp = get(tool, "mcp")
        ref = get(mcp, "server")
        namespace, name, target = self.resolve("RemoteMCPServer", ref, doc.namespace)
        if target is None:
            self.missing(doc, _line(tool, "mcp", "server", "name"), "RemoteMCPServer", namespace, name)
            return
        declared = self.declared[id(target)]
        granted = []
        for item in _entries(get(mcp, "tools")):
            tool_name = value(item)
            granted.append(tool_name)
            if tool_name not in declared:
                self.report("MAP-003", doc, item.line, f"tool {self.echo(tool_name)} not declared by "
                            f"RemoteMCPServer {self.echo(namespace)}/{self.echo(name)}")
        key = "tools" if isinstance(mcp, Mapping) and "tools" in mcp.entries else "server"
        result["grants"].append({"server": name, "namespace": namespace, "tools": granted,
                                 "declaredTools": declared, "audiences": _audiences(get(target.root, "spec")),
                                 "serverSource": target.source,
                                 "ref": {"path": doc.path, "line": _line(tool, "mcp", key)}})

    def check_skill(self, doc, entry, result):
        name = value(get(entry, "name"))
        name_line = _line(entry, "name")
        path = value(get(entry, "source", "path"))

        def fail(line, reason):
            self.report("MAP-002", doc, line, f"skill {self.echo(name)}: {reason}")

        if not path:
            fail(_line(entry, "source", "path"), "source.path missing, the skill is not committed in the GitOps path")
            return
        line = _line(entry, "source", "path")
        if path.startswith("/") or ".." in path.split("/"):
            fail(line, "source.path must be relative without ..")
            return
        relative = posixpath.normpath(posixpath.join(path, "SKILL.md"))
        real = _regular_inside(os.path.join(self.root, path, "SKILL.md"), self.root)
        if real is None:
            fail(line, f"{self.echo(path.rstrip('/'))}/SKILL.md not found")
            return
        found = self.skill(real, relative)
        if not name or found.name != name:
            fail(name_line, f"SKILL.md name is {self.echo(found.name)}")
            return
        result["skills"].append((real, {"name": name, "description": found.description, "path": relative,
                                        "ref": {"path": doc.path, "line": name_line}}))

    # Agents

    def agent(self, doc):
        """(map entry, real paths of the skills it uses)."""
        template = get(doc.root, "spec", "template")
        ref, inline = get(template, "ref"), get(template, "inline")
        mapped_template, analysis = None, None
        if _present(ref):
            namespace, name, target = self.resolve("AgentTemplate", ref, doc.namespace)
            if target is None:
                self.missing(doc, _line(doc.root, "spec", "template", "ref", "name", default=doc.line),
                             "AgentTemplate", namespace, name)
            else:
                mapped_template = {"name": name, "namespace": namespace, "source": target.source}
                analysis = self.analyse(target, get(target.root, "spec"))
        elif isinstance(inline, Mapping):
            analysis = self.analyse(doc, inline)
        unresolved = _present(ref) and analysis is None
        if not unresolved and not (analysis and analysis["has_model"]):
            key = "ref" if _present(ref) else "inline"
            self.report("MAP-001", doc, _line(doc.root, "spec", "template", key, default=doc.line), "no model route")
        analysis = analysis or {"description": "", "model": None, "skills": [], "grants": [], "subAgents": []}
        skills = sorted(analysis["skills"], key=lambda pair: (pair[1]["name"], pair[1]["path"]))
        grants = sorted(analysis["grants"], key=lambda grant: (grant["namespace"], grant["server"]))
        servers = sorted({(grant["namespace"], grant["server"]) for grant in grants})
        entry = {"name": doc.name, "namespace": doc.namespace, "description": analysis["description"],
                 "source": doc.source, "instance": doc.instance, "template": mapped_template, "model": analysis["model"],
                 "skills": [skill for _, skill in skills], "grants": grants,
                 "toolServers": [f"{namespace}/{name}" for namespace, name in servers],
                 "subAgents": sorted(analysis["subAgents"], key=lambda sub: (sub["name"], sub["template"]))}
        return entry, {real for real, _ in skills}

    def build(self, skill_files):
        of = {kind: [doc for doc in self.docs if doc.kind == kind] for kind in KINDS}
        for doc in of["RemoteMCPServer"]:
            self.server(doc)
        for doc in of["AgentTemplate"]:
            self.analyse(doc, get(doc.root, "spec"))
        agents, used_skills, used_servers = [], {}, {}
        for doc in of["Agent"]:
            entry, skills = self.agent(doc)
            if doc.name and self.index[doc.key] is not doc:
                continue  # a duplicate is checked but not listed
            agents.append(entry)
            user = f"{doc.namespace}/{doc.name}"
            for real in skills:
                used_skills.setdefault(real, set()).add(user)
            for server in entry["toolServers"]:
                used_servers.setdefault(server, set()).add(user)
        skills = []
        for relative, full in skill_files:
            real = _regular_inside(full, self.root)
            if real is None:
                continue  # never opened or listed
            found = self.skill(real, relative)
            skills.append({"name": found.name, "description": found.description, "path": relative,
                           "usedBy": sorted(used_skills.get(real, ()))})
        servers = [{"name": doc.name, "namespace": doc.namespace, "declaredTools": self.declared[id(doc)],
                    "source": doc.source, "usedBy": sorted(used_servers.get(f"{doc.namespace}/{doc.name}", ()))}
                   for doc in of["RemoteMCPServer"] if not doc.name or self.index[doc.key] is doc]
        return {"schema": SCHEMA,
                "agents": sorted(agents, key=lambda agent: (agent["namespace"], agent["name"])),
                "skills": sorted(skills, key=lambda skill: (skill["name"], skill["path"])),
                "toolServers": sorted(servers, key=lambda server: (server["namespace"], server["name"]))}


def build_map(gitops_dir, terms=None):
    """(map dict, findings sorted by path then line) for a GitOps directory.

    The map is complete only when there are no findings. Raises NotADirectory, Unreadable, UnsupportedYaml,
    or check_bundle.UsageError when terms is None and the denylist cannot be read.
    """
    if terms is None:
        terms = check_bundle.load_denylist(None) or []
    if not os.path.isdir(gitops_dir):
        raise NotADirectory()
    root = os.path.realpath(gitops_dir)
    manifests, skill_files = _files(root)
    docs, rejected = _documents(root, manifests)
    builder = _Builder(root, docs, list(terms))
    result = builder.build(skill_files)
    for path, line, kind, name, reason in rejected:
        obj = f"{builder.echo(kind)} -/{builder.echo(name)}"
        builder.found.append((path, line, Finding(safe(path, builder.terms, sys.maxsize), line, "KRO-007", obj,
                                                  safe(reason, builder.terms, 200))))
    return result, [finding for _, _, finding in sorted(builder.found, key=lambda item: item[:2])]


def render_json(map_dict):
    return json.dumps(map_dict, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------------- page (MAP-005)

# The only colours on the page. Light: the red decks (S8). Dark: the MkDocs night scheme (S9). See docs/DECISIONS.md.
STYLE = """\
:root {
  --backdrop: #e7e6e2;
  --surface: #ffffff;
  --panel: #f6f5f2;
  --text: #141414;
  --body-text: #383838;
  --muted: #666462;
  --border: #e3e1dc;
  --accent: #e60000;
  --accent-dark: #c90000;
  --on-accent: #ffffff;
  --link: #1f5fa6;
  --font: system-ui,"Segoe UI","Helvetica Neue",Arial,sans-serif;
  --code-font: ui-monospace,Consolas,monospace;
}
@media (prefers-color-scheme: dark) {
  :root {
    --backdrop: #171a1e;
    --surface: #202328;
    --panel: #131519;
    --text: #eee9df;
    --body-text: #eee9df;
    --muted: #b4afa7;
    --border: #4c4b4b;
    --accent: #e60000;
    --accent-dark: #c90000;
    --on-accent: #ffffff;
    --link: #eee9df;
  }
}
body { margin: 0; background: var(--backdrop); color: var(--body-text); font: 15px/1.45 var(--font); overflow-wrap: anywhere; }
header { border-top: 6px solid var(--accent); background: var(--surface); height: 160px; box-sizing: border-box; overflow: hidden; }
.masthead { max-width: 1040px; margin: 0 auto; padding: 20px 40px; box-sizing: border-box; }
h1, h2, h3 { color: var(--text); line-height: 1.25; }
h1 { margin: 0 0 8px; font-size: 32px; }
header p { margin: 4px 0; }
main { max-width: 1040px; margin: 0 auto; padding: 24px 32px; }
.agent, .box { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px 20px; margin: 0 0 20px; }
.agent { border-left: 4px solid var(--accent); }
h2 { margin: 0 0 4px; font-size: 21px; }
h3 { margin: 0 0 8px; font-size: 17px; }
.badge { display: inline-block; vertical-align: middle; margin-left: 8px; padding: 2px 10px; border-radius: 10px; background: var(--accent-dark); color: var(--on-accent); font-size: 13px; }
p { margin: 4px 0; }
dl { display: grid; grid-template-columns: 190px minmax(0, 1fr); margin: 12px 0 0; }
dt, dd { margin: 0; padding: 8px 0; border-top: 1px solid var(--border); }
dt { padding-right: 16px; color: var(--text); font-weight: 600; }
ul { list-style: none; margin: 0; padding: 0; }
li + li { margin-top: 10px; }
a { color: var(--link); text-decoration: underline; }
a:focus { outline: 3px solid var(--accent); outline-offset: 2px; }
code { font-family: var(--code-font); font-size: 0.92em; color: var(--text); background: var(--panel); border: 1px solid var(--border); border-radius: 4px; padding: 0 4px; }
.muted, .src { color: var(--muted); }
.muted code { color: var(--muted); }
.src { font-size: 13px; }
@media (max-width: 640px) {
  dl { grid-template-columns: minmax(0, 1fr); }
  dd { border-top: 0; padding-top: 0; }
}
"""

NONE = '<span class="muted">None</span>'


def _text(text):
    """A manifest or SKILL.md value, safe in text and attributes. "://" is also broken up, so no URL is in the source."""
    return html.escape(str(text), quote=True).replace("://", "&#58;//")


def _list(items):
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>" if items else NONE


def _codes(names):
    return " ".join(f"<code>{_text(name)}</code>" for name in names)


def render_page(map_dict, gitops_dir, out_dir):
    """The static page of a map. Links are relative from out_dir to the files under gitops_dir."""
    def link(path, label):
        target = os.path.relpath(os.path.join(gitops_dir, path), out_dir).replace(os.sep, "/")
        return f'<a href="{html.escape(quote(target), quote=True)}">{label}</a>'

    def where(source):
        return link(source["path"], _text(f'{source["path"]}:{source["line"]}'))

    def named(name, source, extra=""):
        """The linked name, then extra markup, then path:line."""
        return f'{link(source["path"], _text(name))}{extra} <span class="src">{where(source)}</span>'

    def skill(item):
        source = {"path": item["path"], "line": 1}  # the map has no line for SKILL.md
        return f'{named(item["name"], source)}<p>{_text(item["description"])}</p>'

    def model(found):
        if found is None:
            return NONE
        extra = (f' <span class="muted">({_text(found["namespace"])})</span> &middot; provider '
                 f'<code>{_text(found["provider"])}</code> &middot; model <code>{_text(found["model"])}</code>')
        return named(found["name"], found["source"], extra)

    def grant(item):
        granted = list(dict.fromkeys(item["tools"]))
        other = [name for name in item["declaredTools"] if name not in granted]
        extra = f' <span class="muted">({_text(item["namespace"])})</span>'
        count = f'{len(granted)} of {len(item["declaredTools"])} tools granted'
        rest = f'<p class="muted">Not granted: {_codes(other)}</p>' if other else ""
        return (f'{named(item["server"], item["serverSource"], extra)}<p>{count}</p>'
                f'<p>Granted: {_codes(granted) or NONE}</p>{rest}')

    def sub_agent(item):
        extra = f' <span class="muted">(template {_text(item["template"])})</span>'
        return named(item["name"], item["source"], extra)

    def used_by(users):
        if not users:
            return '<p class="muted">unused</p>'
        return f'<p>Used by: {", ".join(_text(user) for user in users)}</p>'

    def card(agent):
        rows = [("Model route", model(agent["model"]))]
        if agent["instance"]:
            found = agent["instance"]
            rows.insert(0, ("Installed by", named(found["name"], found["source"],
                                                  f' <span class="muted">({_text(found["kind"])}, rendered)</span>')))
        template = agent["template"]
        if template:
            extra = f' <span class="muted">({_text(template["namespace"])})</span>'
            rows.append(("Template", named(template["name"], template["source"], extra)))
        rows.append(("Skills", _list([skill(item) for item in agent["skills"]])))
        rows.append(("Tool servers and grants", _list([grant(item) for item in agent["grants"]])))
        if agent["subAgents"]:
            rows.append(("Sub-agents", _list([sub_agent(item) for item in agent["subAgents"]])))
        return "\n".join([
            '<section class="agent">',
            f'<h2>{_text(agent["name"])} <span class="badge">{_text(agent["namespace"])}</span></h2>',
            f'<p>{_text(agent["description"])}</p>',
            f'<p class="src">Source: {where(agent["source"])}</p>',
            "<dl>",
            *(f"<dt>{term}</dt>\n<dd>{detail}</dd>" for term, detail in rows),
            "</dl>",
            "</section>"])

    agents, skills, servers = map_dict["agents"], map_dict["skills"], map_dict["toolServers"]
    all_skills = [skill(item) + used_by(item["usedBy"]) for item in skills]
    all_servers = [named(item["name"], item["source"], f' <span class="muted">({_text(item["namespace"])})</span>')
                   + used_by(item["usedBy"]) for item in servers]
    return "\n".join([
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        "<title>Agent map</title>",
        f"<style>\n{STYLE}</style>",
        "</head>",
        "<body>",
        "<header>",
        '<div class="masthead">',
        "<h1>Agent map</h1>",
        f"<p>{len(agents)} agents &middot; {len(skills)} skills &middot; {len(servers)} tool servers</p>",
        '<p class="muted">Generated from the committed GitOps manifests by <code>tools/agent-map</code></p>',
        "</div>",
        "</header>",
        "<main>",
        *([card(agent) for agent in agents] or [f"<p>{NONE}</p>"]),
        "<section>",
        "<h2>Skills and tool servers</h2>",
        '<div class="box">',
        "<h3>Skills</h3>",
        _list(all_skills),
        "</div>",
        '<div class="box">',
        "<h3>Tool servers</h3>",
        _list(all_servers),
        "</div>",
        "</section>",
        "</main>",
        "</body>",
        "</html>",
        ""])


# Output file name -> renderer(map_dict, gitops_dir, out_dir). The CLI writes these and the agent-map check compares them.
OUTPUTS = {"agent-map.json": lambda map_dict, gitops_dir, out_dir: render_json(map_dict), "index.html": render_page}


# ---------------------------------------------------------------------------- CLI


def _write(directory, outputs):
    """Replace each directory/name through a temporary file.

    Every temporary is complete, and every target checked, before the first file is replaced, so a failure leaves
    all the old files.
    """
    pending = []  # (temporary, target)
    try:
        for name, text in outputs:
            target = os.path.join(directory, name)
            if os.path.isdir(target) and not os.path.islink(target):
                raise IsADirectoryError(name)
            handle, temporary = tempfile.mkstemp(dir=directory, prefix="." + name)
            pending.append((temporary, target))
            with os.fdopen(handle, "wb") as stream:
                stream.write(text.encode("utf-8"))
            mask = os.umask(0)
            os.umask(mask)
            os.chmod(temporary, 0o666 & ~mask)
        for temporary, target in pending:
            os.replace(temporary, target)
    finally:
        for temporary, _ in pending:
            if os.path.lexists(temporary):
                os.unlink(temporary)


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse's text echoes raw arguments
        raise check_bundle.UsageError(f"bad arguments; usage: {USAGE}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    terms = []
    try:
        parser = _Parser(prog="agent_map.py", usage=USAGE, allow_abbrev=False, description=__doc__.splitlines()[0])
        parser.add_argument("gitops_dir", metavar="GITOPS_DIR", help="directory of manifests and skills")
        parser.add_argument("--out", metavar="OUT_DIR", help="write agent-map.json and index.html here when there are no findings")
        args = parser.parse_args(argv)
        terms = check_bundle.load_denylist(None) or []
        result, findings = build_map(args.gitops_dir, terms)
        for finding in findings:
            print(f"agent-map: {finding.path}:{finding.line}: {finding.message}", file=sys.stderr)
        if findings:
            return 1
        if args.out is not None:
            try:
                outputs = [(name, render(result, args.gitops_dir, args.out)) for name, render in OUTPUTS.items()]
                os.makedirs(args.out, exist_ok=True)
                _write(args.out, outputs)
            except (OSError, ValueError) as error:
                raise check_bundle.UsageError(f"cannot write the output ({type(error).__name__})") from None
        return 0
    except check_bundle.UsageError as error:
        message = f"error: {error}"
    except NotADirectory:
        message = "error: GITOPS_DIR is not a directory"
    except UnsupportedYaml as error:
        message = f"{safe(error.path, terms, sys.maxsize)}:{error.line}: unsupported YAML: {error.construct}"
    except Unreadable as error:
        message = f"{safe(error.path, terms, sys.maxsize)}: unreadable file ({error.error_type})"
    except Exception as error:  # never echo content from an unexpected failure
        message = f"internal error: {type(error).__name__}"
    print(f"agent-map: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
