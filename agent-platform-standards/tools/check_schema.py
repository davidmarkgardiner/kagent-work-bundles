#!/usr/bin/env python3
"""Offline CRD schema check for kagent and Agent Substrate manifests: rule MAN-001.

Usage: check_schema.py PATH...
Validates documents in groups api.kagent.dev and ate.dev against the vendored v1.0.1 schemas in schemas/.
CEL (x-kubernetes-validations) rules are not evaluated.
Python 3.11 or later, standard library only. Only reads files; never uses git or the network.
Exit codes: 0 clean, 1 findings, 2 usage error, unreadable file or unsupported YAML.
See docs/FACTORY.md. The rule text lives in rules/manifests.md.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import sys
from datetime import datetime
from typing import NamedTuple

sys.dont_write_bytecode = True  # leave no tools/__pycache__ behind
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import check_bundle  # noqa: E402
import naming_yaml  # noqa: E402
from check_naming import (  # noqa: E402
    MAX_ECHO_FIELD, Unreadable, UnsupportedYaml, safe, safe_name, yaml_files,
)
from naming_yaml import Mapping, Scalar, Sequence  # noqa: E402

SCHEMA_DIR = os.path.join(os.path.dirname(HERE), "schemas")  # next to this script, never --root or the cwd
SCHEMA_FILES = ("kagent-v1.0.1.json", "substrate-v1.0.1.json")
GROUPS = ("api.kagent.dev", "ate.dev")
ROOT_NOT_VALIDATED = ("apiVersion", "kind", "metadata")

# What the validator does with each schema keyword. A test fails when a vendored schema uses another one.
CHECKED_KEYWORDS = frozenset((
    "type", "x-kubernetes-int-or-string", "required", "properties", "additionalProperties",
    "x-kubernetes-preserve-unknown-fields", "items", "minItems", "maxItems", "maxProperties", "x-kubernetes-list-type",
    "enum", "pattern", "minLength", "maxLength", "minimum", "maximum", "format", "anyOf",
))
IGNORED_KEYWORDS = frozenset((
    "default", "x-kubernetes-list-map-keys", "x-kubernetes-map-type", "x-kubernetes-validations",
))
TYPES = frozenset(("object", "array", "string", "boolean", "integer", "number"))
LIST_TYPES = frozenset(("set", "map", "atomic"))  # only "set" adds a check
INTEGER_BITS = {"int32": 32, "int64": 64}
FORMATS = frozenset((*INTEGER_BITS, "date-time"))

# YAML 1.2 core schema, lowercase spellings only.
INTEGER = re.compile(r"[-+]?[0-9]+")
NUMBER = re.compile(r"[-+]?([0-9]+\.[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?")
PLACEHOLDER = re.compile(r"<[A-Z][A-Z0-9_]*>")
MAX_DIGITS = 1000  # far above int64, and below the length at which int() raises


class Finding(NamedTuple):
    path: str  # not scrubbed, so a caller can relativize it; every printer scrubs it
    line: int
    api_version: str  # api_version, kind, name, field and reason are already safe to print
    kind: str
    name: str
    field: str
    reason: str

    @property
    def message(self):
        return f"MAN-001: {self.api_version} {self.kind} {self.name}: {self.field}: {self.reason}"


class SchemaUnavailable(Exception):
    """A vendored schema file is missing or cannot be loaded: an error, never a pass."""


@functools.lru_cache(maxsize=None)
def load_schemas():
    """(group, version, kind) -> openAPIV3Schema, from both vendored files."""
    index = {}
    for name in SCHEMA_FILES:
        try:
            with open(os.path.join(SCHEMA_DIR, name), "rb") as handle:
                crds = json.loads(handle.read().decode("utf-8"))["crds"]
            found = {(crd["group"], version["name"], crd["kind"]): version["openAPIV3Schema"]
                     for crd in crds for version in crd["versions"]}
            if not found or not all(isinstance(schema, dict) for schema in found.values()):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            raise SchemaUnavailable(name) from None
        index.update(found)
    return index


# ------------------------------------------------------------------------- values


@functools.lru_cache(maxsize=None)
def compile_pattern(pattern):
    """Compile a Kubernetes (RE2) pattern for re.search.

    "[:space:]" inside a bracket expression becomes "\\s" (ASCII, by re.ASCII), and "$" outside one becomes
    "\\Z", because Python's "$" also matches before a final newline. Another POSIX class raises ValueError.
    """
    out, position, in_class = [], 0, False
    while position < len(pattern):
        char = pattern[position]
        if char == "\\":
            out.append(pattern[position:position + 2])
            position += 2
            continue
        if in_class:
            if pattern.startswith("[:space:]", position):
                out.append(r"\s")
                position += len("[:space:]")
                continue
            if pattern.startswith("[:", position):
                raise ValueError("unsupported POSIX class")
            in_class = char != "]"
            out.append("\\[" if char == "[" else char)
        elif char == "[":
            in_class = True
            # A "^" and then a "]" right after the opening bracket belong to the class.
            opening = re.compile(r"\[\^?\]?").match(pattern, position).group(0)
            out.append(opening)
            position += len(opening)
            continue
        else:
            out.append(r"\Z" if char == "$" else char)
        position += 1
    return re.compile("".join(out), re.ASCII)


def kind_of(scalar):
    """The YAML type of a scalar: boolean, integer, number, null or string."""
    if scalar.quoted or scalar.block:
        return "string"
    text = scalar.text
    if text in ("true", "false"):
        return "boolean"
    if INTEGER.fullmatch(text):
        return "integer"
    if NUMBER.fullmatch(text):
        return "number"
    if text in ("", "null", "~"):
        return "null"
    return "string"


def is_date_time(text):
    try:
        datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------- validation
# report(path, line, reason): path is a tuple of mapping keys (str) and indexes (int).


def expected_type(node, schema):
    """The type the node should have had, or None when it matches."""
    kind = kind_of(node) if isinstance(node, Scalar) else None
    if schema.get("x-kubernetes-int-or-string"):
        return None if kind in ("integer", "string") else "integer or string"
    wanted = schema.get("type")
    if wanted is None:
        return None
    if wanted == "object":
        matches = isinstance(node, Mapping)
    elif wanted == "array":
        matches = isinstance(node, Sequence)
    elif wanted == "number":
        matches = kind in ("integer", "number")
    elif wanted in TYPES:
        matches = kind == wanted
    else:
        raise ValueError("unsupported schema type")  # fail closed on a new pin
    return None if matches else wanted


def validate(node, schema, path, report):
    wanted = expected_type(node, schema)
    if wanted:
        report(path, node.line, f"expected {wanted}")
        return
    if isinstance(node, Mapping):
        validate_mapping(node, schema, path, report)
    elif isinstance(node, Sequence):
        validate_sequence(node, schema, path, report)
    else:
        validate_scalar(node, schema, path, report)
    if "anyOf" in schema:
        first = None
        for branch in schema["anyOf"]:
            found = []
            validate(node, branch, path, lambda *finding: found.append(finding))
            if not found:
                return
            first = first or found
        for finding in first or []:
            report(*finding)


def validate_mapping(node, schema, path, report):
    properties, extra = schema.get("properties", {}), schema.get("additionalProperties")
    if "maxProperties" in schema and len(node.entries) > schema["maxProperties"]:
        report(path, node.line, f"more than {schema['maxProperties']} properties")
    for key in schema.get("required", ()):
        if key not in node.entries:
            report(path + (key,), node.line, "required")
    for key, (line, child) in node.entries.items():
        if key in properties:
            validate(child, properties[key], path + (key,), report)
        elif isinstance(extra, dict):
            validate(child, extra, path + (key,), report)
        elif not schema.get("x-kubernetes-preserve-unknown-fields"):
            report(path + (key,), line, "unknown field")


def _count(number):
    return f"{number} item" if number == 1 else f"{number} items"


def validate_sequence(node, schema, path, report):
    if "minItems" in schema and len(node.items) < schema["minItems"]:
        report(path, node.line, f"fewer than {_count(schema['minItems'])}")
    if "maxItems" in schema and len(node.items) > schema["maxItems"]:
        report(path, node.line, f"more than {_count(schema['maxItems'])}")
    unique, seen = schema.get("x-kubernetes-list-type") == "set", set()
    for number, item in enumerate(node.items):
        if "items" in schema:
            validate(item, schema["items"], path + (number,), report)
        if unique and isinstance(item, Scalar):
            if item.text in seen:
                report(path + (number,), item.line, "duplicate item")
            seen.add(item.text)


def validate_scalar(node, schema, path, report):
    kind, text, form = kind_of(node), node.text, schema.get("format")

    def fail(reason):
        report(path, node.line, reason)

    if kind == "integer" and len(text) > MAX_DIGITS:
        fail("integer too large")
        return
    if "enum" in schema and text not in [str(entry) for entry in schema["enum"]]:
        fail("not one of " + ", ".join(str(entry) for entry in schema["enum"]))
    if kind == "string" and not PLACEHOLDER.fullmatch(text):
        if "minLength" in schema and len(text) < schema["minLength"]:
            fail(f"shorter than {schema['minLength']} characters")
        if "maxLength" in schema and len(text) > schema["maxLength"]:
            fail(f"longer than {schema['maxLength']} characters")
        elif "pattern" in schema and not compile_pattern(schema["pattern"]).search(text):
            fail("does not match pattern")
        if form == "date-time" and not is_date_time(text):
            fail("not a date-time")
    if kind in ("integer", "number"):
        value = int(text) if kind == "integer" else float(text)
        if "minimum" in schema and value < schema["minimum"]:
            fail(f"below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            fail(f"above maximum {schema['maximum']}")
        if kind == "integer" and form in INTEGER_BITS:
            limit = 2 ** (INTEGER_BITS[form] - 1)
            if not -limit <= value < limit:
                fail(f"outside the {form} range")


# ---------------------------------------------------------------------- documents


def string_of(node):
    """The value of a scalar that YAML reads as a string, block scalars included; "" for anything else."""
    return node.text if isinstance(node, Scalar) and kind_of(node) == "string" else ""


def field_path(path, terms):
    text = ""
    for part in path:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += ("." if text else "") + safe_name(part, terms)
    if len(text) > MAX_ECHO_FIELD:
        return safe(text, terms, MAX_ECHO_FIELD)
    return text or "-"


def check_document(root, path, terms):
    """Findings for one parsed document; [] for a document outside the two groups."""
    if not isinstance(root, Mapping) or "apiVersion" not in root.entries:
        return []
    version_line, version_node = root.entries["apiVersion"]
    if not isinstance(version_node, Scalar):
        return []
    api_version = version_node.text
    group, _, version = api_version.partition("/")
    if group not in GROUPS:
        return []

    kind_node = root.entries["kind"][1] if "kind" in root.entries else None
    kind = string_of(kind_node)
    metadata = root.entries["metadata"][1] if "metadata" in root.entries else None
    name = ""
    if isinstance(metadata, Mapping) and "name" in metadata.entries:
        name = string_of(metadata.entries["name"][1])
    shown = [safe_name(value, terms) if value else "-" for value in (api_version, kind, name)]
    findings = []

    def report(field, line, reason):
        findings.append(Finding(path, line, *shown, field_path(field, terms), reason))

    if kind_node is None:
        report(("kind",), root.line, "required")
        return findings
    if not kind:
        report(("kind",), root.entries["kind"][0], "expected string")
        return findings
    schema = load_schemas().get((group, version, kind))
    if schema is None:
        report(("apiVersion",), version_line,
               f"no schema for {shown[0]} {shown[1]} in kagent v1.0.1 or Substrate v1.0.1")
        return findings

    if metadata is None:
        report(("metadata",), root.line, "required")
    elif not isinstance(metadata, Mapping):
        report(("metadata",), root.entries["metadata"][0], "expected object")
    # apiVersion and kind were checked by the lookup; metadata is Kubernetes ObjectMeta.
    rest = Mapping({key: value for key, value in root.entries.items() if key not in ROOT_NOT_VALIDATED}, root.line)
    required = [key for key in schema.get("required", ()) if key not in ROOT_NOT_VALIDATED]
    validate(rest, {**schema, "required": required}, (), report)
    return findings


# -------------------------------------------------------------------------- files


def check_file(full, display, terms):
    """Findings for one file. Raises UnsupportedYaml or Unreadable."""
    try:
        with open(full, "rb") as handle:
            text = handle.read().decode("utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise Unreadable(display, error) from None
    try:
        documents = naming_yaml.parse(text)
    except naming_yaml.YamlError as error:
        raise UnsupportedYaml(display, error.line, error.construct) from None
    findings = []
    for document in documents:
        findings.extend(check_document(document, display, terms))
    return findings


def check_paths(paths, denylist_terms):
    """Findings for the files and directories, sorted by path then line.

    Raises SchemaUnavailable, or UnsupportedYaml or Unreadable at the first file that cannot be checked.
    """
    load_schemas()
    terms = list(denylist_terms or [])
    findings = []
    for path in paths:
        for full, display in yaml_files(os.fspath(path)):
            findings.extend(check_file(full, display, terms))
    return sorted(findings, key=lambda finding: (finding.path, finding.line))


# ---------------------------------------------------------------------------- CLI

USAGE = "usage: check_schema.py PATH..."


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse's text echoes raw arguments
        raise check_bundle.UsageError(f"bad arguments; {USAGE}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    terms = []
    try:
        parser = _Parser(prog="check_schema.py", usage=USAGE.removeprefix("usage: "), allow_abbrev=False,
                         description=__doc__.splitlines()[0],
                         epilog="CEL (x-kubernetes-validations) rules are not evaluated. "
                                "Exit codes: 0 clean, 1 findings, 2 error.")
        parser.add_argument("paths", metavar="PATH", nargs="+", help="manifest file or directory")
        args = parser.parse_args(argv)
        terms = check_bundle.load_denylist(None) or []
        findings = check_paths(args.paths, terms)
        for finding in findings:
            print(f"schema: {safe(finding.path, terms, sys.maxsize)}:{finding.line}: {finding.message}")
        return 1 if findings else 0
    except check_bundle.UsageError as error:
        message = f"error: {error}"
    except SchemaUnavailable as error:
        message = f"error: cannot load the vendored schema {error}"
    except UnsupportedYaml as error:
        message = f"{safe(error.path, terms, sys.maxsize)}:{error.line}: unsupported YAML: {error.construct}"
    except Unreadable as error:
        message = f"{safe(error.path, terms, sys.maxsize)}: unreadable file ({error.error_type})"
    except Exception as error:  # never echo content from an unexpected failure
        message = f"internal error: {type(error).__name__}"
    print(f"schema: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
