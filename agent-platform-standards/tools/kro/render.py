#!/usr/bin/env python3
"""Offline renderer for the bundle's KRO ResourceGraphDefinitions: validate an owner instance, expand it.

Usage: render.py RGD INSTANCE [--out DIR]
Prints the rendered resources as YAML documents (or writes DIR/<instance>.yaml), exit 0; a rejected owner
request prints one "rejected: <path>: <reason>" line per problem on stderr, exit 1; usage, unreadable file or
unsupported YAML or CEL, exit 2. Python 3.11 or later, standard library only; never uses the network or a cluster.

It reimplements, for the subset the bundle uses, what kro v0.10.0 does with an RGD (sources in README.md here):
SimpleSchema becomes the instance's OpenAPI schema, which the API server enforces with strict field validation
before kro sees the instance; resources are then expanded in order, with "${...}" CEL expressions, string
templating, includeWhen and forEach. Status, readyWhen and the live cluster are never evaluated, only parsed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
for path in (HERE, TOOLS):
    if path not in sys.path:
        sys.path.insert(0, path)

import cel  # noqa: E402
import naming_yaml  # noqa: E402
from naming_yaml import Mapping, Sequence  # noqa: E402

PLAIN_INT = re.compile(r"-?(0|[1-9][0-9]*)")
SAFE_PLAIN = re.compile(r"[A-Za-z0-9<_/][A-Za-z0-9<>_./@=+-]*")
RESERVED = {"true", "false", "null", "yes", "no", "on", "off", "~", "y", "n"}
SCALARS = {"string": str, "boolean": bool, "integer": int}
GROUP = "kro.run"
MARKER = re.compile(r"([A-Za-z]+)=")
LOWER_CAMEL = re.compile(r"[a-z][a-zA-Z0-9]*")
UPPER_CAMEL = re.compile(r"[A-Z][a-zA-Z0-9]*")
# kro v0.10.0 pkg/graph/validation.go: CEL reserved symbols and kro keywords, never a resource id or iterator.
RESERVED_IDS = frozenset("""
    true false null in as break const continue else for function if import let loop package namespace return var void
    while apiVersion context dependency dependencies each externalRef externalReference externalRefs
    externalReferences graph graphengine instance item items kind kro metadata object resource
    resourcegraphdefinition resourceGraphDefinition resources root runtime schema self serviceAccountName spec
    status this variables vars version
