"""s7: the uk8s- resource prefix (A1), the gateway DNS template (A2) and their provenance (A4)."""

import datetime
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402
import check_naming  # noqa: E402
import naming_yaml  # noqa: E402

CHECKER = ROOT / "tools" / "check_naming.py"
BUNDLE = ROOT / "tools" / "check_bundle.py"
FIXTURES = ROOT / "tests" / "fixtures" / "naming"
KAGENT = "api.kagent.dev/v1alpha3"
GATEWAY = "gateway.networking.k8s.io/v1"
DNS = "uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>"
TERM = "zzqterm"


def document(kind, name="uk8s-probe-thing", *body, api=KAGENT, namespace="uk8s-team-agents"):
    head = [f"apiVersion: {api}", f"kind: {kind}", "metadata:", f"  name: {name}"]
    if namespace is not None:
        head.append(f"  namespace: {namespace}")
    return "\n".join(head + list(body)) + "\n"


def block(text):
    """Indented lines of a YAML fragment, as the body of a document."""
    return text.strip("\n").split("\n")


class Case(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = pathlib.Path(os.path.realpath(holder.name))
        (self.tmp / "home").mkdir()

    def write(self, relpath, text):
        path = self.tmp / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def found(self, text, terms=()):
        """(rule, field, name) of each finding for one manifest text."""
        path = self.write("case/m.yaml", text)
        return [(f.rule_id, f.field, f.name) for f in check_naming.check_paths([path], list(terms))]

    def run_script(self, script, *args):
        environment = {key: value for key, value in os.environ.items() if key != "APS_DENYLIST"}
        environment["HOME"] = str(self.tmp / "home")
        return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], capture_output=True, text=True,
                              encoding="utf-8", env=environment, timeout=60, cwd=self.tmp)


