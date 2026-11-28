"""Reader for the YAML subset the naming check accepts. Standard library only.

Anything outside the subset raises YamlError with a fixed phrase that never holds file text. Every
scalar is a string and keeps its line number. See docs/FACTORY.md for the subset.
"""

import re
from typing import NamedTuple

MAX_DEPTH = 100
MAX_KEY = 1024


class Scalar(NamedTuple):
    text: str
    line: int
    block: bool = False
    quoted: bool = False


class Sequence(NamedTuple):
    items: list
    line: int


class Mapping(NamedTuple):
    entries: dict  # key -> (key line, node)
    line: int


class YamlError(Exception):
    def __init__(self, line, construct):
        super().__init__(line, construct)
        self.line, self.construct = line, construct


BAD_CHARS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f  ﻿]")
MARKER = re.compile(r"(?:---|\.\.\.)(?=[ \t]|$)")
COMMENT = re.compile(r"[ \t]#")
COLON = re.compile(r":(?=[ \t]|$)")
KEY_END = re.compile(r"[ \t]*:(?=[ \t]|$)")
QUOTED = {'"': re.compile(r'"(?:[^"\\]|\\.)*"'), "'": re.compile(r"'(?:[^']|'')*'(?!')")}
BLOCK_HEADER = re.compile(r"[|>]-?(?:[ \t]+#.*)?")
FLOW_PLAIN = re.compile(r"[^,\[\]{}]*")
INDICATORS = {"&": "anchor", "*": "alias", "!": "tag", "%": "directive", "@": "reserved indicator",
              "`": "reserved indicator", ",": "reserved indicator", "]": "reserved indicator",
              "}": "reserved indicator"}
ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
           "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": " ",
           "P": " "}
HEX_LENGTHS = {"x": 2, "u": 4, "U": 8}
ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)")


def _is_dash(text):
    return text == "-" or text.startswith(("- ", "-\t"))


def _strip_comment(text):
    found = COMMENT.search(text)
    return text[:found.start()].rstrip(" \t") if found else text


def _end_of_line(text, position, line):
    """Only blanks or a comment may follow a closed quoted scalar or flow collection."""
    rest = text[position:]
    bare = rest.lstrip(" \t")
    if bare and not (bare.startswith("#") and rest != bare):
        raise YamlError(line, "content after a closed value")


def _quoted(text, position, line):
    """(value, end offset) of the quoted scalar starting at text[position]."""
    quote = text[position]
    found = QUOTED[quote].match(text, position)
    if not found:
        raise YamlError(line, "multi-line quoted scalar")
    body = found.group(0)[1:-1]
    if quote == "'":
        return body.replace("''", "'"), found.end()

    def decode(match):
        code = match.group(1)
        if len(code) > 1:
            number = int(code[1:], 16)
            if number <= 0x10FFFF and not 0xD800 <= number <= 0xDFFF:
                return chr(number)
        elif code in ESCAPES and code not in HEX_LENGTHS:
            return ESCAPES[code]
        raise YamlError(line, "unknown escape")

    return ESCAPE.sub(decode, body), found.end()


def _flow_sequence(text, line):
    items, position = [], 1

    def skip():
        nonlocal position
        start = position
        while position < len(text) and text[position] in " \t":
            position += 1
        if position == len(text) or (text[position] == "#" and position > start):
            raise YamlError(line, "multi-line flow collection")
        return text[position]

    while True:
        char = skip()
        if char == "]":
            break
        if char in "[{":
            raise YamlError(line, "nested flow collection")
        quoted = char in "\"'"
        if quoted:
            value, position = _quoted(text, position, line)
        else:
            if char in INDICATORS or char in "#|>":
                raise YamlError(line, INDICATORS.get(char, "reserved indicator"))
            found = FLOW_PLAIN.match(text, position)
            value, position = found.group(0).rstrip(" \t"), found.end()
            if COMMENT.search(value):
                raise YamlError(line, "multi-line flow collection")
            if COLON.search(value):
                raise YamlError(line, "flow mapping")
            if value in ("-", "?") or value.startswith(("- ", "? ")):
                raise YamlError(line, "reserved indicator")
        items.append(Scalar(value, line, quoted=quoted))
        char = skip()
        if char == "]":
            break
        if char != ",":
            raise YamlError(line, "malformed flow sequence")
        position += 1
    _end_of_line(text, position + 1, line)
    return Sequence(items, line)