""".split())


class Rejected(Exception):
    """The owner request breaks the generated schema; .problems lists each one."""

    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


class RenderError(Exception):
    """The RGD itself uses something outside the supported subset."""


# --------------------------------------------------------------------------- YAML


def plain(node):
    """A naming_yaml node as plain Python values, with YAML 1.2 core scalar typing for unquoted values."""
    if isinstance(node, Mapping):
        return {key: plain(value) for key, (_, value) in node.entries.items()}
    if isinstance(node, Sequence):
        return [plain(item) for item in node.items]
    if node.quoted or node.block:
        return node.text
    text = node.text
    if text in ("", "~", "null"):
        return None
    if text in ("true", "false"):
        return text == "true"
    if PLAIN_INT.fullmatch(text):
        return int(text)
    return text


def load_documents(path):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return [plain(root) for root in naming_yaml.parse(text)]


def scalar_text(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if SAFE_PLAIN.fullmatch(value) and value.lower() not in RESERVED and not PLAIN_INT.fullmatch(value):
        return value
    return json.dumps(value, ensure_ascii=False)


def _inline(item):
    return "{}" if item == {} else "[]" if item == [] else scalar_text(item)


def dump(value, indent=0):
    """Block-style YAML lines that tools/naming_yaml.py reads back to the same values."""
    pad = " " * indent
    lines = []
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{pad}{scalar_text(key)}:")
                lines.extend(dump(item, indent + (2 if isinstance(item, dict) else 0)))
            else:
                lines.append(f"{pad}{scalar_text(key)}: {_inline(item)}")
    else:
        for item in value:
            if isinstance(item, (dict, list)) and item:
                inner = dump(item, indent + 2)
                lines.append(f"{pad}- {inner[0].lstrip()}")
                lines.extend(inner[1:])
            else:
                lines.append(f"{pad}- {_inline(item)}")
    return lines


def dump_documents(docs):
    return "".join("---\n" + "\n".join(dump(doc)) + "\n" for doc in docs)


# ------------------------------------------------------------------- SimpleSchema


def _balanced(text, index):
    depth, quote = 0, False
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == '"':
                quote = False
        elif char == '"':
            quote = True
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise RenderError("unbalanced SimpleSchema marker value")


def parse_markers(text):
    """key=value markers: a value is a double-quoted JSON string, a balanced [..] or {..}, or a bare word."""
    markers, index = [], 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        match = MARKER.match(text, index)
        if not match:
            raise RenderError("bad SimpleSchema marker")
        key, index = match.group(1), match.end()
        if index < len(text) and text[index] == '"':
            value, index = json.JSONDecoder().raw_decode(text, index)
        elif index < len(text) and text[index] in "[{":
            end = _balanced(text, index)
            value, index = text[index:end], end
        else:
            start = index
            while index < len(text) and not text[index].isspace():
                index += 1
            value = text[start:index]
        markers.append((key, value))
    return markers


class Field:
    """One SimpleSchema field: a type expression with its markers, or a nested structure."""

    KNOWN = {"required", "default", "description", "enum", "immutable", "pattern", "minLength", "maxLength",
             "minItems", "maxItems", "listType", "listMapKey", "minimum", "maximum"}

    def __init__(self, spec, types):
        self.types, self.markers, self.map_keys = types, {}, []
        if isinstance(spec, dict):
            self.type, self.object = "object", {key: Field(value, types) for key, value in spec.items()}
            return
        if not isinstance(spec, str):
            raise RenderError("a SimpleSchema field must be a string or a mapping")
        type_text, _, marker_text = spec.partition("|")
        self.type, self.object = type_text.strip(), None
        for key, value in parse_markers(marker_text):
            if key not in self.KNOWN:
                raise RenderError(f"unsupported SimpleSchema marker {key}")
            if key == "listMapKey":
                self.map_keys.append(value)
            else:
                self.markers[key] = value

    def required(self):
        return self.markers.get("required") == "true"

    def default(self):
        raw = self.markers["default"]
        return raw if self.type == "string" else json.loads(raw)

    def resolve(self, type_text):
        if type_text.startswith("[]"):
            return "list", type_text[2:]
        if type_text.startswith("map[string]"):
            return "map", type_text[len("map[string]"):]
        if type_text in SCALARS:
            return "scalar", type_text
        if type_text in self.types:
            return "custom", self.types[type_text]
        raise RenderError(f"unknown SimpleSchema type {type_text!r}")

    def check(self, value, path, problems):
        """The value with defaults applied inside it; each problem is one line."""
        if self.object is not None:
            return check_object(self.object, value, path, problems)
        return self.check_type(self.type, value, path, problems, self.markers, self.map_keys)

    def check_type(self, type_text, value, path, problems, markers, map_keys):
        kind, detail = self.resolve(type_text)
        if kind == "custom":
            out = detail.check(value, path, problems)
        elif kind == "list":
            if not isinstance(value, list):
                problems.append(f"{path}: must be a list")
                return value
            out = [self.check_type(detail, item, f"{path}[{index}]", problems, {}, [])
                   for index, item in enumerate(value)]
            if markers.get("listType") == "set" and len({json.dumps(i, sort_keys=True) for i in out}) != len(out):
                problems.append(f"{path}: Duplicate value")
            if markers.get("listType") == "map":
                seen = set()
                for index, item in enumerate(out):
                    key = tuple(json.dumps(item.get(k) if isinstance(item, dict) else None) for k in map_keys)
                    if key in seen:
                        problems.append(f"{path}[{index}]: Duplicate value: {', '.join(map_keys)}")
                    seen.add(key)
        elif kind == "map":
            if not isinstance(value, dict):
                problems.append(f"{path}: must be a map")
                return value
            out = {k: self.check_type(detail, v, f"{path}.{k}", problems, {}, []) for k, v in value.items()}
        else:
            expected = SCALARS[detail]
            if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
                problems.append(f"{path}: must be of type {detail}")
                return value
            out = value
        limits(out, path, problems, markers)
        return out


def limits(value, path, problems, markers):
    if "enum" in markers and value not in [item.strip() for item in markers["enum"].split(",")]:
        problems.append(f"{path}: Unsupported value: {json.dumps(value)}")
    if isinstance(value, str):
        if "pattern" in markers and not re.search(markers["pattern"], value):
            problems.append(f"{path}: should match {json.dumps(markers['pattern'])}")
        if "minLength" in markers and len(value) < int(markers["minLength"]):
            problems.append(f"{path}: should be at least {markers['minLength']} chars long")
        if "maxLength" in markers and len(value) > int(markers["maxLength"]):
            problems.append(f"{path}: may not be more than {markers['maxLength']} characters")
    if isinstance(value, int) and not isinstance(value, bool):
        if "minimum" in markers and value < int(markers["minimum"]):
            problems.append(f"{path}: should be greater than or equal to {markers['minimum']}")
        if "maximum" in markers and value > int(markers["maximum"]):
            problems.append(f"{path}: should be less than or equal to {markers['maximum']}")
    if isinstance(value, list):
        if "minItems" in markers and len(value) < int(markers["minItems"]):
            problems.append(f"{path}: should have at least {markers['minItems']} items")
        if "maxItems" in markers and len(value) > int(markers["maxItems"]):
            problems.append(f"{path}: must have at most {markers['maxItems']} items")


def check_object(fields, value, path, problems):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        problems.append(f"{path}: must be an object")
        return value
    out = {}
    for key in value:
        if key not in fields:
            problems.append(f'{path}: unknown field "{key}"')
    for key, field in fields.items():
        if key in value:
            out[key] = field.check(value[key], f"{path}.{key}", problems)
        elif "default" in field.markers:
            out[key] = field.check(field.default(), f"{path}.{key}", problems)
        elif field.required():
            problems.append(f"{path}.{key}: Required value")
    return out


def compile_schema(schema):
    """(spec fields, instance-name Field or None) from spec.schema."""
    types = {}
    for name, spec in (schema.get("types") or {}).items():
        types[name] = Field(spec, types)
    fields = {key: Field(value, types) for key, value in (schema.get("spec") or {}).items()}
    name_rule = ((schema.get("metadata") or {}).get("validation") or {}).get("name")
    return fields, Field("string | " + name_rule, types) if name_rule else None


def validate(rgd, instance):
    """The instance spec with defaults applied, or Rejected."""
    schema = rgd["spec"]["schema"]
    fields, name_rule = compile_schema(schema)
    api_version = f"{schema.get('group', GROUP)}/{schema['apiVersion']}"
    problems = []
    if instance.get("apiVersion") != api_version:
        problems.append(f"apiVersion: must be {api_version}")
    if instance.get("kind") != schema["kind"]:
        problems.append(f"kind: must be {schema['kind']}")
    metadata = instance.get("metadata") or {}
    name = metadata.get("name")
    if not isinstance(name, str) or not name:
        problems.append("metadata.name: Required value")
    elif name_rule is not None:
        name_rule.check(name, "metadata.name", problems)
    if schema.get("scope") == "Cluster" and "namespace" in metadata:
        problems.append("metadata.namespace: must be absent on a cluster-scoped instance")
    for key in instance:
        if key not in ("apiVersion", "kind", "metadata", "spec"):
            problems.append(f'unknown field "{key}"')
    spec = check_object(fields, instance.get("spec"), "spec", problems)
    if problems:
        raise Rejected(problems)
    return spec


# --------------------------------------------------------------------- expansion


def segments(text):
    """[(is_expression, text)] for a string holding ${...} expressions; quotes and braces are respected."""
    out, index, start = [], 0, 0
    while True:
        begin = text.find("${", index)
        if begin < 0:
            break
        depth, position, quote = 1, begin + 2, None
        while position < len(text) and depth:
            char = text[position]
            if quote:
                if char == "\\":
                    position += 1
                elif char == quote:
                    quote = None
            elif char in "\"'":
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            position += 1
        if depth:
            raise RenderError("unterminated ${ expression")
        if begin > start:
            out.append((False, text[start:begin]))
        out.append((True, text[begin + 2:position - 1]))
        index = start = position
    if start < len(text):
        out.append((False, text[start:]))
    return out


def expressions(value):
    """Every expression in a template value, in document order."""
    if isinstance(value, dict):
        for key, item in value.items():
            if "${" in str(key):
                raise RenderError("expressions in mapping keys are not supported")
            yield from expressions(item)
    elif isinstance(value, list):
        for item in value:
            yield from expressions(item)
    elif isinstance(value, str):
        for is_expression, text in segments(value):
            if is_expression:
                yield text


def substitute(value, env):
    """kro's rules: a whole-value expression keeps its type; several in one string must all be strings."""
    if isinstance(value, dict):
        return {key: substitute(item, env) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, env) for item in value]
    if not isinstance(value, str) or "${" not in value:
        return value
    parts = segments(value)
    if len(parts) == 1 and parts[0][0]:
        return cel.evaluate(cel.parse(parts[0][1]), env)
    out = []
    for is_expression, text in parts:
        if not is_expression:
            out.append(text)
            continue
        result = cel.evaluate(cel.parse(text), env)
        if not isinstance(result, str):
            raise cel.CelError("string templating needs string expressions")
        out.append(result)
    return "".join(out)