class PrefixTests(Case):
    def test_prefix_predicate(self):
        for good in ("uk8s-a", "uk8s-support-triage", "uk8s-team-purpose"):
            self.assertTrue(check_naming.has_prefix(good), good)
        for bad in ("uk8s", "uk8s-", "uk8sfoo", "uk8s_x", "UK8S-a", "Uk8s-a", "uk8-a", "xuk8s-a", "a-uk8s-b", ""):
            self.assertFalse(check_naming.has_prefix(bad), bad)

    def test_prefix_every_resource_category(self):
        for kind, api, namespace in (
            ("Agent", KAGENT, "uk8s-a"), ("AgentTemplate", KAGENT, "uk8s-a"), ("RemoteMCPServer", KAGENT, "uk8s-a"),
            ("ModelConfig", KAGENT, "uk8s-a"), ("Harness", KAGENT, "uk8s-a"), ("EgressPolicy", KAGENT, "uk8s-a"),
            ("WorkerPool", "ate.dev/v1", "uk8s-a"), ("Gateway", GATEWAY, "uk8s-a"), ("HTTPRoute", GATEWAY, "uk8s-a"),
            ("NetworkPolicy", "networking.k8s.io/v1", "uk8s-a"), ("Namespace", "v1", None),
            ("AuthorizationPolicy", "security.istio.io/v1", "uk8s-a"),
            ("PeerAuthentication", "security.istio.io/v1", "uk8s-a"), ("ConfigMap", "v1", "uk8s-a"),
        ):
            with self.subTest(kind=kind):
                name = {"Agent": "grafana-evidence-agent", "RemoteMCPServer": "grafana-observability-mcp",
                        "HTTPRoute": "grafana-evidence-route"}.get(kind, "grafana-thing")
                self.assertEqual(self.found(document(kind, name, api=api, namespace=namespace)),
                                 [("NAM-010", "metadata.name", name)])
                self.assertEqual(self.found(document(kind, f"uk8s-{name}", api=api, namespace=namespace)), [])
                if namespace:
                    self.assertEqual(self.found(document(kind, f"uk8s-{name}", api=api, namespace="team-agents")),
                                     [("NAM-010", "metadata.namespace", "team-agents")])

    def test_prefix_skill_and_tool_server_references(self):
        body = block("""
spec:
  skills:
    - name: incident-evidence
  plugins:
    - skills: [alert-triage]
  tools:
    - mcp:
        server:
          name: observability-tools-mcp
          namespace: observability-agents
        tools: [list_datasources, admin.tools.list]
""")
        self.assertEqual(self.found(document("AgentTemplate", "uk8s-template", *body)), [
            ("NAM-010", "spec.skills[0].name", "incident-evidence"),
            ("NAM-010", "spec.plugins[0].skills[0]", "alert-triage"),
            ("NAM-010", "spec.tools[0].mcp.server.name", "observability-tools-mcp"),
            ("NAM-010", "spec.tools[0].mcp.server.namespace", "observability-agents"),
        ])

    def assert_references(self, template, fields):
        """Each "@" value in the template is checked at the field, its namespace too."""
        good = template.replace("@name", "uk8s-target").replace("@space", "uk8s-other")
        self.assertEqual(self.found(good), [])
        bad = template.replace("@name", "target").replace("@space", "other")
        expected = []
        for field in fields:
            expected += [("NAM-010", f"{field}.name", "target"), ("NAM-010", f"{field}.namespace", "other")]
        self.assertEqual(self.found(bad), expected)
        placeholder = template.replace("@name", "<TARGET>").replace("@space", "<SPACE>")
        self.assertEqual(self.found(placeholder), [])
        reserved = template.replace("@name", "uk8s-target").replace("@space", "kube-system")
        self.assertEqual([entry[0] for entry in self.found(reserved)], ["NAM-007", "NAM-010"] * len(fields))
        invalid = template.replace("@name", "Target").replace("@space", "uk8s-other")
        self.assertEqual(self.found(invalid), [("NAM-001", f"{field}.name", "Target") for field in fields])

    def test_prefix_agent_and_harness_references(self):
        for key, field in (("harnessRef:\n    ", "spec.harnessRef"),
                           ("template:\n    ref:\n      ", "spec.template.ref")):
            indent = " " * (len(key.rsplit("\n", 1)[1]))
            body = block(f"spec:\n  {key}name: @name\n{indent}namespace: @space")
            with self.subTest(field=field):
                self.assert_references(document("Agent", "uk8s-a-b-agent", *body), [field])
        body = block("spec:\n  substrate:\n    workerPoolRef:\n      name: @name\n      namespace: @space")
        self.assert_references(document("Harness", "uk8s-harness", *body), ["spec.substrate.workerPoolRef"])

    def test_prefix_template_references(self):
        inner = ("modelConfig:\n  name: @name\n  namespace: @space\ntools:\n  - subAgent:\n      name: helper\n"
                 "      templateRef:\n        name: @name\n        namespace: @space")
        for kind, opening, indent, base in (
            ("Agent", "spec:\n  template:\n    inline:\n", " " * 6, "spec.template.inline"),
            ("AgentTemplate", "spec:\n", " " * 2, "spec"),
        ):
            body = block(opening + "\n".join(indent + line for line in inner.split("\n")))
            name = "uk8s-a-b-agent" if kind == "Agent" else "uk8s-template"
            with self.subTest(kind=kind):
                self.assert_references(document(kind, name, *body),
                                       [f"{base}.modelConfig", f"{base}.tools[0].subAgent.templateRef"])

    def route(self, section, extra=""):
        entry = f"name: @name\nnamespace: @space{extra}".split("\n")
        if section == "backendRefs":
            lines = ["spec:", "  rules:", "    - backendRefs:", "        - " + entry[0]]
            lines += ["          " + line for line in entry[1:]]
            lines += ["        - name: <OTHER_BACKEND>"]  # two backends, so NAM-009 asks for no prefix
        else:
            lines = ["spec:", "  parentRefs:", "    - " + entry[0]] + ["      " + line for line in entry[1:]]
        return document("HTTPRoute", "uk8s-observability-route", *lines, api=GATEWAY)

    def test_prefix_route_backends(self):
        field = ["spec.rules[0].backendRefs[0]"]
        for extra in ("", "\nkind: Service", '\ngroup: ""\nkind: Service', "\ngroup: api.kagent.dev\nkind: Agent"):
            with self.subTest(extra=extra):
                self.assert_references(self.route("backendRefs", extra), field)
        for extra in ("\nkind: Backend", "\ngroup: example.com\nkind: Service",
                      "\ngroup: agentgateway.dev\nkind: AgentgatewayBackend"):
            with self.subTest(external=extra):
                external = self.route("backendRefs", extra).replace("@name", "Vendor_Name").replace("@space", "other")
                self.assertEqual(self.found(external), [])

    def test_prefix_route_parents(self):
        for extra in ("", "\nkind: Gateway", "\ngroup: gateway.networking.k8s.io\nkind: Gateway"):
            with self.subTest(extra=extra):
                self.assert_references(self.route("parentRefs", extra), ["spec.parentRefs[0]"])
        for extra in ("\nkind: Service", '\ngroup: ""', "\ngroup: example.com\nkind: Gateway"):
            with self.subTest(external=extra):
                external = self.route("parentRefs", extra).replace("@name", "Vendor_Name").replace("@space", "other")
                self.assertEqual(self.found(external), [])

    def gateway(self, ref, name="uk8s-agent-gateway"):
        lines = ["spec:", "  listeners:", "    - name: https", "      tls:", "        certificateRefs:"]
        entry = ref.split("\n")
        lines += ["          - " + entry[0]] + ["            " + line for line in entry[1:]]
        return document("Gateway", name, *lines, api=GATEWAY)

    def test_prefix_gateway_certificate_references(self):
        field = "spec.listeners[0].tls.certificateRefs[0]"
        for extra in ("", "\nkind: Secret", '\ngroup: ""\nkind: Secret'):
            with self.subTest(extra=extra):
                good = self.gateway("name: uk8s-agent-gateway-tls\nnamespace: uk8s-certs" + extra)
                self.assertEqual(self.found(good), [])
                self.assertEqual(self.found(self.gateway("name: tls-cert\nnamespace: certs" + extra)), [
                    ("NAM-008", f"{field}.name", "tls-cert"), ("NAM-010", f"{field}.name", "tls-cert"),
                    ("NAM-010", f"{field}.namespace", "certs")])
        for extra in ("\nkind: ConfigMap", "\ngroup: example.com\nkind: Secret"):
            self.assertEqual(self.found(self.gateway("name: Vendor_Name" + extra)), [])
        self.assertEqual(self.found(self.gateway("name: <CERTIFICATE_SECRET_NAME>")), [])
        # Gateway is not required to set a namespace.
        self.assertEqual(self.found(document("Gateway", "uk8s-agent-gateway", api=GATEWAY, namespace=None)), [])

    def test_prefix_secret_references_without_a_consumer(self):
        body = ("spec:", "  secretRef:", "    name: other-key")
        for consumer in ("<NAME>", '""'):
            with self.subTest(consumer=consumer):
                self.assertEqual(self.found(document("Thing", consumer, *body, api="v1")),
                                 [("NAM-010", "spec.secretRef.name", "other-key")])
        absent = "apiVersion: v1\nkind: Thing\nspec:\n  secretRef:\n    name: other-key\n"
        self.assertEqual(self.found(absent), [("NAM-010", "spec.secretRef.name", "other-key")])
        placeholder = document("Thing", "uk8s-my-thing", "spec:", "  secretRef:", "    name: <SECRET_NAME>", api="v1")
        self.assertEqual(self.found(placeholder), [])

    def test_prefix_value_reached_by_two_selectors_is_reported_once(self):
        body = block("""
spec:
  listeners:
    - tls:
        certificateRefs:
          - name: agent-gateway-tls
            type: Secret
""")
        found = self.found(document("Gateway", "<NAME>", *body, api=GATEWAY))
        self.assertEqual([entry[0] for entry in found], ["NAM-010"])

    def test_prefix_lookalikes_syntax_and_role_words(self):
        for name, rules in (("uk8s", ["NAM-010"]), ("uk8sfoo", ["NAM-010"]), ("xuk8s-a", ["NAM-010"]),
                            ("uk8s_x", ["NAM-001"]), ("uk8s-", ["NAM-001"]), ("UK8S-thing", ["NAM-001"]),
                            ("Uk8s-thing", ["NAM-001"]), ("uk8s-thing", []), ("uk8s-agent", []), ("uk8s-route", [])):
            with self.subTest(name=name):
                self.assertEqual([f[0] for f in self.found(document("ConfigMap", name, api="v1"))], rules)
        for kind, name, api, rule in (("Agent", "uk8s-agent", KAGENT, "NAM-003"),
                                      ("RemoteMCPServer", "uk8s-mcp", KAGENT, "NAM-005"),
                                      ("HTTPRoute", "uk8s-route", GATEWAY, "NAM-009")):
            with self.subTest(role=name):
                self.assertEqual(self.found(document(kind, name, api=api)), [(rule, "metadata.name", name)])
                self.assertEqual(self.found(document(kind, name.replace("uk8s-", "uk8s-x-"), api=api)), [])

    def test_prefix_keeps_the_other_safeguards(self):
        duplicate = block("spec:\n  skills:\n    - name: uk8s-triage\n    - name: uk8s-triage\n  tools:\n"
                          "    - mcp:\n        tools: [get, get]")
        self.assertEqual([f[0] for f in self.found(document("AgentTemplate", "uk8s-template", *duplicate))],
                         ["NAM-004", "NAM-006"])
        route = block("spec:\n  rules:\n    - backendRefs:\n        - name: uk8s-evidence-agent")
        self.assertEqual([f[0] for f in self.found(document("HTTPRoute", "uk8s-billing-route", *route, api=GATEWAY))],
                         ["NAM-009"])
        self.assertEqual(self.found(document("HTTPRoute", "uk8s-evidence-agent-route", *route, api=GATEWAY)), [])
        consumer = ("spec:", "  secretRef:", "    name: uk8s-shared-token")
        self.assertEqual([f[0] for f in self.found(document("Thing", "uk8s-my-thing", *consumer, api="v1"))],
                         ["NAM-008"])
        self.assertEqual([f[0] for f in self.found(document("ConfigMap", "uk8s-thing-prod", api="v1"))], ["NAM-002"])
        path = self.write("anchor/m.yaml", "apiVersion: &v v1\nkind: ConfigMap\n")
        self.assertEqual(self.run_script(CHECKER, path).returncode, 2)

    def test_prefix_denylisted_value_is_redacted(self):
        denylist = self.write("deny.txt", TERM + "\n")
        self.write("m.yaml", document("ConfigMap", f"{TERM}-thing", api="v1"))
        result = self.run_script(CHECKER, "--denylist", denylist, "m.yaml")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("NAM-010", result.stdout)
        self.assertIn("NAM-002", result.stdout)
        self.assertNotIn(TERM, result.stdout.lower())

    def test_prefix_fixtures_through_the_cli_and_the_gate(self):
        cases = sorted((FIXTURES / "bad").glob("nam-010-*"))
        self.assertGreaterEqual(len(cases), 4)
        for case in cases:
            with self.subTest(case=case.name):
                expected = (case / "EXPECT").read_text(encoding="utf-8").splitlines()[1]
                result = self.run_script(CHECKER, case)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
                self.assertIn(expected, result.stdout)
                self.assertNotIn("NAM-001", result.stdout)
                root = self.tmp / case.name
                self.write(f"{case.name}/deploy/manifest.yaml", (case / "manifest.yaml").read_text(encoding="utf-8"))
                gate = self.run_script(BUNDLE, "--root", root, "--only", "naming")
                self.assertEqual(gate.returncode, 1, gate.stderr)
                self.assertIn("naming: deploy/" + expected, gate.stdout)

    def skill(self, directory, name, root="tree"):
        return self.write(f"{root}/examples/gitops/skills/{directory}/SKILL.md",
                          f"---\nname: {name}\ndescription: Does it; use when asked.\n---\n\n# Skill\n")

    def test_prefix_gitops_skills_through_the_cli_and_the_gate(self):
        self.skill("uk8s-good-skill", "uk8s-good-skill")
        self.skill("unreferenced-skill", "unreferenced-skill")  # nothing refers to it
        self.skill("Bad_Dir", "uk8s-good-name")
        self.skill("uk8s-placeholder", "<SKILL_NAME>")
        self.write("tree/skills/bundle-skill/SKILL.md", "---\nname: bundle-skill\n---\n")  # REP-001, not NAM
        base = "examples/gitops/skills"
        expected = [
            (f"{base}/Bad_Dir/SKILL.md:1", "NAM-001", 'Skill directory "Bad_Dir"'),
            (f"{base}/uk8s-placeholder/SKILL.md:2", "NAM-001", 'Skill name "<SKILL_NAME>"'),
            (f"{base}/unreferenced-skill/SKILL.md:1", "NAM-010", 'Skill directory "unreferenced-skill"'),
            (f"{base}/unreferenced-skill/SKILL.md:2", "NAM-010", 'Skill name "unreferenced-skill"'),
        ]
        for result in (self.run_script(CHECKER, "tree"),
                       self.run_script(BUNDLE, "--root", self.tmp / "tree", "--only", "naming")):
            with self.subTest(args=result.args[2]):
                self.assertEqual(result.returncode, 1, result.stderr)
                lines = [line for line in result.stdout.splitlines() if line.startswith("naming: ")]
                self.assertEqual(len(lines), len(expected), result.stdout)
                for line, (place, rule, subject) in zip(lines, expected):
                    self.assertTrue(line.startswith(f"naming: {place}: {rule}: {subject}: "), line)
        one = self.run_script(CHECKER, f"tree/{base}/unreferenced-skill/SKILL.md")
        self.assertEqual((one.returncode, len(one.stdout.splitlines())), (1, 2), one.stdout + one.stderr)
        inside = self.run_script(CHECKER, self.tmp / "tree" / base / "unreferenced-skill")
        self.assertIn("naming: SKILL.md:2: NAM-010: ", inside.stdout)

    def test_prefix_gitops_skill_safeguards(self):
        denylist = self.write("deny.txt", TERM + "\n")
        self.skill(f"{TERM}-skill", f"{TERM}-skill")
        for result in (self.run_script(CHECKER, "--denylist", denylist, "tree"),
                       self.run_script(BUNDLE, "--root", self.tmp / "tree", "--only", "naming",
                                       "--denylist", denylist)):
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("NAM-010", result.stdout)
            self.assertNotIn(TERM, result.stdout.lower())
        # A link that leaves the walked directory is never opened; a missing front matter still checks the directory.
        outside = self.write("outside.md", "---\nname: outside-secret\n---\n")
        folder = self.tmp / "linked/examples/gitops/skills/uk8s-linked"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").symlink_to(outside)
        for result in (self.run_script(CHECKER, "linked"),
                       self.run_script(BUNDLE, "--root", self.tmp / "linked", "--only", "naming")):
            self.assertNotIn("outside-secret", result.stdout)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # A broken, looping or directory link stays inside the root and is skipped, not an error.
        for number, target in enumerate(("missing.md", "SKILL.md", ".")):
            folder = self.tmp / f"broken{number}/examples/gitops/skills/uk8s-broken"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").symlink_to(target)
            for result in (self.run_script(CHECKER, f"broken{number}"),
                           self.run_script(BUNDLE, "--root", self.tmp / f"broken{number}", "--only", "naming")):
                with self.subTest(target=target, args=result.args[2]):
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.write("plain/examples/gitops/skills/plain-dir/SKILL.md", "No front matter.\n")
        result = self.run_script(CHECKER, "plain")
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
        self.assertIn('Skill directory "plain-dir"', result.stdout)
        (self.tmp / "plain/examples/gitops/skills/plain-dir/SKILL.md").write_bytes(b"\xff\n")
        self.assertEqual(self.run_script(CHECKER, "plain").returncode, 2)

    def test_prefix_walk_skips_worktrees(self):
        self.skill("unprefixed-skill", "unprefixed-skill")
        self.skill("unprefixed-skill", "unprefixed-skill", root="tree/.worktrees/job")
        self.write("tree/deploy/.worktrees/other/m.yaml", document("ConfigMap", "unprefixed", api="v1"))
        expected = ["examples/gitops/skills/unprefixed-skill/SKILL.md"] * 2
        # The current checkout, then a walked root that itself lives under .worktrees.
        for root in ("tree", "tree/.worktrees/job"):
            with self.subTest(root=root):
                result = self.run_script(CHECKER, root)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual([line.split(":")[1].strip() for line in result.stdout.splitlines()], expected,
                                 result.stdout)

    def test_prefix_skill_discovery_is_for_the_naming_check_only(self):
        # The schema check shares the directory walk; a SKILL.md is not YAML and must not reach its parser.
        skill = self.skill("unprefixed-skill", "unprefixed-skill")
        skill.write_text(skill.read_text(encoding="utf-8") + "\n# Title\n\nProse: with a colon.\n- item\n",
                         encoding="utf-8")
        manifest = self.write("tree/examples/gitops/agents/a/m.yaml", document("ConfigMap", "uk8s-settings", api="v1"))
        schema = ROOT / "tools" / "check_schema.py"
        for root in ("tree", "tree/examples/gitops", ROOT / "examples" / "gitops"):
            with self.subTest(root=str(root)):
                result = self.run_script(schema, root)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        manifest.write_text(document("Agent", "uk8s-a-b-agent", "spec:", "  unknownField: x"), encoding="utf-8")
        result = self.run_script(schema, "tree")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("schema: examples/gitops/agents/a/m.yaml:", result.stdout)
        result = self.run_script(CHECKER, "tree")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("naming: examples/gitops/skills/unprefixed-skill/SKILL.md:2: NAM-010: ", result.stdout)

    def test_prefix_committed_material_is_clean(self):
        paths = [ROOT / "naming" / "examples", ROOT / "templates" / "agent", ROOT / "examples" / "gitops",
                 FIXTURES / "good"]
        self.assertEqual(check_naming.check_paths(paths, []), [])