class _Document:
    def __init__(self, lines, first):
        self.lines, self.first, self.index = lines, first, 0

    @property
    def number(self):
        return self.first + self.index

    def fail(self, construct, line=None):
        raise YamlError(self.number if line is None else line, construct)

    def peek(self):
        """(indent, content) of the next line that is not blank or a comment, else None."""
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            text = raw.lstrip(" \t")
            if not text or text.startswith("#"):
                self.index += 1
                continue
            indent = len(raw) - len(text)
            if "\t" in raw[:indent]:
                self.fail("tab indentation")
            return indent, text.rstrip(" \t")
        return None

    def split_key(self, text):
        """(key, rest of line) when the content is a "key:" entry, else None."""
        first = text[0]
        if first in QUOTED:
            found = QUOTED[first].match(text)
            if found and KEY_END.match(text, found.end()):
                self.fail("quoted key")
            return None
        if first == "?" and text[1:2] in ("", " ", "\t"):
            self.fail("complex key")
        if first in INDICATORS or first in "[{|>#":
            return None
        body = _strip_comment(text)
        colon = COLON.search(body)
        if not colon:
            return None
        key = body[:colon.start()].rstrip(" \t")
        if not key:
            self.fail("empty key")
        if key == "<<":
            self.fail("merge key")
        if len(key) > MAX_KEY:
            self.fail("key too long")
        return key, text[colon.end():].strip(" \t")

    def node(self, parent, depth):
        indent, text = self.peek()
        if _is_dash(text):
            return self.sequence(indent, depth)
        if self.split_key(text):
            return self.mapping(indent, depth)
        line = self.number
        self.index += 1
        return self.value(text, parent, line)

    def entries_at(self, indent, depth):
        """Yield the content of each following line at this column."""
        if depth > MAX_DEPTH:
            self.fail("nesting too deep")
        while (item := self.peek()) and item[0] >= indent:
            if item[0] > indent:
                self.fail("bad indentation or multi-line plain scalar")
            yield item[1]

    def mapping(self, indent, depth):
        entries, start = {}, self.number
        for text in self.entries_at(indent, depth):
            if _is_dash(text):
                break
            split = self.split_key(text)
            if not split:
                self.fail("line that is not a mapping entry")
            key, rest = split
            line = self.number
            if key in entries:
                self.fail("duplicate key")
            self.index += 1
            entries[key] = (line, self.child(rest, indent, line, depth, same_column=True))
        return Mapping(entries, start)

    def sequence(self, indent, depth):
        items, start = [], self.number
        for text in self.entries_at(indent, depth):
            if not _is_dash(text):
                break
            line = self.number
            rest = text[1:].lstrip(" ")
            if rest.startswith("\t"):
                self.fail("tab indentation")
            if not rest or rest.startswith("#"):
                self.index += 1
                items.append(self.child("", indent, line, depth))
            elif _is_dash(rest):
                self.fail("nested compact sequence")
            elif self.split_key(rest):  # "- key: value": a mapping starting at the key's column
                column = indent + len(text) - len(rest)
                self.lines[self.index] = " " * column + rest
                items.append(self.mapping(column, depth + 1))
            else:
                self.index += 1
                items.append(self.value(rest, indent, line))
        return Sequence(items, start)

    def child(self, rest, indent, line, depth, same_column=False):
        """The value of a "key:" or "-" entry: on the same line or nested below it."""
        if rest and not rest.startswith("#"):
            return self.value(rest, indent, line)
        item = self.peek()
        if item and (item[0] > indent or (same_column and item[0] == indent and _is_dash(item[1]))):
            return self.node(indent, depth + 1)
        return Scalar("", line)

    def value(self, text, parent, line):
        first = text[0]
        if first in "|>":
            if not BLOCK_HEADER.fullmatch(text):
                self.fail("block scalar header", line)
            return self.block(parent, line)
        if first in INDICATORS:
            self.fail(INDICATORS[first], line)
        if first in QUOTED:
            value, end = _quoted(text, 0, line)
            _end_of_line(text, end, line)
            return Scalar(value, line, quoted=True)
        if first == "[":
            return _flow_sequence(text, line)
        if first == "{":
            inside = text[1:].lstrip(" \t")
            if not inside.startswith("}"):
                self.fail("flow mapping" if inside and inside[0] != "#" else "multi-line flow collection", line)
            _end_of_line(inside, 1, line)
            return Mapping({}, line)
        if first in "-?:" and text[1:2] in ("", " ", "\t"):
            self.fail("reserved indicator", line)
        body = _strip_comment(text)
        if COLON.search(body):
            self.fail("colon and space in a plain scalar", line)
        return Scalar(body, line)

    def block(self, parent, line):
        column, widest_blank, content = None, 0, []
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            text = raw.lstrip(" ")
            indent = len(raw) - len(text)
            if not text.strip(" \t"):
                widest_blank = max(widest_blank, indent)
                content.append(raw[column:] if column is not None else "")
                self.index += 1
                continue
            if column is None:
                if indent <= parent:
                    break
                if text.startswith("\t"):
                    self.fail("tab indentation")
                if widest_blank > indent:
                    self.fail("block scalar indentation")
                column = indent
            if indent < column:
                if text.startswith("\t"):
                    self.fail("tab indentation")
                if indent > parent and not text.startswith("#"):
                    self.fail("block scalar indentation")
                break
            content.append(raw[column:])
            self.index += 1
        return Scalar("\n".join(content), line, True)


def parse(text):
    """The root node of every non-empty document in the text."""
    lines = text.removeprefix("﻿").replace("\r\n", "\n").split("\n")
    for number, line in enumerate(lines, 1):
        if BAD_CHARS.search(line):
            raise YamlError(number, "control character")
    roots, start = [], 0
    for index, line in enumerate(lines + ["..."]):
        if not MARKER.match(line):
            continue
        document = _Document(lines[start:index], start + 1)
        if document.peek():
            roots.append(document.node(-1, 0))
            if document.peek():
                document.fail("content after the document root")
        rest = line[3:].strip(" \t")
        if rest and not rest.startswith("#"):
            raise YamlError(index + 1, INDICATORS.get(rest[0], "content after a document marker"))
        start = index + 1
    return roots
