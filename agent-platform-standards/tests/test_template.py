"""The agent template keeps its files, its secure defaults and an honest README."""

import pathlib
import re
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402
import naming_yaml  # noqa: E402

TEMPLATE = ROOT / "templates" / "agent"
DOCUMENTS = [
    ("namespace.yaml", "Namespace", "uk8s-support-triage"),
    ("workerpool.yaml", "WorkerPool", "uk8s-support-triage-workers"),
    ("harness.yaml", "Harness", "uk8s-support-triage-harness"),
    ("modelconfig.yaml", "ModelConfig", "uk8s-support-triage-model"),
    ("remotemcpserver.yaml", "RemoteMCPServer", "uk8s-support-tickets-mcp"),
    ("agent.yaml", "Agent", "uk8s-support-triage-agent"),
    ("networkpolicy.yaml", "NetworkPolicy", "uk8s-default-deny"),
    ("networkpolicy.yaml", "NetworkPolicy", "uk8s-allow-gateway-and-dns"),
    ("istio.yaml", "PeerAuthentication", "uk8s-default"),
    ("istio.yaml", "AuthorizationPolicy", "uk8s-allow-nothing"),
    ("istio.yaml", "AuthorizationPolicy", "uk8s-allow-gateway"),
]
YAML_FILES = sorted({name for name, _, _ in DOCUMENTS})
FORBIDDEN_KINDS = {"Secret", "EgressPolicy", "SandboxAgent"}
FORBIDDEN_KEYS = {"egressPolicyRefs", "env", "apiKeySecret", "headersFrom", "tokenPassthrough"}
PLACEHOLDER = re.compile(r"<[A-Z][A-Z0-9_]*>")
RULE_ID = re.compile(r"\b[A-Z]{3}-[0-9]{3}\b")
SENTENCE = "This template as a whole has not run on any cluster: it is neither lab-proven nor shown on the work cluster."


def read(path):
    return path.read_text(encoding="utf-8")


def keys(node):
    """Every mapping key at any depth."""
    if isinstance(node, naming_yaml.Mapping):
        for key, (_, child) in node.entries.items():
            yield key
            yield from keys(child)
    elif isinstance(node, naming_yaml.Sequence):
        for child in node.items:
            yield from keys(child)


def section(text, title):
    """The lines under one "## " heading."""
    found = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    return found.group(1).strip().splitlines()


def table(lines):
    """The body rows of the first table in the lines, as lists of cells."""
    rows = [line for line in lines if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows[2:]]


class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(TEMPLATE / "README.md")
        cls.documents = [(name, root) for name in YAML_FILES for root in naming_yaml.parse(read(TEMPLATE / name))]

    def run_tool(self, tool, *paths):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / tool), *paths],
                                cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_directory_holds_exactly_the_files(self):
        self.assertEqual(sorted(path.name for path in TEMPLATE.iterdir()), sorted(YAML_FILES + ["README.md"]))
        self.assertTrue(all(path.is_file() for path in TEMPLATE.iterdir()))

    def test_documents_are_exactly_the_eleven(self):
        found = [(name, root.entries["kind"][1].text, root.entries["metadata"][1].entries["name"][1].text)
                 for name, root in self.documents]
        self.assertEqual(sorted(found), sorted(DOCUMENTS))

    def test_schema_and_naming_checks_pass(self):
        self.run_tool("check_schema.py", "templates/agent")
        self.run_tool("check_naming.py", *(f"templates/agent/{name}" for name in YAML_FILES))

    def test_public_safety_is_clean_under_templates(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "check_bundle.py"), "--only",
                                 "public-safety"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        output = result.stdout + result.stderr
        self.assertIn(result.returncode, (0, 1), output)  # 2 would mean the check did not run
        self.assertNotIn("templates/", output)

    def test_no_forbidden_kind_or_key(self):
        for name, root in self.documents:
            self.assertNotIn(root.entries["kind"][1].text, FORBIDDEN_KINDS, name)
            self.assertEqual(FORBIDDEN_KEYS & set(keys(root)), set(), name)

    def test_placeholder_table_matches_the_manifests(self):
        used = {found for name in YAML_FILES for found in PLACEHOLDER.findall(read(TEMPLATE / name))}
        listed = [row[0].strip("`") for row in table(section(self.readme, "Placeholders"))]
        self.assertEqual(sorted(listed), sorted(used))
        self.assertEqual(len(listed), 12)

    def test_readme_states_its_limits(self):
        self.assertIn(SENTENCE, self.readme)
        lines = section(self.readme, "Unknowns")
        items = re.split(r"^[0-9]+\. ", "\n".join(lines), flags=re.M)[1:]
        self.assertEqual(len(items), 5)
        for item in items:
            self.assertIn("UNKNOWN", item)
        self.assertLess(len(self.readme.splitlines()), 200)

    def test_control_statuses_equal_the_rule_files(self):
        records = [check_bundle.Record(f"rules/{name}.md", read(ROOT / "rules" / f"{name}.md").splitlines())
                   for name in ("security", "istio")]
        rules, findings = check_bundle.parse_rules(records)
        self.assertEqual(findings, [])
        statuses = {rule.id: rule.fields["Status"][1] for rule in rules}
        covered = set()
        for _, rule_cell, status in table(section(self.readme, "Control labels")):
            ids = set(RULE_ID.findall(rule_cell))
            self.assertTrue(ids, rule_cell)
            for rule_id in ids:
                self.assertEqual(status.strip("`"), statuses[rule_id], rule_id)
            covered |= ids
        required = {f"SEC-{n:03}" for n in (2, 4, 5, 6, 7, 10)} | {f"MSH-{n:03}" for n in range(1, 5)}
        self.assertLessEqual(required, covered)

    def test_securing_skill_points_to_the_template(self):
        text = read(ROOT / "skills" / "securing-an-agent" / "SKILL.md")
        self.assertIn("templates/agent/", text)
        self.assertLess(len(text.splitlines()), 120)


if __name__ == "__main__":
    unittest.main()
