"""Tests for tools/check_naming.py and its YAML subset reader."""

import contextlib
import io
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "check_naming.py"
FIXTURES = ROOT / "tests" / "fixtures" / "naming"
sys.path.insert(0, str(ROOT / "tools"))

import check_naming  # noqa: E402
import naming_yaml  # noqa: E402

BAD_CASES = """
nam-001-uppercase nam-001-underscore nam-001-dot-namespace nam-001-leading-digit nam-001-double-hyphen
nam-001-too-long nam-002-env-segment nam-002-version-segment nam-002-vague-segment nam-003-no-agent-suffix
nam-003-too-few-segments nam-004-one-segment nam-004-agent-suffix nam-004-plugin-skill nam-004-duplicate
nam-005-server-suffix nam-005-binding-ref nam-006-space nam-006-too-long nam-006-duplicate nam-007-default
nam-007-missing nam-007-kube-prefix nam-007-binding-namespace nam-008-model-config nam-008-secret-key-ref
nam-008-value-source nam-008-volume nam-009-no-suffix nam-009-backend-mismatch nam-010-resource-name
nam-010-bare-prefix nam-010-harness-ref nam-010-route-backend nam-010-secret-placeholder-consumer
nam-011-listener-hostname nam-011-route-hostname
""".split()
# A reserved namespace or a one-segment skill name cannot carry the prefix, so these break NAM-010 as well.
ALSO_UNPREFIXED = {"nam-004-one-segment", "nam-007-default", "nam-007-kube-prefix", "nam-007-binding-namespace"}
UNSUPPORTED_CASES = ["alias", "anchor", "duplicate-key", "flow-mapping", "tab-indent", "tag"]
LINE = re.compile(r'^naming: (.+?):(\d+): (NAM-\d{3}): (\S+) (\S+) "(.*?)": .+$')
TERM = "zzqterm"


def manifest(kind, name, *body, api="api.kagent.dev/v1alpha3", namespace="uk8s-team-agents"):
    head = [f"apiVersion: {api}", f"kind: {kind}", "metadata:", f"  name: {name}"]
    if namespace is not None:
        head.append(f"  namespace: {namespace}")
    return "\n".join(head + list(body)) + "\n"


class NamingCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = pathlib.Path(holder.name)
        (self.tmp / "home").mkdir()

    def write(self, relpath, text):
        path = self.tmp / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def run_checker(self, *args):
        # Hermetic: no local denylist can be picked up.
        environment = {k: v for k, v in os.environ.items() if k != "APS_DENYLIST"}
        environment["HOME"] = str(self.tmp / "home")
        return subprocess.run(
            [sys.executable, "-B", str(CHECKER), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8", env=environment, timeout=60, cwd=self.tmp,
        )

    def found(self, text, terms=()):
        """(rule, field, line, name) of each finding for one manifest text."""
        path = self.write("case/m.yaml", text)
        return [(f.rule_id, f.field, f.line, f.name) for f in check_naming.check_paths([path], list(terms))]


class FixtureTests(NamingCase):
    def test_every_required_case_exists(self):
        for folder, cases in (("bad", BAD_CASES), ("unsupported", UNSUPPORTED_CASES)):
            self.assertEqual(sorted(p.name for p in (FIXTURES / folder).iterdir()), sorted(cases))
            for case in cases:
                self.assertEqual(sorted(p.name for p in (FIXTURES / folder / case).iterdir()),
                                 ["EXPECT", "manifest.yaml"], case)

    def test_good_tree_is_silent(self):
        result = self.run_checker(FIXTURES / "good")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_bad_cases(self):
        for case in BAD_CASES:
            with self.subTest(case=case):
                rule, fragment = (FIXTURES / "bad" / case / "EXPECT").read_text(encoding="utf-8").splitlines()
                self.assertEqual(rule, case[:7].upper())
                result = self.run_checker(FIXTURES / "bad" / case)
                self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout)
                lines = result.stdout.splitlines()
                rules = [rule, "NAM-010"] if case in ALSO_UNPREFIXED else [rule]
                self.assertEqual([LINE.match(line).group(3) for line in lines], rules, result.stdout)
                self.assertIn(fragment, lines[0])

    def test_unsupported_cases(self):
        for case in UNSUPPORTED_CASES:
            with self.subTest(case=case):
                construct = (FIXTURES / "unsupported" / case / "EXPECT").read_text(encoding="utf-8").strip()
                result = self.run_checker(FIXTURES / "unsupported" / case)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertRegex(result.stderr, rf"^naming: manifest\.yaml:\d+: unsupported YAML: {construct}\n$")

    def test_rule_ids(self):
        self.assertEqual(check_naming.RULE_IDS, tuple(f"NAM-{n:03}" for n in range(1, 12)))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            findings = check_naming.check_paths([FIXTURES / "bad" / case for case in BAD_CASES], None)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual({f.rule_id for f in findings}, set(check_naming.RULE_IDS))


