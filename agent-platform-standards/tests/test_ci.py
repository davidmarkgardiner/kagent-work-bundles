"""The CI definitions (.github/workflows/docs.yml and .gitlab-ci.yml), their pins and the docs hash lock.

These tests read the files; they do not run either pipeline.
"""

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

import naming_yaml  # noqa: E402

GITHUB = ".github/workflows/docs.yml"
GITLAB = ".gitlab-ci.yml"
ACTIONS = {
    "actions/checkout": "actions-checkout",
    "actions/setup-python": "actions-setup-python",
    "actions/upload-artifact": "actions-upload-artifact",
}
COMMANDS = [
    "python -m pip install --require-hashes -r requirements-docs.txt",
    "python3 tools/check_bundle.py",
    "python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map",
    "git diff --exit-code -- docs/agent-map",
    "python3 tools/site/build_site.py --site-dir site",
]
BANNED = ("secrets.", "pull_request_target", "docker push", "twine", "gh-pages")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def plain(node):
    """The parsed node as dicts, lists and strings."""
    if isinstance(node, naming_yaml.Mapping):
        return {key: plain(value) for key, (_, value) in node.entries.items()}
    if isinstance(node, naming_yaml.Sequence):
        return [plain(item) for item in node.items]
    return node.text


def document(name):
    roots = naming_yaml.parse(read(name))
    if len(roots) != 1:
        raise AssertionError(f"{name}: expected one document")
    return roots[0]


def entries(node):
    """Every (key, value node) of every mapping at any depth."""
    if isinstance(node, naming_yaml.Mapping):
        for key, (_, value) in node.entries.items():
            yield key, value
            yield from entries(value)
    elif isinstance(node, naming_yaml.Sequence):
        for item in node.items:
            yield from entries(item)


def command_lines(blocks):
    return [line.strip() for block in blocks for line in block.split("\n") if line.strip()]


def without_comments(text):
    lines = (line for line in text.split("\n") if not line.lstrip().startswith("#"))
    return "\n".join(re.split(r"[ \t]#", line)[0] for line in lines)


def components():
    return json.loads(read("versions.lock.json"))["components"]


class GitHub(unittest.TestCase):
    def setUp(self):
        self.root = document(GITHUB)
        self.workflow = plain(self.root)
        self.job = self.workflow["jobs"]["site"]
        self.steps = self.job["steps"]

    def uses(self):
        """The scalar of every uses: key, at job or step level."""
        return [value for key, value in entries(self.root) if key == "uses"]

    def step(self, action):
        found = [step for step in self.steps if step.get("uses", "").startswith(action + "@")]
        self.assertEqual(len(found), 1, action)
        return found[0]

    def test_triggers(self):
        on = self.workflow["on"]
        self.assertEqual(set(on), {"push", "pull_request", "workflow_dispatch"})
        self.assertEqual(on["push"], {"branches": ["main"]})

    def test_name_concurrency_and_job(self):
        self.assertEqual(self.workflow["name"], "docs")
        self.assertEqual(self.workflow["concurrency"], {
            "group": "${{ github.workflow }}-${{ github.ref }}",
            "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
        })
        self.assertEqual(self.job["runs-on"], "ubuntu-26.04")
        self.assertEqual(self.job["timeout-minutes"], "15")

    def test_actions_match_the_lock(self):
        lines = read(GITHUB).split("\n")
        lock = components()
        for scalar in self.uses():
            found = re.fullmatch(r"([\w.-]+/[\w.-]+)@([0-9a-f]{40})", scalar.text)
            self.assertIsNotNone(found, scalar.text)
            action, sha = found.groups()
            self.assertIn(action, ACTIONS)
            pin = lock[ACTIONS[action]]
            self.assertEqual(sha, pin["notes"], action)
            self.assertEqual(pin["source"], f"https://github.com/{action}/releases/tag/{pin['version']}")
            comment = re.search(r"[ \t]#[ \t]*(\S+)[ \t]*$", lines[scalar.line - 1])
            self.assertIsNotNone(comment, action)
            self.assertEqual(comment.group(1), pin["version"], action)

    def test_checkout_python_and_artifact(self):
        self.assertEqual(self.step("actions/checkout")["with"], {"persist-credentials": "false"})
        self.assertEqual(self.step("actions/setup-python")["with"],
                         {"python-version": components()["python-ci"]["version"]})
        self.assertEqual(self.step("actions/upload-artifact")["with"],
                         {"name": "site", "path": "site/", "retention-days": "14"})

    def test_commands_in_order(self):
        self.assertEqual(command_lines(step["run"] for step in self.steps if "run" in step), COMMANDS)
        # The checkout and Python come before the commands, the artifact after them.
        kinds = [step["uses"].partition("@")[0] if "uses" in step else "run" for step in self.steps]
        self.assertEqual(kinds, ["actions/checkout", "actions/setup-python", "run", "run", "run", "run",
                                 "actions/upload-artifact"])

    def test_nothing_can_write_or_publish(self):
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})
        for key, value in entries(self.root):
            if key == "permissions":
                self.assertIsInstance(value, naming_yaml.Mapping, "a scalar such as write-all")
                self.assertLessEqual(set(plain(value).values()), {"read", "none"})
        self.assertEqual({scalar.text.partition("@")[0] for scalar in self.uses()}, set(ACTIONS))
        self.assertEqual(len(self.uses()), len(ACTIONS))
        self.assertEqual(list(self.workflow["jobs"]), ["site"])


