"""tools/review/roadmap_check.py (REV-008): docs, map and roadmap questions asked of every change."""

import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools" / "review"))

import roadmap_check  # noqa: E402

HEAD = "| ID | Outcome | Engineering | Development | Production | Watches | Evidence | Backlog |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n"


def row(ident, eng, dev, prod, watches="`src/**`", evidence="[proof](evidence/proof.md)"):
    return f"| {ident} | Outcome {ident} | {eng} | {dev} | {prod} | {watches} | {evidence} | |\n"


class Repo:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                path.unlink()
            else:
                path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")


class RoadmapCheckTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.tmp.cleanup)
        self.base = self.repo.commit({"ROADMAP.md": "# Roadmap\n\n" + HEAD + row("R-01", "doing", "next", "next"),
                                      "evidence/proof.md": "proof\n", "src/a.py": "a = 1\n"})

    def run_check(self, head):
        return roadmap_check.check(self.repo.root, self.base, head)

    def test_stage_move_is_reported_and_passes_with_evidence(self):
        head = self.repo.commit({"ROADMAP.md": "# Roadmap\n\n" + HEAD + row("R-01", "done", "next", "next"),
                                 "src/a.py": "a = 2\n"})
        result = self.run_check(head)
        self.assertEqual(result["verdict"], "OK", result["blocking"])
        self.assertEqual(result["moves"], [{"id": "R-01", "stage": "Engineering", "from": "doing", "to": "done",
                                            "outcome": "Outcome R-01"}])
        self.assertEqual(result["touched"][0]["files"], ["src/a.py"])

    def test_done_without_existing_evidence_blocks(self):
        head = self.repo.commit({"ROADMAP.md": "# Roadmap\n\n" + HEAD + row("R-01", "done", "next", "next",
                                                                            evidence="[gone](evidence/missing.md)")})
        result = self.run_check(head)
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertIn("links no evidence file that exists", result["blocking"][0]["message"])

    def test_bad_stage_value_and_duplicate_id_block(self):
        head = self.repo.commit({"ROADMAP.md": "# Roadmap\n\n" + HEAD + row("R-01", "finished", "next", "next")
                                 + row("R-01", "next", "next", "next")})
        messages = [f["message"] for f in self.run_check(head)["blocking"]]
        self.assertTrue(any("'finished'" in m for m in messages), messages)
        self.assertTrue(any("appears twice" in m for m in messages), messages)

    def test_touched_without_move_is_advisory(self):
        head = self.repo.commit({"src/a.py": "a = 3\n"})
        result = self.run_check(head)
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual([m["id"] for m in result["moves"]], [])
        self.assertIn("no stage moved", result["advisory"][0]["message"])

    def test_missing_roadmap_blocks_and_removed_item_is_a_move(self):
        head = self.repo.commit({"ROADMAP.md": None})
        self.assertEqual(self.run_check(head)["blocking"][0]["message"], "ROADMAP.md is missing")
        head = self.repo.commit({"ROADMAP.md": "# Roadmap\n\n" + HEAD + row("R-02", "next", "next", "next")})
        self.assertIn({"id": "R-01", "stage": "all", "from": "listed", "to": "removed", "outcome": "Outcome R-01"},
                      self.run_check(head)["moves"])

    def test_changed_tool_without_readme_change_is_advisory(self):
        self.base = self.repo.commit({"tools/x/README.md": "x\n", "tools/x/x.py": "x = 1\n"})
        head = self.repo.commit({"tools/x/x.py": "x = 2\n"})
        advisory = self.run_check(head)["advisory"]
        self.assertEqual([f["file"] for f in advisory if f["check"] == "docs"], ["tools/x/README.md"])

    def test_usage_error_on_unknown_revision(self):
        with self.assertRaises(roadmap_check.UsageError):
            roadmap_check.check(self.repo.root, "nope", "HEAD")


class RepositoryRoadmapTests(unittest.TestCase):
    def test_the_bundle_roadmap_parses_and_done_stages_have_evidence(self):
        items, problems = roadmap_check.parse((ROOT / "ROADMAP.md").read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
        self.assertGreaterEqual(len(items), 10)
        for item in items.values():
            for stage, value in item["stages"].items():
                if value == "done":
                    self.assertTrue(any((ROOT / e).is_file() for e in item["evidence"]), (item["id"], stage))
            for pattern in item["watches"]:
                self.assertFalse(pattern.startswith("/"), pattern)


if __name__ == "__main__":
    unittest.main()
