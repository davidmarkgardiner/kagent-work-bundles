#!/usr/bin/env python3
"""Offline checks for the standards bundle: links, rules, skills, public safety, layout, versions, naming, schema, manifests, agent-map.

Python 3.11 or later, standard library only. Never uses git or the network.
Exit codes: 0 clean, 1 findings, 2 usage or internal error.
See docs/FACTORY.md for what each check does.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import html
import ipaddress
import json
import os
import re
import stat
import sys
import tempfile
from collections import namedtuple
from pathlib import Path
from urllib.parse import unquote

# --------------------------------------------------------------------------- data

# detail is the only part of a finding that echoes file content; it is scrubbed.
Finding = namedtuple("Finding", "check path line message detail", defaults=("",))
Record = namedtuple("Record", "path lines")  # path: root-relative, "/" separated
Fence = namedtuple("Fence", "info body")  # body: [(line number, text)]
Heading = namedtuple("Heading", "line text")
Rule = namedtuple("Rule", "id path line fields")  # fields: name -> (line, value)
Hit = namedtuple("Hit", "category name start end")

# --------------------------------------------------------------------------- walk

SKIP_ANYWHERE = {".git", "__pycache__", ".venv", "venv", "node_modules", "site"}
SKIP_AT_ROOT = {"factory", ".agents", ".claude", ".worktrees", "tests/fixtures", "build"}


def _raise(error):
    raise error


def _inside(path, root):
    return path == root or path.startswith(os.path.join(root, ""))


def _to_lines(text):
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def walk(root):
    """Return (number of files walked, records of the text files).

    A symbolic link is followed only when it is a file inside the root. For any
    other link the stored target string is what gets scanned.
    """
    root = os.path.realpath(root)
    count, records = 0, []
    for folder, dirs, names in os.walk(root, onerror=_raise):
        rel_folder = os.path.relpath(folder, root).replace(os.sep, "/")
        prefix = "" if rel_folder == "." else rel_folder + "/"
        kept, linked_dirs = [], []
        for name in sorted(dirs):
            if name in SKIP_ANYWHERE or prefix + name in SKIP_AT_ROOT:
                continue
            (linked_dirs if os.path.islink(os.path.join(folder, name)) else kept).append(name)
        dirs[:] = kept
        for name in sorted(names + linked_dirs):
            if name == ".git":  # a git worktree keeps its metadata pointer in a file
                continue
            full = os.path.join(folder, name)
            if os.path.islink(full) and not (os.path.isfile(full) and _inside(os.path.realpath(full), root)):
                count += 1
                records.append(Record(prefix + name, _to_lines(os.readlink(full))))
                continue
            if not os.path.isfile(full):  # sockets, pipes and devices
                continue
            count += 1
            with open(full, "rb") as handle:
                data = handle.read()
            if b"\0" in data[:8192]:
                continue
            records.append(Record(prefix + name, _to_lines(data.decode("utf-8", errors="replace"))))
    records.sort(key=lambda record: record.path)
    return count, records


# ----------------------------------------------------------------------- Markdown

QUOTE_PREFIX = re.compile(r"^(?:[ \t]{0,3}>[ \t]?)*")
FENCE_OPEN = re.compile(r"^([ \t]*)(`{3,}(?=[^`]*$)|~{3,})[ \t]*(.*)$")


def split_fences(lines):
    """Return (lines with fenced blocks blanked, list of Fence)."""
    visible, fences = [], []
    opened = None  # (marker, indent, quote depth, Fence)
    for number, raw in enumerate(lines, 1):
        prefix = QUOTE_PREFIX.match(raw).group(0)
        depth, rest = prefix.count(">"), raw[len(prefix):]
        if opened and depth < opened[2]:
            opened = None  # the enclosing block quote ended
        if opened:
            marker, indent, open_depth, fence = opened
            if depth > open_depth:  # ">" is content inside this block
                rest = re.sub(r"^(?:[ \t]{0,3}>[ \t]?){%d}" % open_depth, "", raw)
            closing = rest.strip()
            if closing.startswith(marker) and not closing.strip(marker[0]):
                opened = None
            else:
                strip = min(indent, len(rest) - len(rest.lstrip(" ")))
                fence.body.append((number, rest[strip:]))
            visible.append("")
            continue
        match = FENCE_OPEN.match(re.sub(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?=```|~~~)", "", rest))
        if match:
            info = match.group(3).split()
            fence = Fence(info[0].lower() if info else "", [])
            fences.append(fence)
            indent = len(rest) - len(rest.lstrip(" "))
            opened = (match.group(2), indent, depth, fence)
            visible.append("")
            continue
        visible.append(raw)
    return visible, fences


BLOCK_START = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:#{1,6}(?:[ \t]|$)|[-*+][ \t]|\d+[.)][ \t]|\|)")
ATX = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(.*?))?[ \t]*$")


def blocks(visible):
    """Group lines into paragraph-like blocks: [(first line number, text)]."""
    result, current, start = [], [], 0
    for number, line in enumerate(visible, 1):
        if current and (not line.strip() or BLOCK_START.match(line) or ATX.match(current[-1])):
            result.append((start, "\n".join(current)))
            current = []
        if line.strip():
            if not current:
                start = number
            current.append(line)
    if current:
        result.append((start, "\n".join(current)))
    return result


def mask_code_spans(text):
    """Blank inline code spans (delimiters included), keeping offsets and newlines."""
    runs = [(m.start(), m.end()) for m in re.finditer(r"`+", text)]
    out, index = list(text), 0
    while index < len(runs):
        start, end = runs[index]
        before = text[:start]
        if (len(before) - len(before.rstrip("\\"))) % 2:  # escaped backtick
            start += 1
        size = end - start
        close = next((j for j in range(index + 1, len(runs)) if runs[j][1] - runs[j][0] == size), None) if size else None
        if close is None:
            index += 1
            continue
        for position in range(start, runs[close][1]):
            if out[position] != "\n":
                out[position] = " "
        index = close + 1
    return "".join(out)


def headings(lines):
    """ATX and setext headings outside code fences."""
    visible, _ = split_fences(lines)
    if visible and visible[0].rstrip() == "---":  # front matter is not content
        end = next((i for i in range(1, len(visible)) if visible[i].rstrip() == "---"), None)
        if end is not None:
            visible = [""] * (end + 1) + visible[end + 1:]
    found, paragraph = [], []
    for number, line in enumerate(visible, 1):
        atx = ATX.match(line)
        if atx:
            text = re.sub(r"(?:^|[ \t]+)#+$", "", atx.group(1) or "")
            found.append(Heading(number, text))
            paragraph = []
        elif paragraph and re.match(r"^ {0,3}(?:=+|-+)[ \t]*$", line):
            found.append(Heading(number - len(paragraph), " ".join(paragraph)))
            paragraph = []
        elif not line.strip() or BLOCK_START.match(line) or line.lstrip().startswith(">"):
            paragraph = []
        else:
            paragraph.append(line.strip())
    return found


def visible_text(markdown):
    """The text a reader sees in a heading."""
    spans = []

    def keep(match):
        spans.append(match.group(2).strip())
        return "\0%d\0" % (len(spans) - 1)

    text = re.sub(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", keep, markdown)
    text = re.sub(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])", "", text)
    text = re.sub(r"\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", text)
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    text = re.sub(r"(?<!\w)(_{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    text = html.unescape(text)
    return re.sub("\0(\\d+)\0", lambda m: spans[int(m.group(1))], text).strip()


def slugs(lines):
    seen, result = {}, set()
    for heading in headings(lines):
        text = visible_text(heading.text).lower()
        base = "".join(c for c in text if c.isalnum() or c in " -_").replace(" ", "-")
        slug = base
        while slug in result:
            seen[base] = seen.get(base, 0) + 1
            slug = f"{base}-{seen[base]}"
        result.add(slug)
    return result


TITLE = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\))"""
REFERENCE = re.compile(
    r"^[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d+[.)])[ \t]+)?\[(?!\^)(?:\\.|[^\]\\])+\]:"
    r"[ \t]*\n?[ \t]*(<[^<>\n]*>|[^\s<]\S*)(?:[ \t]*\n?[ \t]*" + TITLE + r")?[ \t]*$",
    re.MULTILINE,
)
AFTER_DESTINATION = re.compile(r"(?:\s+" + TITLE + r")?\s*\)")


