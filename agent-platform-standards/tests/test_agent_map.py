"""The agent map generator, its committed example and output, its bad fixtures and the agent-map check."""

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
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "agent-map"))

import agent_map  # noqa: E402
import check_bundle  # noqa: E402

TOOL = ROOT / "tools" / "agent-map" / "agent_map.py"
EXAMPLE = ROOT / "examples" / "gitops"
COMMITTED = ROOT / "docs" / "agent-map" / "agent-map.json"
BAD = ROOT / "tests" / "fixtures" / "agent-map" / "bad"
CASES = ("cross-namespace-miss", "dangling-model", "dangling-skill", "dangling-template", "dangling-tool",
         "dangling-tool-server", "invalid-tool-annotation", "no-model-route", "plugin-skill", "skill-name-mismatch",
         "skill-path-missing", "undeclared-tools")
SUPPORT = "agents/support-triage/agent.yaml"
SERVER = "agents/support-triage/remotemcpserver.yaml"
STALE = ("agent-map: docs/agent-map/agent-map.json: MAP-004: stale, run python3 tools/agent-map/agent_map.py "
         "examples/gitops --out docs/agent-map")
LINE = re.compile(r"agent-map: [^:]+:\d+: (MAP-00\d): \S+ \S+/\S+: .+")


def run(script, *args):
    env = {key: value for key, value in os.environ.items() if key != "APS_DENYLIST"}
    return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], capture_output=True, text=True,
                          env=env, timeout=60)


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, (dict, list)):
        for child in (node.values() if isinstance(node, dict) else node):
            yield from strings(child)


