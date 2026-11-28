import importlib.util, json, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("serve", ROOT / "tools/site/serve.py")
serve = importlib.util.module_from_spec(spec); spec.loader.exec_module(serve)

BUILD = "mkdir -p {out} && cp page.html {out}/index.html"


def git(repo, *a):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


class ServeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.repo = self.tmp / "repo"; self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.commit("<html><body>one</body></html>")
        self.state = serve.State(self.tmp / "site")

    def commit(self, html):
        (self.repo / "page.html").write_text(html); git(self.repo, "add", "-A"); git(self.repo, "commit", "-qm", "c")

    def test_inject_adds_reload_script_before_body_end(self):
        out = serve.inject(b"<html><body>x</body></html>")
        self.assertIn(b"EventSource", out); self.assertLess(out.index(b"EventSource"), out.index(b"</body>"))
        self.assertEqual(serve.inject(b"no body"), b"no body")

    def test_rebuilds_only_when_the_ref_moves(self):
        self.assertTrue(serve.rebuild(self.state, self.repo, "main", BUILD))
        self.assertIn("one", (self.state.site_dir / "index.html").read_text())
        self.assertFalse(serve.rebuild(self.state, self.repo, "main", BUILD))
        v = self.state.version
        self.commit("<html><body>two</body></html>")
        self.assertTrue(serve.rebuild(self.state, self.repo, "main", BUILD))
        self.assertIn("two", (self.state.site_dir / "index.html").read_text()); self.assertEqual(self.state.version, v + 1)

    def test_failed_build_keeps_the_last_good_site_and_reports_the_error(self):
        serve.rebuild(self.state, self.repo, "main", BUILD)
        self.commit("<html><body>bad</body></html>")
        self.assertFalse(serve.rebuild(self.state, self.repo, "main", "exit 3"))
        self.assertIn("one", (self.state.site_dir / "index.html").read_text())
        self.assertIsNotNone(self.state.error)
        self.assertTrue(serve.rebuild(self.state, self.repo, "main", BUILD, force=True))
        self.assertIsNone(self.state.error)

    def test_unknown_ref_is_reported(self):
        self.assertFalse(serve.rebuild(self.state, self.repo, "nope", BUILD)); self.assertIn("cannot resolve", self.state.error)

    def test_live_output_is_swapped_in_only_when_it_changes_and_survives_a_rebuild(self):
        serve.rebuild(self.state, self.repo, "main", BUILD)
        cmd = "mkdir -p {out} && echo '{{\"agents\": 2}}' > {out}/live-map.json"
        self.assertTrue(serve.refresh_live(self.state, cmd, self.repo))
        self.assertFalse(serve.refresh_live(self.state, cmd, self.repo))
        self.commit("<html><body>three</body></html>")
        serve.rebuild(self.state, self.repo, "main", BUILD)
        self.assertEqual(json.loads((self.state.site_dir / "live/live-map.json").read_text()), {"agents": 2})


if __name__ == "__main__":
    unittest.main()
