#!/usr/bin/env python3
"""Offline naming check for Kubernetes, kagent and Gateway API manifests: rules NAM-001 to NAM-011.

Usage: check_naming.py [--denylist FILE] PATH...
PATH is a manifest file, a GitOps skill file or a directory. A directory is walked for *.yaml, *.yml and
examples/gitops/skills/<dir>/SKILL.md; .git and .worktrees directories below it are skipped.
Python 3.11 or later, standard library only. Only reads files; never uses git or the network.
Exit codes: 0 clean, 1 findings, 2 usage error, unreadable file or unsupported YAML.
See docs/FACTORY.md. The rule text lives in naming/CONVENTION.md.
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
from typing import NamedTuple

sys.dont_write_bytecode = True  # leave no tools/__pycache__ behind
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import check_bundle  # noqa: E402
import naming_yaml  # noqa: E402
from naming_yaml import Mapping, Scalar, Sequence  # noqa: E402

RULE_IDS = ("NAM-001", "NAM-002", "NAM-003", "NAM-004", "NAM-005", "NAM-006", "NAM-007", "NAM-008", "NAM-009",
            "NAM-010", "NAM-011")

KAGENT = "api.kagent.dev"
GATEWAY = "gateway.networking.k8s.io"
PLACEHOLDER = re.compile(r"<[A-Z][A-Z0-9_]*>")
LABEL = re.compile(r"[a-z]([a-z0-9]*(-[a-z0-9]+)*)?")
TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
PREFIX = "uk8s-"  # NAM-010
GATEWAY_DNS = "uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>"  # NAM-011: source text, never a rendered hostname
SKIP_DIRECTORIES = (".git", ".worktrees")  # below a walked directory; the PATH itself may lie inside one
# Matched on the absolute path: only the platform's GitOps skills, not the bundle skills under skills/.
GITOPS_SKILL = re.compile(r"(?:^|/)examples/gitops/skills/([^/]+)/SKILL\.md\Z")
VERSION_SEGMENT = re.compile(r"v[0-9]+")
BANNED_SEGMENTS = {"dev", "development", "test", "testing", "qa", "uat", "stage", "staging", "preprod", "prod",
                   "production", "live", "tmp", "temp", "new", "old"}
# Longer values are only previewed: this bounds output and the work done by the redaction patterns.
MAX_ECHO = 300
MAX_ECHO_FIELD = 1000


class Finding(NamedTuple):
    path: str  # not scrubbed, so a caller can relativize it; every printer scrubs it
    line: int
    rule_id: str
    kind: str  # kind, field, name and reason are already safe to print
    field: str
    name: str
    reason: str

    @property
    def message(self):
        return f'{self.rule_id}: {self.kind} {self.field} "{self.name}": {self.reason}'


class UnsupportedYaml(Exception):
    def __init__(self, path, line, construct):
        super().__init__(line, construct)
        self.path, self.line, self.construct = path, line, construct


class Unreadable(Exception):
    def __init__(self, path, error):
        super().__init__(type(error).__name__)
        self.path, self.error_type = path, type(error).__name__


# ------------------------------------------------------------------------- output


def safe(value, terms, limit=MAX_ECHO):
    if len(value) > limit:
        return check_bundle.scrub(check_bundle.redact(value, terms), terms)
    return check_bundle.scrub(value, terms)


def safe_name(value, terms):
    if check_bundle.denylist_terms_in(value, terms):
        return check_bundle.scrub(check_bundle.redact(value, terms), terms)
    return safe(value, terms)


# -------------------------------------------------------------------------- names


def has_prefix(value):
    """The value starts with exactly "uk8s-" and something follows."""
    return value.startswith(PREFIX) and len(value) > len(PREFIX)


def syntax_ok(value):
    return len(value) <= 63 and LABEL.fullmatch(value) is not None


SYNTAX_REASON = ("not lowercase letters, digits and single hyphens, starting with a letter, "
                 "at most 63 characters")
PREFIX_REASON = "a platform name starts with uk8s- followed by a purpose"


# -------------------------------------------------------------------------- nodes


def get(node, *keys):
    for key in keys:
        if not isinstance(node, Mapping) or key not in node.entries:
            return None
        node = node.entries[key][1]
    return node


def text_of(node):
    """The value of a checked scalar; "" for anything else, block scalars included."""
    return node.text if isinstance(node, Scalar) and not node.block else ""


def items(node, field):
    if isinstance(node, Sequence):
        for number, item in enumerate(node.items):
            yield f"{field}[{number}]", item


def reference_target(node, default_group, default_kind):
    """(group, kind) of a Gateway API reference; an absent key means the field's default."""
    group, kind = get(node, "group"), get(node, "kind")
    return (default_group if group is None else text_of(group),
            default_kind if kind is None else text_of(kind))


