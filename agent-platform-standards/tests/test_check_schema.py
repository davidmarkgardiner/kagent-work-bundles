"""Tests for tools/check_schema.py, the `schema` check and the vendored CRD schemas (MAN-001)."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "check_schema.py"
BUNDLE = ROOT / "tools" / "check_bundle.py"
FIXTURES = ROOT / "tests" / "fixtures" / "schema"
sys.path.insert(0, str(ROOT / "tools"))

import check_schema  # noqa: E402
import naming_yaml  # noqa: E402

BAD_CASES = """
unknown-kind-sandboxagent unknown-version missing-required unknown-field wrong-type quoted-integer enum
placeholder-enum pattern-posix-class max-items maximum duplicate-set-item substrate-unknown-field
""".split()
LINE = re.compile(r"^schema: (.+?):(\d+): MAN-001: (\S+) (\S+) (\S+): (\S+): (.+)$")
TERM = "zzqterm"
KAGENT = "api.kagent.dev/v1alpha3"
SUBSTRATE = "ate.dev/v1"


def manifest(kind, *body, api=SUBSTRATE, name="demo-pool"):
    return "\n".join([f"apiVersion: {api}", f"kind: {kind}", "metadata:", f"  name: {name}", *body]) + "\n"


def pool(replicas="1", *extra, image="<WORKER_IMAGE>", **options):
    return manifest("WorkerPool", "spec:", f"  replicas: {replicas}", "  sandboxClasses:", "    - name: gvisor",
                    f"  workerImage: {image}", *extra, **options)


def schema_nodes(node):
    yield node
    children = list(node.get("properties", {}).values()) + list(node.get("anyOf", []))
    children += [node[key] for key in ("items", "additionalProperties") if isinstance(node.get(key), dict)]
    for child in children:
        yield from schema_nodes(child)


def vendored(label):
    return json.loads((ROOT / "schemas" / f"{label}-v1.0.1.json").read_text(encoding="utf-8"))


def all_nodes():
    for label in ("kagent", "substrate"):
        for crd in vendored(label)["crds"]:
            for version in crd["versions"]:
                yield from schema_nodes(version["openAPIV3Schema"])


class SchemaCase(unittest.TestCase):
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

    def run_script(self, script, *args, env=None):
        # Hermetic: no local denylist can be picked up.
        environment = {k: v for k, v in os.environ.items() if k != "APS_DENYLIST"}
        environment["HOME"] = str(self.tmp / "home")
        environment.update(env or {})
        return subprocess.run(
            [sys.executable, "-B", str(script), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8", env=environment, timeout=60, cwd=self.tmp,
        )

    def run_checker(self, *args, **options):
        return self.run_script(CHECKER, *args, **options)

    def run_gate(self, root):
        return self.run_script(BUNDLE, "--root", root, "--only", "schema")

    def found(self, text, terms=()):
        """(field, line, reason) of each finding for one manifest text."""
        path = self.write("case/m.yaml", text)
        return [(f.field, f.line, f.reason) for f in check_schema.check_paths([path], list(terms))]


class VendoredSchemaTests(unittest.TestCase):
    def test_kinds_and_provenance(self):
        expected = {
            "kagent": ({"Agent", "AgentTemplate", "EgressPolicy", "Harness", "ModelConfig", "ModelProviderConfig",
                        "RemoteMCPServer", "SandboxTemplate"}, "api.kagent.dev", "v1alpha3"),
            "substrate": ({"CSIDriverConfig", "SandboxConfig", "WorkerPool"}, "ate.dev", "v1"),
        }
        readme = (ROOT / "schemas" / "README.md").read_text(encoding="utf-8")
        for label, (kinds, group, version) in expected.items():
            data = vendored(label)
            self.assertEqual(sorted(crd["kind"] for crd in data["crds"]), sorted(kinds))
            self.assertEqual({(crd["group"], v["name"]) for crd in data["crds"] for v in crd["versions"]},
                             {(group, version)})
            self.assertRegex(data["commit"], r"\A[0-9a-f]{40}\Z")
            self.assertIn(data["commit"], readme)
            self.assertIn(data["transform"], readme)
            self.assertTrue(data["sources"])
            for source in data["sources"]:
                self.assertRegex(source["sha256"], r"\A[0-9a-f]{64}\Z")

    def test_no_schema_node_has_a_description(self):
        self.assertFalse([node for node in all_nodes() if "description" in node])

    def test_every_keyword_and_format_is_known(self):
        handled = check_schema.CHECKED_KEYWORDS | check_schema.IGNORED_KEYWORDS
        for node in all_nodes():
            self.assertLessEqual(set(node), handled)
            if "format" in node:
                self.assertIn(node["format"], check_schema.FORMATS)
            if "type" in node:
                self.assertIn(node["type"], check_schema.TYPES)
            if "x-kubernetes-list-type" in node:
                self.assertIn(node["x-kubernetes-list-type"], check_schema.LIST_TYPES)
            if "additionalProperties" in node:
                self.assertIsInstance(node["additionalProperties"], dict)
            if "items" in node:
                self.assertIsInstance(node["items"], dict)
            self.assertTrue(all(isinstance(entry, str) for entry in node.get("enum", [])))
            if "pattern" in node:
                check_schema.compile_pattern(node["pattern"])


class PatternAndScalarTests(SchemaCase):
    def test_posix_space_class_and_end_anchor(self):
        pattern = check_schema.compile_pattern(r"^[^[:space:]]+$")
        self.assertIsNone(pattern.search("a b"))
        self.assertIsNotNone(pattern.search("ab"))
        self.assertIsNone(pattern.search("ab\n"))

    def test_dollar_inside_a_class_or_escaped_stays_literal(self):
        self.assertIsNotNone(check_schema.compile_pattern(r"^[a$]+$").search("a$"))
        self.assertIsNotNone(check_schema.compile_pattern(r"^[]$]+$").search("]$"))
        self.assertIsNotNone(check_schema.compile_pattern(r"^a\$$").search("a$"))

    def test_other_posix_classes_are_refused(self):
        with self.assertRaises(ValueError):
            check_schema.compile_pattern("^[[:alpha:]]$")

    def test_quoted_flag(self):
        root = naming_yaml.parse("a: x\nb: 'x'\nc: \"x\"\nd: |\n  x\ne: [1, '2', \"3\"]\nf:\n  - \"x\"\n")[0]
        values = {key: node for key, (_, node) in root.entries.items()}
        self.assertEqual([values[key].quoted for key in "abcd"], [False, True, True, False])
        self.assertEqual([item.quoted for item in values["e"].items], [False, True, True])
        self.assertTrue(values["f"].items[0].quoted)
        self.assertEqual([check_schema.kind_of(item) for item in values["e"].items], ["integer", "string", "string"])

    def test_core_schema_types(self):
        cases = {"true": "boolean", "True": "string", "-7": "integer", "0x1A": "string", "1.5": "number",
                 ".5e3": "number", "1e3": "string", "null": "null", "~": "null", "": "null", "yes": "string"}
        for text, kind in cases.items():
            self.assertEqual(check_schema.kind_of(naming_yaml.Scalar(text, 1)), kind, text)


class KeywordTests(SchemaCase):
    def test_trailing_newline_fails_the_pattern(self):
        text = pool("1", "  template:", "    labels:", '      app: "ab\\n"')
        self.assertEqual(self.found(text), [("spec.template.labels.app", 12, "does not match pattern")])

    def test_quoted_value_in_a_flow_sequence_stays_a_string(self):
        schema = {"type": "array", "items": {"type": "integer"}}
        node = naming_yaml.parse('a: [1, "2"]\n')[0].entries["a"][1]
        found = []
        check_schema.validate(node, schema, ("a",), lambda *finding: found.append(finding))
        self.assertEqual(found, [(("a", 1), 1, "expected integer")])

    def test_integers(self):
        self.assertEqual(self.found(pool("9" * 4400)), [("spec.replicas", 6, "integer too large")])
        self.assertEqual(self.found(pool("2147483648")), [("spec.replicas", 6, "outside the int32 range")])
        self.assertEqual(self.found(pool("-1")), [("spec.replicas", 6, "below minimum 0")])
        self.assertEqual(self.found(pool("<REPLICAS>")), [("spec.replicas", 6, "expected integer")])
        self.assertEqual(self.found(pool("")), [("spec.replicas", 6, "expected integer")])

    def test_int_or_string(self):
        for value in ("2", "250m", "<CPU>"):
            text = pool("1", "  template:", "    resources:", "      limits:", f"        cpu: {value}")
            self.assertEqual(self.found(text), [], value)
        for value, reason in (("true", "expected integer or string"), ("lots", "does not match pattern")):
            text = pool("1", "  template:", "    resources:", "      limits:", f"        cpu: {value}")
            self.assertEqual(self.found(text), [("spec.template.resources.limits.cpu", 13, reason)])

    def test_any_of_reports_the_first_branch(self):
        found = []
        schema = {"anyOf": [{"type": "integer"}, {"type": "boolean"}]}
        check_schema.validate(naming_yaml.Scalar("x", 3), schema, (), lambda *finding: found.append(finding))
        self.assertEqual(found, [((), 3, "expected integer")])

    def test_unknown_fields_and_preserved_ones(self):
        agent = ["spec:", "  harnessRef:", "    name: demo", "  template:", "    inline:", "      outputSchema:",
                 "        anything:", "          goes: 1"]
        self.assertEqual(self.found(manifest("Agent", *agent, api=KAGENT)), [])
        harness = ["spec:", "  byo:", "    extra: 1", "  substrate:", "    workerPoolRef: {}", "    snapshotPolicy:",
                   "      location: <LOCATION>"]
        self.assertEqual(self.found(manifest("Harness", *harness, api=KAGENT)),
                         [("spec.byo.extra", 7, "unknown field")])
        self.assertEqual(self.found(pool("1", "surprise: 1")), [("surprise", 10, "unknown field")])

    def test_root_requirements(self):
        self.assertEqual(self.found(manifest("WorkerPool")), [("spec", 1, "required")])
        self.assertEqual(self.found("apiVersion: ate.dev/v1\nkind: CSIDriverConfig\nspec:\n"
                                    "  driverName: <DRIVER>\n  controllerEndpoint: dns://<CONTROLLER>\n"),
                         [("metadata", 1, "required")])


class ScopeTests(SchemaCase):
    def test_in_scope_document_without_a_kind(self):
        text = "apiVersion: ate.dev/v1\nmetadata:\n  name: demo\n"
        self.assertEqual(self.found(text), [("kind", 1, "required")])
        text = "apiVersion: ate.dev/v1\nkind:\n  - WorkerPool\n"
        self.assertEqual(self.found(text), [("kind", 2, "expected string")])

    def test_block_scalar_api_version_is_in_scope(self):
        text = pool().replace("apiVersion: ate.dev/v1", "apiVersion: |-\n  ate.dev/v1")
        text = text.replace("replicas: 1", "replicas: one")
        self.assertEqual(self.found(text), [("spec.replicas", 7, "expected integer")])

    def test_group_without_a_version(self):
        for group in ("ate.dev", "api.kagent.dev"):
            ((field, line, reason),) = self.found(manifest("WorkerPool", api=group))
            self.assertEqual((field, line), ("apiVersion", 1))
            self.assertTrue(reason.startswith("no schema for "), reason)

    def test_other_documents_are_skipped(self):
        for text in (manifest("Agent", "anything: 1", api="other.example/v1"), manifest("Pod", api="v1"),
                     "kind: Agent\n", "- a\n", "just text\n", ""):
            self.assertEqual(self.found(text), [], text)

    def test_missing_name_prints_a_hyphen(self):
        path = self.write("m.yaml", "apiVersion: ate.dev/v1\nkind: Nothing\n")
        result = self.run_checker(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MAN-001: ate.dev/v1 Nothing -: apiVersion: no schema for", result.stdout)


class FixtureTests(SchemaCase):
    def test_every_case_exists(self):
        self.assertEqual(sorted(p.name for p in (FIXTURES / "bad").iterdir()), sorted(BAD_CASES))
        for case in BAD_CASES:
            self.assertEqual(sorted(p.name for p in (FIXTURES / "bad" / case).iterdir()), ["EXPECT", "manifest.yaml"])

    def test_good_fixture_is_silent(self):
        result = self.run_checker(FIXTURES / "good" / "manifests.yaml")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_bad_cases(self):
        for case in BAD_CASES:
            with self.subTest(case=case):
                rule, fragment = (FIXTURES / "bad" / case / "EXPECT").read_text(encoding="utf-8").splitlines()
                self.assertEqual(rule, "MAN-001")
                result = self.run_checker(FIXTURES / "bad" / case)
                self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout)
                lines = result.stdout.splitlines()
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertRegex(lines[0], LINE)
                self.assertIn(fragment, lines[0])

    def test_findings_are_sorted_by_path_then_line(self):
        self.write("tree/b.yaml", pool("one"))
        self.write("tree/a.yml", pool("1", "  privileged: true") + "---\n" + pool("one"))
        result = self.run_checker(self.tmp / "tree")
        self.assertEqual([LINE.match(line).group(1, 2) for line in result.stdout.splitlines()],
                         [("a.yml", "10"), ("a.yml", "17"), ("b.yaml", "6")])


class CliTests(SchemaCase):
    def test_unsupported_yaml_and_unreadable_input(self):
        self.write("bad.yaml", "a: &hidden value\n")
        self.write("latin.yaml", b"a: \xff\n")
        for args, message in (
            (["bad.yaml"], "schema: bad.yaml:1: unsupported YAML: anchor\n"),
            (["latin.yaml"], "schema: latin.yaml: unreadable file (UnicodeDecodeError)\n"),
            (["absent.yaml"], "schema: absent.yaml: unreadable file (FileNotFoundError)\n"),
            ([], "schema: error: bad arguments; usage: check_schema.py PATH...\n"),
            (["--nope=hidden", "bad.yaml"], "schema: error: bad arguments; usage: check_schema.py PATH...\n"),
        ):
            result = self.run_checker(*args)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (2, "", message), args)

    def test_help_says_cel_is_not_evaluated(self):
        result = self.run_checker("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("CEL (x-kubernetes-validations) rules are not evaluated", " ".join(result.stdout.split()))

    def test_directory_without_yaml_is_clean(self):
        (self.tmp / "empty").mkdir()
        self.assertEqual(self.run_checker("empty").returncode, 0)

    def test_missing_schema_file_is_an_error(self):
        shutil.copytree(ROOT / "tools", self.tmp / "copy" / "tools")
        self.write("ok.yaml", "a: 1\n")
        result = self.run_script(self.tmp / "copy" / "tools" / "check_schema.py", "ok.yaml")
        self.assertEqual((result.returncode, result.stderr),
                         (2, "schema: error: cannot load the vendored schema kagent-v1.0.1.json\n"))
        (self.tmp / "root").mkdir()
        gate = self.run_script(self.tmp / "copy" / "tools" / "check_bundle.py", "--root", "root", "--only", "schema")
        self.assertEqual(gate.returncode, 2, gate.stdout)

    def test_echoed_values_are_redacted(self):
        address = ".".join(["10", "20", "30", "40"])
        terms = self.write("terms.txt", TERM + "\n")
        for value in (address, f"{TERM}-secretpart"):
            texts = {
                "name": pool("one", name=value),
                "kind": manifest(value),
                "key": pool("1", f"  {value}: 1"),
                "version": manifest("WorkerPool", api=f"ate.dev/{value}"),
            }
            for where, text in texts.items():
                self.write(f"{where}.yaml", text)
                result = self.run_checker(f"{where}.yaml", env={"APS_DENYLIST": str(terms)})
                self.assertEqual(result.returncode, 1, where)
                self.assertNotIn(value, result.stdout, where)
                self.assertNotIn(TERM, result.stdout, where)
        self.write("value.yaml", pool(f"{TERM}-secretpart"))
        self.assertNotIn("secretpart", self.run_checker("value.yaml").stdout)


class GateTests(SchemaCase):
    def test_bad_fixture_under_templates(self):
        shutil.copytree(FIXTURES / "bad" / "unknown-field", self.tmp / "root" / "templates" / "demo")
        result = self.run_gate(self.tmp / "root")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("schema: templates/demo/manifest.yaml:24: MAN-001: api.kagent.dev/v1alpha3 Agent", result.stdout)
        self.assertIn("spec.serviceAccountName: unknown field", result.stdout)

    def test_no_yaml_passes(self):
        (self.tmp / "root").mkdir()
        self.assertEqual(self.run_gate(self.tmp / "root").returncode, 0)
        self.write("root/templates/README.md", "# Templates\n")
        self.write("root/elsewhere.yaml", pool("one"))
        self.assertEqual(self.run_gate(self.tmp / "root").returncode, 0)

    def test_unsupported_yaml_is_a_finding_and_the_rest_is_checked(self):
        self.write("root/templates/a.yaml", "a: &hidden value\n")
        self.write("root/templates/b.yml", pool("one"))
        self.write("root/templates/c.yaml", pool("one") + "# \0\n")
        result = self.run_gate(self.tmp / "root")
        lines = result.stdout.splitlines()
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertEqual(lines[0], "schema: templates/a.yaml:1: MAN-001: unsupported YAML: anchor")
        self.assertIn("schema: templates/b.yml:6: ", lines[1])
        self.assertIn("schema: templates/c.yaml:10: MAN-001: unsupported YAML: control character", lines[2])
        self.assertNotIn("hidden", result.stdout)

    def test_unreadable_yaml_is_an_error(self):
        self.write("root/templates/a.yaml", b"a: \xff\n")
        self.assertEqual(self.run_gate(self.tmp / "root").returncode, 2)

    def test_links_never_leave_the_root_silently(self):
        self.write("outside/secret.yaml", pool("outsidecontent", name="outsidecontent"))
        self.write("root/inside/pool.yaml", pool("one"))
        templates = self.tmp / "root" / "templates"
        templates.mkdir()
        (templates / "out.yaml").symlink_to(self.tmp / "outside" / "secret.yaml")
        (templates / "broken.yml").symlink_to(self.tmp / "root" / "absent")
        (templates / "folder").symlink_to(self.tmp / "outside", target_is_directory=True)
        (templates / "in.yaml").symlink_to(self.tmp / "root" / "inside" / "pool.yaml")
        os.mkfifo(templates / "pipe.yaml")
        result = self.run_gate(self.tmp / "root")
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertNotIn("outsidecontent", result.stdout)
        for name in ("out.yaml", "broken.yml", "folder", "pipe.yaml"):
            self.assertIn(f"schema: templates/{name}:1: MAN-001: not validated: ", result.stdout)
        self.assertIn("schema: templates/in.yaml:6: MAN-001: ate.dev/v1", result.stdout)

    def test_templates_itself_a_link(self):
        self.write("root/real/pool.yaml", pool())
        (self.tmp / "root" / "templates").symlink_to(self.tmp / "root" / "real", target_is_directory=True)
        result = self.run_gate(self.tmp / "root")
        self.assertEqual(result.returncode, 1)
        self.assertIn("schema: templates:1: MAN-001: not validated: ", result.stdout)

    def test_default_run_includes_schema(self):
        self.write("root/templates/a.yaml", pool("one"))
        result = self.run_script(BUNDLE, "--root", self.tmp / "root")
        self.assertIn("schema: templates/a.yaml:6: MAN-001: ", result.stdout)


if __name__ == "__main__":
    unittest.main()