def inline_target(text, position):
    """Destination of an inline link whose "(" ends just before position, or None."""
    size = len(text)
    while position < size and text[position].isspace():
        position += 1
    if text.startswith("<", position):
        end = text.find(">", position)
        if end < 0 or "\n" in text[position:end]:
            return None
        target, position = text[position + 1:end], end + 1
    else:
        start, depth = position, 0
        while position < size and not text[position].isspace():
            char = text[position]
            if char == "\\":
                position += 1
            elif char == "(":
                depth += 1
            elif char == ")":
                if not depth:
                    break
                depth -= 1
            position += 1
        target = text[start:position]
    return target if AFTER_DESTINATION.match(text, position) else None


def link_targets(lines):
    """Yield (line number, target) for inline, image and reference links."""
    visible, _ = split_fences(lines)
    for first, block in blocks(visible):
        masked = mask_code_spans(block)
        opening = masked.find("[")
        if opening < 0:
            continue
        for match in re.finditer(r"\]\(", masked):
            if match.start() < opening or masked[:match.start()].endswith("\\"):
                continue
            # Brackets come from the masked text, the destination from the original.
            target = inline_target(block, match.end())
            if target is not None:
                yield first + block.count("\n", 0, match.start()), target
        for match in REFERENCE.finditer(masked):
            target = block[match.start(1):match.end(1)]
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            yield first + block.count("\n", 0, match.start(1)), target


# ------------------------------------------------------------------------ context


class Context:
    def __init__(self, root, file_count, records, denylist):
        self.root = os.path.realpath(root)
        self.file_count = file_count
        self.records = records
        self.denylist = denylist  # list of terms, or None when no file was found
        self.by_path = {record.path: record for record in records}

    @functools.cached_property
    def rules(self):
        """(rules, heading findings), shared by the rules and skills checks."""
        return parse_rules(self.records)


# -------------------------------------------------------------------------- links


def check_links(ctx):
    findings, total = [], 0
    slug_cache = {}

    def slugs_of(full):
        if full not in slug_cache:
            with open(full, "rb") as handle:
                slug_cache[full] = slugs(_to_lines(handle.read().decode("utf-8", errors="replace")))
        return slug_cache[full]

    for record in ctx.records:
        if not record.path.endswith(".md"):
            continue
        here = os.path.join(ctx.root, record.path)
        for line, target in link_targets(record.lines):
            total += 1
            if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target):
                continue  # a scheme: counted, never fetched
            path_part, _, anchor = target.partition("#")
            path, anchor = unquote(path_part), unquote(anchor)

            def report(message):
                findings.append(Finding("links", record.path, line, message, target))

            if "\0" in path:
                report("target does not exist")
                continue
            joined = os.path.join(os.path.dirname(here), path) if path else here
            resolved = os.path.realpath(joined)
            if not _inside(resolved, ctx.root):
                report("target is outside the root")
            elif not os.path.exists(joined) or not os.path.exists(resolved):
                report("target does not exist")
            elif anchor and resolved.lower().endswith(".md") and os.path.isfile(resolved):
                if anchor not in slugs_of(resolved):
                    report("anchor matches no heading")
    return findings, {"links": total}


# -------------------------------------------------------------------------- rules

RULE_HEADING = re.compile(r"^## ([A-Z]{2,5}-[0-9]{3}): (.+)$")
LOOKS_LIKE_RULE = re.compile(r"^## ([A-Za-z]+-[0-9]+):")
FIELD = re.compile(r"^- \*\*([A-Za-z][A-Za-z ]*):\*\*(?: (.*))?$")
REQUIRED_FIELDS = ("MUST", "Check", "Status", "Source", "Specialist")
STATUSES = {"upstream-recommended", "lab-proven", "work-unverified"}
RULE_INDEX = "rules/README.md"
CONVENTION = "naming/CONVENTION.md"  # a rule file whose rules need more fields
CONVENTION_FIELDS = ("Good", "Bad", "Why", "Approval")
APPROVALS = ("PROPOSED", "APPROVED")
SPECIALISTS = (  # the project's panel reference
    "Upstream researcher",
    "Istio and mesh",
    "Kubernetes security and encryption",
    "kagent, Substrate and agentgateway",
    "GitOps and naming",
    "Agent-friendly repository",
    "Documentation and visual design",
)
EVIDENCE_AREAS = ("SEC", "ENC", "MSH")  # these rules need Lab evidence
MESH_AREA = "MSH"  # these rules also need Applies to
APPLIES_TO = ("AKS Istio add-on", "open-source Istio", "both")
URL = re.compile(r"https?://[^\s)>\]]+")
HTTPS_URL = re.compile(r"https://[A-Za-z0-9\[]")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
COMMIT = re.compile(r"\b[0-9a-f]{7,40}\b")


def is_rule_file(path):
    if path == CONVENTION:
        return True
    return path.startswith("rules/") and path.count("/") == 1 and path.endswith(".md") and path != RULE_INDEX


def parse_rules(records):
    rules, findings = [], []
    for record in records:
        if not is_rule_file(record.path):
            continue
        visible, _ = split_fences(record.lines)
        current = None
        for number, raw in enumerate(visible, 1):
            line = raw.rstrip()
            if line.startswith("## "):
                heading = RULE_HEADING.match(line)
                current = None
                if heading and heading.group(2).strip():
                    current = Rule(heading.group(1), record.path, number, {})
                    rules.append(current)
                    continue
                looks = LOOKS_LIKE_RULE.match(line)
                detail = ""
                if not looks:
                    message = "unexpected ## heading in a rule file"
                elif re.fullmatch(r"[A-Z]{2,5}-[0-9]{3}", looks.group(1)):
                    message = f"{looks.group(1)}: malformed rule heading (expected '## ID: title')"
                else:
                    message, detail = "malformed rule ID", looks.group(1)
                findings.append(Finding("rules", record.path, number, message, detail))
            elif line.startswith("# "):
                current = None
            elif current:
                field = FIELD.match(line)
                if field:
                    current.fields.setdefault(field.group(1), (number, (field.group(2) or "").strip()))
    return rules, findings


