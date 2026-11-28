"""Offline contract tests for the public export."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
NAME = "agent-platform-standards"


class ExportTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.temp = Path(holder.name)
        self.source = self.temp / "source"
        self.source.mkdir()
        self.output = self.temp / "out"
        self.env = dict(os.environ)
        self.env.pop("PUBLIC_SAFETY_DENYLIST", None)
        self.env.pop("APS_DENYLIST", None)
        self.env["HOME"] = str(self.temp)
        self.env.pop("PYTHONDONTWRITEBYTECODE", None)
        (self.source / "tools").mkdir()
        for name in ("export_bundle.py", "check_bundle.py"):
            shutil.copy2(ROOT / "tools" / name, self.source / "tools" / name)
        shutil.copytree(ROOT / "scripts" / "export", self.source / "scripts" / "export")
        shutil.copy2(ROOT / "scripts" / "export-bundle.sh", self.source / "scripts")
        self.write("AGENTS.md", "[Bundle](BUNDLE.md)\n")

    def write(self, relative, content):
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def export(self, output=None):
        return subprocess.run(
            ["bash", str(self.source / "scripts" / "export-bundle.sh"), str(output or self.output)],
            env=self.env, capture_output=True, text=True, timeout=60,
        )

    def assert_passed(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assert_rejected(self, result, finding):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(finding, result.stderr)
        self.assertFalse((self.output / NAME).exists())
        self.assertNotIn("Exported", result.stdout)

    def test_public_safety_findings(self):
        term = "fictional-employer-" + "canary"
        denylist = self.temp / "private-denylist"
        denylist.write_text(f"# local list\n{term}\nDICE\nUK8S\n", encoding="utf-8")
        self.env["PUBLIC_SAFETY_DENYLIST"] = str(denylist)
        cases = (
            ("-----BEGIN " + "PRIVATE KEY-----", "private-key-header"),
            (term.upper(), "denylist"),
            (".".join(("gateway", "team", "internal")), "internal-host"),
            ("-".join(("12345678", "1234", "1234", "1234", "123456789abc")), "tenant-id"),
            (".".join(("10", "20", "30", "40")), "ip-address"),
            (".".join(("eyJhbGci", "eyJzdWIi", "sig")), "token-like value"),
            ("glpat-" + "a" * 24, "token-like value"),
        )
        for value, category in cases:
            with self.subTest(category=category):
                path = "tests/fixtures/canary.txt"
                self.write(path, f"DICE and UK8S\n{value}\n")
                result = self.export()
                self.assert_rejected(result, f"{path}:2: ")
                self.assertIn(category, result.stderr)
                self.assertNotIn(f"{path}:1: ", result.stderr)
                self.assertNotIn(value, result.stdout + result.stderr)

    def test_private_model_gateway_is_rejected_outside_evidence_and_docs(self):
        host = ".".join(("ai-gateway", "agentgateway-system"))
        path = "cluster/values/kagent.yaml"
        for value in (host, f"http://{host.upper()}.svc.cluster.local/model/v1"):
            with self.subTest(value=value):
                self.write(path, f"baseUrl: {value}\n")
                result = self.export()
                self.assert_rejected(result, f"{path}:1: public-safety: private model gateway hostname")
                self.assertNotIn(host, (result.stdout + result.stderr).lower())

    def test_kubeconfig_contents_under_an_unrelated_name(self):
        path = "tools/site/connection.yaml"
        self.write(path, "apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\nusers: []\n")
        self.assert_rejected(self.export(), f"{path}:3: " + "secret" + ": kubeconfig structure")

    def test_unknown_top_level_path_fails_closed(self):
        self.write("unclassified.txt", "ordinary content\n")
        self.assert_rejected(self.export(), "unclassified.txt:1: unknown top-level path")

    def test_nested_symlink_fails_closed(self):
        private = self.temp / "private"
        private.write_text("outside the source tree\n", encoding="utf-8")
        (self.source / "tools" / "linked.txt").symlink_to(private)
        self.assert_rejected(self.export(), "tools/linked.txt:1: expected a regular file or directory")

    def test_denylist_path_and_unreadable_denylist(self):
        self.env["PUBLIC_SAFETY_DENYLIST"] = str(self.temp / "private-denylist")
        result = self.export()
        self.assertEqual(result.returncode, 2)
        self.assertIn("cannot read PUBLIC_SAFETY_DENYLIST", result.stderr)
        term = "private" + "-employer-marker"
        Path(self.env["PUBLIC_SAFETY_DENYLIST"]).write_text(term, encoding="utf-8")
        self.write(f"docs/{term}/notes.md", "clean content\n")
        result = self.export()
        self.assert_rejected(result, "denylist: path matches term")
        self.assertNotIn(term, result.stdout + result.stderr)

    def test_clean_export_is_deterministic_and_excludes_denied_paths(self):
        # Copy the runnable bundle without checkout metadata or local runtime files.
        for name in ("rules", "skills", "templates", "profiles", "naming", "tools", "scripts", "cluster", "rgd",
                     "policies", "dashboards", "examples", "docs", "docs-site", "schemas", "tests", "evidence",
                     "catalog", "charts"):
            shutil.copytree(ROOT / name, self.source / name, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("README.md", "BUNDLE.md", "BACKLOG.md", "WORK-AGENT-PROMPT.md",
                     "versions.lock.json", "mkdocs.yml", "requirements-docs.txt"):
            shutil.copy2(ROOT / name, self.source)
        self.write("AGENTS.md", (ROOT / "AGENTS.md").read_text())
        denied = ("factory/private", "specs/private", "tasks/private", "milestones/private", "build/private",
                  "charts/uk8s-agent-stack/charts/private.tgz", "charts/uk8s-agent-stack/crds/private.yaml",
                  ".git/config", ".gitignore", "DIRECT-RUN-rebuild-fix2.txt", "docs/direct-runs/private", "docs/.env" + ".local", "docs/kubeconfig",
                  "tools/__pycache__/private", "docs/access-token.txt", "docs/private.pem", "evidence/private.key")
        for path in denied:
            self.write(path, "-----BEGIN " + "PRIVATE KEY-----\n")
        self.write("docs/products.txt", "DICE and UK8S\n")
        first = self.export()
        self.assert_passed(first)
        self.assertIn("git " + "push", first.stdout)
        bundle = self.output / NAME
        alternate = self.temp / "second"
        self.assert_passed(self.export(alternate))
        self.assertEqual((bundle / "SHA256SUMS").read_bytes(), (alternate / NAME / "SHA256SUMS").read_bytes())
        for path in denied:
            self.assertFalse((bundle / path).exists(), path)
        self.assertFalse((bundle / ".git").exists())
        self.assertNotIn("software-factory:", (bundle / "AGENTS.md").read_text())
        verify = bundle / "verify-bundle.sh"
        self.assert_passed(subprocess.run(
            [str(verify)], cwd=bundle, env=self.env, capture_output=True, text=True, timeout=150,
        ))
        self.assertEqual(list(bundle.rglob("__pycache__")), [])
        (bundle / "docs" / "products.txt").write_text("Changed after export\n", encoding="utf-8")
        checked = subprocess.run([str(verify)], cwd=bundle, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("SHA256SUMS:1: file inventory or content differs", checked.stderr)

    def publish(self, record):
        return subprocess.run(["bash", str(self.source / "scripts" / "export-bundle.sh"), "--publish", str(record),
                               str(self.output)], env=self.env, capture_output=True, text=True, timeout=60)

    def review(self, lines, reviewer="A Reviewer", date="2026-11-28"):
        record = self.temp / "screenshot-review.txt"
        record.write_text("\n".join([f"reviewer: {reviewer}", f"date: {date}", *lines]) + "\n", encoding="utf-8")
        return record

    def test_publish_requires_the_denylist_and_a_screenshot_review(self):
        # Sol A9: publication staging is refused without the private denylist; a dry export only warns.
        result = self.publish(self.review([]))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("publish refused: set PUBLIC_SAFETY_DENYLIST", result.stderr)
        self.assertFalse((self.output / NAME).exists())
        denylist = self.temp / "private-denylist"
        denylist.write_text("fictional-employer-canary\n", encoding="utf-8")
        self.env["PUBLIC_SAFETY_DENYLIST"] = str(denylist)
        result = subprocess.run(["python3", "-B", "-I", str(self.source / "tools" / "export_bundle.py"), "publish",
                                 str(self.output)], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("screenshot disclosure review", result.stderr)
        self.assert_passed(self.publish(self.review([])))

    def test_publish_refuses_a_denylist_without_effective_terms(self):
        # Sol A7 (second review): an empty list, comments only, or only public product names scans for nothing.
        denylist = self.temp / "private-denylist"
        self.env["PUBLIC_SAFETY_DENYLIST"] = str(denylist)
        for content in ("", "# nothing yet\n\n", "DICE\nUK8S\n"):
            denylist.write_text(content, encoding="utf-8")
            with self.subTest(content=content):
                result = self.publish(self.review([]))
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("no effective terms", result.stderr)
                self.assertFalse((self.output / NAME).exists())

    def test_publish_binds_the_review_to_each_staged_screenshot_hash(self):
        # Sol A7 (second review): the record names reviewer, date and the SHA-256 of every staged PNG.
        import hashlib
        png = "docs/screenshots/site-dark.png"
        (self.source / png).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / png, self.source / png)
        digest = hashlib.sha256((self.source / png).read_bytes()).hexdigest()
        denylist = self.temp / "private-denylist"
        denylist.write_text("fictional-employer-canary\n", encoding="utf-8")
        self.env["PUBLIC_SAFETY_DENYLIST"] = str(denylist)
        refused = (([], "missing from the screenshot review record"),
                   ([f"{'0' * 64}  {png}"], "SHA-256 mismatch"),
                   ([f"{digest}  {png}", f"{digest}  docs/screenshots/site-light.png"], "not staged"),
                   (["not a hash line"], "screenshot review record:3"))
        for lines, finding in refused:
            with self.subTest(finding=finding):
                self.assert_rejected(self.publish(self.review(lines)), finding)
        for kwargs, finding in (({"reviewer": ""}, "no reviewer"), ({"date": "yesterday"}, "YYYY-MM-DD")):
            with self.subTest(finding=finding):
                self.assert_rejected(self.publish(self.review([f"{digest}  {png}"], **kwargs)), finding)
        inside = self.source / "review.txt"
        inside.write_text(self.review([f"{digest}  {png}"]).read_text(encoding="utf-8"), encoding="utf-8")
        self.assert_rejected(self.publish(inside), "outside the source tree")
        inside.unlink()
        result = self.publish(self.review([f"{digest}  {png}"]))
        self.assert_passed(result)
        self.assertIn("1 staged screenshot(s) match the record by A Reviewer on 2026-11-28", result.stdout)

    def test_dry_export_without_a_denylist_warns(self):
        result = self.export()
        self.assert_passed(result)
        self.assertIn("warning: PUBLIC_SAFETY_DENYLIST is not set", result.stderr)

    def test_observed_service_names_must_be_placeholders(self):
        self.write("evidence/receipt.md", "child span POST kagent-controller.kagent.svc.cluster.local:8083\n")
        self.assert_rejected(self.export(), "observed service name outside the uk8s-* namespaces")

    def test_own_and_placeholder_service_names_are_allowed(self):
        self.write("evidence/receipt.md", "uk8s-tempo.uk8s-observability.svc.cluster.local and "
                   "<KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local and "
                   "kube-dns.kube-system.svc.cluster.local\n")
        self.assert_passed(self.export())