class GatewayDnsTests(Case):
    def listener(self, value):
        lines = ["spec:", "  listeners:", "    - name: https"]
        if value is not None:
            lines += f"      hostname:{value}".split("\n")
        return document("Gateway", "uk8s-agent-gateway", *lines, api=GATEWAY)

    def route(self, value):
        lines = ["spec:"] + ([] if value is None else f"  hostnames:{value}".split("\n"))
        lines += ["  rules: []"]
        return document("HTTPRoute", "uk8s-observability-route", *lines, api=GATEWAY)

    def assert_dns(self, text, field, line):
        path = self.write("dns/m.yaml", text)
        found = check_naming.check_paths([path], [])
        self.assertEqual([(f.rule_id, f.field, f.line) for f in found], [("NAM-011", field, line)], text)
        self.assertIn(DNS, found[0].reason)

    def test_gateway_dns_accepts_the_literal_plain_and_quoted(self):
        for value in (DNS, f'"{DNS}"', f"'{DNS}'"):
            with self.subTest(value=value):
                self.assertEqual(self.found(self.listener(f" {value}")), [])
                self.assertEqual(self.found(self.route(f"\n    - {value}")), [])
                self.assertEqual(self.found(self.route(f" [{value}]")), [])

    def test_gateway_dns_rejects_other_listener_values(self):
        field = "spec.listeners[0].hostname"
        for value, line in ((" <ENV>.<GATEWAY_DNS_SUFFIX>", 9), (" uk8s-<ENV>", 9), (" <HOSTNAME>", 9),
                            (' "*.<GATEWAY_DNS_SUFFIX>"', 9), (" uk8s-dev.<GATEWAY_DNS_SUFFIX>", 9),
                            (f" {DNS}.", 9), (" Uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>", 9), ('  ""', 9), ("", 9),
                            (f" |-\n        {DNS}", 9), (f" >\n        {DNS}", 9), (f" [{DNS}]", 9),
                            (f"\n        - {DNS}", 10), ("\n        name: x", 10)):
            with self.subTest(value=value):
                self.assert_dns(self.listener(value), field, line)

    def test_gateway_dns_rejects_other_route_values(self):
        for value in ("<ENV>.<GATEWAY_DNS_SUFFIX>", "uk8s-<ENV>", "<HOSTNAME>", '"*.<GATEWAY_DNS_SUFFIX>"',
                      "uk8s-prod.<GATEWAY_DNS_SUFFIX>", '""'):
            with self.subTest(value=value):
                self.assert_dns(self.route(f"\n    - {DNS}\n    - {value}"), "spec.hostnames[1]", 9)
        for value in (" |-\n    - x", f"\n    - |-\n      {DNS}", "\n    - name: x", f"\n    - [{DNS}]"):
            with self.subTest(value=value):
                found = self.found(self.route(value))
                self.assertEqual([f[0] for f in found], ["NAM-011"], found)
        for value in (f" {DNS}", "", ' ""', "\n    name: x"):  # not a list
            with self.subTest(value=value):
                self.assertEqual([f[:2] for f in self.found(self.route(value))], [("NAM-011", "spec.hostnames")])

    def test_gateway_dns_omission_is_silent(self):
        for text in (self.listener(None), self.route(None), self.route(" []")):
            self.assertEqual(self.found(text), [])

    def test_gateway_dns_scope(self):
        other = self.listener(" example").replace(GATEWAY, "example.com/v1")
        self.assertEqual(self.found(other), [])
        self.assertEqual([f[0] for f in self.found(self.listener(" other").replace("/v1\n", "/v1beta1\n"))],
                         ["NAM-011"])
        # The template is for hostnames only: resource names still reject environment words and the literal.
        for name, rule in (("uk8s-dev-gateway", "NAM-002"), (DNS, "NAM-001")):
            self.assertEqual([f[0] for f in self.found(document("Gateway", name, api=GATEWAY))], [rule])

    def test_gateway_dns_rejected_value_is_only_previewed(self):
        denylist = self.write("deny.txt", TERM + "\n")
        host = "agents-zzz.example.org"
        self.write("m.yaml", self.listener(f" {host}") + "---\n" + self.route(f"\n    - {TERM}.example.org"))
        result = self.run_script(CHECKER, "--denylist", denylist, "m.yaml")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.count("NAM-011"), 2, result.stdout)
        self.assertNotIn(host, result.stdout)
        self.assertNotIn(TERM, result.stdout.lower())

    def test_gateway_dns_fixtures_through_the_cli_and_the_gate(self):
        self.assertEqual(self.run_script(CHECKER, FIXTURES / "good" / "gateway.yaml").stdout, "")
        self.assertEqual(self.run_script(CHECKER, ROOT / "naming" / "examples" / "routes.yaml").stdout, "")
        cases = sorted((FIXTURES / "bad").glob("nam-011-*"))
        self.assertEqual(len(cases), 2)
        for case in cases:
            with self.subTest(case=case.name):
                expected = (case / "EXPECT").read_text(encoding="utf-8").splitlines()[1]
                self.assertIn(expected, self.run_script(CHECKER, case).stdout)
                self.write(f"{case.name}/deploy/manifest.yaml", (case / "manifest.yaml").read_text(encoding="utf-8"))
                gate = self.run_script(BUNDLE, "--root", self.tmp / case.name, "--only", "naming")
                self.assertEqual(gate.returncode, 1, gate.stderr)
                self.assertIn("naming: deploy/" + expected, gate.stdout)