class Case(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = pathlib.Path(os.path.realpath(temporary.name))
        self.gitops = self.tmp / "gitops"
        self.out = self.tmp / "out"

    def copy(self):
        shutil.copytree(EXAMPLE, self.gitops)

    def edit(self, relative, old, new):
        path = self.gitops / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def write(self, relative, text):
        path = self.gitops / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def findings(self):
        """The stderr lines of a run that must fail with findings only."""
        result = run(TOOL, self.gitops, "--out", self.out)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertFalse(self.out.exists())
        lines = result.stderr.splitlines()
        for line in lines:
            self.assertRegex(line, LINE)
        return [line.removeprefix("agent-map: ") for line in lines]


class ExampleTest(Case):
    def test_example_matches_the_committed_map(self):
        result = run(TOOL, EXAMPLE, "--out", self.out)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual((self.out / "agent-map.json").read_bytes(), COMMITTED.read_bytes())
        data, findings = agent_map.build_map(EXAMPLE, [])
        self.assertEqual(findings, [])
        self.assertEqual(agent_map.render_json(data), COMMITTED.read_text(encoding="utf-8"))
        self.assertEqual(data, json.loads(COMMITTED.read_text(encoding="utf-8")))

    def test_shape_of_the_map(self):
        data = json.loads(COMMITTED.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"schema", "agents", "skills", "toolServers"})
        self.assertEqual(data["schema"], "agent-map/v1")
        agents = {agent["name"]: agent for agent in data["agents"]}
        release, support = agents["uk8s-release-notes-agent"], agents["uk8s-support-triage-agent"]
        self.assertEqual([release["namespace"], support["namespace"]], ["uk8s-release-notes", "uk8s-support-triage"])
        self.assertEqual([release["instance"], support["instance"]], [None, None])
        for entry in data["agents"] + data["skills"] + data["toolServers"]:
            self.assertTrue(entry["name"].startswith("uk8s-"), entry["name"])
        for entry in data["skills"]:
            self.assertEqual(entry["path"], f"skills/{entry['name']}/SKILL.md")
            self.assertTrue((EXAMPLE / entry["path"]).is_file(), entry["path"])
        for agent in data["agents"]:
            self.assertEqual(set(agent), {"name", "namespace", "description", "source", "instance", "template", "model",
                                          "skills", "toolServers", "grants", "subAgents"})
            self.assertEqual(set(agent["model"]), {"name", "namespace", "provider", "model", "audiences", "source",
                                                   "ref"})
        self.assertEqual(release["template"]["name"], "uk8s-release-notes-template")
        template = "agents/release-notes/agenttemplate.yaml"
        self.assertEqual(release["skills"][0]["name"], "uk8s-release-change-summary")
        self.assertEqual(release["skills"][0]["ref"]["path"], template)
        self.assertEqual(release["grants"][0]["tools"], ["list_merged_changes"])
        self.assertEqual(release["grants"][0]["ref"]["path"], template)
        self.assertIsNone(support["template"])
        self.assertEqual(support["model"]["ref"], {"path": SUPPORT, "line": 17})
        self.assertEqual(support["skills"][0]["ref"], {"path": SUPPORT, "line": 20})
        grant = support["grants"][0]
        self.assertEqual(grant["tools"], ["get_ticket", "add_ticket_note"])
        self.assertEqual(grant["declaredTools"], ["add_ticket_note", "close_ticket", "get_ticket"])
        self.assertEqual(grant["audiences"], ["<TOOL_ROUTE_AUDIENCE>"])
        self.assertEqual(support["model"]["audiences"], ["<MODEL_ROUTE_AUDIENCE>"])
        self.assertEqual(support["toolServers"], ["uk8s-support-triage/uk8s-support-tickets-mcp"])
        skills = {skill["name"]: skill for skill in data["skills"]}
        self.assertEqual(skills["uk8s-support-ticket-triage"]["usedBy"], ["uk8s-support-triage/uk8s-support-triage-agent"])
        self.assertLessEqual({"uk8s-release-changes-mcp", "uk8s-support-tickets-mcp"},
                             {server["name"] for server in data["toolServers"]})

    def test_output_is_deterministic_and_holds_no_absolute_path(self):
        self.copy()
        outputs = []
        for name in ("first", "second"):
            result = run(TOOL, self.gitops, "--out", self.tmp / name)
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append((self.tmp / name / "agent-map.json").read_bytes())
        self.assertEqual(outputs[0], outputs[1])
        for text in strings(json.loads(outputs[0])):
            self.assertFalse(text.startswith("/"), text)
            self.assertNotIn(str(self.tmp), text)
            self.assertNotIn(os.path.expanduser("~"), text)

    def test_each_agent_set_passes_the_other_checks(self):
        sets = sorted((EXAMPLE / "agents").iterdir())
        self.assertEqual([path.name for path in sets], ["release-notes", "support-triage"])  # file layout
        for directory in sets:
            for script in ("check_schema.py", "check_naming.py", "check_manifests.py"):
                with self.subTest(set=directory.name, script=script):
                    result = run(ROOT / "tools" / script, directory)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_templates_have_no_findings_and_nothing_is_written_without_out(self):
        self.assertEqual(agent_map.build_map(ROOT / "templates", [])[1], [])
        self.copy()
        before = sorted(self.tmp.rglob("*"))
        result = run(TOOL, self.gitops)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(sorted(self.tmp.rglob("*")), before)


class BadFixtureTest(Case):
    def test_case_list_equals_the_directories(self):
        self.assertEqual(sorted(path.name for path in BAD.iterdir()), sorted(CASES))

    def test_each_case(self):
        for case in CASES:
            with self.subTest(case=case):
                gitops = self.tmp / case
                shutil.copytree(EXAMPLE, gitops)
                shutil.copytree(BAD / case, gitops, dirs_exist_ok=True)
                (gitops / "EXPECT").unlink()
                if (gitops / "DELETE").exists():
                    for relative in (gitops / "DELETE").read_text(encoding="utf-8").split():
                        (gitops / relative).unlink()
                    (gitops / "DELETE").unlink()
                rule, substring = (BAD / case / "EXPECT").read_text(encoding="utf-8").splitlines()
                empty, kept = self.tmp / f"{case}-empty", self.tmp / f"{case}-kept"
                empty.mkdir()
                kept.mkdir()
                (kept / "agent-map.json").write_bytes(b"previous\n")
                for out in (empty, kept):
                    result = run(TOOL, gitops, "--out", out)
                    self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
                lines = result.stderr.splitlines()
                self.assertTrue(any(substring in line for line in lines), result.stderr)
                for line in lines:
                    self.assertEqual(LINE.fullmatch(line).group(1), rule, line)
                self.assertEqual(list(empty.iterdir()), [])
                self.assertEqual([path.name for path in kept.iterdir()], ["agent-map.json"])
                self.assertEqual((kept / "agent-map.json").read_bytes(), b"previous\n")


