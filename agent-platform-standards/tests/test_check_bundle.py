"""Black-box tests for tools/check_bundle.py.

Values that match a public-safety pattern are assembled at run time, so this
file stays clean under the checker.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "check_bundle.py"
FIXTURES = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "tools"))

import check_bundle  # noqa: E402

# case directory -> (EXPECT line, text the finding must contain)
CASES = {
    "broken-link": ("links", "target does not exist"),
    "broken-anchor": ("links", "anchor matches no heading"),
    "duplicate-rule-id": ("rules", "DEMO-001: ID: duplicate rule ID"),
    "malformed-rule-id": ("rules", "malformed rule ID"),
    "extra-heading": ("rules", "unexpected ## heading"),
    "rule-missing-check": ("rules", "DEMO-001: Check: missing field"),
    "rule-empty-field": ("rules", "DEMO-001: Specialist: empty field"),
    "rule-must-without-word": ("rules", "DEMO-001: MUST: value does not contain"),
    "rule-invalid-status": ("rules", "DEMO-001: Status:"),
    "rule-source-no-url": ("rules", "DEMO-001: Source: no https URL"),
    "rule-source-no-date": ("rules", "DEMO-001: Source: no YYYY-MM-DD date"),
    "rule-check-missing-tool": ("rules", "DEMO-001: Check: path does not exist"),
    "rule-not-in-index": ("rules", "DEMO-001: index:"),
    "skill-no-front-matter": ("skills", "missing front matter"),
    "skill-unterminated-front-matter": ("skills", "unterminated front matter"),
    "skill-name-mismatch": ("skills", "name: does not equal the directory name"),
    "skill-name-rule": ("skills", "name: breaks the name rule"),
    "skill-empty-description": ("skills", "description: missing or empty"),
    "skill-long-description": ("skills", "description: longer than 1024"),
    "skill-no-trigger": ("skills", "description: no trigger"),
    "skill-no-rule-id": ("skills", "body cites no rule ID"),
    "skill-unknown-rule-id": ("skills", "DEMO-999: cites an unknown rule ID"),
    "private-key-header": ("public-safety:secret", "private-key-header"),
    "credential-assignment": ("public-safety:secret", "credential-assignment"),
    "k8s-secret-stringdata": ("public-safety:secret", "kubernetes-secret-manifest"),
    "internal-hostname": ("public-safety:hostname", "internal-host"),
    "tenant-cloud-hostname": ("public-safety:hostname", "tenant-cloud-host"),
    "private-ipv4": ("public-safety:ip-address", "ipv4"),
    "ipv6-outside-doc-range": ("public-safety:ip-address", "ipv6"),
    "non-zero-guid": ("public-safety:tenant-id", "guid"),
    "denylist-term": ("public-safety:denylist", "denylist term #1"),
    "layout-missing-agents": ("layout", "AGENTS.md:1: missing required path"),
    "layout-missing-bundle": ("layout", "BUNDLE.md:1: missing required path"),
    "layout-agents-no-link": ("layout", "AGENTS.md:1: no link to BUNDLE.md"),
    "layout-bundle-no-link": ("layout", "BUNDLE.md:1: no link to naming/README.md"),
    "versions-invalid-json": ("versions", "invalid JSON"),
    "versions-missing-checked": ("versions", "missing top-level checked"),
    "versions-missing-version": ("versions", "component field version: missing: demo"),
    "versions-missing-reason": ("versions", "component field reason: missing: demo"),
    "versions-bad-released": ("versions", "component field released: not YYYY-MM-DD: demo"),
    "versions-http-source": ("versions", "component field source: does not start with https://: demo"),
    "versions-empty-reason": ("versions", "component field reason: empty although version differs"),
    "naming-agent-suffix": ("naming", "NAM-003"),
    "convention-missing-good": ("rules", "DEMO-001: Good: missing field"),
    "convention-missing-bad": ("rules", "DEMO-001: Bad: missing field"),
    "convention-missing-why": ("rules", "DEMO-001: Why: missing field"),
    "convention-missing-approval": ("rules", "DEMO-001: Approval: missing field"),
    "convention-invalid-approval": ("rules", "DEMO-001: Approval: not PROPOSED or APPROVED"),
    "rule-check-no-reviewer": ("rules", "DEMO-001: Check: names no tools/ check"),
    "rule-check-unknown-reviewer": ("rules", "DEMO-001: Check: names no tools/ check"),
    "rule-unknown-specialist": ("rules", "DEMO-001: Specialist: names no listed specialist"),
    "rule-lab-proven-alone": ("rules", "DEMO-001: Status: lab-proven: without work-unverified"),
    "rule-lab-evidence-missing": ("rules", "SEC-001: Lab evidence: missing field"),
    "rule-lab-evidence-bad-prefix": ("rules", "SEC-001: Lab evidence: does not start with"),
    "rule-lab-evidence-proven-no-status": ("rules", "SEC-001: Lab evidence: proven: without lab-proven in Status"),
    "rule-lab-evidence-proven-no-commit": ("rules", "SEC-001: Lab evidence: proven: no commit"),
    "rule-lab-evidence-not-proven-with-status": ("rules", "SEC-001: Lab evidence: not proven: with lab-proven in Status"),
    "rule-applies-to-missing": ("rules", "MSH-001: Applies to: missing field"),
    "rule-applies-to-invalid": ("rules", "MSH-001: Applies to: not AKS Istio add-on"),
}
# Fixtures that must give exactly one finding, besides the layout and versions ones.
SINGLE_FINDING = {name for name in CASES if name.startswith(
    ("rule-check-no-", "rule-check-unknown-", "rule-unknown-", "rule-lab-", "rule-applies-"))}

# The checks that small temporary trees, which lack the bundle layout, are run with.
CONTENT_CHECKS = ("--only", "links,rules,skills,public-safety")
REQUIRED_PATHS = (
    "AGENTS.md", "BUNDLE.md", "rules/README.md", "skills/", "naming/README.md", "templates/README.md",
    "tools/README.md", "docs/FACTORY.md", "docs/DECISIONS.md", "versions.lock.json",
)


def dotted(*parts):
    return ".".join(parts)


def colons(*parts):
    return ":".join(parts)


# The published fixtures use placeholders. Materialize negative inputs only in a
# temporary tree so the shipped fixture files can pass the same scan as the docs.
SAFETY_INPUTS = {
    "credential-assignment": ("settings.ini", "<SYNTHETIC_CREDENTIAL>", "not-a-real-value-123"),
    "internal-hostname": ("notes.md", "<SYNTHETIC_HOST>", dotted("db", "team", "internal")),
    "ipv6-outside-doc-range": ("notes.md", "<SYNTHETIC_IP>", colons("fd12", "3456", "", "1")),
    "k8s-secret-stringdata": ("manifest.yaml", "<SYNTHETIC_USERNAME>", "made-up-user"),
    "non-zero-guid": ("notes.md", "<SYNTHETIC_GUID>",
                      "-".join(("12345678", "1234", "1234", "1234", "123456789abc"))),
    "private-ipv4": ("notes.md", "<SYNTHETIC_IP>", dotted("10", "20", "30", "40")),
    "private-key-header": ("key.txt", "<SYNTHETIC_KEY_BLOCK>",
                           "-----BEGIN RSA " + "PRIVATE KEY-----\nanVuaw==\n"),
    "tenant-cloud-hostname": ("notes.md", "<SYNTHETIC_HOST>", dotted("madeupregistry", "azurecr", "io")),
}


class CheckerCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = pathlib.Path(holder.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.tree = self.tmp / "tree"
        self.tree.mkdir()

    def write(self, relpath, text, base=None):
        path = (base or self.tree) / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def run_checker(self, *args, root=None, env=None):
        # Isolate HOME and APS_DENYLIST so a local denylist cannot affect results.
        environment = {k: v for k, v in os.environ.items() if k != "APS_DENYLIST"}
        environment["HOME"] = str(self.home)
        environment.update(env or {})
        return subprocess.run(
            [sys.executable, "-B", str(CHECKER), "--root", str(root or self.tree), *args],
            capture_output=True, text=True, encoding="utf-8", env=environment, timeout=60,
        )

    def findings(self, result):
        return result.stdout.splitlines()[:-1]

    def flagged_lines(self, relpath, lines, category, *args):
        """Write one value per line and return the line numbers reported."""
        self.write(relpath, "\n".join(lines) + "\n")
        result = self.run_checker("--only", "public-safety", *args)
        prefix = f"public-safety: {relpath}:"
        return {int(line[len(prefix):].split(":")[0]) for line in self.findings(result)
                if line.startswith(prefix) and f": {category}: " in line}


class FixtureTests(CheckerCase):
    def test_good_tree_passes(self):
        result = self.run_checker(root=FIXTURES / "good")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout.splitlines()[-1],
                         r"^check_bundle: OK \(\d+ files, 11 links, 1 rules, 1 skills\)")

    def test_every_required_case_exists(self):
        self.assertEqual(sorted(p.name for p in (FIXTURES / "bad").iterdir()), sorted(CASES))

    def test_bad_cases(self):
        denylist = self.write("deny.txt", "# comment\n\nexamplecorp\n", base=self.tmp)
        for name, (expect, fragment) in CASES.items():
            with self.subTest(case=name):
                case = FIXTURES / "bad" / name
                self.assertEqual((case / "EXPECT").read_text(encoding="utf-8"), expect + "\n")
                args = ["--denylist", str(denylist)] if expect.endswith(":denylist") else []
                check, _, category = expect.partition(":")
                if name in SAFETY_INPUTS:
                    filename, placeholder, value = SAFETY_INPUTS[name]
                    case = shutil.copytree(case, self.tree / name)
                    sample = case / filename
                    sample.write_text(sample.read_text().replace(placeholder, value), encoding="utf-8")
                result = self.run_checker("--only", check, *args, root=case)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                lines = self.findings(result)
                self.assertTrue(lines)
                if check in ("layout", "versions") or name in SINGLE_FINDING:
                    self.assertEqual(len(lines), 1, result.stdout)  # one intended reason
                for line in lines:
                    self.assertRegex(line, rf"^{check}: [^:]+:\d+: ")
                    if category:
                        self.assertIn(f": {category}: ", line)
                    self.assertIn(fragment, line)
                self.assertTrue(result.stdout.splitlines()[-1].startswith(f"check_bundle: {len(lines)} findings"))


class CliTests(CheckerCase):
    def test_only_limits_checks(self):
        self.write("a.md", "[x](missing.md)\n" + dotted("10", "1", "2", "3") + "\n")
        self.write("rules/r.md", "## Notes\n")
        for only, present in (("links", {"links"}), ("rules", {"rules"}), ("skills", set()),
                              ("links,public-safety", {"links", "public-safety"})):
            with self.subTest(only=only):
                result = self.run_checker("--only", only)
                self.assertEqual({line.split(":")[0] for line in self.findings(result)}, present)
                self.assertEqual(result.returncode, 1 if present else 0)

    def test_usage_errors_exit_2(self):
        for args in (["--only", "nonsense"], ["--only", ""], ["--only", "links,"], ["--bogus"],
                     ["--denylist", str(self.tmp / "absent")]):
            with self.subTest(args=args):
                self.assertEqual(self.run_checker(*args).returncode, 2)
        self.assertEqual(self.run_checker(root=self.tmp / "absent").returncode, 2)
        self.assertEqual(self.run_checker(env={"APS_DENYLIST": str(self.tmp / "absent")}).returncode, 2)

    def test_denylist_sources_and_precedence(self):
        self.write("a.txt", "alphaterm betaterm gammaterm\n")
        self.write(".config/agent-platform-standards/denylist.txt", "GammaTerm\n", base=self.home)
        env_file = self.write("env.txt", "betaterm\ngammaterm\n", base=self.tmp)
        option_file = self.write("opt.txt", "alphaterm\n", base=self.tmp)

        def count(*args, env=None):
            result = self.run_checker(*CONTENT_CHECKS, *args, env=env)
            self.assertNotIn("no denylist", result.stdout)
            for term in ("alphaterm", "betaterm", "gammaterm"):
                self.assertNotIn(term, result.stdout.lower())
            return len(self.findings(result))

        self.assertEqual(count(), 1)
        self.assertEqual(count(env={"APS_DENYLIST": str(env_file)}), 2)
        self.assertEqual(count("--denylist", str(option_file), env={"APS_DENYLIST": str(env_file)}), 1)

    def test_no_denylist_is_noted(self):
        result = self.run_checker(*CONTENT_CHECKS)
        self.assertEqual(result.returncode, 0)
        self.assertIn("no denylist", result.stdout.splitlines()[-1])
        self.assertNotIn("no denylist", self.run_checker("--only", "links").stdout)

    def test_planning_inputs_skip_only_the_denylist(self):
        denylist = self.write("deny.txt", "examplecorp\n", base=self.tmp)
        planning = ("SPEC.md", "GOAL.md", "VISION.md", "REPORT.md", "specs/a.md", "tasks/a.md", "milestones/a.json")
        for relpath in planning + ("other.md", "docs/SPEC.md"):
            self.write(relpath, "Made for ExampleCorp\n")
        result = self.run_checker(*CONTENT_CHECKS, "--denylist", str(denylist))
        self.assertEqual(sorted(line.split(":")[1].strip() for line in self.findings(result)),
                         ["docs/SPEC.md", "other.md"])
        self.write("SPEC.md", dotted("10", "1", "2", "3") + "\n")
        self.assertIn("public-safety: SPEC.md:1: ip-address", self.run_checker().stdout)


class WalkTests(CheckerCase):
    def test_skipped_directories(self):
        bad = "[x](missing.md)\n" + dotted("10", "1", "2", "3") + "\n"
        skipped = (".git", "factory", ".agents", ".claude", ".worktrees", "__pycache__", ".venv", "venv",
                   "node_modules", "site", "tests/fixtures", "build", "deep/node_modules")
        for folder in skipped:
            self.write(folder + "/a.md", bad)
        result = self.run_checker(*CONTENT_CHECKS)
        self.assertEqual(result.returncode, 0, result.stdout)
        for folder in ("docs", "deep/factory", "deep/tests/fixtures", "deep/build"):
            self.write(folder + "/a.md", bad)
        output = self.run_checker().stdout
        for folder in ("docs", "deep/factory", "deep/tests/fixtures", "deep/build"):
            self.assertIn(f"links: {folder}/a.md:1: ", output)
            self.assertIn(f"public-safety: {folder}/a.md:2: ip-address: ", output)

    def test_binary_and_non_utf8(self):
        address = dotted("10", "1", "2", "3").encode()
        self.write("blob.bin", b"\0\n" + address)
        self.assertEqual(self.run_checker(*CONTENT_CHECKS).returncode, 0)
        self.write("latin.txt", b"\xff\xfe caf\xe9\n" + address + b"\n")
        result = self.run_checker(*CONTENT_CHECKS)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(len(self.findings(result)), 1)

    def test_links_out_of_the_tree_are_not_read(self):
        outside = self.write("outside.txt", dotted("10", "1", "2", "3") + "\n", base=self.tmp)
        (self.tree / "alias.txt").symlink_to(outside)
        self.assertEqual(self.run_checker(*CONTENT_CHECKS).returncode, 0)
        (self.tree / "pointer").symlink_to(dotted("db", "team", "corp"))
        self.assertIn("public-safety: pointer:1: hostname", self.run_checker().stdout)


class LinkTests(CheckerCase):
    def test_accepted_forms(self):
        self.write("my file.md", "# A `<NAME>` and [link](x.md), _done_!\n\n## Twice\n\n## Twice\n\nSetext\n------\n")
        self.write("x.md", "# X\n")
        self.write("pic(1).png", "x")
        self.write("docs/a.md", "\n".join([
            "# Top part",
            "[a](<../my file.md>) [b](../my%20file.md \"title\") ![c](../pic(1).png 'title')",
            "[d](#top-part) [e](../my%20file.md#a-name-and-link-done) [f](../my%20file.md#twice-1)",
            "[g](../my%20file.md#setext) [![h](../pic(1).png)](..) [i](https://example.com/none)",
            "[j](mailto:someone@example.com) `[k](none.md)` ``a ` [l](none.md)``",
            "",
            "```",
            "[m](none.md)",
            "```",
            "~~~~",
            "[n](none.md)",
            "~~~",
            "[o](none.md)",
            "~~~~",
            "",
            "[ref]: ../x.md \"title\"",
            "[^note]: footnote text",
        ]) + "\n")
        result = self.run_checker("--only", "links")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(" 13 links,", result.stdout)

    def test_rejected_forms(self):
        self.write("outside.md", "# Out\n", base=self.tmp)
        self.write("b.md", "# Once\n\n```\n# Fenced\n```\n")
        self.write("a.md", "\n".join([
            "![x](none.png)",
            "",
            "[ref]: <no such.md>",
            "",
            "[y](../outside.md)",
            "[z](b.md#once-1) [w](b.md#fenced) [v](#nowhere)",
            "[a link",
            "over lines](none.md)",
        ]) + "\n")
        result = self.run_checker("--only", "links")
        self.assertEqual([int(line.split(":")[2]) for line in self.findings(result)], [1, 3, 5, 6, 6, 6, 8])
        self.assertIn("outside the root", result.stdout)


class RuleAndSkillTests(CheckerCase):
    def test_tree_without_rules_passes(self):
        self.write("rules/README.md", "## Anything\n")
        self.assertEqual(self.run_checker("--only", "rules").returncode, 0)

    def test_missing_index_and_duplicates_across_files(self):
        rule = ("## DEMO-001: Title\n- **MUST:** It MUST hold.\n- **Check:** Reviewer: Upstream researcher\n"
                "- **Status:** lab-proven, work-unverified\n"
                "- **Source:** https://example.com/a (2026-11-26)\n- **Specialist:** Upstream researcher\n")
        self.write("rules/a.md", rule)
        self.write("rules/b.md", rule + "\n```\n## not a heading\n```\n## sec-001: x\n")
        output = self.run_checker("--only", "rules").stdout
        self.assertIn("rules: rules/b.md:1: DEMO-001: ID: duplicate rule ID", output)
        self.assertIn("DEMO-001: index: missing file rules/README.md", output)
        self.assertIn("rules: rules/b.md:11: malformed rule ID: sec-001", output)
        self.assertIn("check_bundle: 3 findings", output)

    def test_missing_name_and_description(self):
        self.write("skills/demo/SKILL.md", "---\nother: 'x'\n---\nNothing.\n")
        output = self.run_checker("--only", "skills").stdout
        for message in ("name: missing", "description: missing or empty", "body cites no rule ID"):
            self.assertIn(message, output)


class EvidenceRuleTests(CheckerCase):
    PROVEN_STATUS = "lab-proven, work-unverified"

    def check(self, rule_id, status, evidence, applies=" both"):
        self.write("rules/README.md", rule_id + "\n")
        self.write("rules/a.md", f"## {rule_id}: Title\n- **MUST:** It MUST hold.\n"
                   f"- **Check:** Reviewer: Istio and mesh\n- **Status:** {status}\n"
                   "- **Source:** https://example.com/a (2026-11-27)\n- **Specialist:** Istio and mesh\n"
                   f"- **Lab evidence:**{evidence}\n- **Applies to:**{applies}\n")
        return self.run_checker("--only", "rules")

    def test_mesh_rule_with_proven_evidence_passes(self):
        result = self.check("MSH-001", self.PROVEN_STATUS,
                            " proven: https://example.com/receipt, commit 0123abc, 2026-11-27.")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(" 1 rules,", result.stdout)

    def test_proven_evidence_needs_each_part_outside_the_url(self):
        url = "https://example.com/0123abc/2026-11-27"
        for area in ("SEC", "ENC", "MSH"):
            with self.subTest(area=area):
                prefix = f"rules: rules/a.md:7: {area}-001: Lab evidence: proven: "
                found = self.findings(self.check(f"{area}-001", self.PROVEN_STATUS, f" proven: {url}"))
                self.assertEqual(found, [prefix + "no commit", prefix + "no YYYY-MM-DD date"])
                found = self.findings(self.check(f"{area}-001", self.PROVEN_STATUS, " proven: 0123abc 2026-11-27"))
                self.assertEqual(found, [prefix + "no https URL"])

    def test_empty_evidence_fields_give_only_the_empty_finding(self):
        self.assertEqual(self.findings(self.check("MSH-001", "work-unverified", "", "")), [
            "rules: rules/a.md:7: MSH-001: Lab evidence: empty field",
            "rules: rules/a.md:8: MSH-001: Applies to: empty field",
        ])

    def test_other_areas_are_not_validated(self):
        result = self.check("DEMO-001", "work-unverified", " yes", " AKS")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_two_word_field_names_parse(self):
        lines = ["## MSH-001: Title", "- **Lab evidence:** not proven: ...", "- **Applies to:** both"]
        rules, findings = check_bundle.parse_rules([check_bundle.Record("rules/a.md", lines)])
        self.assertEqual(findings, [])
        self.assertEqual(rules[0].fields, {"Lab evidence": (2, "not proven: ..."), "Applies to": (3, "both")})

    def test_specialist_list(self):
        self.assertEqual(check_bundle.SPECIALISTS, (
            "Upstream researcher", "Istio and mesh", "Kubernetes security and encryption",
            "kagent, Substrate and agentgateway", "GitOps and naming", "Agent-friendly repository",
            "Documentation and visual design"))


class ConventionRuleTests(CheckerCase):
    BASE = ("- **MUST:** It MUST hold.\n- **Check:** Reviewer: Upstream researcher\n- **Status:** work-unverified\n"
            "- **Source:** https://example.com/a (2026-11-27)\n- **Specialist:** Upstream researcher\n")

    def rule(self, rule_id, extra=""):
        return f"## {rule_id}: Title\n{self.BASE}{extra}"

    def test_empty_and_wrongly_cased_fields(self):
        self.write("rules/README.md", "DEMO-001\n")
        self.write("naming/CONVENTION.md", self.rule(
            "DEMO-001", "- **Good:**\n- **Bad:**\n- **Why:**\n- **Approval:** proposed\n"))
        result = self.run_checker("--only", "rules")
        self.assertEqual(self.findings(result), [
            "rules: naming/CONVENTION.md:7: DEMO-001: Good: empty field",
            "rules: naming/CONVENTION.md:8: DEMO-001: Bad: empty field",
            "rules: naming/CONVENTION.md:9: DEMO-001: Why: empty field",
            "rules: naming/CONVENTION.md:10: DEMO-001: Approval: not PROPOSED or APPROVED",
        ])

    def test_approved_passes_and_other_rule_files_need_no_extra_fields(self):
        self.write("rules/README.md", "DEMO-001 DEMO-002\n")
        self.write("naming/CONVENTION.md", self.rule(
            "DEMO-001", "- **Good:** a\n- **Bad:** b\n- **Why:** c\n- **Approval:** APPROVED\n"))
        self.write("rules/a.md", self.rule("DEMO-002", "- **Approval:** maybe\n"))
        result = self.run_checker("--only", "rules")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(" 2 rules,", result.stdout)

    def test_convention_joins_duplicate_index_tool_path_and_skill_lookups(self):
        extra = "- **Good:** a\n- **Bad:** b\n- **Why:** c\n- **Approval:** PROPOSED\n"
        convention = self.rule("DEMO-001", extra) + self.rule("DEMO-002", extra)
        self.write("naming/CONVENTION.md", convention.replace("Reviewer: Upstream researcher", "`tools/absent.py`", 1))
        self.write("rules/README.md", "DEMO-001\n")
        self.write("rules/a.md", self.rule("DEMO-001"))
        self.write("skills/demo/SKILL.md",
                   "---\nname: demo\ndescription: Use when testing.\n---\n\nDEMO-002\n")
        result = self.run_checker("--only", "rules,skills")
        output = result.stdout
        self.assertIn("rules: rules/a.md:1: DEMO-001: ID: duplicate rule ID", output)
        self.assertIn("DEMO-002: index: not listed in rules/README.md", output)
        self.assertIn("rules: naming/CONVENTION.md:3: DEMO-001: Check: path does not exist", output)
        self.assertEqual(len(self.findings(result)), 3, output)


class SecretTests(CheckerCase):
    def test_token_shapes_are_found_and_redacted(self):
        body = "Q" * 40
        tokens = [
            "AKIA" + "Q" * 16,
            "ASIA" + "7" * 16,
            *("gh" + kind + "_" + body for kind in "pousr"),
            "github" + "_pat_" + body,
            "xox" + "b-" + "1" * 12,
            "sk" + "-" + body,
            "AIza" + "Q" * 35,
            ".".join(["ey" + "J" + "a" * 12, "ey" + "J" + "b" * 12, "c" * 12]),
            "Account" + "Key=" + body,
            "SharedAccess" + "Key=" + body,
        ]
        for number, value in enumerate(tokens):
            with self.subTest(number=number):
                # In a plain line, and echoed through another check's message and a file name.
                self.write("a.md", f"value {value} here\n\n[x]({value})\n")
                self.write("rules/b.md", f"## {value}\n")
                result = self.run_checker()
                self.assertEqual(result.returncode, 1)
                self.assertIn("public-safety: a.md:1: secret: ", result.stdout)
                self.assertIn("links: a.md:3: ", result.stdout)
                self.assertNotIn(value, result.stdout + result.stderr)
                self.assertNotIn(value[:12], result.stdout)

    def test_credential_assignments(self):
        value = "z9" * 5
        keys = ["password", "PassWd", "pwd", "client_secret", "client-secret", "clientsecret", "api_key",
                "api-key", "apikey", "access_key", "auth-token", "authtoken", "secret", "token"]
        bad = [f"{key}{'='}{value}" for key in keys]
        bad += [f'"{keys[0]}": "{value}"', f"{keys[0]} : '{'two words'}'", f"{keys[0]}:   {value}"]
        self.assertEqual(self.flagged_lines("bad.txt", bad, "secret"), set(range(1, len(bad) + 1)))
        allowed = ["<NAME>-and-more", "${NAME_HERE}", "{{ name_here }}", "$(print name)", "replace_me",
                   "CHANGEME", "Redacted", "***", "short", '""', '"<NAME>"']
        good = [f"{keys[0]}{':'} {item}" for item in allowed] + [f"my_{keys[0]}{'='}{value}", f"{keys[-1]}s are rotated"]
        self.assertEqual(self.flagged_lines("good.txt", good, "secret"), set())
        self.assertNotIn(value, self.run_checker().stdout)

    def manifest(self, *body):
        return "\n".join(["apiVersion: v1", "kind" + ": Secret", "metadata:", "  name: demo", *body]) + "\n"

    def test_secret_manifests(self):
        literal = [
            self.manifest("data:", "  tls.crt: bWFkZS11cA=="),
            self.manifest("stringData:", "  config: |", "    <NAME>"),
            self.manifest("stringData: {user: made-up}"),
            self.manifest("data: {", "  user: bWFkZS11cA==", "}"),
            self.manifest("stringData:", "  user:", "    made-up"),
            '{"kind": "Secret", "stringData": {"user": "made-up"}}\n',
            "kind: List\nitems:\n- apiVersion: v1\n  data:\n    user: bWFk\n  kind: Secret\n",
            "kind: ConfigMap\n---\n" + self.manifest("data:", "  user: bWFk"),
            "{{- if .Values.on }}\n" + self.manifest("data:", "  user: bWFk") + "{{- end }}\n",
        ]
        for number, text in enumerate(literal):
            for relpath, content in (("m.yaml", text), ("m.yml", text),
                                     ("m.md", "- step\n\n  ```yaml\n" + "".join(
                                         "  " + line for line in text.splitlines(True)) + "  ```\n")):
                with self.subTest(number=number, relpath=relpath):
                    path = self.write(relpath, content)
                    result = self.run_checker("--only", "public-safety")
                    self.assertIn(": ".join(("secret", "kubernetes-secret-manifest")), result.stdout, content)
                    self.assertNotIn("made-up", result.stdout)
                    path.unlink()

    def test_secret_manifests_with_placeholders_and_other_kinds_pass(self):
        self.write("a.yaml", self.manifest("stringData:", "  user: <USER>", "  other: '${OTHER}'",
                                           "  more: changeme  # note", "data: {}", "type: Opaque"))
        self.write("b.yaml", "kind: ConfigMap\ndata:\n  user: made-up\n---\n" + self.manifest("type: Opaque"))
        self.write("c.yaml", "kind: List\nitems:\n- kind: Secret\n  stringData:\n    user: <USER>\n"
                             "- kind: ConfigMap\n  data:\n    user: made-up\n")
        result = self.run_checker("--only", "public-safety")
        self.assertEqual(result.returncode, 0, result.stdout)


class HostAndAddressTests(CheckerCase):
    def test_hostnames(self):
        bad = [dotted("db", last) for last in
               ("internal", "corp", "lan", "intranet", "private", "localdomain", "local", "LOCAL")]
        bad += [dotted("printer", "home", "arpa"), dotted("mycluster", "local")]
        bad += [dotted("tenant", suffix) for suffix in (
            "azmk8s.io", "azurecr.io", "vault.azure.net", "core.windows.net", "servicebus.windows.net",
            "azurewebsites.net", "openai.azure.com", "cognitiveservices.azure.com", "amazonaws.com")]
        bad += [dotted("store", "privatelink", "net"), "see " + dotted("db", "corp") + "."]
        self.assertEqual(self.flagged_lines("bad.txt", bad, "hostname"), set(range(1, len(bad) + 1)))
        good = [
            "a local word, corp and internal",
            dotted("svc", "ns", "svc", "cluster", "local"),
            dotted("cluster", "local"),
            dotted("settings", "local", "json"),
            "<ACR_NAME>" + dotted("", "azurecr", "io"),
            "${NAME}" + dotted("", "vault", "azure", "net"),
            "<NAME>" + dotted("", "privatelink", "azurecr", "io"),
            "the suffix " + dotted("azurecr", "io"),
            dotted("www", "example", "com"),
            dotted("db", "corp", "example"),
            dotted("db", "corp", "test"),
            dotted("db", "corp", "invalid"),
        ]
        self.assertEqual(self.flagged_lines("good.txt", good, "hostname"), set())

    def test_underscore_placeholders_before_a_cloud_suffix(self):
        # "_" is not a host label character; the closing ">" or "}" must still excuse the host.
        registry = dotted("", "azurecr", "io")
        regional = dotted("", "eastus", "azmk8s", "io")
        private = dotted("", "privatelink", "azurecr", "io")
        names = ("<ACR_NAME>", "<acr_name>", "<MY_ACR_NAME>", "{acr_name}", "${ACR_NAME}", "{{ acr_name }}")
        good = [name + suffix for name in names for suffix in (registry, regional, private)]
        good += ["<ACR_NAME>-prod" + registry, "push to `<ACR_NAME>" + registry + "/app:1` now",
                 "https://<ACR_NAME>" + registry + "/v2/"]
        self.assertEqual(self.flagged_lines("good.txt", good, "hostname"), set())
        # Without a closing ">" or "}" an underscore name is not a placeholder.
        bad = [name + registry for name in ("ACR_NAME", "$ACR_NAME", "my_registry", "<ACR_NAME> my_registry")]
        self.assertEqual(self.flagged_lines("bad.txt", bad, "hostname"), set(range(1, len(bad) + 1)))

    def test_addresses(self):
        bad = [
            dotted("10", "0", "0", "1"), dotted("172", "16", "0", "0") + "/12", dotted("192", "168", "1", "1") + ".",
            dotted("8", "8", "8", "8"), dotted("127", "0", "0", "2"),
            colons("fe80", "", "1"), colons("fd00", "", ""), "addr:" + colons("fd00", "", "1"),
            "[" + colons("2001", "db9", "", "1") + "]", colons(*"12345678"),
            "see " + colons("fd00", "", "1") + ":",
        ]
        self.assertEqual(self.flagged_lines("bad.txt", bad, "ip-address"), set(range(1, len(bad) + 1)))
        good = [
            "192.0.2.0/24 198.51.100.7 203.0.113.255 127.0.0.1 0.0.0.0",
            "2001:db8::/32 2001:db8:1::5 ::1 ::",
            dotted("1", "2", "3", "4", "5"), dotted("300", "1", "1", "1"), "at 12:34:56",
            colons("aa", "bb", "cc", "dd", "ee", "ff"), "std" + colons("", "", "add") + "er",
        ]
        self.assertEqual(self.flagged_lines("good.txt", good, "ip-address"), set())

    def test_guids(self):
        value = "-".join(["abcdef01", "2345", "6789", "abcd", "ef0123456789"])
        zero = "-".join("0" * n for n in (8, 4, 4, 4, 12))
        self.assertEqual(self.flagged_lines("a.txt", [value, value.upper(), zero], "tenant-id"), {1, 2})

    def test_output_never_holds_a_full_match(self):
        short = colons("fc", "", "")  # shorter than the 4-character preview
        term = "zq7"
        host = dotted(term, "corp")
        denylist = self.write("deny.txt", term + "\n", base=self.tmp)
        self.write(f"{term}/a.md", f"{short} {host}\n[x]({host})\n[y](%0Aforged)\n")
        result = self.run_checker(*CONTENT_CHECKS, "--denylist", str(denylist))
        for value in (short, host, term):
            self.assertNotIn(value, result.stdout)
        self.assertIn("[denylist term #1]/a.md:1: ", result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), len(self.findings(result)) + 1)
        for line in self.findings(result):
            self.assertRegex(line, r"^(links|public-safety): ")


class LayoutTests(CheckerCase):
    def setUp(self):
        super().setUp()
        shutil.copytree(FIXTURES / "good", self.tree, dirs_exist_ok=True)

    def layout(self):
        result = self.run_checker("--only", "layout")
        found = self.findings(result)
        self.assertEqual(result.returncode, 1 if found else 0, result.stdout + result.stderr)
        return found

    def test_each_missing_path_is_named(self):
        for path in REQUIRED_PATHS:
            with self.subTest(path=path):
                target = self.tree / path
                aside = self.tmp / "aside"
                target.rename(aside)
                self.assertEqual(self.layout(), [f"layout: {path}:1: missing required path"])
                aside.rename(target)
        self.assertEqual(self.layout(), [])

    def test_skills_must_be_a_directory(self):
        shutil.rmtree(self.tree / "skills")
        self.write("skills", "x\n")
        self.assertEqual(self.layout(), ["layout: skills/:1: missing required path"])

    def test_each_bundle_link_is_required_and_code_is_not_a_link(self):
        bundle = (self.tree / "BUNDLE.md").read_text(encoding="utf-8")
        for path in REQUIRED_PATHS[2:]:
            link = f"[{path}]({path})"
            for replacement in (path, f"`{link}`", f"\n```\n{link}\n```\n"):
                with self.subTest(path=path, replacement=replacement):
                    self.assertIn(link, bundle)
                    self.write("BUNDLE.md", bundle.replace(link, replacement))
                    self.assertEqual(self.layout(), [f"layout: BUNDLE.md:1: no link to {path}"])

    def test_link_forms(self):
        self.write("AGENTS.md", "`[BUNDLE.md](BUNDLE.md)`\n")
        self.assertEqual(self.layout(), ["layout: AGENTS.md:1: no link to BUNDLE.md"])
        self.write("AGENTS.md", "[entry](./BUNDLE%2Emd#top)\n")
        bundle = (self.tree / "BUNDLE.md").read_text(encoding="utf-8")
        self.write("BUNDLE.md", bundle.replace("](skills/)", "](skills)"))
        self.assertEqual(self.layout(), [])


class VersionsTests(CheckerCase):
    ENTRY = {"version": "v1", "latest_stable": "v1", "released": "2026-11-26",
             "source": "https://example.com/v1", "checked": "2026-11-26", "reason": ""}

    def versions(self, content, *args):
        if not isinstance(content, (str, bytes)):
            content = json.dumps(content)
        self.write("versions.lock.json", content)
        result = self.run_checker("--only", "versions", *args)
        found = self.findings(result)
        self.assertEqual(result.returncode, 1 if found else 0, result.stdout + result.stderr)
        return found

    def lock(self, **changes):
        return {"checked": "2026-11-26", "components": {"demo": {**self.ENTRY, **changes}}}

    def test_accepted(self):
        self.assertEqual(self.versions(self.lock()), [])
        self.assertEqual(self.versions(self.lock(latest_stable="v2", reason="why")), [])
        self.assertEqual(self.run_checker("--only", "versions", root=self.tmp / "home").returncode, 0)

    def test_every_required_field(self):
        for field in self.ENTRY:
            with self.subTest(field=field):
                lock = self.lock()
                del lock["components"]["demo"][field]
                self.assertEqual(self.versions(lock),
                                 [f"versions: versions.lock.json:1: component field {field}: missing: demo"])
        for key in ("checked", "components"):
            with self.subTest(key=key):
                lock = self.lock()
                del lock[key]
                self.assertEqual(self.versions(lock), [f"versions: versions.lock.json:1: missing top-level {key}"])

    def test_bad_values(self):
        for changes, message in (
            ({"checked": "26-11-2026"}, "component field checked: not YYYY-MM-DD"),
            ({"released": "2026-11-26T00:00"}, "component field released: not YYYY-MM-DD"),
            ({"source": "git://example.com"}, "component field source: does not start with https://"),
            ({"latest_stable": "v2", "reason": "  "}, "component field reason: empty although"),
        ):
            with self.subTest(changes=changes):
                found = self.versions(self.lock(**changes))
                self.assertEqual(len(found), 1, found)
                self.assertIn(message, found[0])
        found = self.versions({**self.lock(), "checked": "yesterday"})
        self.assertIn("top-level checked: not YYYY-MM-DD", found[0])

    def test_wrong_shapes_are_findings(self):
        deep = "[" * 100000
        for content in ("", "{", deep, b"\xff{}", b"{}\0", '{"checked": NaN}', "[]", "null", "1", '"x"',
                        {"checked": 1, "components": {}}, {"checked": "2026-11-26", "components": []},
                        {"checked": "2026-11-26", "components": None},
                        {"checked": "2026-11-26", "components": {"demo": "v1"}},
                        self.lock(version=1, released=None, source=[], reason={})):
            with self.subTest(content=str(content)[:60]):
                found = self.versions(content)
                self.assertTrue(found)
                for line in found:
                    self.assertTrue(line.startswith("versions: versions.lock.json:"), line)

    def test_component_names_are_redacted(self):
        token = "gh" + "p_" + "Q" * 40
        denylist = self.write("deny.txt", "examplecorp\n", base=self.tmp)
        lock = {"checked": "2026-11-26", "components": {token: 1, "examplecorp\nforged": 1}}
        output = "\n".join(self.versions(lock, "--denylist", str(denylist)))
        self.assertNotIn(token[:12], output)
        self.assertNotIn("examplecorp", output)
        self.assertIn("[denylist term #1]?forged", output)
        self.assertEqual(len(output.splitlines()), 2)


class NamingGateTests(CheckerCase):
    AGENT = ("apiVersion: api.kagent.dev/v1alpha3\nkind: Agent\nmetadata:\n"
             "  name: {}\n  namespace: uk8s-observability-agents\n")

    def naming(self, *args):
        result = self.run_checker("--only", "naming", *args)
        self.assertEqual(result.stderr, "")
        found = self.findings(result)
        self.assertEqual(result.returncode, 1 if found else 0, result.stdout)
        return found

    def test_paths_are_root_relative_and_unsupported_yaml_is_a_finding(self):
        self.write("deploy/a.yaml", "kind: Agent\nmetadata: &x\n")
        self.write("deploy/b.yml", self.AGENT.format("uk8s-grafana-evidence"))
        found = self.naming()
        self.assertEqual(found[0], "naming: deploy/a.yaml:2: unsupported YAML: anchor")
        self.assertTrue(found[1].startswith('naming: deploy/b.yml:4: NAM-003: Agent metadata.name "uk8s-grafana-evidence": '))
        self.assertEqual(len(found), 2)
        self.assertIn("naming: deploy/b.yml:4: ", self.run_checker().stdout)  # runs by default

    def test_files_that_are_not_checked(self):
        for relpath in ("tests/fixtures/a.yaml", "node_modules/a.yaml", "factory/a.yaml", "a.txt"):
            self.write(relpath, self.AGENT.format("Bad_Name"))
        self.write("values.yaml", "name: Bad_Name\nitems:\n  kind: Agent\nanchor: &x y\n")
        outside = self.write("outside.yaml", self.AGENT.format("Bad_Name"), base=self.tmp)
        (self.tree / "linked.yaml").symlink_to(outside)
        self.assertEqual(self.naming(), [])

    def test_non_utf8_manifest_is_a_finding(self):
        self.write("a.yaml", b"kind: Agent\n# \xff\n")
        self.assertEqual(self.naming(), ["naming: a.yaml: unreadable file (UnicodeDecodeError)"])

    def test_denylist_terms_never_appear(self):
        denylist = self.write("deny.txt", "zzqterm\n", base=self.tmp)
        self.write("zzqterm/ZZQterm.yaml", self.AGENT.format("uk8s-zzqterm-evidence-agent"))
        self.write("zzqterm.yaml", "kind: Agent\nzzqterm: 1\nzzqterm: 2\n")
        found = self.naming("--denylist", str(denylist))
        self.assertEqual(len(found), 2)
        self.assertIn("unsupported YAML: duplicate key", "\n".join(found))
        self.assertIn("NAM-002", "\n".join(found))
        self.assertNotIn("zzqterm", "\n".join(found).lower())


if __name__ == "__main__":
    unittest.main()