def gateway_hostnames(root, kind):
    """Yield (field, node, wrong shape) for each set hostname of a Gateway or HTTPRoute."""
    if kind == "Gateway":
        for field, listener in items(get(root, "spec", "listeners"), "spec.listeners"):
            node = get(listener, "hostname")
            if node is not None:
                yield f"{field}.hostname", node, False
        return
    hostnames = get(root, "spec", "hostnames")
    if isinstance(hostnames, Sequence):
        for field, node in items(hostnames, "spec.hostnames"):
            yield field, node, False
    elif hostnames is not None:
        yield "spec.hostnames", hostnames, True


def secret_references(node, field="", parent=""):
    """Yield (field, node) for every secret name reference at any depth."""
    if isinstance(node, Sequence):
        for child_field, item in items(node, field):
            yield from secret_references(item, child_field)
    if not isinstance(node, Mapping):
        return
    prefix = field + "." if field else ""
    keys = []
    # A longer path is only ever previewed, so cutting it keeps the work linear.
    cut = MAX_ECHO_FIELD + 1
    if parent in ("secretKeyRef", "secretRef"):
        keys.append("name")
    if parent == "secret":
        keys.append("secretName")
    if text_of(get(node, "type")) == "Secret":
        keys.append("name")
    for key in keys:
        if key in node.entries:
            yield prefix + key, node.entries[key][1]
    for key, (_, child) in node.entries.items():
        yield from secret_references(child, (prefix + key)[:cut], key)


# -------------------------------------------------------------------------- rules