# ------------------------------------------------------------------- provenance

DECISIONS = ROOT / "docs" / "DECISIONS.md"
CONVENTION = ROOT / "naming" / "CONVENTION.md"
HEADING = "## s7: Platform name prefix and gateway DNS template"
FIELDS = ("Choice", "Reason", "Source (URL)", "Version or commit", "Checked", "Status", "Specialist")
CHECKED = "2026-11-27"
REPO = "https://github.com/"
DRAFT = "https://example.org/source-bundles/tree/385716a18a31/agent-platform-naming-plan"
K8S = "https://kubernetes.io/docs/concepts/"
NAMES = K8S + "overview/working-with-objects/names/"
NAMESPACES = K8S + "overview/working-with-objects/namespaces/"
SECRETS = K8S + "security/secrets-good-practices/"
SKILLS = "https://agentskills.io/specification"
KAGENT_API = REPO + "kagent-dev/kagent/tree/v1.0.1/go/api/v1alpha3"
GATEWAY_TYPES = REPO + "kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/gateway_types.go"
ROUTE_TYPES = REPO + "kubernetes-sigs/gateway-api/blob/v1.7.0/apis/v1/httproute_types.go"
RFC = "https://www.rfc-editor.org/rfc/rfc1123#section-2.1"
PEER_API = REPO + "istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto"
PEER_APPLIER = REPO + "istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go"
# source ID -> (URL, version, commit or edition)
SOURCES = {
    "N-draft": (DRAFT, "commit 385716a18a31"),
    "N-names": (NAMES, "kubernetes/website commit 61712ddb6196 (v1.37 docs)"),
    "N-namespaces": (NAMESPACES, "kubernetes/website commit 61712ddb6196 (v1.37 docs)"),
    "N-skills": (SKILLS, "commit 83021e2be457"),
    "N-kagent": (KAGENT_API, "tag v1.0.1"),
    "N-substrate": (REPO + "agent-substrate/substrate/releases/tag/v1.0.1", "tag v1.0.1"),
    "N-gateway": (GATEWAY_TYPES, "tag v1.7.0"),
    "N-httproute": (ROUTE_TYPES, "tag v1.7.0"),
    "N-rfc1123": (RFC, "edition October 1989"),
    "N-secrets": (SECRETS, "kubernetes/website commit 61712ddb6196 (v1.37 docs)"),
    "N-mcp": ("https://modelcontextprotocol.io/specification/2026-07-28/server/tools", "version 2026-07-28"),
    "N-peer": ("https://istio.io/v1.31/docs/reference/config/security/peer_authentication/",
               "version 1.31 (pin 1.31.4)"),
    "N-peer-api": (PEER_API + "#L135-L141", "tag 1.31.4"),
    "N-peer-applier": (PEER_APPLIER + "#L369-L407", "tag 1.31.4"),
    "N-peer-scope": (PEER_API + "#L141-L146", "tag 1.31.4"),
    "N-peer-oldest": (PEER_APPLIER + "#L406-L420", "tag 1.31.4"),
}
# (start of the choice, source IDs, specialist), in table order
ROWS = [
    ("Platform names start with `uk8s-`", "N-draft N-names N-skills", "GitOps and naming"),
    ("A declared gateway hostname", "N-gateway N-httproute N-rfc1123", "kagent, Substrate and agentgateway"),
    ("Typed reference fields only", "N-kagent N-substrate N-gateway N-httproute",
     "kagent, Substrate and agentgateway"),
    ("Gateway listener certificateRefs", "N-gateway N-secrets", "Kubernetes security and encryption"),
    ("Keep the purpose suffixes", "N-draft N-names N-namespaces", "GitOps and naming"),
    ("GitOps skill directories", "N-skills", "Agent-friendly repository"),
    ("Rename identifiers only", "N-mcp N-peer N-peer-api N-peer-applier N-peer-scope N-peer-oldest", "Istio and mesh"),
]
# The rules s7 adds or changes: (status, specialist, text the Source must hold)
RULES = {
    "NAM-001": ("upstream-recommended, work-unverified", "GitOps and naming",
                (NAMES, "61712ddb6196", SKILLS, "83021e2be457", KAGENT_API, GATEWAY_TYPES, ROUTE_TYPES, "v1.7.0")),
    "NAM-002": ("work-unverified", "GitOps and naming", (DRAFT, "385716a18a31")),
    "NAM-003": ("work-unverified", "kagent, Substrate and agentgateway", (DRAFT, KAGENT_API, "v1.0.1")),
    "NAM-004": ("upstream-recommended, work-unverified", "Agent-friendly repository",
                (SKILLS, "83021e2be457", DRAFT, KAGENT_API, "v1.0.1")),
    "NAM-005": ("work-unverified", "kagent, Substrate and agentgateway", (DRAFT, KAGENT_API, "v1.0.1")),
    "NAM-007": ("upstream-recommended, work-unverified", "Kubernetes security and encryption",
                (NAMESPACES, "61712ddb6196", KAGENT_API, GATEWAY_TYPES, ROUTE_TYPES, "v1.7.0")),
    "NAM-008": ("work-unverified", "Kubernetes security and encryption",
                (SECRETS, "61712ddb6196", KAGENT_API, GATEWAY_TYPES, "v1.7.0")),
    "NAM-009": ("work-unverified", "kagent, Substrate and agentgateway",
                (DRAFT, "385716a18a31", GATEWAY_TYPES, ROUTE_TYPES, "v1.7.0")),
    "NAM-010": ("work-unverified", "GitOps and naming",
                ("David's s7 direction of 2026-11-27", "a local decision", DRAFT, NAMES, "61712ddb6196", SKILLS,
                 "83021e2be457", KAGENT_API, "v1.0.1")),
    "NAM-011": ("work-unverified", "kagent, Substrate and agentgateway",
                ("David's s7 direction of 2026-11-27", "a local decision", GATEWAY_TYPES, ROUTE_TYPES, "v1.7.0", RFC,
                 "October 1989")),
}