class CliTests(NamingCase):
    def test_several_paths_sorted_with_both_extensions(self):
        bad = manifest("Agent", "uk8s-grafana-evidence")
        for relpath in ("tree/b.yml", "tree/sub/a.yaml", "tree/.git/c.yaml", "tree/d.txt", "one.yaml"):
            self.write(relpath, bad + "---\n" + bad)
        (self.tmp / "tree" / "out.yaml").symlink_to(self.write("outside.yaml", bad))
        (self.tmp / "tree" / "gone.yaml").symlink_to(self.tmp / "absent")
        result = self.run_checker("tree", "one.yaml")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual([LINE.match(line).group(1, 2) for line in result.stdout.splitlines()],
                         [(path, str(line)) for path in ("b.yml", "one.yaml", "sub/a.yaml") for line in (4, 10)])

    def test_errors_exit_2_without_traceback(self):
        self.write("bad.yaml", b"\xff\n")
        self.write("ok.yaml", "a: b\n")
        os.mkfifo(self.tmp / "pipe.yaml")
        for args in ([], ["--bogus", "ok.yaml"], ["--deny", "x", "ok.yaml"], ["absent"], ["bad.yaml"],
                     ["pipe.yaml"], ["--denylist", "absent", "ok.yaml"]):
            with self.subTest(args=args):
                result = self.run_checker(*args)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertRegex(result.stderr, r"^naming: [^\n]+\n$")
        self.write("bom.yaml", b"\xef\xbb\xbf" + manifest("Agent", "uk8s-a-b-agent").replace("\n", "\r\n").encode())
        self.assertEqual(self.run_checker("bom.yaml").returncode, 0)