def check_document(root, path, terms):
    """Findings for one parsed document."""
    kind, api_version = text_of(get(root, "kind")), text_of(get(root, "apiVersion"))
    if not kind or not api_version:
        return []
    group = api_version.split("/")[0] if "/" in api_version else ""
    kagent, route = group == KAGENT, group == GATEWAY and kind == "HTTPRoute"
    gateway = group == GATEWAY and kind == "Gateway"
    findings = []

    def report(rule_id, field, line, value, reason):
        assert rule_id in RULE_IDS
        findings.append(Finding(path, line, rule_id, safe(kind, terms), safe(field, terms, MAX_ECHO_FIELD),
                                safe_name(value, terms), reason))

    # One entry per value node, so a value reached by two selectors is checked once per rule.
    names = {}  # id(node) -> (field, node, roles)

    def name(field, node, *roles):
        value = text_of(node)
        if value and not PLACEHOLDER.fullmatch(value):
            names.setdefault(id(node), (field, node, set()))[2].update(roles)

    def reference(field, node, *roles):
        """The name of a typed reference and any namespace it sets."""
        name(f"{field}.name", get(node, "name"), *roles)
        name(f"{field}.namespace", get(node, "namespace"), "namespace")

    own_name, namespace = get(root, "metadata", "name"), get(root, "metadata", "namespace")
    name("metadata.name", own_name)
    name("metadata.namespace", namespace)
    if kagent and kind == "Agent":
        name("metadata.name", own_name, "agent")
    if kagent and kind == "RemoteMCPServer":
        name("metadata.name", own_name, "mcp")
    if api_version == "v1" and kind == "Namespace":
        name("metadata.name", own_name, "namespace")
    if route:
        name("metadata.name", own_name, "route")
    if kagent or route:
        if isinstance(namespace, Scalar) and (namespace.block or namespace.text):
            name("metadata.namespace", namespace, "namespace")
        else:
            line = root.entries["metadata"][0] if "metadata" in root.entries else root.line
            report("NAM-007", "metadata.namespace", line, "", "the object has no namespace")

    if kagent and kind == "Agent":
        reference("spec.harnessRef", get(root, "spec", "harnessRef"))
        reference("spec.template.ref", get(root, "spec", "template", "ref"))
    if kagent and kind == "Harness":
        reference("spec.substrate.workerPoolRef", get(root, "spec", "substrate", "workerPoolRef"))

    skills, tool_lists = [], []
    template = None
    if kagent and kind == "Agent":
        template, base = get(root, "spec", "template", "inline"), "spec.template.inline"
    elif kagent and kind == "AgentTemplate":
        template, base = get(root, "spec"), "spec"
    if template is not None:
        reference(f"{base}.modelConfig", get(template, "modelConfig"))
        for field, skill in items(get(template, "skills"), f"{base}.skills"):
            skills.append((f"{field}.name", get(skill, "name")))
        for field, plugin in items(get(template, "plugins"), f"{base}.plugins"):
            skills.extend(items(get(plugin, "skills"), f"{field}.skills"))
        for field, tool in items(get(template, "tools"), f"{base}.tools"):
            name(f"{field}.mcp.server.name", get(tool, "mcp", "server", "name"), "mcp")
            name(f"{field}.mcp.server.namespace", get(tool, "mcp", "server", "namespace"), "namespace")
            tool_lists.append(list(items(get(tool, "mcp", "tools"), f"{field}.mcp.tools")))
            reference(f"{field}.subAgent.templateRef", get(tool, "subAgent", "templateRef"))
    # Document order, so a duplicate is reported at the later occurrence.
    skills.sort(key=lambda entry: entry[1].line if entry[1] is not None else 0)
    repeated, seen = set(), set()
    for field, node in skills:
        name(field, node, "skill")
        value = text_of(node)
        if value in seen:
            repeated.add(id(node))
        seen.add(value)

    for field, node in secret_references(root):
        name(field, node, "secret")
    if kagent and kind == "ModelConfig":
        name("spec.apiKeySecret", get(root, "spec", "apiKeySecret"), "secret")

    # Gateway API references to platform objects. Any other group or kind is external and left alone.
    if route:
        for field, parent in items(get(root, "spec", "parentRefs"), "spec.parentRefs"):
            if reference_target(parent, GATEWAY, "Gateway") == (GATEWAY, "Gateway"):
                reference(field, parent)
        for rule_field, rule in items(get(root, "spec", "rules"), "spec.rules"):
            for field, backend in items(get(rule, "backendRefs"), f"{rule_field}.backendRefs"):
                target = reference_target(backend, "", "Service")
                if target == ("", "Service") or target[0] == KAGENT:
                    reference(field, backend)
    if gateway:
        for listener_field, listener in items(get(root, "spec", "listeners"), "spec.listeners"):
            for field, ref in items(get(listener, "tls", "certificateRefs"), f"{listener_field}.tls.certificateRefs"):
                if reference_target(ref, "", "Secret") == ("", "Secret"):
                    reference(field, ref, "secret")

    if route or gateway:
        for field, node, wrong_shape in gateway_hostnames(root, kind):
            scalar = isinstance(node, Scalar)
            if not wrong_shape and scalar and not node.block and node.text == GATEWAY_DNS:
                continue
            value = node.text if scalar else ""
            # A rejected value may be a real hostname, so only a short preview is echoed.
            report("NAM-011", field, node.line, check_bundle.redact(value, terms) if value else "",
                   f"a declared gateway hostname is the literal {GATEWAY_DNS}")

    consumer = text_of(own_name)
    if PLACEHOLDER.fullmatch(consumer):
        consumer = ""
    backends = set()
    if route:
        for _, rule in items(get(root, "spec", "rules"), "spec.rules"):
            for _, backend in items(get(rule, "backendRefs"), "backendRefs"):
                backends.add(text_of(get(backend, "name")))
        backends.discard("")

    for field, node, roles in names.values():
        value = node.text

        def fail(rule_id, reason):
            report(rule_id, field, node.line, value, reason)

        if not syntax_ok(value):
            fail("NAM-001", SYNTAX_REASON)
            continue
        segments = value.split("-")
        if check_bundle.denylist_terms_in(value, terms):
            fail("NAM-002", "contains a denylist term")
        elif any(part in BANNED_SEGMENTS or VERSION_SEGMENT.fullmatch(part) for part in segments):
            fail("NAM-002", "has an environment, version or vague segment")
        if "agent" in roles and (len(segments) < 3 or segments[-1] != "agent"):
            fail("NAM-003", "an Agent name has the shape uk8s-{purpose}-agent")
        if "skill" in roles:
            if len(segments) < 2 or segments[-1] in ("agent", "mcp"):
                fail("NAM-004", "a skill name has the shape uk8s-{purpose}, not ending in agent or mcp")
            elif id(node) in repeated:
                fail("NAM-004", "the skill name appears more than once in this object")
        if "mcp" in roles and (len(segments) < 3 or segments[-1] != "mcp"):
            fail("NAM-005", "an MCP server name has the shape uk8s-{purpose}-mcp")
        if "namespace" in roles and (value == "default" or value.startswith("kube-")):
            fail("NAM-007", "the namespace is default or starts with kube-")
        if "secret" in roles and consumer and not (value.startswith(consumer + "-") and len(value) > len(consumer) + 1):
            fail("NAM-008", f'a secret name has the shape {{consumer}}-{{purpose}}; the consumer is '
                            f'"{safe_name(consumer, terms)}"')
        if "route" in roles:
            only = next(iter(backends)) if len(backends) == 1 else ""
            if len(segments) < 2 or segments[-1] != "route" or value == PREFIX + "route":
                fail("NAM-009", "a route name has the shape {backend}-route or {backend}-{purpose}-route")
            elif only and not PLACEHOLDER.fullmatch(only) and not value.startswith(only + "-"):
                fail("NAM-009", f'does not start with its only backend "{safe_name(only, terms)}" and a hyphen')
        if not has_prefix(value):
            fail("NAM-010", PREFIX_REASON)

    for tools in tool_lists:
        seen = set()
        for field, node in tools:
            value = text_of(node)
            if not value or PLACEHOLDER.fullmatch(value):
                continue
            if not TOOL_NAME.fullmatch(value):
                report("NAM-006", field, node.line, value, "a tool name is 1 to 128 of A-Z a-z 0-9 _ . -")
            elif value in seen:
                report("NAM-006", field, node.line, value, "the tool appears twice in one binding")
            seen.add(value)
    return findings


