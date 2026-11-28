"""The agent change review gate (scripts/review-agent-change.sh, tools/review/review.py, rules/review.md).

Each test copies the bundle into a temporary git repository, makes one change there and runs the gate offline.
"""

import json
import os
import re
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "review"
GOOD = "examples/gitops/secure-agents/linkcheck.yaml"
BAD = "examples/gitops/secure-agents/ticket-reader.yaml"
SYNTHETIC_CREDENTIAL = "sk-" + "synthetic-0123456789abcdef"
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def run(cwd, *args, check=True):
    return subprocess.run(args, cwd=cwd, env=ENV, capture_output=True, text=True, check=check)


class Copy:
    """A temporary git repository holding the bundle's files, committed once as the base."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "bundle"
        files = run(ROOT, "git", "ls-files", "-co", "--exclude-standard", "-z").stdout.split("\0")
        for name in filter(None, files):
            source = ROOT / name
            if source.is_file():
                target = self.root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        run(self.root, "git", "init", "-q", "-b", "main")
        run(self.root, "git", "add", "-A")
        run(self.root, "git", "commit", "-q", "--no-verify", "-m", "base")

    def apply(self, fixture):
        for source in (FIXTURES / fixture).rglob("*"):
            relative = source.relative_to(FIXTURES / fixture).as_posix()
            if source.is_file() and relative.startswith("examples/"):
                target = self.root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                if fixture == "bad" and relative == BAD:
                    target.write_text(target.read_text().replace("<SYNTHETIC_CREDENTIAL>", SYNTHETIC_CREDENTIAL),
                                      encoding="utf-8")
        rows = FIXTURES / fixture / "grant-rows.json"
        if rows.is_file():
            matrix_path = self.root / "examples" / "grant-matrix.json"
            matrix, extra = json.loads(matrix_path.read_text()), json.loads(rows.read_text())
            matrix["namespaces"] = sorted(set(matrix["namespaces"]) | set(extra["namespaces"]))
            matrix["grants"] += extra["grants"]
            matrix_path.write_text(json.dumps(matrix, indent=2) + "\n")
        deletions = FIXTURES / fixture / "DELETE"
        for line in deletions.read_text().splitlines() if deletions.is_file() else []:
            if line.strip() and not line.startswith("#"):
                (self.root / line.strip()).unlink()

    def commit(self, hooks):
        if hooks:
            run(self.root, "bash", "scripts/install-hooks.sh")
        run(self.root, "git", "add", "-A")
        run(self.root, "git", "commit", "-q", *([] if hooks else ["--no-verify"]), "-m", "change")

    def gate(self, base="HEAD~1", head="HEAD"):
        out = self.root.parent / "review"
        done = run(self.root, "bash", "scripts/review-agent-change.sh", base, head, "--out", str(out), check=False)
        report = json.loads((out / "review.json").read_text()) if (out / "review.json").is_file() else None
        return done, report

    def close(self):
        self.tmp.cleanup()


class ReviewGateTests(unittest.TestCase):
    def setUp(self):
        self.copy = Copy()
        self.addCleanup(self.copy.close)

    def test_good_agent_change_passes(self):
        self.copy.apply("good")
        self.copy.commit(hooks=True)
        done, report = self.copy.gate()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(report["blocking"], [])
        self.assertIn(GOOD, [r["file"] for r in report["reviewed"]])
        self.assertEqual(report["profiles"][GOOD], "kagent-1.0")
        checks = {p["check"] for p in report["passed"]}
        self.assertTrue({"kro", "naming", "schema", "manifests", "drift", "public-safety", "sync"} <= checks, checks)
        self.assertTrue((self.copy.root.parent / "review" / "review.md").is_file())

    def test_bad_agent_change_is_blocked_with_each_finding_named(self):
        self.copy.apply("bad")
        self.copy.commit(hooks=False)
        done, report = self.copy.gate()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        by_rule = {}
        for row in report["blocking"]:
            by_rule.setdefault(row["rule_id"], set()).add(row["file"])
            self.assertTrue(row["line"] >= 1 and row["evidence"] and row["fix"] and row["severity"], row)
        expected = {
            "KRO-002": BAD,   # the wildcard tool
            "KRO-003": BAD,   # a wildcard audience
            "NAM-001": BAD,   # wrong name
            "SEC-001": BAD,   # a credential value
            "REV-004": BAD,   # state-changing grants for a read-only purpose
            "MSH-001": "examples/gitops/agents/support-triage",  # no mesh policy left
        }
        for rule, path in expected.items():
            self.assertIn(rule, by_rule, sorted(by_rule))
            self.assertTrue(any(f.startswith(path) for f in by_rule[rule]), (rule, by_rule[rule]))
        self.assertNotIn(SYNTHETIC_CREDENTIAL, json.dumps(report))  # the finding redacts the value
        self.assertTrue(report["verdict"].startswith("BLOCKED"))

    def test_grants_outside_the_matrix_block(self):
        self.copy.apply("good")
        matrix_path = self.copy.root / "examples" / "grant-matrix.json"
        matrix = json.loads(matrix_path.read_text())
        matrix["grants"][-1]["tools"] = ["docs_get_page"]  # the reviewed row approves one tool, the request asks for two
        matrix_path.write_text(json.dumps(matrix, indent=2) + "\n")
        self.copy.commit(hooks=True)
        done, report = self.copy.gate()
        self.assertEqual(done.returncode, 1)
        self.assertEqual({r["rule_id"] for r in report["blocking"]}, {"SEC-002", "SEC-003"})
        self.assertIn("REV-005", {r["rule_id"] for r in report["advisory"]})

    def test_stale_generated_docs_block(self):
        self.copy.apply("good")
        self.copy.commit(hooks=False)  # the author skipped the pre-commit hook
        done, report = self.copy.gate()
        self.assertEqual(done.returncode, 1)
        self.assertEqual({r["rule_id"] for r in report["blocking"]}, {"REV-006"})

    def test_change_without_agents_passes_and_bad_ref_is_a_usage_error(self):
        (self.copy.root / "BACKLOG.md").write_text("A change that touches no agent.\n")
        self.copy.commit(hooks=False)
        done, report = self.copy.gate()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(report["reviewed"], [])
        done, _ = self.copy.gate(base="no-such-ref")
        self.assertEqual(done.returncode, 2)


class DocsFollowAgentsTests(unittest.TestCase):
    """docs/REALTIME.md: committing one owner request regenerates every generated view of the agents."""

    def test_committing_an_owner_request_regenerates_map_graph_live_map_and_site_pages(self):
        copy = Copy()
        self.addCleanup(copy.close)
        name = "uk8s-docs-linkcheck"
        outputs = ["docs/agent-map/agent-map.json", "docs/agent-map/index.html", "docs/agent-map/graph/graph.json",
                   "docs/agent-map/graph/graph.html", "docs/agent-map/live/live-map.json", "docs/agent-map/live/live.html"]
        for path in outputs:
            self.assertNotIn(name, (copy.root / path).read_text(), path)
        copy.apply("good")
        copy.commit(hooks=True)  # the only step: commit with the hooks installed
        self.assertEqual(run(copy.root, "git", "status", "--porcelain").stdout, "")
        committed = run(copy.root, "git", "show", "--name-only", "--format=", "HEAD").stdout.split()
        for path in outputs:
            self.assertIn(path, committed)
            self.assertIn(name, (copy.root / path).read_text(), path)
        live = json.loads((copy.root / "docs/agent-map/live/live-map.json").read_text())
        self.assertIn(name, json.dumps(live))
        # The site pages are generated at build time from the same GitOps files (tools/site/build_site.py).
        script = ("import sys, pathlib; sys.path.insert(0, 'tools/site'); import build_site as b; "
                  "docs = pathlib.Path('build/site-docs'); "
                  "b.assemble(docs, b.gitops_files(b.EXAMPLE, []), [], False); "
                  "print('\\n'.join(p.read_text() for p in docs.rglob('*') if p.suffix in ('.md', '.json', '.html')))")
        pages = run(copy.root, sys.executable, "-B", "-c", script).stdout
        self.assertIn(name, pages)


class ReviewerRequestTests(unittest.TestCase):
    """tools/review/ask_reviewer.py: advisory, pointer-only, skipped when no endpoint is configured."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = pathlib.Path(self.tmp.name)
        self.report = self.out / "review.json"
        self.report.write_text(json.dumps({"verdict": "BLOCKED: 1 blocking and 0 advisory findings",
                                           "blocking": [{"rule_id": "KRO-002"}], "advisory": []}))

    def ask(self, env, *extra):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("REVIEW_")}
        return subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "review" / "ask_reviewer.py"), "--report",
                               str(self.report), "--out", str(self.out), "--timeout", "5", *extra],
                              env={**clean, **env}, capture_output=True, text=True)

    def test_skips_cleanly_without_an_endpoint(self):
        done = self.ask({})
        self.assertEqual(done.returncode, 0)
        self.assertFalse((self.out / "reviewer-run.json").exists())

    def test_sends_a_pointer_only_and_stays_advisory(self):
        import http.server
        import threading
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                             self.headers.get("Authorization")))
                body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"status": {"state": "completed"}}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        env = {"REVIEW_AGENT_URL": f"http://127.0.0.1:{server.server_port}/", "REVIEW_AGENT_TOKEN": "t0ken-for-test",
               "REVIEW_REPOSITORY": "group/project", "REVIEW_CHANGE_ID": "42", "REVIEW_HEAD_SHA": "0123456789abcdef"}
        done = self.ask(env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("t0ken-for-test", done.stdout + done.stderr)
        (message, auth), = seen
        self.assertEqual(message["method"], "message/send")
        self.assertEqual(auth, "Bearer " + "t0ken-for-test")
        text = message["params"]["message"]["parts"][0]["text"]
        pointer = json.loads(text.split("REQUEST: ", 1)[1])
        self.assertEqual(pointer["blocking_rules"], ["KRO-002"])
        self.assertEqual(json.loads((self.out / "reviewer-run.json").read_text())["status"], "answered")
        server.shutdown()
        failed = self.ask(env, "--strict")  # nothing listens now: advisory exits 0, --strict exits 1
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(self.ask(env).returncode, 0)


class WorkflowTests(unittest.TestCase):
    """The GitHub review workflow keeps the docs workflow's pins and never widens its token."""

    def test_pins_triggers_and_permissions(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import naming_yaml
        text = (ROOT / ".github/workflows/agent-review.yml").read_text()
        docs = (ROOT / ".github/workflows/docs.yml").read_text()
        pins = set(re.findall(r"uses: (\S+@[0-9a-f]{40})", text))
        self.assertTrue(pins and pins <= set(re.findall(r"uses: (\S+@[0-9a-f]{40})", docs)), pins)
        naming_yaml.parse(text)
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        self.assertNotIn("pull_request_target", code)
        self.assertIn("\non:\n  pull_request:\n", code)
        self.assertIn("permissions:\n  contents: read\n", text)
        self.assertIn("scripts/review-agent-change.sh", text)
        self.assertIn("vars.REVIEW_AGENT_URL != ''", text)


if __name__ == "__main__":
    unittest.main()