class YamlTests(NamingCase):
    @staticmethod
    def plain(node):
        if isinstance(node, naming_yaml.Mapping):
            return {key: YamlTests.plain(child) for key, (_, child) in node.entries.items()}
        if isinstance(node, naming_yaml.Sequence):
            return [YamlTests.plain(child) for child in node.items]
        return (node.text, node.line)

    def test_supported_constructs(self):
        text = "\n".join([
            "# comment",                                  # 1
            "---",
            "a: one # trailing",
            'b: "x # y\\t\\x41" # c',
            "c: 'it''s # z'",
            "d:",
            "- e: a & b ?x *y",                            # 7
            "  f: <TEAM_NAMESPACE>",
            "-   g",
            "-",
            "  h: x#y",
            "i: |",                                        # 12
            "  &no *no",
            "\t",
            "  # kept",
            "j: |-",
            "    {x: y}",
            "k: >",
            "  text",
            "l: >- # header comment",                      # 20
            "  text",
            "m: []",
            "n: {}",
            "o: [a, \"b, ]\", '*', ]",
            "p:",
            "q:",
            "    - r",
            "s:",
            "  http://example.com/?a=1",                   # 29
            "...",
            "- second",
        ]) + "\n"
        first, second = naming_yaml.parse(text)
        self.assertEqual(self.plain(first), {
            "a": ("one", 3), "b": ("x # y\tA", 4), "c": ("it's # z", 5),
            "d": [{"e": ("a & b ?x *y", 7), "f": ("<TEAM_NAMESPACE>", 8)}, ("g", 9), {"h": ("x#y", 11)}],
            "i": ("&no *no\n\n# kept", 12), "j": ("{x: y}", 16), "k": ("text", 18), "l": ("text", 20),
            "m": [], "n": {}, "o": [("a", 24), ("b, ]", 24), ("*", 24)], "p": ("", 25), "q": [("r", 27)],
            "s": ("http://example.com/?a=1", 29),
        })
        self.assertEqual(self.plain(second), [("second", 31)])

    def test_refused_constructs(self):
        for text, construct in (
            ("%YAML 1.2\n---\na: b\n", "directive"),
            ("? a\n: b\n", "complex key"),
            ("a: [b,\n  c]\n", "multi-line flow collection"),
            ("a: {\n}\n", "multi-line flow collection"),
            ('a: "b\n  c"\n', "multi-line quoted scalar"),
            ("a: 'b\n", "multi-line quoted scalar"),
            ("a: b\n  c\n", "bad indentation or multi-line plain scalar"),
            ('"a": b\n', "quoted key"),
            ("a:\n  <<: x\n", "merge key"),
            ("a: |+\n  b\n", "block scalar header"),
            ("a: [[b]]\n", "nested flow collection"),
            ("a: [&x b]\n", "anchor"),
            ("a: [b: c]\n", "flow mapping"),
            ("- - a\n", "nested compact sequence"),
            ("--- &x\na: b\n", "anchor"),
            ("a: b: c\n", "colon and space in a plain scalar"),
            ('a: "\\q"\n', "unknown escape"),
            ('a: "b" c\n', "content after a closed value"),
            ("a: b\n- c\n", "content after the document root"),
            ("a: |\n    b\n  c\n", "block scalar indentation"),
            ("-\ta\n", "tab indentation"),
            ("a: b\rc: d\n", "control character"),
            ("".join(" " * n + "a:\n" for n in range(500)), "nesting too deep"),
            ("- " * 5000 + "a\n", "nested compact sequence"),
        ):
            with self.subTest(text=text[:30]):
                with self.assertRaises(naming_yaml.YamlError) as caught:
                    naming_yaml.parse(text)
                self.assertEqual(caught.exception.construct, construct)

    def test_very_long_lines_finish(self):
        long = "x" * 200000
        self.write("long.yaml", manifest("Agent", "eyJ-" * 50000, "spec:", f'  a: "{long}"', f"  b: [{'c,' * 50000}]"))
        result = self.run_checker("long.yaml")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertLess(len(result.stdout), 1000)