class RuleTest(Case):
    """The exact text, line and order of findings."""

    def test_missing_references_on_the_agent(self):
        self.copy()
        self.edit(SUPPORT, "name: uk8s-support-triage-model", "name: other-model")
        self.edit(SUPPORT, "name: uk8s-support-tickets-mcp", "name: other-mcp")
        self.edit(SUPPORT, "            tools:\n", "            tools:\n              - unknown_tool\n")
        self.edit(SUPPORT, "      tools:\n", "      tools:\n        - subAgent:\n            name: helper\n"
                  "            templateRef:\n              name: other-template\n")
        who = "Agent uk8s-support-triage/uk8s-support-triage-agent"
        self.assertEqual(self.findings(), [
            f"{SUPPORT}:18: MAP-001: {who}: ModelConfig uk8s-support-triage/other-model not found",
            f"{SUPPORT}:30: MAP-001: {who}: AgentTemplate uk8s-support-triage/other-template not found",
            f"{SUPPORT}:34: MAP-001: {who}: RemoteMCPServer uk8s-support-triage/other-mcp not found"])

    def test_template_findings_are_reported_once_on_the_template(self):
        self.copy()
        template = "agents/release-notes/agenttemplate.yaml"
        self.edit(template, "name: uk8s-release-notes-model", "name: other-model")
        self.edit(template, "path: skills/uk8s-release-change-summary", "path: skills/other")
        self.edit(template, "- list_merged_changes", "- delete_change")
        second = (self.gitops / "agents/release-notes/agent.yaml").read_text(encoding="utf-8")
        self.write("agents/release-notes/second.yaml",
                   second.replace("uk8s-release-notes-agent", "uk8s-release-copy-agent"))
        who = "AgentTemplate uk8s-release-notes/uk8s-release-notes-template"
        self.assertEqual(self.findings(), [
            f"{template}:14: MAP-001: {who}: ModelConfig uk8s-release-notes/other-model not found",
            f"{template}:21: MAP-002: {who}: skill uk8s-release-change-summary: skills/other/SKILL.md not found",
            f"{template}:28: MAP-003: {who}: tool delete_change not declared by RemoteMCPServer "
            "uk8s-release-notes/uk8s-release-changes-mcp"])

    def test_no_model_route_through_a_template(self):
        self.copy()
        self.edit("agents/release-notes/agenttemplate.yaml", "  modelConfig:\n    name: uk8s-release-notes-model\n", "")
        self.assertEqual(self.findings(), ["agents/release-notes/agent.yaml:13: MAP-001: Agent "
                                           "uk8s-release-notes/uk8s-release-notes-agent: no model route"])

    def test_reference_namespace_wins(self):
        self.copy()
        self.edit(SUPPORT, "        name: uk8s-support-triage-model\n",
                  "        name: uk8s-release-notes-model\n        namespace: uk8s-release-notes\n")
        data, findings = agent_map.build_map(self.gitops, [])
        self.assertEqual(findings, [])
        support, = [agent for agent in data["agents"] if agent["name"] == "uk8s-support-triage-agent"]
        self.assertEqual(support["model"]["namespace"], "uk8s-release-notes")

    def test_sub_agent_unused_entries_and_block_description(self):
        self.copy()
        self.edit(SUPPORT, "      tools:\n", "      tools:\n        - subAgent:\n            name: helper\n"
                  "            templateRef:\n              name: uk8s-release-notes-template\n"
                  "              namespace: uk8s-release-notes\n")
        self.edit(SUPPORT, "description: Reads a support ticket and adds a triage note.",
                  "description: |\n        Reads a ticket.")
        self.write("skills/unused-skill/SKILL.md", "No front matter.\n")
        self.write(".hidden/broken.yaml", "a: &anchor\n")
        self.write(".hidden/skill/SKILL.md", "---\nname: skill\n---\n")
        data, findings = agent_map.build_map(self.gitops, [])
        self.assertEqual(findings, [])
        support, = [agent for agent in data["agents"] if agent["name"] == "uk8s-support-triage-agent"]
        self.assertEqual(support["description"], "Reads a ticket.")
        self.assertEqual(support["subAgents"], [{
            "name": "helper", "template": "uk8s-release-notes/uk8s-release-notes-template",
            "source": {"path": "agents/release-notes/agenttemplate.yaml", "line": 1}}])
        self.assertEqual(data["skills"][0], {"name": "", "description": "", "path": "skills/unused-skill/SKILL.md",
                                             "usedBy": []})
        self.assertEqual(len(data["skills"]), 5)  # with the two skills of the owner requests

    def test_annotation_messages(self):
        for value, item in (("get_ticket,add_ticket_note,get_ticket", "get_ticket"),
                            ("get_ticket,add_ticket_note,GET_TICKET," + "x" * 129, "xxxx…"),
                            ('""', "-")):
            with self.subTest(value=value[:40]):
                shutil.rmtree(self.gitops, ignore_errors=True)
                self.copy()
                self.edit(SERVER, "add_ticket_note,close_ticket,get_ticket", value)
                first = self.findings()[-1 if item == "-" else 0]
                if item == "-":
                    first = [line for line in self.findings() if "annotation" in line][0]
                shown = first.partition("annotation agent-map/tools invalid: ")[2]
                self.assertTrue(shown == item or item.endswith("…") and shown.startswith("xxx"), first)

    def test_wrong_types_are_findings_not_crashes(self):
        for old, new in (("      modelConfig:\n        name: uk8s-support-triage-model\n", "      modelConfig: nothing\n"),
                         ("      tools:\n", "      tools: everything\n      other:\n"),
                         ("      skills:\n", "      skills: everything\n      other:\n"),
                         ("        name: uk8s-support-triage-model\n",
                          "        name: uk8s-support-triage-model\n        namespace: 5\n"),
                         ("            path: skills/uk8s-support-ticket-triage\n", "            path: 5\n")):
            with self.subTest(new=new):
                shutil.rmtree(self.gitops, ignore_errors=True)
                self.copy()
                self.edit(SUPPORT, old, new)
                self.assertEqual(len(self.findings()), 1)

    def test_findings_are_sorted_by_path_then_line(self):
        self.copy()
        self.edit(SUPPORT, "name: uk8s-support-triage-model", "name: other-model")
        self.edit("agents/release-notes/agent.yaml", "name: uk8s-release-notes-template", "name: other-template")
        self.assertEqual([line.split(":")[0] for line in self.findings()], ["agents/release-notes/agent.yaml", SUPPORT])