def tool_words(value):
    """The words in the code spans of a value that start with tools/."""
    for span in re.findall(r"`([^`]+)`", value):
        for word in span.split():
            word = word.removeprefix("./")
            if word.startswith("tools/"):
                yield word


def missing_tool_paths(root, value):
    for word in tool_words(value):
        path = re.split(r"[#:]", word)[0].rstrip(".,;)")
        full = os.path.realpath(os.path.join(root, path))
        if "\0" in path or not _inside(full, root) or not os.path.exists(full):
            yield path


def lab_evidence_problems(evidence, status):
    """What is wrong with a non-empty Lab evidence value, given the Status value."""
    lab_proven = "lab-proven" in status
    if evidence.startswith("not proven:"):
        if lab_proven:
            yield "not proven: with lab-proven in Status"
        return
    if not evidence.startswith("proven:"):
        yield "does not start with proven: or not proven:"
        return
    if not lab_proven:
        yield "proven: without lab-proven in Status"
    if not HTTPS_URL.search(evidence):
        yield "proven: no https URL"
    without_urls = URL.sub(" ", evidence)
    if not COMMIT.search(without_urls):
        yield "proven: no commit"
    if not DATE.search(without_urls):
        yield "proven: no YYYY-MM-DD date"


def check_rules(ctx):
    rules, findings = ctx.rules
    findings = list(findings)
    first_seen = {}
    for rule in rules:
        def report(field, message, detail="", rule=rule):
            line = rule.fields.get(field, (rule.line, ""))[0]
            findings.append(Finding("rules", rule.path, line, f"{rule.id}: {field}: {message}", detail))

        if rule.id in first_seen:
            report("ID", "duplicate rule ID")
        else:
            first_seen[rule.id] = rule
        convention = rule.path == CONVENTION
        area = rule.id.partition("-")[0]
        required = REQUIRED_FIELDS + (CONVENTION_FIELDS if convention else ())
        if area in EVIDENCE_AREAS:
            required += ("Lab evidence",)
        if area == MESH_AREA:
            required += ("Applies to",)
        for name in required:
            if name not in rule.fields:
                report(name, "missing field")
            elif not rule.fields[name][1]:
                report(name, "empty field")
        values = {name: value for name, (_, value) in rule.fields.items() if value}
        if convention and "Approval" in values and values["Approval"] not in APPROVALS:
            report("Approval", "not " + " or ".join(APPROVALS))
        if "MUST" in values and not re.search(r"\bMUST\b", values["MUST"]):
            report("MUST", "value does not contain the word MUST")
        if "Status" in values and not all(part.strip() in STATUSES for part in values["Status"].split(",")):
            report("Status", "not a comma-separated list of " + ", ".join(sorted(STATUSES)))
        if "Source" in values:
            if not HTTPS_URL.search(values["Source"]):
                report("Source", "no https URL")
            if not DATE.search(URL.sub(" ", values["Source"])):
                report("Source", "no YYYY-MM-DD date")
        for path in missing_tool_paths(ctx.root, values.get("Check", "")):
            report("Check", "path does not exist", path)
        if "Check" in values and not (any(tool_words(values["Check"]))
                                      or any(f"Reviewer: {name}" in values["Check"] for name in SPECIALISTS)):
            report("Check", "names no tools/ check and no Reviewer: <specialist>")
        if "Specialist" in values and not any(name in values["Specialist"] for name in SPECIALISTS):
            report("Specialist", "names no listed specialist")
        status = values.get("Status", "")
        if "lab-proven" in status and "work-unverified" not in status:
            report("Status", "lab-proven: without work-unverified")
        if area in EVIDENCE_AREAS and "Lab evidence" in values:
            for problem in lab_evidence_problems(values["Lab evidence"], status):
                report("Lab evidence", problem)
        if area == MESH_AREA and "Applies to" in values and values["Applies to"] not in APPLIES_TO:
            report("Applies to", "not AKS Istio add-on, open-source Istio or both")
    index = ctx.by_path.get(RULE_INDEX)
    index_text = "\n".join(index.lines) if index else ""
    for rule_id in first_seen:
        if not re.search(rf"(?<![A-Za-z0-9-]){rule_id}(?![0-9])", index_text):
            reason = "not listed in" if index else "missing file"
            findings.append(Finding("rules", RULE_INDEX, 1, f"{rule_id}: index: {reason} {RULE_INDEX}"))
    return findings, {"rules": len(rules)}


# ------------------------------------------------------------------------- skills

# Format source: Agent Skills specification, https://agentskills.io/specification,
# repo agentskills/agentskills commit 83021e2be457 (2026-11-04), checked 2026-11-26.
# It requires `name` (1 to 64 chars, lowercase letters, digits, hyphens, no
# leading, trailing or double hyphen, matching the parent directory) and
# `description` (1 to 1024 chars, what the skill does and when to use it).
SKILL_PATH = re.compile(r"skills/([^/]+)/SKILL\.md")
SKILL_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
CITED_ID = re.compile(r"\b[A-Z]{2,5}-[0-9]{3}\b")


def front_matter(lines):
    """Return ({key: (line, value)}, index of the first body line) or a message."""
    if not lines or lines[0].rstrip() != "---":
        return "missing front matter"
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if end is None:
        return "unterminated front matter"
    values = {}
    for index in range(1, end):
        match = re.match(r"([A-Za-z0-9_-]+):(?:[ \t]+(.*))?$", lines[index].rstrip())
        if match:
            value = (match.group(2) or "").strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[match.group(1)] = (index + 1, value)
    return values, end + 1


def check_skills(ctx):
    known = {rule.id for rule in ctx.rules[0]}
    findings, total = [], 0
    for record in ctx.records:
        match = SKILL_PATH.fullmatch(record.path)
        if not match:
            continue
        total += 1

        def report(line, message, path=record.path):
            findings.append(Finding("skills", path, line, message))

        parsed = front_matter(record.lines)
        if isinstance(parsed, str):
            report(1, parsed)
            continue
        values, body = parsed
        name_line, name = values.get("name", (1, ""))
        if not name:
            report(name_line, "name: missing")
        else:
            if name != match.group(1):
                report(name_line, "name: does not equal the directory name")
            if len(name) > 64 or not SKILL_NAME.fullmatch(name):
                report(name_line, "name: breaks the name rule")
        line, description = values.get("description", (1, ""))
        if not description.strip():
            report(line, "description: missing or empty")
        else:
            if len(description) > 1024:
                report(line, "description: longer than 1024 characters")
            if "use when" not in description.lower():
                report(line, "description: no trigger ('Use when')")
        cited = {}
        for number, text in enumerate(record.lines[body:], body + 1):
            for rule_id in CITED_ID.findall(text):
                cited.setdefault(rule_id, number)
        if not cited:
            report(body, "body cites no rule ID")
        for rule_id, number in cited.items():
            if rule_id not in known:
                report(number, f"{rule_id}: cites an unknown rule ID")
    return findings, {"skills": total}