def check_skill(lines, path, directory, terms):
    """Findings for one GitOps SKILL.md: NAM-001 and NAM-010 on its directory and front-matter name."""
    names = [("directory", 1, directory)]
    parsed = check_bundle.front_matter(lines)
    if not isinstance(parsed, str):  # a missing front matter or name is left to the map check
        line, value = parsed[0].get("name", (1, ""))
        names.append(("name", line, value))
    findings = []
    for field, line, value in names:
        if not value:
            continue
        if not syntax_ok(value):
            rule_id, reason = "NAM-001", SYNTAX_REASON
        elif not has_prefix(value):
            rule_id, reason = "NAM-010", PREFIX_REASON
        else:
            continue
        findings.append(Finding(path, line, rule_id, "Skill", field, safe_name(value, terms), reason))
    return findings


def skill_directory(full):
    """The skill directory name when the path is a GitOps SKILL.md, else None."""
    found = GITOPS_SKILL.search(os.path.abspath(full).replace(os.sep, "/"))
    return found.group(1) if found else None


# -------------------------------------------------------------------------- files


def _raise(error):
    raise error


def yaml_files(path, skills=False):
    """Yield (full path, display path) for one PATH argument.

    A walked directory gives *.yaml and *.yml; only the naming check also asks for GitOps SKILL.md files,
    which are not YAML. A PATH that is a file is yielded whatever its name.
    """
    try:
        mode = os.stat(path).st_mode
        if stat.S_ISREG(mode):
            yield path, path
            return
        if not stat.S_ISDIR(mode):
            raise OSError("not a regular file")
        root = os.path.realpath(path)
        found = []
        for folder, dirs, names in os.walk(path, onerror=_raise):  # directory links are not followed
            dirs[:] = [name for name in dirs if name not in SKIP_DIRECTORIES]
            for name in names:
                full = os.path.join(folder, name)
                if not name.endswith((".yaml", ".yml")) and not (skills and skill_directory(full) is not None):
                    continue
                linked = os.path.islink(full)
                if linked and not (os.path.isfile(full) and check_bundle._inside(os.path.realpath(full), root)):
                    continue
                if not linked and not stat.S_ISREG(os.stat(full).st_mode):  # a stat error is unreadable
                    continue
                found.append((os.path.relpath(full, path).replace(os.sep, "/"), full))
    except (OSError, ValueError) as error:
        raise Unreadable(getattr(error, "filename", None) or path, error) from None
    for display, full in sorted(found):
        yield full, display