def rows():
    section = DECISIONS.read_text(encoding="utf-8").split(HEADING + "\n")
    if len(section) != 2:
        raise ValueError("missing or duplicate s7 heading")
    lines = [line for line in section[1].split("\n## ", 1)[0].splitlines() if line.startswith("|")]
    table = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    if not table or tuple(table[0]) != FIELDS:
        raise ValueError("invalid table header")
    return table[2:]


def validate_rows(table):
    if len(table) != len(ROWS):
        raise ValueError("wrong number of rows")
    for row, (choice, ids, specialist) in zip(table, ROWS):
        if len(row) != len(FIELDS) or not all(row) or not row[0].startswith(choice):
            raise ValueError(f"{choice}: missing field or unexpected row")
        for column, index in ((2, 0), (3, 1)):
            expected = "; ".join(f"{key}: {SOURCES[key][index]}" for key in ids.split())
            if row[column] != expected:
                raise ValueError(f"{choice}: {FIELDS[column]}")
        if row[4] != CHECKED or datetime.date.fromisoformat(row[4]).isoformat() != row[4]:
            raise ValueError(f"{choice}: Checked")
        if row[5] != "work-unverified":
            raise ValueError(f"{choice}: Status")
        if row[6] != specialist:
            raise ValueError(f"{choice}: Specialist")