def condition(text, env, what):
    parts = segments(text) if isinstance(text, str) else []
    if len(parts) != 1 or not parts[0][0]:
        raise RenderError(f"{what} must be one expression")
    result = cel.evaluate(cel.parse(parts[0][1]), env)
    if not isinstance(result, bool):
        raise RenderError(f"{what} is not a bool")
    return result


def check_graph(rgd):
    """Parse every expression and enforce the ordering and reference rules this renderer relies on."""
    resources = rgd["spec"]["resources"]
    ids = [resource["id"] for resource in resources]
    if len(set(ids)) != len(ids):
        raise RenderError("duplicate resource id")
    if not UPPER_CAMEL.fullmatch(rgd["spec"]["schema"]["kind"]):
        raise RenderError("the kind must be UpperCamelCase")
    names = ids + [next(iter(item)) for resource in resources for item in resource.get("forEach", [])]
    for name in names:
        if not LOWER_CAMEL.fullmatch(name) or name in RESERVED_IDS:
            raise RenderError(f"{name!r} is not a valid kro resource id or iterator name")
    seen = set()
    for resource in resources:
        loops = [next(iter(item)) for item in resource.get("forEach", [])]
        allowed = {"schema", "json"} | seen | set(loops)
        sources = list(expressions(resource["template"]))
        sources += [text for item in resource.get("forEach", []) for text in expressions(list(item.values()))]
        sources += list(expressions(resource.get("includeWhen", [])))
        for text in sources:
            unknown = cel.identifiers(cel.parse(text)) - allowed
            if unknown:
                raise RenderError(f"{resource['id']}: reference to {sorted(unknown)} before it is defined")
        for text in expressions(resource.get("readyWhen", [])):
            if cel.identifiers(cel.parse(text)) - ({"each"} if "forEach" in resource else {resource["id"]}):
                raise RenderError(f"{resource['id']}: readyWhen may only read the resource itself")
        seen.add(resource["id"])
    for text in expressions(rgd["spec"]["schema"].get("status") or {}):
        if cel.identifiers(cel.parse(text)) - set(ids) - {"schema"}:
            raise RenderError("status reads an unknown resource")