class SafetyTest(Case):
    PATH = "path: skills/uk8s-support-ticket-triage\n"

    def outside_skill(self):
        """A valid SKILL.md next to, not inside, the GitOps directory."""
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "SKILL.md").write_text("---\nname: uk8s-support-ticket-triage\ndescription: OUTSIDE-TEXT\n---\n",
                                          encoding="utf-8")
        return outside

    def test_source_path_cannot_leave_the_directory(self):
        self.copy()
        outside = self.outside_skill()
        (self.gitops / "linked").symlink_to(outside)
        (self.gitops / "filelink").mkdir()
        (self.gitops / "filelink" / "SKILL.md").symlink_to(outside / "SKILL.md")
        for path, reason in ((str(outside), "source.path must be relative without .."),
                             ("../outside", "source.path must be relative without .."),
                             ("skills/../../outside", "source.path must be relative without .."),
                             ("linked", "linked/SKILL.md not found"),
                             ("filelink", "filelink/SKILL.md not found"),
                             ('"a\\0b"', "a?b/SKILL.md not found"),
                             ("x" * 5000, "SKILL.md not found")):
            with self.subTest(path=path[-40:]):
                text = (EXAMPLE / SUPPORT).read_text(encoding="utf-8")
                self.write(SUPPORT, text.replace(self.PATH, f"path: {path}\n"))
                found = self.findings()
                self.assertEqual(len(found), 1, found)
                self.assertIn(reason, found[0])
        self.write(SUPPORT, (EXAMPLE / SUPPORT).read_text(encoding="utf-8"))
        data, findings = agent_map.build_map(self.gitops, [])
        self.assertEqual(findings, [])
        self.assertNotIn("OUTSIDE-TEXT", agent_map.render_json(data))
        self.assertEqual(len(data["skills"]), 4)

    def test_yaml_link_that_leaves_the_directory_or_a_pipe_exits_2(self):
        outside = self.tmp / "outside.yaml"
        outside.write_text("apiVersion: v1\nkind: Namespace\n", encoding="utf-8")
        for name, make in (("leaves", lambda path: path.symlink_to(outside)),
                           ("broken", lambda path: path.symlink_to(self.tmp / "absent")),
                           ("directory", lambda path: path.symlink_to(self.tmp)),
                           ("pipe", os.mkfifo)):
            with self.subTest(name=name):
                shutil.rmtree(self.gitops, ignore_errors=True)
                self.copy()
                make(self.gitops / f"{name}.yaml")
                result = run(TOOL, self.gitops, "--out", self.out)
                self.assertEqual((result.returncode, result.stderr),
                                 (2, f"agent-map: {name}.yaml: unreadable file (OSError)\n"))
                self.assertFalse(self.out.exists())

    def test_exit_2_for_usage_missing_directory_and_bad_input(self):
        self.copy()
        self.out.mkdir()
        (self.out / "agent-map.json").write_bytes(b"previous\n")
        for args in ((), (self.gitops, "--unknown-SECRETARG"), (self.tmp / "absent", "--out", self.out),
                     (self.gitops / SUPPORT,), (self.gitops, "--out", self.gitops / SUPPORT)):
            with self.subTest(args=args):
                result = run(TOOL, *args)
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertTrue(result.stderr.startswith("agent-map: error: "), result.stderr)
                self.assertNotIn("SECRETARG", result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1)
        for text, message in (("kind: &SECRETTEXT x\n", "bad.yaml:1: unsupported YAML: anchor"),
                              ("apiVersion: v1\nkind: List\nitems: []\n", "bad.yaml:2: unsupported YAML: list document")):
            with self.subTest(message=message):
                self.write("bad.yaml", text)
                result = run(TOOL, self.gitops, "--out", self.out)
                self.assertEqual((result.returncode, result.stderr), (2, f"agent-map: {message}\n"))
        (self.gitops / "bad.yaml").write_bytes(b"\xff\xfe SECRETTEXT")
        result = run(TOOL, self.gitops, "--out", self.out)
        self.assertEqual((result.returncode, result.stderr),
                         (2, "agent-map: bad.yaml: unreadable file (UnicodeDecodeError)\n"))
        self.assertEqual((self.out / "agent-map.json").read_bytes(), b"previous\n")

    def test_a_linked_output_file_is_replaced_not_followed(self):
        target = self.tmp / "target"
        target.write_bytes(b"keep\n")
        self.out.mkdir()
        (self.out / "agent-map.json").symlink_to(target)
        self.assertEqual(run(TOOL, EXAMPLE, "--out", self.out).returncode, 0)
        self.assertEqual(target.read_bytes(), b"keep\n")
        self.assertFalse((self.out / "agent-map.json").is_symlink())
        self.assertEqual(sorted(path.name for path in self.out.iterdir()), ["agent-map.json", "index.html"])