def rules():
    parsed, findings = check_bundle.parse_rules(
        [check_bundle.Record("naming/CONVENTION.md", CONVENTION.read_text(encoding="utf-8").splitlines())])
    if findings:
        raise ValueError("convention headings")
    return {rule.id: {name: value for name, (_, value) in rule.fields.items()} for rule in parsed}


def validate_rules(parsed):
    if sorted(parsed) != [f"NAM-{number:03}" for number in range(1, 12)]:
        raise ValueError("rule IDs")
    for rule_id, fields in parsed.items():
        if fields.get("Approval") != "APPROVED":
            raise ValueError(f"{rule_id}: Approval")
    for rule_id, (status, specialist, evidence) in RULES.items():
        fields = parsed[rule_id]
        if fields.get("Status") != status:
            raise ValueError(f"{rule_id}: Status")
        if fields.get("Specialist") != specialist:
            raise ValueError(f"{rule_id}: Specialist")
        source = fields.get("Source", "")
        for item in (*evidence, "https://", f"checked {CHECKED}"):
            if item not in source:
                raise ValueError(f"{rule_id}: Source: {item}")


class ProvenanceTests(unittest.TestCase):
    def test_provenance_rules(self):
        valid = rules()
        validate_rules(valid)

        def rejected(rule_id, field, value):
            changed = {key: dict(fields) for key, fields in valid.items()}
            if value is None:
                del changed[rule_id][field]
            else:
                changed[rule_id][field] = value
            with self.subTest(rule=rule_id, field=field, value=value and value[:60]):
                with self.assertRaisesRegex(ValueError, f"{rule_id}: {field}"):
                    validate_rules(changed)

        for rule_id, (_, _, evidence) in RULES.items():
            for field in ("Status", "Source", "Specialist", "Approval"):
                rejected(rule_id, field, None)
                rejected(rule_id, field, "")
            for item in (*evidence, f"checked {CHECKED}"):
                rejected(rule_id, "Source", valid[rule_id]["Source"].replace(item, ""))
            for status in ("lab-proven, work-unverified", "upstream-recommended"):
                rejected(rule_id, "Status", status)
        for rule_id in ("NAM-010", "NAM-011"):
            rejected(rule_id, "Status", "upstream-recommended, work-unverified")
        for rule_id in valid:
            rejected(rule_id, "Approval", "PROPOSED")

    def test_provenance_decisions(self):
        valid = rows()
        validate_rows(valid)

        def rejected(table):
            with self.assertRaises(ValueError):
                validate_rows(table)

        for index, row in enumerate(valid):
            for column in range(len(FIELDS)):
                changed = [list(entry) for entry in valid]
                changed[index][column] = ""
                with self.subTest(row=index, absent=FIELDS[column]):
                    rejected(changed)
            for column, value in ((2, row[2].replace("https://", "http://")), (3, "tag wrong"), (4, "2026-11-26"),
                                  (5, "upstream-recommended"), (5, "lab-proven"), (6, "Someone else")):
                changed = [list(entry) for entry in valid]
                changed[index][column] = value
                with self.subTest(row=index, column=FIELDS[column], value=value[:40]):
                    rejected(changed)
        rejected(valid[1:])
        rejected(valid + valid[:1])

    def test_provenance_documents_agree(self):
        text = DECISIONS.read_text(encoding="utf-8").split(HEADING, 1)[1]
        for phrase in ("local choices", "David's direction of 2026-11-27", "not upstream", "lab proof or work proof",
                       "| 2026-11-27 | David | Approved", "prefix applies to every platform resource"):
            self.assertIn(phrase, " ".join(text.split()))
        index = (ROOT / "rules" / "README.md").read_text(encoding="utf-8")
        skill = (ROOT / "skills" / "naming" / "SKILL.md").read_text(encoding="utf-8")
        for rule_id in rules():
            self.assertIn(f"| [{rule_id}](../naming/CONVENTION.md#", index)
            self.assertTrue(re.search(rf"\| {rule_id} \|", skill), rule_id)