IDENTITY_KINDS = ("SecureAgent", "ClassicSecureAgent")


def identity(rgd, instance, spec):
    """KRO-003, the offline twin of policies/kro/uk8s-secure-agent-identity.yaml: the name is uk8s-<team>-<purpose>, so
    the derived audience api://<name>-agent is unique, and a supplied spec.audience may only repeat that value."""
    if rgd["spec"]["schema"].get("kind") not in IDENTITY_KINDS:
        return
    name, problems = instance["metadata"]["name"], []
    if name != f"uk8s-{spec.get('team')}-{spec.get('purpose')}":
        problems.append("uk8s-secure-agent-identity: metadata.name must be uk8s-<team>-<purpose>, so the derived route "
                        "audience api://uk8s-<team>-<purpose>-agent is unique (KRO-003)")
    if "audience" in spec and spec["audience"] != f"api://{name}-agent":
        problems.append("uk8s-secure-agent-identity: spec.audience is derived (api://<metadata.name>-agent) and may not "
                        "be set to anything else (KRO-003)")
    if problems:
        raise Rejected(problems)


def render(rgd, instance):
    """The resources one instance expands to, in RGD order; raises Rejected for a bad owner request."""
    check_graph(rgd)
    spec = validate(rgd, instance)
    identity(rgd, instance, spec)
    env = {"schema": {"apiVersion": instance["apiVersion"], "kind": instance["kind"],
                      "metadata": {"name": instance["metadata"]["name"]}, "spec": spec}}
    rendered = []
    for resource in rgd["spec"]["resources"]:
        if not all(condition(text, env, "includeWhen") for text in resource.get("includeWhen", [])):
            continue
        combos = [{}]
        for item in resource.get("forEach", []):
            (var, source), = item.items()
            values = substitute(source, env)
            if not isinstance(values, list):
                raise RenderError(f"{resource['id']}: forEach must evaluate to a list")
            combos = [{**combo, var: value} for combo in combos for value in values]
        outputs = [substitute(resource["template"], {**env, **combo}) for combo in combos]
        env[resource["id"]] = outputs if "forEach" in resource else outputs[0]
        rendered.extend(outputs)
    return rendered


def rgd_for(rgds, instance):
    """The RGD whose generated API the instance names, else None."""
    for rgd in rgds:
        schema = rgd["spec"]["schema"]
        api_version = f"{schema.get('group', GROUP)}/{schema['apiVersion']}"
        if instance.get("kind") == schema["kind"] and instance.get("apiVersion") == api_version:
            return rgd
    return None


ERRORS = (OSError, ValueError, naming_yaml.YamlError, RenderError, cel.CelError, KeyError, TypeError)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="render.py", description="Render a SecureAgent owner instance offline.")
    parser.add_argument("rgd")
    parser.add_argument("instance")
    parser.add_argument("--out", metavar="DIR")
    args = parser.parse_args(argv)
    try:
        rgd, = load_documents(args.rgd)
        instance, = load_documents(args.instance)
        docs = render(rgd, instance)
    except Rejected as error:
        for problem in error.problems:
            print(f"rejected: {problem}", file=sys.stderr)
        return 1
    except ERRORS as error:
        print(f"render: error: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    text = dump_documents(docs)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, instance["metadata"]["name"] + ".yaml"), "w", encoding="utf-8") as out:
            out.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
