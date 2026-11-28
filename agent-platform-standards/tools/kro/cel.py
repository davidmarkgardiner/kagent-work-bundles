"""A small, strict subset of CEL, enough to render the bundle's ResourceGraphDefinitions offline.

Standard library only. Anything outside the subset raises CelError, so a renderer built on it fails closed
instead of guessing. The subset and its sources are listed in tools/kro/README.md.

Semantics follow the CEL language definition (https://github.com/google/cel-spec/blob/v0.24.0/doc/langdef.md,
checked 2026-11-27): no implicit conversions, "+" on two strings, two lists or two integers only, "==" between
values of the same type only, short-circuit "&&", "||" and "?:", and the map, filter, all and exists macros.
Functions are the CEL standard size() and string(), the cel-go strings extension join(), startsWith(),
endsWith() and contains(), and kro's json.marshal() (kro v0.10.0 docs, concepts/expressions/02-cel-libraries.md).
"""

from __future__ import annotations

import json
import re

LEXEME = re.compile(r"""
    (?P<space>\s+)
  | (?P<number>\d+)
  | (?P<string>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>==|!=|<=|>=|&&|\|\||[-+*/%<>!?:.,()\[\]{}])
""", re.VERBOSE)
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}
MACROS = ("map", "filter", "all", "exists")
KEYWORDS = {"true": True, "false": False, "null": None}


class CelError(Exception):
    pass


def tokenize(text):
    tokens, position = [], 0
    while position < len(text):
        match = LEXEME.match(text, position)
        if not match:
            raise CelError(f"unsupported character at {position}")
        position = match.end()
        kind = match.lastgroup
        if kind != "space":
            tokens.append((kind, match.group(kind)))
    tokens.append(("end", ""))
    return tokens


def unquote(literal):
    body, out, index = literal[1:-1], [], 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 1
            if index >= len(body) or body[index] not in ESCAPES:
                raise CelError("unsupported string escape")
            out.append(ESCAPES[body[index]])
        else:
            out.append(char)
        index += 1
    return "".join(out)


class Parser:
    """Recursive descent over the CEL grammar, producing nested tuples."""

    def __init__(self, text):
        self.tokens, self.index = tokenize(text), 0

    def peek(self, value=None):
        kind, text = self.tokens[self.index]
        return text if value is None else (text == value and kind in ("op", "ident"))

    def take(self, value=None):
        kind, text = self.tokens[self.index]
        if value is not None and not (text == value and kind in ("op", "ident")):
            raise CelError(f"expected {value!r}")
        self.index += 1
        return kind, text

    def parse(self):
        node = self.conditional()
        if self.tokens[self.index][0] != "end":
            raise CelError("unexpected trailing input")
        return node

    def conditional(self):
        node = self.binary(0)
        if self.peek("?"):
            self.take("?")
            yes = self.conditional()
            self.take(":")
            return ("cond", node, yes, self.conditional())
        return node

    LEVELS = (("||",), ("&&",), ("==", "!=", "<", "<=", ">", ">=", "in"), ("+", "-"), ("*", "/", "%"))

    def binary(self, level):
        if level == len(self.LEVELS):
            return self.unary()
        node = self.binary(level + 1)
        while self.peek() in self.LEVELS[level] and self.tokens[self.index][0] in ("op", "ident"):
            _, op = self.take()
            node = (op, node, self.binary(level + 1))
        return node

    def unary(self):
        if self.peek("!"):
            self.take()
            return ("not", self.unary())
        if self.peek("-"):
            self.take()
            return ("neg", self.unary())
        return self.member()

    def arguments(self, closer):
        args = []
        while not self.peek(closer):
            args.append(self.conditional())
            if not self.peek(closer):
                self.take(",")
        self.take(closer)
        return args

    def member(self):
        node = self.primary()
        while True:
            if self.peek("."):
                self.take(".")
                kind, name = self.take()
                if kind != "ident":
                    raise CelError("expected a field name")
                if self.peek("("):
                    self.take("(")
                    if name in MACROS:
                        var_kind, var = self.take()
                        if var_kind != "ident":
                            raise CelError("macro needs a variable")
                        self.take(",")
                        body = self.conditional()
                        self.take(")")
                        node = ("macro", name, node, var, body)
                    else:
                        node = ("method", name, node, self.arguments(")"))
                else:
                    node = ("field", node, name)
            elif self.peek("["):
                self.take("[")
                key = self.conditional()
                self.take("]")
                node = ("index", node, key)
            else:
                return node

    def primary(self):
        kind, text = self.take()
        if kind == "number":
            return ("lit", int(text))
        if kind == "string":
            return ("lit", unquote(text))
        if kind == "ident":
            if text in KEYWORDS:
                return ("lit", KEYWORDS[text])
            if self.peek("("):
                self.take("(")
                if text == "has":
                    arg = self.conditional()
                    self.take(")")
                    if arg[0] != "field":
                        raise CelError("has() needs a field selection")
                    return ("has", arg)
                return ("call", text, self.arguments(")"))
            return ("ident", text)
        if text == "(":
            node = self.conditional()
            self.take(")")
            return node
        if text == "[":
            return ("list", self.arguments("]"))
        if text == "{":
            entries = []
            while not self.peek("}"):
                key = self.conditional()
                self.take(":")
                entries.append((key, self.conditional()))
                if not self.peek("}"):
                    self.take(",")
            self.take("}")
            return ("map", entries)
        raise CelError(f"unexpected {text!r}")