# ------------------------------------------------------------------- s7 repair

SKILLS_BASE = "examples/gitops/skills"


class RepairTests(Case):
    def scratch(self, root, directory, front, body=""):
        self.write(f"{root}/{SKILLS_BASE}/{directory}/SKILL.md",
                   f"---\n{front}\ndescription: Does it; use when asked.\n---\n\n# Skill\n{body}")
        return self.tmp / root

    def both(self, root, *options):
        yield self.run_script(CHECKER, *options, root)
        yield self.run_script(BUNDLE, "--root", root, "--only", "naming", *options)

    def assert_one_finding(self, root, expected, *options):
        for result in self.both(root, *options):
            with self.subTest(script=result.args[2]):
                self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout)
                self.assertEqual([line for line in result.stdout.splitlines() if line.startswith("naming: ")],
                                 [expected])
                if options:
                    self.assertNotIn(TERM, (result.stdout + result.stderr).lower())

    def assert_clean(self, root):
        for result in self.both(root):
            with self.subTest(root=root.name, script=result.args[2]):
                self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout)
                self.assertNotIn("naming: ", result.stdout)

    def test_repair_skill_placeholder_directory_and_name(self):
        reason = "not lowercase letters, digits and single hyphens, starting with a letter, at most 63 characters"
        for root, directory, name, place, subject in (
            ("directory", "<SKILL_DIR>", "uk8s-good-skill", "<SKILL_DIR>/SKILL.md:1",
             'Skill directory "<SKILL_DIR>"'),
            ("name", "uk8s-good-skill", "<SKILL_NAME>", "uk8s-good-skill/SKILL.md:2", 'Skill name "<SKILL_NAME>"'),
        ):
            with self.subTest(case=root):
                self.assert_one_finding(self.scratch(root, directory, f"name: {name}"),
                                        f"naming: {SKILLS_BASE}/{place}: NAM-001: {subject}: {reason}")

    def test_repair_skill_placeholder_is_redacted(self):
        reason = "not lowercase letters, digits and single hyphens, starting with a letter, at most 63 characters"
        denylist = self.write("deny.txt", TERM + "\n")
        for root, directory, name, place, subject in (
            ("directory", "<ZZQTERM_DIR>", "uk8s-good-skill", "<[denylist term #1]_DIR>/SKILL.md:1",
             'Skill directory "<ZZQ\u2026"'),
            ("name", "uk8s-zzqterm-skill", "<ZZQTERM_NAME>", "uk8s-[denylist term #1]-skill/SKILL.md:2",
             'Skill name "<ZZQ\u2026"'),
        ):
            with self.subTest(case=root):
                self.assert_one_finding(self.scratch(root, directory, f"name: {name}"),
                                        f"naming: {SKILLS_BASE}/{place}: NAM-001: {subject}: {reason}",
                                        "--denylist", denylist)

    def test_repair_skill_pass_controls(self):
        for root, front in (("empty", "name:"), ("quoted", 'name: ""')):
            self.assert_clean(self.scratch(root, "uk8s-good-skill", front))
        # Manifest name, namespace and typed reference placeholders keep their handling.
        self.write("manifest/deploy/manifest.yaml",
                   document("Agent", "<AGENT_NAME>", "spec:", "  harnessRef:", "    name: <HARNESS_NAME>",
                            "    namespace: <HARNESS_NAMESPACE>", namespace="<AGENT_NAMESPACE>"))
        self.assert_clean(self.tmp / "manifest")

    def test_repair_unreadable_skill_is_a_redacted_finding(self):
        root = self.tmp / "tree"
        skill = root / SKILLS_BASE / "uk8s-zzqterm-skill" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(b"---\nname: uk8s-zzqterm-skill\ndescription: x; use when asked.\n---\n\nRAWMARKER \xff\n")
        denylist = self.write("deny.txt", TERM + "\n")
        for options, directory in (((), "uk8s-zzqterm-skill"),
                                   (("--denylist", denylist), "uk8s-[denylist term #1]-skill")):
            with self.subTest(directory=directory):
                result = self.run_script(BUNDLE, "--root", root, "--only", "naming", *options)
                self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout)
                self.assertEqual(result.stdout.splitlines(), [
                    f"naming: {SKILLS_BASE}/{directory}/SKILL.md: unreadable file (UnicodeDecodeError)",
                    "check_bundle: 1 findings"])
                output = result.stdout + result.stderr
                for absent in (str(root), "RAWMARKER", "\ufffd", "0xff", "Traceback", "internal error", "Unreadable:"):
                    self.assertNotIn(absent, output)
                if options:
                    self.assertNotIn(TERM, output.lower())

    def test_repair_peer_authentication_scope_and_provenance(self):
        manifest = (ROOT / "templates" / "agent" / "istio.yaml").read_text(encoding="utf-8")
        [policy] = [node for node in naming_yaml.parse(manifest)
                    if check_naming.text_of(check_naming.get(node, "kind")) == "PeerAuthentication"]
        for keys, value in ((("apiVersion",), "security.istio.io/v1"), (("metadata", "name"), "uk8s-default"),
                            (("metadata", "namespace"), "uk8s-support-triage"), (("spec", "mtls", "mode"), "STRICT")):
            self.assertEqual(check_naming.text_of(check_naming.get(policy, *keys)), value, keys)
        self.assertEqual(list(check_naming.get(policy, "spec").entries), ["mtls"])  # so no selector

        readme = (ROOT / "templates" / "agent" / "README.md").read_text(encoding="utf-8")
        opening = "Scope of `uk8s-default` under [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls)"
        [paragraph] = [part for part in readme.split("\n\n") if part.startswith(opening)]
        table = rows()
        [row] = [row for row in table if row[0].startswith("Rename identifiers only")]
        for record, text in (("README", paragraph), ("DECISIONS", row[1])):
            flat = " ".join(text.split())
            for phrase in (
                "Istio 1.31.4", "uses selector, namespace and creation timestamp, not a required object name",
                "the name is used for logging, not selection", "An absent or empty selector is evaluated by namespace",
                "Outside the mesh root namespace a selector-less policy is namespace-wide",
                "the root namespace has separate mesh-wide treatment", "the oldest by creation timestamp is selected",
                "is not guaranteed to be the effective one if an older namespace-wide policy exists",
                "source-confirmed selection only",
                "runtime behaviour, actual workload mTLS and work-cluster results are unverified",
                "nothing is claimed for ambient mode", "2026-11-27", "Istio and mesh", "work-unverified",
            ):
                with self.subTest(record=record, phrase=phrase):
                    self.assertIn(phrase, flat)
            self.assertNotIn("has not been confirmed", flat)
        self.assertNotIn("has not been confirmed", " ".join(readme.split()))
        self.assertNotIn("open limit", " ".join(readme.split()))
        for key in ("N-peer-api", "N-peer-applier", "N-peer-scope", "N-peer-oldest"):
            self.assertIn(f"]({SOURCES[key][0]})", paragraph, key)
        validate_rows(table)


if __name__ == "__main__":
    unittest.main()