def check_paths(paths, denylist_terms):
    """Findings for the files and directories, sorted by path then line.

    Raises UnsupportedYaml or Unreadable at the first file that cannot be checked.
    """
    terms = list(denylist_terms or [])
    findings = []
    for path in paths:
        for full, display in yaml_files(os.fspath(path), skills=True):
            try:
                with open(full, "rb") as handle:
                    text = handle.read().decode("utf-8-sig")
            except (OSError, UnicodeError) as error:
                raise Unreadable(display, error) from None
            directory = skill_directory(full)
            if directory is not None:
                findings.extend(check_skill(check_bundle._to_lines(text), display, directory, terms))
                continue
            try:
                documents = naming_yaml.parse(text)
            except naming_yaml.YamlError as error:
                raise UnsupportedYaml(display, error.line, error.construct) from None
            for document in documents:
                if isinstance(document, Mapping):
                    findings.extend(check_document(document, display, terms))
    return sorted(findings, key=lambda finding: (finding.path, finding.line))


# ---------------------------------------------------------------------------- CLI

USAGE = "usage: check_naming.py [--denylist FILE] PATH..."


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse's text echoes raw arguments
        raise check_bundle.UsageError(f"bad arguments; {USAGE}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    terms = []
    try:
        parser = _Parser(prog="check_naming.py", usage=USAGE.removeprefix("usage: "), allow_abbrev=False,
                         description=__doc__.splitlines()[0])
        parser.add_argument("--denylist", metavar="FILE", help="local file of forbidden terms")
        parser.add_argument("paths", metavar="PATH", nargs="+", help="manifest file or directory")
        args = parser.parse_args(argv)
        terms = check_bundle.load_denylist(args.denylist) or []
        findings = check_paths(args.paths, terms)
        for finding in findings:
            print(f"naming: {safe(finding.path, terms, sys.maxsize)}:{finding.line}: {finding.message}")
        return 1 if findings else 0
    except check_bundle.UsageError as error:
        message = f"error: {error}"
    except UnsupportedYaml as error:
        message = f"{safe(error.path, terms, sys.maxsize)}:{error.line}: unsupported YAML: {error.construct}"
    except Unreadable as error:
        message = f"{safe(error.path, terms, sys.maxsize)}: unreadable file ({error.error_type})"
    except Exception as error:  # never echo content from an unexpected failure
        message = f"internal error: {type(error).__name__}"
    print(f"naming: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