class GitLab(unittest.TestCase):
    def setUp(self):
        self.root = document(GITLAB)
        self.pipeline = plain(self.root)
        self.job = self.pipeline["docs-site"]

    def test_rules_image_and_artifacts(self):
        self.assertEqual(self.job["rules"], [
            {"if": '$CI_PIPELINE_SOURCE == "merge_request_event"'},
            {"if": "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH"},
        ])
        self.assertEqual(self.job["image"], f"python:{components()['python-ci']['version']}-slim-trixie")
        self.assertEqual(self.job["artifacts"], {"paths": ["site/"], "expire_in": "14 days"})

    def test_commands_in_order(self):
        self.assertEqual(command_lines(self.job["before_script"]),
                         ["apt-get update -qq", "apt-get install -y --no-install-recommends git"])
        self.assertEqual(command_lines(self.job["script"]), COMMANDS)

    def test_nothing_publishes(self):
        self.assertEqual(list(self.pipeline), ["docs-site", "agent-review", "agent-review-advisory"])
        # The review gate needs the full history to diff BASE and HEAD; that is the only variable allowed.
        self.assertEqual(self.pipeline["agent-review"].pop("variables"), {"GIT_DEPTH": "0"})
        self.assertNotIn("variables", self.pipeline["docs-site"])
        for key, value in entries(self.root):
            self.assertNotIn(key, ("pages", "release", "environment", "trigger", "after_script"))
            if key in ("stage", "stages"):
                self.assertNotIn("deploy", str(plain(value)))


class BothFiles(unittest.TestCase):
    def test_no_banned_tokens_outside_comments(self):
        for name in (GITHUB, GITLAB):
            text = without_comments(read(name)).lower()
            for token in BANNED:
                with self.subTest(file=name, token=token):
                    self.assertNotIn(token, text)

    def test_public_safety_scans_both_files(self):
        host = ".".join(("db", "internal"))  # as in test_check_bundle; never written literally
        with tempfile.TemporaryDirectory() as folder:
            copy = pathlib.Path(folder) / "repo"

            def ignore(current, names):
                relative = pathlib.Path(current).relative_to(ROOT).as_posix()
                skipped = {"__pycache__"}
                if relative == ".":
                    skipped |= {".git", ".worktrees", "build", "site"}
                if relative == "factory":
                    skipped |= {"jobs", "runs"}
                return skipped & set(names)

            shutil.copytree(ROOT, copy, ignore=ignore, symlinks=True)
            env = {key: value for key, value in os.environ.items() if key != "APS_DENYLIST"}
            env["HOME"] = folder

            def check():
                return subprocess.run(
                    [sys.executable, "-B", str(ROOT / "tools" / "check_bundle.py"), "--only", "public-safety",
                     "--root", str(copy)], capture_output=True, text=True, env=env, timeout=120)

            clean = check()
            self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
            for name in (GITHUB, GITLAB):
                with self.subTest(file=name):
                    original = (copy / name).read_text(encoding="utf-8")
                    (copy / name).write_text(f"{original}# {host}\n", encoding="utf-8")
                    result = check()
                    (copy / name).write_text(original, encoding="utf-8")
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertRegex(result.stdout, rf"{re.escape(name)}:\d+: hostname: ")


class RequirementsLock(unittest.TestCase):
    def requirements(self):
        """The logical requirement lines: continuations joined, comments and blank lines dropped."""
        kept = [line for line in read("requirements-docs.txt").split("\n")
                if line.strip() and not line.lstrip().startswith("#")]
        return [line.strip() for line in "\n".join(kept).replace("\\\n", " ").split("\n")]

    def test_every_line_is_pinned_and_hashed(self):
        lines = self.requirements()
        self.assertTrue(lines)
        pinned = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!]+(\s*;[^\\]*?)?"
                            r"(\s+--hash=sha256:[0-9a-f]{64})+")
        for line in lines:
            with self.subTest(requirement=line.split()[0]):
                self.assertRegex(line, rf"\A(?:{pinned.pattern})\Z")

    def test_mkdocs_pins_match_the_lock(self):
        lock = components()
        for name, version in (("mkdocs", "1.6.1"), ("mkdocs-material", "9.8.2")):
            found = [line.split()[0] for line in self.requirements() if line.startswith(name + "==")]
            self.assertEqual(found, [f"{name}=={version}"])
            self.assertEqual(lock[name]["version"], version)


if __name__ == "__main__":
    unittest.main()