class RuleTests(NamingCase):
    def test_agent_template_other_version_and_positions(self):
        text = "---\nkind: x\n---\n" + manifest(
            "AgentTemplate", "uk8s-any-template", "spec:",
            "  plugins:", "    - skills: [uk8s-grafana-triage, uk8s]",
            "  skills:", "    - name: uk8s-grafana-triage",
            "  tools:", "    - mcp:", "        server:", "          name: uk8s-bad-server",
            "        tools: [ok, ok]", api="api.kagent.dev/v9")
        self.assertEqual(self.found(text), [
            ("NAM-004", "spec.plugins[0].skills[1]", 11, "uk8s"),
            ("NAM-010", "spec.plugins[0].skills[1]", 11, "uk8s"),
            ("NAM-004", "spec.skills[0].name", 13, "uk8s-grafana-triage"),
            ("NAM-005", "spec.tools[0].mcp.server.name", 17, "uk8s-bad-server"),
            ("NAM-006", "spec.tools[0].mcp.tools[1]", 18, "ok"),
        ])

    def test_secret_ref_consumers_and_suppression(self):
        body = ("spec:", "  secretRef:", "    name: uk8s-other-key")
        self.assertEqual(self.found(manifest("Thing", "uk8s-my-thing", *body, api="v1")),
                         [("NAM-008", "spec.secretRef.name", 8, "uk8s-other-key")])
        for consumer in ("<NAME>", '""'):  # no consumer to compare with
            self.assertEqual(self.found(manifest("Thing", consumer, *body, api="v1")), [])
        self.assertEqual([f[0] for f in self.found(manifest("Thing", "uk8s-my-thing", "spec:", "  secretRef:",
                                                            "    name: New_Prod", api="v1"))], ["NAM-001"])

    def test_scope_placeholders_and_skipped_documents(self):
        # Out of scope for NAM-003 and NAM-007: only the unprefixed namespace is reported.
        self.assertEqual(self.found(manifest("Agent", "uk8s-x", "spec: wrong", api="example.com/v1",
                                             namespace="default")),
                         [("NAM-010", "metadata.namespace", 5, "default")])
        for text in (
            manifest("Agent", "<NAME>", "spec:", "  template:", "    inline:", "      skills:",
                     "        - name: <SKILL>", "        - name: <SKILL>", namespace="<NS>"),
            manifest("HTTPRoute", "uk8s-a-route", "spec:", "  rules:", "    - backendRefs:", "        - name: <SVC>",
                     api="gateway.networking.k8s.io/v1"),
            "kind: Agent\nmetadata:\n  name: Bad_Name\n",
            "apiVersion: v1\nmetadata:\n  name: Bad_Name\n",
            "- apiVersion: v1\n  kind: Namespace\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.found(text), [])
        self.assertEqual(self.found("apiVersion: api.kagent.dev/v1\nkind: ModelConfig\n"),
                         [("NAM-007", "metadata.namespace", 1, "")])
        self.assertEqual(self.found(manifest("ModelConfig", "uk8s-a-model", namespace='""')),
                         [("NAM-007", "metadata.namespace", 3, "")])
        missing = check_naming.check_paths([FIXTURES / "bad" / "nam-007-missing"], [])
        self.assertEqual([(f.line, f.field, f.name) for f in missing], [(3, "metadata.namespace", "")])


class RedactionTests(NamingCase):
    def setUp(self):
        super().setUp()
        self.denylist = self.write("deny.txt", TERM + "\n")

    def check(self, code, *args):
        result = self.run_checker("--denylist", self.denylist, *args)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        self.assertNotIn(TERM, output.lower())
        self.assertNotIn("Traceback", output)
        return output

    def test_denylisted_name(self):
        self.write("m.yaml", manifest("Agent", f"{TERM}-evidence-agent"))
        self.assertIn('NAM-002: Agent metadata.name "zzqt\u2026"', self.check(1, "m.yaml"))

    def test_term_in_every_echoed_place(self):
        mixed = "ZzqTerm"
        for text in (
            manifest("Agent", f"{mixed}_X"),
            manifest("Agent", "a-b-agent", "spec:", "  template:", "    inline:", "      tools:", "        - mcp:",
                     f"            tools: [{mixed} x]"),
            manifest(mixed, "Bad_Name", api="v1"),
            manifest("Thing", f"{TERM}-thing", f"{mixed}:", "  secretRef:", "    name: other-key", api="v1"),
            manifest("HTTPRoute", "a-route", "spec:", "  rules:", "    - backendRefs:", f"        - name: {mixed}",
                     api="gateway.networking.k8s.io/v1"),
        ):
            with self.subTest(text=text):
                self.write("m.yaml", text)
                self.check(1, "m.yaml")
        self.write(f"{mixed}/{TERM}.yaml", manifest("Agent", "bad"))
        self.check(1, f"{mixed}/{TERM}.yaml")
        self.check(1, ".")
        self.write(f"{mixed}/{TERM}.yaml", f"{TERM}: 1\n{TERM}: 2\n")
        self.assertIn("duplicate key", self.check(2, f"{mixed}/{TERM}.yaml"))
        self.check(2, f"{mixed}/absent")
        self.check(2, f"--{TERM}", "m.yaml")


if __name__ == "__main__":
    unittest.main()