FUNCTIONS = {"size", "string"}
METHODS = {"size", "join", "startsWith", "endsWith", "contains"}


def parse(text):
    """The syntax tree of one expression; any function or method outside the subset is a CelError."""
    node = Parser(text).parse()
    supported(node)
    return node


def supported(node):
    if not isinstance(node, tuple):
        return
    if node[0] == "call" and node[1] not in FUNCTIONS:
        raise CelError(f"unsupported function {node[1]}()")
    if node[0] == "method" and node[1] not in METHODS and not (node[2] == ("ident", "json") and node[1] == "marshal"):
        raise CelError(f"unsupported method {node[1]}()")
    for part in node[1:]:
        for item in part if isinstance(part, list) else [part]:
            if isinstance(item, tuple) and item and isinstance(item[0], str):
                supported(item)
            elif isinstance(item, tuple):  # a map entry: (key, value)
                for sub in item:
                    supported(sub)


def type_name(value):
    if isinstance(value, bool):
        return "bool"
    return {int: "int", str: "string", list: "list", dict: "map", type(None): "null"}.get(type(value), "dyn")


def same_type(left, right):
    if type_name(left) != type_name(right):
        raise CelError(f"no matching overload for {type_name(left)} and {type_name(right)}")


def marshal(value):
    """kro json.marshal: compact JSON (Go encoding/json style, keys sorted)."""
    return json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def identifiers(node):
    """The root identifiers a parsed expression reads, macro variables excluded."""
    found, bound = set(), set()

    def walk(item, scope):
        if not isinstance(item, tuple):
            return
        if item[0] == "ident":
            if item[1] not in scope:
                found.add(item[1])
        elif item[0] == "macro":
            walk(item[2], scope)
            walk(item[4], scope | {item[3]})
        elif item[0] == "map":
            for key, value in item[1]:
                walk(key, scope)
                walk(value, scope)
        elif item[0] in ("list", "call", "method"):
            for part in item[1:]:
                for sub in (part if isinstance(part, list) else [part]):
                    walk(sub, scope)
        else:
            for part in item[1:]:
                walk(part, scope)

    walk(node, bound)
    return found