# ------------------------------------------------------------------ public safety

SECRET_PATTERNS = [
    ("private-key-header", r"-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY-----"),
    ("aws-access-key-id", r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("github-token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    ("github-fine-grained", r"\bgithub_pat_[A-Za-z0-9_]{22,}"),
    ("slack-token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("sk-prefixed-key", r"\bsk-[A-Za-z0-9_-]{20,}"),
    ("google-api-key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("azure-account-key", r"AccountKey=[A-Za-z0-9+/]{20,}"),
    ("azure-shared-access-key", r"SharedAccessKey=[A-Za-z0-9+/]{20,}"),
]
SECRET_PATTERNS = [(name, re.compile(pattern)) for name, pattern in SECRET_PATTERNS]

CREDENTIAL_KEY = re.compile(
    r"(?i)\b(password|passwd|pwd|client[_-]?secret|api[_-]?key|access[_-]?key|auth[_-]?token|secret|token)\b"
    r"""["']?\s*[:=]\s*"""
)
PLACEHOLDER_STARTS = ("<", "${", "{{", "$(")
PLACEHOLDER_WORDS = {"replace_me", "changeme", "redacted", "***"}

INTERNAL_LABELS = {"internal", "corp", "lan", "intranet", "private", "localdomain", "local"}
CLOUD_SUFFIXES = (
    "azmk8s.io", "azurecr.io", "vault.azure.net", "core.windows.net", "servicebus.windows.net",
    "azurewebsites.net", "openai.azure.com", "cognitiveservices.azure.com", "amazonaws.com",
)
RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_TLDS = {"example", "test", "invalid"}
HOST_RUN = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*")

IPV4 = re.compile(r"(?<![0-9])(?<![0-9]\.)(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9])(?!\.[0-9])")
IPV4_ALLOWED_NETS = [ipaddress.ip_network(net) for net in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
IPV4_ALLOWED = {"127.0.0.1", "0.0.0.0"}
IPV6_RUN = re.compile(r"[0-9A-Fa-f:]+")
IPV6_DOC_NET = ipaddress.ip_network("2001:db8::/32")
IPV6_ALLOWED = {ipaddress.IPv6Address("::1"), ipaddress.IPv6Address("::")}

GUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")

DENYLIST_SKIP_FILES = {"SPEC.md", "GOAL.md", "VISION.md", "REPORT.md"}
DENYLIST_SKIP_DIRS = ("specs/", "tasks/", "milestones/")


def is_placeholder(value):
    return value.startswith(PLACEHOLDER_STARTS) or value.lower() in PLACEHOLDER_WORDS


def credential_hits(line):
    for match in CREDENTIAL_KEY.finditer(line):
        start = match.end()
        quote = line[start:start + 1]
        value = None
        if quote and quote in "\"'":
            close = line.find(quote, start + 1)
            if close >= 0:
                value, end = line[start + 1:close], close + 1
            else:
                start += 1
        if value is None:
            run = re.compile(r"\S*").match(line, start)
            value, end = run.group(0), run.end()
            if is_placeholder(value.rstrip(",;`")):
                continue
        if len(value) >= 8 and not is_placeholder(value):
            yield Hit("secret", "credential-assignment", match.start(), end)


def classify_host(host, before):
    """Pattern name for a host that must not appear, else None."""
    labels = host.lower().split(".")
    name = ".".join(labels)
    if len(labels) < 2 or labels[-1] in RESERVED_TLDS:
        return None
    if any(name == domain or name.endswith("." + domain) for domain in RESERVED_DOMAINS):
        return None
    cluster_service = name == "cluster.local" or name.endswith(".cluster.local")
    if (labels[-1] in INTERNAL_LABELS or name.endswith(".home.arpa")) and not cluster_service:
        return "internal-host"
    cloud = any(name.endswith("." + suffix) for suffix in CLOUD_SUFFIXES) or "privatelink" in labels
    # A placeholder before the host (with or without the joining dot) excuses it.
    # An underscore inside the placeholder does not matter. For `<ACR_NAME>.azurecr.io`,
    # HOST_RUN cannot cross `_` or `>`, so it yields "ACR", "NAME" and "azurecr.io" as
    # three separate runs: the closing `>` keeps "NAME" apart from the suffix. The last
    # run has no label before the suffix, and the two characters before it are ">.".
    # Longer forms (a region label after the placeholder) rely on those two characters.
    if cloud and not before.removesuffix(".").endswith((">", "}")):
        return "tenant-cloud-host"
    return None


def host_hits(line):
    for match in HOST_RUN.finditer(line):
        name = classify_host(match.group(0), line[max(0, match.start() - 2):match.start()])
        if name:
            yield Hit("hostname", name, match.start(), match.end())


def ip_hits(line):
    for match in IPV4.finditer(line):
        octets = [int(part) for part in match.group(0).split(".")]
        if max(octets) > 255:
            continue
        text = ".".join(str(octet) for octet in octets)
        address = ipaddress.IPv4Address(text)
        if text not in IPV4_ALLOWED and not any(address in net for net in IPV4_ALLOWED_NETS):
            yield Hit("ip-address", "ipv4", match.start(), match.end())
    for match in IPV6_RUN.finditer(line):
        run, start, end = match.group(0), match.start(), match.end()
        # Trim a punctuation colon, then require the token not to be glued to a word.
        if run.startswith(":") and (not run.startswith("::") or run.startswith(":::")):
            run, start = run[1:], start + 1
        if run.endswith(":") and (not run.endswith("::") or run.endswith(":::")):
            run, end = run[:-1], end - 1
        if "::" not in run and run.count(":") != 7:
            continue
        if line[max(0, start - 1):start].isalnum() or line[end:end + 1].isalnum():
            continue
        try:
            address = ipaddress.IPv6Address(run)
        except ValueError:
            continue
        if address not in IPV6_ALLOWED and address not in IPV6_DOC_NET:
            yield Hit("ip-address", "ipv6", start, end)


def scan_line(line):
    """Every pattern match in one line, except Secret manifests and the denylist."""
    for name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(line):
            yield Hit("secret", name, match.start(), match.end())
    yield from credential_hits(line)
    yield from host_hits(line)
    yield from ip_hits(line)
    for match in GUID.finditer(line):
        if match.group(0).strip("0-"):
            yield Hit("tenant-id", "guid", match.start(), match.end())


WORD_TERM = "word:"


def term_pattern(term):
    """A denylist term as a regex: plain terms match as case-insensitive substrings; "word:<term>" matches only as a
    whole word (so a short name does not hit every longer word that contains it)."""
    if term.lower().startswith(WORD_TERM):
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term[len(WORD_TERM):]) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    return re.compile(re.escape(term), re.IGNORECASE)


def denylist_terms_in(text, terms):
    return [number for number, term in enumerate(terms or [], 1) if term_pattern(term).search(text)]


def redact(value, terms):
    """The only way a matched value reaches the output: at most 4 characters."""
    preview = value[:min(4, len(value) - 1)]
    if denylist_terms_in(preview, terms):
        preview = ""
    return preview + "\u2026"


def scrub(text, terms):
    """Make echoed file content or paths safe to print on one line."""
    spans = sorted((hit.start, hit.end) for hit in scan_line(text))
    merged = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    for start, end in reversed(merged):
        text = text[:start] + redact(text[start:end], terms) + text[end:]
    for number, term in enumerate(terms or [], 1):
        text = term_pattern(term).sub(f"[denylist term #{number}]", text)
    return "".join(char if char.isprintable() else "?" for char in text)


# Kubernetes Secret manifests, read line by line (no YAML library).

YAML_KEY = re.compile(r"""^("(?:\\.|[^"\\])*"|'[^']*'|[^\s"'{\[#][^#]*?)[ \t]*:(?:[ \t]+(.*))?$""")
BLOCK_SCALAR = re.compile(r"^[|>][0-9+-]*[ \t]*(?:#.*)?$")


def yaml_column(line):
    """(column where content starts, content), counting "- " list markers."""
    prefix = re.match(r"^[ \t]*(?:-[ \t]+)*", line).group(0)
    return len(prefix), line[len(prefix):].rstrip()


def yaml_scalar(text):
    text = re.sub(r"^(?:[!&]\S*[ \t]+)+", "", text.strip())
    if text[:1] in ('"', "'"):
        close = text.find(text[0], 1)
        if close > 0:
            return text[1:close]
    return re.sub(r"(?:^|[ \t]+)#.*$", "", text)


def flow_entries(text):
    """Split a "{...}" or "[...]" collection into its top-level items with offsets."""
    depth, quote, start, items = 0, "", 1, []
    position = 0
    while position < len(text):
        char = text[position]
        if quote:
            if char == "\\" and quote == '"':
                position += 1
            elif char == quote:
                quote = ""
        elif char in "\"'" and (text[:position].rstrip()[-1:] in "{[,:"):
            quote = char
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
            if not depth:
                break
        elif char == "," and depth == 1:
            items.append((start, text[start:position]))
            start = position + 1
        position += 1
    items.append((start, text[start:position]))
    return [(offset + len(item) - len(item.lstrip()), item.strip()) for offset, item in items if item.strip()]


def flow_pair(item):
    match = re.match(r"""^("(?:\\.|[^"\\])*"|'[^']*'|[^:"'{\[]+)\s*:\s*(.*)$""", item, re.DOTALL)
    return (yaml_scalar(match.group(1)), match.group(2).strip()) if match else (item, "")


def flow_literal_offset(text):
    """Offset of the first non-placeholder value in a flow map, else None."""
    for offset, item in flow_entries(text):
        if not is_placeholder(yaml_scalar(flow_pair(item)[1])):
            return offset
    return None


def flow_secrets(text):
    """Offsets of literal values in Secret objects written in flow (JSON) style."""
    entries = [(offset, flow_pair(item), item) for offset, item in flow_entries(text)]
    is_secret = any(key == "kind" and yaml_scalar(value) == "Secret" for _, (key, value), _ in entries)
    for offset, (key, value), item in entries:
        nested = value if value else item
        inner = offset + item.rfind(nested)
        if is_secret and key in ("data", "stringData") and value.startswith("{"):
            found = flow_literal_offset(value)
            if found is not None:
                yield inner + found
        elif nested[:1] in ("{", "["):
            for found in flow_secrets(nested):
                yield inner + found


def block_literal_line(lines, start, column):
    """Line number of the first literal entry of the block map under lines[start]."""
    child = None
    entries = []  # [line number, inline value, continuation lines]
    for number, raw in lines[start + 1:]:
        text = raw.strip()
        if not text or text.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if indent <= column:
            break
        child = indent if child is None else child
        match = YAML_KEY.match(text) if indent == child else None
        if match:
            entries.append([number, match.group(2) or "", []])
        elif entries:
            entries[-1][2].append(text)
    for number, inline, more in entries:
        if BLOCK_SCALAR.match(inline):
            return number
        value = yaml_scalar(inline) or yaml_scalar(" ".join(more))
        if not is_placeholder(value):
            return number
    return None


def document_secrets(lines):
    """Line numbers of literal Secret values in one YAML document."""
    significant = [(n, text) for n, text in lines if text.strip() and not text.lstrip().startswith("#")]
    first_text = significant[0][1].lstrip() if significant else ""
    if first_text.startswith(("{", "[")) and not first_text.startswith("{{"):  # "{{" opens a template
        joined = "\n".join(text for _, text in significant).lstrip()
        for offset in flow_secrets(joined):
            yield significant[joined.count("\n", 0, offset)][0]
        return
    columns = [yaml_column(text) for _, text in significant]
    for index, (column, content) in enumerate(columns):
        match = YAML_KEY.match(content)
        if not match or yaml_scalar(match.group(1)) != "kind" or yaml_scalar(match.group(2) or "") != "Secret":
            continue
        # The enclosing mapping: everything around this line indented this far.
        first = index
        while first > 0 and "-" not in significant[first][1][:column]:
            indent = len(significant[first - 1][1]) - len(significant[first - 1][1].lstrip())
            if columns[first - 1][0] < column and indent < column:
                break
            first -= 1
        last = index + 1
        while last < len(significant):
            raw = significant[last][1]
            if len(raw) - len(raw.lstrip()) < column:
                break
            last += 1
        for position in range(first, last):
            key = YAML_KEY.match(columns[position][1])
            if columns[position][0] != column or not key or yaml_scalar(key.group(1)) not in ("data", "stringData"):
                continue
            rest = re.sub(r"^(?:[!&]\S*(?:[ \t]+|$))+", "", (key.group(2) or "").strip())
            if rest.startswith("{"):
                joined = "\n".join([rest] + [text for _, text in significant[position + 1:last]])
                found = flow_literal_offset(joined)
                if found is not None:
                    yield significant[position + joined.count("\n", 0, found)][0]
            elif not rest or rest.startswith("#"):
                found = block_literal_line(significant, position, column)
                if found is not None:
                    yield found
            elif yaml_scalar(rest) not in ("null", "Null", "NULL", "~") and not is_placeholder(yaml_scalar(rest)):
                yield significant[position][0]


def secret_manifests(record):
    lowered = record.path.lower()
    if lowered.endswith((".yaml", ".yml")):
        sources = [list(enumerate(record.lines, 1))]
    elif lowered.endswith(".md"):
        sources = [f.body for f in split_fences(record.lines)[1] if f.info in ("yaml", "yml")]
    else:
        return
    for source in sources:
        document = []
        for number, text in source + [(0, "---")]:
            if re.match(r"^---(?:[ \t]|$)", text):
                yield from document_secrets(document)
                document = []
                rest = text[3:].strip()
                if rest.startswith("{"):
                    document.append((number, rest))
            else:
                document.append((number, text))


def check_public_safety(ctx):
    findings = []
    for record in ctx.records:
        def report(line, message, path=record.path):
            findings.append(Finding("public-safety", path, line, message))

        deny = ctx.denylist
        if record.path in DENYLIST_SKIP_FILES or record.path.startswith(DENYLIST_SKIP_DIRS):
            deny = None
        for number, line in enumerate(record.lines, 1):
            for hit in scan_line(line):
                report(number, f"{hit.category}: {hit.name}: {redact(line[hit.start:hit.end], ctx.denylist)}")
            for term in denylist_terms_in(line, deny):
                report(number, f"denylist: denylist term #{term}")
        for number in secret_manifests(record):
            report(number, ": ".join(("secret", "kubernetes-secret-manifest", "literal value in data or stringData")))
    return findings, {}


# ----------------------------------------------------------------------- layout

# SPEC.md A1. A trailing "/" marks a directory.
REQUIRED_PATHS = (
    "AGENTS.md", "BUNDLE.md", "rules/README.md", "skills/", "naming/README.md", "templates/README.md",
    "tools/README.md", "docs/FACTORY.md", "docs/DECISIONS.md", "versions.lock.json",
)
# file -> the paths it must link to
REQUIRED_LINKS = {"AGENTS.md": ("BUNDLE.md",), "BUNDLE.md": REQUIRED_PATHS[2:]}


def present(root, path):
    """True when the file (or directory, for "name/") exists inside the root."""
    full = os.path.realpath(os.path.join(root, path))
    return _inside(full, root) and (os.path.isdir if path.endswith("/") else os.path.isfile)(full)


def linked_paths(ctx, record):
    """The resolved local paths a root-level Markdown file links to."""
    here = os.path.join(ctx.root, record.path)
    found = set()
    for _, target in link_targets(record.lines):
        if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target):
            continue
        path = unquote(target.partition("#")[0])
        if "\0" not in path:
            found.add(os.path.realpath(os.path.join(os.path.dirname(here), path) if path else here))
    return found


def check_layout(ctx):
    findings = [Finding("layout", path, 1, "missing required path")
                for path in REQUIRED_PATHS if not present(ctx.root, path)]
    for source, wanted in REQUIRED_LINKS.items():
        if not present(ctx.root, source):
            continue  # already reported as missing
        record = ctx.by_path.get(source)
        linked = linked_paths(ctx, record) if record else set()
        for path in wanted:
            if os.path.realpath(os.path.join(ctx.root, path)) not in linked:
                findings.append(Finding("layout", source, 1, f"no link to {path}"))
    return findings, {}


# --------------------------------------------------------------------- versions

LOCK_FILE = "versions.lock.json"
LOCK_KEYS = ("checked", "components")
COMPONENT_FIELDS = ("version", "latest_stable", "released", "source", "checked", "reason")
DATE_FIELDS = ("released", "checked")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _reject_constant(name):
    raise ValueError("not a JSON value")  # NaN and Infinity


def is_date(value):
    return isinstance(value, str) and DATE.fullmatch(value) is not None


def component_problems(entry):
    """Messages for one component. They never contain text from the file."""
    if not isinstance(entry, dict):
        yield "component is not an object"
        return
    for field in COMPONENT_FIELDS:
        if field not in entry:
            yield f"component field {field}: missing"
        elif not isinstance(entry[field], str):
            yield f"component field {field}: not a string"
    values = {field: value for field, value in entry.items() if isinstance(value, str)}
    for field in DATE_FIELDS:
        if field in values and not is_date(values[field]):
            yield f"component field {field}: not YYYY-MM-DD"
    if "source" in values and not values["source"].startswith("https://"):
        yield "component field source: does not start with https://"
    if all(field in values for field in ("version", "latest_stable", "reason")):
        if values["version"] != values["latest_stable"] and not values["reason"].strip():
            yield "component field reason: empty although version differs from latest_stable"


def check_versions(ctx):
    findings = []

    def report(message, detail="", line=1):
        findings.append(Finding("versions", LOCK_FILE, line, message, detail))

    if not present(ctx.root, LOCK_FILE):
        return findings, {}  # the layout check reports a missing file
    with open(os.path.join(ctx.root, LOCK_FILE), "rb") as handle:
        data = handle.read()
    try:
        lock = json.loads(data.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (ValueError, RecursionError) as error:
        report("invalid JSON", line=getattr(error, "lineno", 1))
        return findings, {}
    if not isinstance(lock, dict):
        report("top level is not an object")
        return findings, {}
    for key in LOCK_KEYS:
        if key not in lock:
            report(f"missing top-level {key}")
    if "checked" in lock and not is_date(lock["checked"]):
        report("top-level checked: not YYYY-MM-DD")
    components = lock.get("components", {})
    if not isinstance(components, dict):
        report("top-level components: not an object")
        return findings, {}
    for name, entry in components.items():
        for message in component_problems(entry):
            report(message, name)  # the name is file text: detail, so it is scrubbed
    return findings, {}


# ----------------------------------------------------------------------- naming

MANIFEST_KIND = re.compile(r"^kind:\s*\S")
GITOPS_SKILL_PATH = re.compile(r"examples/gitops/skills/[^/]+/SKILL\.md")


def check_naming_rules(ctx):
    """Run tools/check_naming.py over the walked manifests (YAML with a top-level kind) and GitOps SKILL.md files."""
    # Imported here, from this script's directory (never --root): check_naming imports this module.
    sys.dont_write_bytecode = True
    tools = os.path.dirname(os.path.abspath(__file__))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import check_naming

    findings = []
    for record in ctx.records:
        manifest = record.path.endswith((".yaml", ".yml")) and any(map(MANIFEST_KIND.match, record.lines))
        if not manifest and not GITOPS_SKILL_PATH.fullmatch(record.path):
            continue
        full = os.path.join(ctx.root, record.path)
        if os.path.islink(full) and not (os.path.isfile(full) and _inside(os.path.realpath(full), ctx.root)):
            continue  # never open a file outside the root; a broken or directory link has nothing to read
        try:
            for found in check_naming.check_paths([full], ctx.denylist):
                findings.append(Finding("naming", record.path, found.line, found.message))
        except check_naming.UnsupportedYaml as error:
            findings.append(Finding("naming", record.path, error.line, f"unsupported YAML: {error.construct}"))
        except check_naming.Unreadable as error:  # error.path is absolute: name the record instead
            findings.append(Finding("naming", record.path, None, f"unreadable file ({error.error_type})"))
    return findings, {}


# ----------------------------------------------------------------------- schema

TEMPLATES = "templates"


def check_schema_rules(ctx):
    """Run tools/check_schema.py over every YAML file under templates/.

    This walks the directory itself: ctx.records drops binary files. Anything a symbolic link would
    leave unvalidated is a finding, and nothing outside the root is opened or listed.
    """
    # Imported here, from this script's directory (never --root): check_schema imports this module.
    sys.dont_write_bytecode = True
    tools = os.path.dirname(os.path.abspath(__file__))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import check_schema

    check_schema.load_schemas()  # a missing schema is an error even with nothing to validate
    terms = list(ctx.denylist or [])
    findings = []

    def relative(full):
        return os.path.relpath(full, ctx.root).replace(os.sep, "/")

    def skipped(full, reason):
        findings.append(Finding("schema", relative(full), 1, f"MAN-001: not validated: {reason}"))

    top = os.path.join(ctx.root, TEMPLATES)
    if os.path.islink(top):
        skipped(top, "the directory is a symbolic link")
        return findings, {}
    if not os.path.isdir(top):
        return findings, {}
    for folder, dirs, names in os.walk(top, onerror=_raise):  # directory links are not followed
        for name in dirs:
            if os.path.islink(os.path.join(folder, name)):
                skipped(os.path.join(folder, name), "the directory is a symbolic link")
        for name in names:
            if not name.endswith((".yaml", ".yml")):
                continue
            full = os.path.join(folder, name)
            if os.path.islink(full):
                if not (_inside(os.path.realpath(full), ctx.root) and os.path.isfile(full)):
                    skipped(full, "the link is broken, leaves the root or is not to a regular file")
                    continue
            elif not stat.S_ISREG(os.stat(full).st_mode):
                skipped(full, "not a regular file")
                continue
            path = relative(full)
            try:
                for found in check_schema.check_file(full, path, terms):
                    findings.append(Finding("schema", path, found.line, found.message))
            except check_schema.UnsupportedYaml as error:
                findings.append(Finding("schema", path, error.line, f"MAN-001: unsupported YAML: {error.construct}"))
    return findings, {}


# ---------------------------------------------------------------------- manifests


def check_manifests_rules(ctx):
    """Run tools/check_manifests.py on each directory directly under templates/ that holds YAML.

    As in the schema check, anything a symbolic link would leave unchecked is a finding, and nothing
    outside the root is opened or listed.
    """
    # Imported here, from this script's directory (never --root): check_manifests imports this module.
    sys.dont_write_bytecode = True
    tools = os.path.dirname(os.path.abspath(__file__))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import check_manifests

    check_manifests.cluster_scoped()  # a missing schema is an error even with nothing to check
    terms = list(ctx.denylist or [])
    findings = []

    def relative(full):
        return os.path.relpath(full, ctx.root).replace(os.sep, "/")

    def skipped(full, reason):
        findings.append(Finding("manifests", relative(full), 1, f"MAN-003: not checked: {reason}"))

    top = os.path.join(ctx.root, TEMPLATES)
    if os.path.islink(top):
        skipped(top, "the directory is a symbolic link")
        return findings, {}
    if not os.path.isdir(top):
        return findings, {}
    for name in sorted(os.listdir(top)):
        folder = os.path.join(top, name)
        if os.path.islink(folder):
            if not os.path.isfile(folder):  # a directory, or a target that cannot be told
                skipped(folder, "the directory is a symbolic link")
            continue
        if not os.path.isdir(folder):
            continue
        entries = list(check_manifests.yaml_entries(folder, ctx.root))
        if not entries:
            continue
        docs = []
        try:
            for _, full, problem in entries:
                if problem:
                    skipped(full, problem)
                else:
                    docs.extend(check_manifests.load_file(full, relative(full)))
        except check_manifests.UnsupportedYaml as error:
            findings.append(Finding("manifests", error.path, error.line, f"unsupported YAML: {error.construct}"))
            continue
        for found in check_manifests.check_set(relative(folder), docs, terms):
            findings.append(Finding("manifests", found.path, found.line, found.message))
    # The two readiness roots have additional version-aware checks. The original
    # schema and manifest passes above remain in force for every template.
    import importlib.util
    module_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "readiness", "references.py")
    spec = importlib.util.spec_from_file_location("readiness_references", module_path)
    readiness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(readiness)
    # Real bundle roots contain the owner spec; the deliberately small checker
    # fixtures do not opt into this project-specific contract.
    try:
        with open(os.path.join(ctx.root, "versions.lock.json"), encoding="utf-8") as handle:
            has_reference_pin = "legacy_references" in json.load(handle)
    except (OSError, ValueError):
        has_reference_pin = False
    if has_reference_pin or os.path.lexists(os.path.join(ctx.root, "specs", "agent-platform-standards-s14.md")):
        for path, line, message in readiness.check(ctx.root):
            findings.append(Finding("manifests", path, line, message))
    return findings, {}


# ---------------------------------------------------------------------- agent map

MAP_EXAMPLE = "examples/gitops"
MAP_OUTPUT = "docs/agent-map"
MAP_REGENERATE = f"python3 tools/agent-map/agent_map.py {MAP_EXAMPLE} --out {MAP_OUTPUT}"
MAP_PAGE = f"{MAP_OUTPUT}/index.html"
MAP_SCREENSHOTS = f"{MAP_OUTPUT}/screenshots.json"
MAP_SCREENSHOT = f"python3 tools/agent-map/screenshot.py {MAP_PAGE} {MAP_OUTPUT}"


def check_agent_map(ctx):
    """Run the map generator on the example and the templates, compare the committed output (MAP-004) and
    check that the screenshots belong to the committed page (MAP-005).

    Nothing is written. As in the schema check, nothing outside the root is opened.
    """
    # Imported here, from this script's directory (never --root): agent_map imports this module.
    sys.dont_write_bytecode = True
    generator = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent-map")
    if generator not in sys.path:
        sys.path.insert(0, generator)
    import agent_map

    terms = list(ctx.denylist or [])
    findings = []

    def report(path, line, message):
        findings.append(Finding("agent-map", path, line, message))

    def build(top):
        """The map of one directory under the root, or None when it is absent or has findings."""
        full = os.path.join(ctx.root, top)
        if not os.path.lexists(full):
            return None
        if os.path.islink(full) or not _inside(os.path.realpath(full), ctx.root) or not os.path.isdir(full):
            report(top, 1, "not checked: not a directory, or a symbolic link")
            return None
        try:
            result, found = agent_map.build_map(full, terms)
        except agent_map.UnsupportedYaml as error:
            report(f"{top}/{error.path}", error.line, f"unsupported YAML: {error.construct}")
        except agent_map.Unreadable as error:
            report(f"{top}/{error.path}", 1, f"unreadable file ({error.error_type})")
        else:
            for item in found:
                report(f"{top}/{item.path}", item.line, item.message)
            return None if found else result
        return None

    def committed_bytes(path):
        """The bytes of a regular file inside the root, else None."""
        full = os.path.join(ctx.root, path)
        if not _inside(os.path.realpath(full), ctx.root) or not os.path.isfile(full):
            return None
        with open(full, "rb") as handle:
            return handle.read()

    example = build(MAP_EXAMPLE)
    has_example = os.path.lexists(os.path.join(ctx.root, MAP_EXAMPLE))
    for name, render in agent_map.OUTPUTS.items():
        path = f"{MAP_OUTPUT}/{name}"
        full = os.path.join(ctx.root, path)
        committed = os.path.lexists(full)
        if example is None and (has_example or not committed):
            continue  # nothing to compare, or the example's own findings come first
        same = False
        if example is not None:
            # Always the repository's own two paths, so the page's relative links never depend on a caller.
            text = render(example, os.path.join(ctx.root, MAP_EXAMPLE), os.path.join(ctx.root, MAP_OUTPUT))
            same = committed_bytes(path) == text.encode("utf-8")
        if not same:
            report(path, None, f"MAP-004: stale, run {MAP_REGENERATE}")
    if os.path.lexists(os.path.join(ctx.root, MAP_PAGE)):
        page, record = committed_bytes(MAP_PAGE), committed_bytes(MAP_SCREENSHOTS)
        try:
            recorded = json.loads(record)["page_sha256"]
        except (TypeError, ValueError, KeyError, RecursionError):
            recorded = None
        if page is None or recorded != hashlib.sha256(page).hexdigest():
            report(MAP_SCREENSHOTS, None, f"MAP-005: screenshots are stale, run {MAP_SCREENSHOT}")
    build(TEMPLATES)
    return findings, {}


# -------------------------------------------------------------------------- kro

KRO_RGDS = "rgd"
KRO_EXAMPLES = "examples"


def check_kro(ctx):
    """Render every owner request under examples/ with the bundle's RGDs (rules/kro.md) and run the naming,
    schema and manifest checks on each rendered set. Writes only to a temporary directory."""
    sys.dont_write_bytecode = True
    tools = os.path.dirname(os.path.abspath(__file__))
    for path in (tools, os.path.join(tools, "kro")):
        if path not in sys.path:
            sys.path.insert(0, path)
    import check_manifests
    import check_naming
    import check_schema
    import render as kro

    terms = list(ctx.denylist or [])
    findings, rgds = [], []
    top = os.path.join(ctx.root, KRO_RGDS)
    for name in sorted(os.listdir(top)) if os.path.isdir(top) else []:
        if not name.endswith(".yaml"):
            continue
        path = f"{KRO_RGDS}/{name}"
        try:
            for rgd in kro.load_documents(os.path.join(top, name)):
                kro.check_graph(rgd)
                rgds.append(rgd)
        except kro.ERRORS as error:
            findings.append(Finding("kro", path, 1, f"KRO-008: not renderable: {type(error).__name__}"))
    for record in ctx.records:
        if not (record.path.startswith(KRO_EXAMPLES + "/") and record.path.endswith((".yaml", ".yml"))):
            continue
        if not any(line.startswith("apiVersion: " + kro.GROUP + "/") for line in record.lines):
            continue
        try:
            instances = kro.load_documents(os.path.join(ctx.root, record.path))
        except kro.ERRORS as error:
            findings.append(Finding("kro", record.path, 1, f"KRO-007: unreadable: {type(error).__name__}"))
            continue
        for instance in instances:
            rgd = kro.rgd_for(rgds, instance)
            if rgd is None:
                findings.append(Finding("kro", record.path, 1, "KRO-007: no RGD in rgd/ defines this kind"))
                continue
            try:
                docs = kro.render(rgd, instance)
            except kro.Rejected as error:
                for problem in error.problems:
                    findings.append(Finding("kro", record.path, 1, f"KRO-007: owner request rejected: {problem}"))
                continue
            except kro.ERRORS as error:
                findings.append(Finding("kro", record.path, 1, f"KRO-008: render failed: {type(error).__name__}"))
                continue
            findings.extend(rendered_findings(record.path, kro.dump_documents(docs), terms,
                                              check_naming, check_schema, check_manifests))
    return findings, {}


def rendered_findings(path, text, terms, check_naming, check_schema, check_manifests):
    """KRO-005: the bundle's naming, schema and manifest checks over one rendered set."""
    found = []
    with tempfile.TemporaryDirectory() as folder:
        full = os.path.join(folder, "rendered.yaml")
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)
        for item in check_naming.check_paths([full], terms):
            found.append(f"naming: {item.message}")
        for item in check_schema.check_file(full, "rendered.yaml", terms):
            found.append(f"schema: {item.message}")
        docs = check_manifests.load_file(full, "rendered.yaml")
        for item in check_manifests.check_set("rendered", docs, terms):
            found.append(f"manifests: {item.message}")
    return [Finding("kro", path, 1, f"KRO-005: rendered {message}") for message in found]


# ----------------------------------------------------------------- registry / CLI

# Each check takes the Context and returns (findings, {count name: n}).
CHECKS = {
    "links": check_links,
    "rules": check_rules,
    "skills": check_skills,
    "public-safety": check_public_safety,
    "layout": check_layout,
    "versions": check_versions,
    "naming": check_naming_rules,
    "schema": check_schema_rules,
    "manifests": check_manifests_rules,
    "agent-map": check_agent_map,
    "kro": check_kro,
}


class UsageError(Exception):
    pass


def load_denylist(option):
    """Terms from --denylist, else APS_DENYLIST, else the default file, else None."""
    path = option if option is not None else os.environ.get("APS_DENYLIST") or None
    if path is None:
        default = os.path.expanduser("~/.config/agent-platform-standards/denylist.txt")
        if not os.path.exists(default):
            return None
        path = default
    try:
        if not os.path.isfile(path):
            raise OSError("not a file")
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise UsageError(f"cannot read the denylist file ({type(error).__name__})") from None
    terms = (line.strip() for line in text.splitlines())
    return [term for term in terms if term and not term.startswith("#")]


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="check_bundle.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--root", help="tree to check (default: the repository root)")
    parser.add_argument("--only", metavar="CHECK[,CHECK...]", help="run only these: " + ", ".join(CHECKS))
    parser.add_argument("--denylist", metavar="FILE", help="local file of forbidden terms")
    args = parser.parse_args(argv)
    selected = list(CHECKS)
    if args.only is not None:
        names = [name.strip() for name in args.only.split(",")]
        unknown = [name for name in names if name not in CHECKS]
        if unknown:
            parser.error(f"unknown or empty --only value: {', '.join(map(repr, unknown))}")
        selected = [name for name in CHECKS if name in names]
    return args, selected


def run(argv):
    args, selected = parse_args(argv)
    root = Path(args.root) if args.root is not None else Path(__file__).resolve().parent.parent
    if args.root == "" or not root.is_dir():
        raise UsageError("--root is not a directory")
    denylist = load_denylist(args.denylist)
    file_count, records = walk(root)
    ctx = Context(root, file_count, records, denylist)
    findings, counts = [], {"links": 0, "rules": 0, "skills": 0}
    for name in selected:
        found, counted = CHECKS[name](ctx)
        findings.extend(sorted(found, key=lambda f: (f.path, f.line or 0)))
        counts.update(counted)
    for f in findings:
        detail = f": {scrub(f.detail, denylist)}" if f.detail else ""
        line = "" if f.line is None else f":{f.line}"  # None: the finding is about the whole file
        print(f"{f.check}: {scrub(f.path, denylist)}{line}: {f.message}{detail}")
    if findings:
        summary = f"check_bundle: {len(findings)} findings"
    else:
        summary = (f"check_bundle: OK ({file_count} files, {counts['links']} links, "
                   f"{counts['rules']} rules, {counts['skills']} skills)")
    if denylist is None and "public-safety" in selected:
        summary += " [no denylist found; denylist category skipped]"
    print(summary)
    return 1 if findings else 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except UsageError as error:
        print(f"check_bundle: error: {error}", file=sys.stderr)
    except Exception as error:  # never echo content from an unexpected failure
        reason = getattr(error, "strerror", None) or "unexpected failure"
        print(f"check_bundle: internal error: {type(error).__name__}: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