class BundleCheckTest(Case):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "root"
        for relative in ("examples/gitops", "docs/agent-map", "templates"):
            shutil.copytree(ROOT / relative, self.root / relative)

    def check(self):
        result = run(ROOT / "tools" / "check_bundle.py", "--root", self.root, "--only", "agent-map")
        return result.returncode, result.stdout.splitlines()[:-1]

    def test_registered_and_listed_in_help(self):
        self.assertIn("agent-map", check_bundle.CHECKS)
        self.assertIn("agent-map", run(ROOT / "tools" / "check_bundle.py", "--help").stdout)

    def test_stale_output(self):
        self.assertEqual(self.check(), (0, []))
        committed = self.root / "docs" / "agent-map" / "agent-map.json"
        committed.write_bytes(committed.read_bytes() + b"\n")
        self.assertEqual(self.check(), (1, [STALE]))
        committed.unlink()
        self.assertEqual(self.check(), (1, [STALE]))
        shutil.copy(COMMITTED, committed)
        shutil.rmtree(self.root / "examples")
        self.assertEqual(self.check(), (1, [STALE, STALE.replace("agent-map.json:", "index.html:")]))
        committed.unlink()
        (self.root / "docs" / "agent-map" / "index.html").unlink()
        self.assertEqual(self.check(), (0, []))

    def test_findings_in_the_example_and_the_templates(self):
        server = self.root / "examples" / "gitops" / SERVER
        server.write_text(server.read_text(encoding="utf-8").replace("close_ticket,get_ticket", "close_ticket"),
                          encoding="utf-8")
        template = self.root / "templates" / "agent" / "modelconfig.yaml"
        template.unlink()
        self.assertEqual(self.check(), (1, [
            f"agent-map: examples/gitops/{SUPPORT}:32: MAP-003: Agent uk8s-support-triage/uk8s-support-triage-agent: tool "
            "get_ticket not declared by RemoteMCPServer uk8s-support-triage/uk8s-support-tickets-mcp",
            "agent-map: templates/agent/agent.yaml:18: MAP-001: Agent uk8s-support-triage/uk8s-support-triage-agent: "
            "ModelConfig uk8s-support-triage/uk8s-support-triage-model not found"]))
        server.write_text("a: &anchor x\n", encoding="utf-8")
        code, lines = self.check()
        self.assertEqual((code, lines[0]),
                         (1, f"agent-map: examples/gitops/{SERVER}:1: unsupported YAML: anchor"))

    def test_nothing_outside_the_root_is_opened(self):
        shutil.rmtree(self.root / "examples")
        (self.root / "examples").mkdir()
        (self.root / "examples" / "gitops").symlink_to(EXAMPLE)
        self.assertEqual(self.check(), (1, [
            "agent-map: examples/gitops:1: not checked: not a directory, or a symbolic link"]))


class MapRulesTest(unittest.TestCase):
    def test_rules_and_status_labels(self):
        text = (ROOT / "rules" / "map.md").read_text(encoding="utf-8")
        rules = {rule.id: rule for rule in check_bundle.parse_rules(
            [check_bundle.Record("rules/map.md", text.split("\n"))])[0]}
        self.assertLessEqual({"MAP-001", "MAP-002", "MAP-003", "MAP-004"}, set(rules))
        for rule_id in ("MAP-002", "MAP-003"):
            self.assertEqual(rules[rule_id].fields["Status"][1], "work-unverified")
        for rule in rules.values():
            self.assertIn("2026-11-27", rule.fields["Source"][1])


if __name__ == "__main__":
    unittest.main()