def evaluate(node, env):
    op = node[0]
    if op == "lit":
        return node[1]
    if op == "ident":
        if node[1] not in env:
            raise CelError(f"undeclared reference to {node[1]!r}")
        return env[node[1]]
    if op == "field":
        target = evaluate(node[1], env)
        if not isinstance(target, dict):
            raise CelError(f"field {node[2]!r} of a {type_name(target)}")
        if node[2] not in target:
            raise CelError(f"no such key: {node[2]}")
        return target[node[2]]
    if op == "has":
        target = evaluate(node[1][1], env)
        if not isinstance(target, dict):
            raise CelError("has() on a non-map")
        return node[1][2] in target
    if op == "index":
        target, key = evaluate(node[1], env), evaluate(node[2], env)
        if isinstance(target, list) and type_name(key) == "int":
            if not 0 <= key < len(target):
                raise CelError("index out of range")
            return target[key]
        if isinstance(target, dict) and isinstance(key, str):
            if key not in target:
                raise CelError(f"no such key: {key}")
            return target[key]
        raise CelError("unsupported index")
    if op == "list":
        return [evaluate(item, env) for item in node[1]]
    if op == "map":
        out = {}
        for key, value in node[1]:
            key = evaluate(key, env)
            if not isinstance(key, str):
                raise CelError("map keys must be strings in this subset")
            out[key] = evaluate(value, env)
        return out
    if op == "cond":
        test = evaluate(node[1], env)
        if not isinstance(test, bool):
            raise CelError("condition is not a bool")
        return evaluate(node[2] if test else node[3], env)
    if op == "not":
        value = evaluate(node[1], env)
        if not isinstance(value, bool):
            raise CelError("! needs a bool")
        return not value
    if op == "neg":
        value = evaluate(node[1], env)
        if type_name(value) != "int":
            raise CelError("- needs an int")
        return -value
    if op in ("&&", "||"):
        left = evaluate(node[1], env)
        if not isinstance(left, bool):
            raise CelError(f"{op} needs bools")
        if (op == "&&" and not left) or (op == "||" and left):
            return left
        right = evaluate(node[2], env)
        if not isinstance(right, bool):
            raise CelError(f"{op} needs bools")
        return right
    if op in ("==", "!="):
        left, right = evaluate(node[1], env), evaluate(node[2], env)
        if left is not None and right is not None:
            same_type(left, right)
        return (left == right) == (op == "==")
    if op in ("<", "<=", ">", ">="):
        left, right = evaluate(node[1], env), evaluate(node[2], env)
        same_type(left, right)
        if type_name(left) not in ("int", "string"):
            raise CelError("ordering needs ints or strings")
        return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}[op]
    if op == "in":
        left, right = evaluate(node[1], env), evaluate(node[2], env)
        if isinstance(right, list):
            return any(type_name(left) == type_name(item) and left == item for item in right)
        if isinstance(right, dict) and isinstance(left, str):
            return left in right
        raise CelError("in needs a list or map")
    if op in ("+", "-", "*", "/", "%"):
        left, right = evaluate(node[1], env), evaluate(node[2], env)
        same_type(left, right)
        kind = type_name(left)
        if op == "+" and kind in ("string", "list", "int"):
            return left + right
        if kind == "int" and op in ("-", "*"):
            return left - right if op == "-" else left * right
        raise CelError(f"no matching overload for {op} on {kind}")
    if op == "macro":
        _, name, target, var, body = node
        items = evaluate(target, env)
        if not isinstance(items, list):
            raise CelError(f"{name}() needs a list in this subset")
        results = [evaluate(body, {**env, var: item}) for item in items]
        if name == "map":
            return results
        if any(not isinstance(result, bool) for result in results):
            raise CelError(f"{name}() predicate is not a bool")
        if name == "filter":
            return [item for item, keep in zip(items, results) if keep]
        return all(results) if name == "all" else any(results)
    if op == "call":
        name, args = node[1], [evaluate(arg, env) for arg in node[2]]
        if name == "size" and len(args) == 1 and isinstance(args[0], (str, list, dict)):
            return len(args[0])
        if name == "string" and len(args) == 1 and type_name(args[0]) in ("string", "int", "bool"):
            value = args[0]
            return ("true" if value else "false") if isinstance(value, bool) else str(value)
        raise CelError(f"unsupported function {name}()")
    if op == "method":
        name, target_node, arg_nodes = node[1], node[2], node[3]
        if target_node == ("ident", "json") and "json" not in env and name == "marshal" and len(arg_nodes) == 1:
            return marshal(evaluate(arg_nodes[0], env))
        target, args = evaluate(target_node, env), [evaluate(arg, env) for arg in arg_nodes]
        if name == "size" and not args and isinstance(target, (str, list, dict)):
            return len(target)
        if isinstance(target, str) and len(args) == 1 and isinstance(args[0], str):
            if name in ("startsWith", "endsWith", "contains"):
                return {"startsWith": target.startswith, "endsWith": target.endswith,
                        "contains": target.__contains__}[name](args[0])
        if name == "join" and isinstance(target, list) and all(isinstance(item, str) for item in target):
            if len(args) <= 1 and all(isinstance(arg, str) for arg in args):
                return (args[0] if args else "").join(target)
        raise CelError(f"unsupported method {name}()")
    raise CelError(f"unsupported construct {op}")
