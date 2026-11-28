"""The docs site build: tools/site/build_site.py, mkdocs.yml and docs-site/. Needs the pinned mkdocs; never skips."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "agent-map"), str(ROOT / "tools" / "site")]

import build_site  # noqa: E402
import check_bundle  # noqa: E402

NEEDS = "build_site: needs mkdocs 1.6.1 and mkdocs-material 9.8.2 (see requirements-docs.txt)"
GENERATOR = '<meta name="generator" content="mkdocs-1.6.1, mkdocs-material-9.8.2">'
SKILL = """---
name: site-test-skill
description: Use when the site test adds a skill | with <b>markup</b>.
---

# Site test skill

It cites XYZ-901.
"""


def copy_repo(destination):
    """A copy of the repository without its history, runtime state and build output."""
    def ignore(folder, names):
        relative = pathlib.Path(folder).relative_to(ROOT).as_posix()
        skipped = {"__pycache__"}
        if relative == ".":
            skipped |= {".git", ".worktrees", "build", "site"}  # at the root only: tools/site is kept
        if relative == "factory":
            skipped |= {"jobs", "runs"}
        return skipped & set(names)

    shutil.copytree(ROOT, destination, ignore=ignore, symlinks=True)
    return destination


def build(repo, *args, **extra):
    env = {key: value for key, value in os.environ.items() if key not in ("APS_MKDOCS", "APS_DENYLIST")}
    env.update(extra)
    return subprocess.run([sys.executable, "-B", str(repo / "tools" / "site" / "build_site.py"), *map(str, args)],
                          cwd=repo, capture_output=True, text=True, env=env, timeout=180)


def append(path, text):
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def nav_of(repo):
    for line in (repo / "build" / "mkdocs-site.yml").read_text(encoding="utf-8").splitlines():
        if line.startswith("nav: "):
            return json.loads(line.removeprefix("nav: "))
    raise AssertionError("no nav")


def nav_pages(node):
    if isinstance(node, str):
        yield node
    else:
        for child in (node.values() if isinstance(node, dict) else node):
            yield from nav_pages(child)


def built(page):
    """The built file of a Markdown page, with use_directory_urls false."""
    return re.sub(r"README\.md$", "index.html", page).removesuffix(".md") + (
        "" if page.endswith("README.md") else ".html")


def rule(rule_id):
    return (f"\n## {rule_id}: Site test rule\n\n- **MUST:** A page MUST appear.\n"
            "- **Check:** Reviewer: Agent-friendly repository\n- **Status:** work-unverified\n"
            "- **Source:** https://example.com/ 2026-11-27\n- **Specialist:** Agent-friendly repository\n")


class Temporary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name).resolve()

    def repo(self):
        return copy_repo(self.tmp / "repo")


class BuiltSiteTests(unittest.TestCase):
    """One clean build, shared by the read-only assertions."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.tmp = pathlib.Path(folder.name).resolve()
        cls.repo = copy_repo(cls.tmp / "repo")
        cls.site = cls.tmp / "out"
        cls.result = build(cls.repo, "--site-dir", cls.site)
        if cls.result.returncode:
            raise AssertionError(cls.result.stdout + cls.result.stderr)
        cls.records = check_bundle.walk(cls.repo)[1]

    def page(self, name):
        return (self.site / name).read_text(encoding="utf-8")

    def test_clean_build(self):
        self.assertRegex(self.result.stdout, r"(?m)^build_site: OK \(\d+ pages, site at .+/out\)$")
        self.assertIn(GENERATOR, self.page("index.html"))
        nav = nav_of(self.repo)
        self.assertEqual([next(iter(entry)) for entry in nav],
                         ["Home", "Roadmap", "Agent catalog", "Rules", "Naming", "Skills", "Templates", "Agent map", "Connection graph", "Decisions",
                      "Connectivity matrix"])
        for page in nav_pages(nav):
            self.assertTrue((self.site / built(page)).is_file(), page)
        config = (self.repo / "build" / "mkdocs-site.yml").read_text(encoding="utf-8")
        self.assertTrue(config.startswith("INHERIT: ../mkdocs.yml\ndocs_dir: site-docs\n"))
        self.assertNotRegex((self.repo / "mkdocs.yml").read_text(encoding="utf-8"), r"(?m)^nav:")

    def test_indexes_hold_every_rule_and_skill(self):
        rules = check_bundle.parse_rules(self.records)[0]
        page = self.page("rules/rule-index.html")
        found = re.findall(r">([A-Z]{2,5}-\d{3})</a>", page)
        self.assertEqual(found, [item.id for item in rules])
        skills = [check_bundle.front_matter(record.lines)[0]["name"][1] for record in self.records
                  if check_bundle.SKILL_PATH.fullmatch(record.path)]
        self.assertTrue(skills)
        for name in skills:
            self.assertIn(f">{name}</a>", self.page("skills/index.html"))

    def test_home_links_resolve(self):
        links = re.findall(r'<li><a href="([^"]+)"', (ROOT / "docs-site" / "index.md").read_text(encoding="utf-8"))
        self.assertEqual(len(links), 7)
        for link in links:
            self.assertTrue((self.site / link).is_file(), link)

    def test_directory_links_become_text(self):
        for name in ("naming/index.html", "naming/CONVENTION.html", "skills/naming/SKILL.html"):
            page = self.page(name)
            self.assertIn("<code>naming/examples/</code>", page, name)
            self.assertNotRegex(page, r'href="[^"]*examples/', name)

    def test_indented_fence_is_a_block(self):
        self.assertRegex(self.page("templates/agent/index.html"), r"(?s)<pre.{0,400}check_schema")

    def test_map_is_embedded_and_its_links_resolve(self):
        hrefs = [target for target in re.findall(r'href="([^"]*)"', self.page("map/index.html"))
                 if not re.match(r"#|[a-z]+:", target)]
        self.assertTrue(hrefs)
        for target in hrefs:
            resolved = (self.site / "map" / unquote(target.partition("#")[0])).resolve()
            self.assertTrue(resolved.is_relative_to(self.site) and resolved.is_file(), target)
        page = self.page("agent-map.html")
        self.assertRegex(page, r'<iframe src="map/index.html" title="[^"]+"')
        self.assertIn('href="map/agent-map.json"', page)
        json.loads(self.page("map/agent-map.json"))
        self.assertEqual(list((self.site / "gitops").rglob("*.html")), [])  # copied, never rendered

    def test_static_connection_view(self):
        article = re.search(r"(?s)<article\b.*?</article>", self.page("connection-graph.html")).group(0)
        self.assertNotRegex(article, r"<(script|iframe|object)\b")
        images = re.findall(r'<img alt="([^"]+)" src="([^"]+)"', article)
        self.assertEqual([src for _, src in images], ["connection-graph/agent-map-light.png#only-light",
                                                      "connection-graph/agent-map-dark.png#only-dark"])
        for _, src in images:
            name = src.partition("#")[0]
            committed = ROOT / "docs" / "agent-map" / "graph" / pathlib.PurePosixPath(name).name
            self.assertEqual((self.site / name).read_bytes(), committed.read_bytes(), name)
        self.assertIn('href="connection-graph/graph.html"', article)
        self.assertTrue((self.site / "connection-graph" / "graph.html").is_file())
        table = re.search(r'(?s)id="agents".*?</table>', article).group(0)
        rows = {re.search(r"<td><code>([^<]+)</code></td>", row).group(1): row
                for row in re.findall(r"(?s)<tr>.*?</tr>", table) if "<td>" in row}
        data = json.loads(self.page("connection-graph/graph.json"))
        nodes = {node["id"]: node for node in data["nodes"]}
        agents = [node for node in data["nodes"] if node["kind"] == "agent"]
        self.assertTrue(agents)
        for agent in agents:
            row = rows[agent["label"]]
            self.assertIn(f'<code>{agent["source"]["path"]}:{agent["source"]["line"]}</code>', row)
            self.assertIn("<td>STRICT</td>" if agent["namespace"] in data["strictNamespaces"] else "<td>not STRICT</td>",
                          row)
            instance = dict(agent["details"]).get("KRO instance")
            self.assertIn(f"<code>{instance}</code>" if instance else "<td>none</td>", row)
            for edge in (e for e in data["edges"] if e["to"] == agent["id"] and e["from"].startswith("route:")):
                route = nodes[edge["from"]]
                self.assertIn(f'<code>{route["label"]}</code> JWT {dict(route["details"])["JWT mode"]}', row)
        grants = re.search(r'(?s)id="tool-grants".*?</table>', article).group(0)
        for edge in data["edges"]:
            if edge["kind"] in ("granted", "denied") and edge["to"].startswith("tool:"):
                self.assertRegex(grants, rf'(?s)<code>{nodes[edge["from"]]["label"]}</code>.*?'
                                         rf'<code>{nodes[edge["to"]]["label"]}</code>')

    def test_nothing_external_is_loaded_and_no_local_path_leaks(self):
        external = re.compile(r"""<(?:link|script|iframe)\b[^>]*?\b(?:href|src)\s*=\s*["']?https?://"""
                              r"""|@import\s+(?:url\()?\s*["']?https?://""", re.IGNORECASE)
        forbidden = [str(self.tmp).encode(), b"/home/", b"/tmp/"]
        for path in self.site.rglob("*"):
            if not path.is_file():
                continue
            data = path.read_bytes()
            for text in forbidden:
                self.assertNotIn(text, data, path.relative_to(self.site))
            if path.suffix in (".html", ".css"):
                self.assertIsNone(external.search(data.decode("utf-8")), path.relative_to(self.site))


class ChangedRepositoryTests(Temporary):
    def test_added_rules_skill_and_outside_link(self):
        repo = self.repo()
        append(repo / "rules" / "repository.md",
               rule("XYZ-901") + "\nSee [the checker](../tools/check_bundle.py).\n")
        (repo / "rules" / "zz-site-test.md").write_text("# Site test rules\n" + rule("ZZZ-901"), encoding="utf-8")
        (repo / "skills" / "site-test-skill").mkdir()
        (repo / "skills" / "site-test-skill" / "SKILL.md").write_text(SKILL, encoding="utf-8")
        result = build(repo, "--site-dir", self.tmp / "out")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        index = (self.tmp / "out" / "rules" / "rule-index.html").read_text(encoding="utf-8")
        self.assertIn(">XYZ-901</a>", index)
        self.assertIn(">ZZZ-901</a>", index)
        skills = (self.tmp / "out" / "skills" / "index.html").read_text(encoding="utf-8")
        self.assertIn(">site-test-skill</a>", skills)
        self.assertIn("a skill | with &lt;b&gt;markup&lt;/b&gt;.", skills)
        nav = {next(iter(entry)): next(iter(entry.values())) for entry in nav_of(repo)}
        expected = sorted(f"rules/{path.name}" for path in (repo / "rules").glob("*.md") if path.name != "README.md")
        self.assertEqual(nav["Rules"][2:], expected)
        self.assertEqual(nav["Rules"][-1], "rules/zz-site-test.md")
        self.assertIn("skills/site-test-skill/SKILL.md", nav["Skills"])
        page = (self.tmp / "out" / "rules" / "repository.html").read_text(encoding="utf-8")
        self.assertIn("the checker (<code>tools/check_bundle.py</code>)", page)

    def test_another_gitops_directory_gets_tables_but_not_the_example_screenshots(self):
        repo = self.repo()
        gitops = pathlib.Path(shutil.copytree(ROOT / "examples" / "gitops", self.tmp / "gitops"))
        result = build(repo, "--gitops", gitops, "--site-dir", self.tmp / "out")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        page = (self.tmp / "out" / "connection-graph.html").read_text(encoding="utf-8")
        self.assertNotIn("<img", page)
        self.assertIn("<code>secure-agents/assay.yaml:3</code>", page)

    def broken(self, link):
        repo = self.repo()
        append(repo / "rules" / "repository.md", f"\nSee [broken]({link}).\n")
        result = build(repo, "--site-dir", self.tmp / "out")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(link.partition("#")[2] or link, result.stdout + result.stderr)
        self.assertNotIn("build_site: OK", result.stdout)

    def test_missing_page_fails_the_strict_build(self):
        self.broken("missing.md")

    def test_missing_anchor_fails_the_strict_build(self):
        self.broken("istio.md#no-such-heading")


class StoppedBeforeMkDocsTests(Temporary):
    """Cases that end before MkDocs builds anything."""

    def refused(self, result, message):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stderr)
        self.assertNotIn("Building documentation", result.stdout + result.stderr)

    def gitops(self):
        return pathlib.Path(shutil.copytree(ROOT / "examples" / "gitops", self.tmp / "gitops"))

    def test_dangling_reference(self):
        repo, gitops = self.repo(), self.gitops()
        shutil.copytree(ROOT / "tests" / "fixtures" / "agent-map" / "bad" / "dangling-skill", gitops,
                        dirs_exist_ok=True)
        (gitops / "EXPECT").unlink()
        result = build(repo, "--gitops", gitops, "--site-dir", self.tmp / "out")
        self.refused(result, "MAP-002")
        self.assertFalse((self.tmp / "out").exists())

    def test_dangling_policy_or_missing_screenshot(self):
        repo, gitops = self.repo(), self.gitops()
        path = gitops / "agents" / "support-triage" / "gateway.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("      name: uk8s-support-triage-route\n  traffic",
                                                                 "      name: uk8s-gone-route\n  traffic"),
                        encoding="utf-8")
        self.refused(build(repo, "--gitops", gitops, "--site-dir", self.tmp / "out"), "MAP-008")
        (repo / "docs" / "agent-map" / "graph" / "agent-map-dark.png").unlink()
        self.refused(build(repo, "--site-dir", self.tmp / "out"),
                     "build_site: missing docs/agent-map/graph/agent-map-dark.png")
        self.assertFalse((self.tmp / "out").exists())

    def test_missing_or_wrong_mkdocs(self):
        repo = self.repo()
        other = self.tmp / "mkdocs"
        other.write_text("#!/bin/sh\necho 'mkdocs, version 1.6.10 from nowhere'\n", encoding="utf-8")
        other.chmod(0o755)
        for command in ("/nonexistent", str(other)):
            result = build(repo, APS_MKDOCS=command)
            self.assertEqual((result.returncode, result.stderr), (2, NEEDS + "\n"), command)
        self.assertFalse((repo / "build").exists())

    def test_refused_site_dirs_delete_nothing(self):
        repo, gitops = self.repo(), self.gitops()
        keep = [repo / "build" / "site-docs" / "keep", self.tmp / "full" / "keep", self.tmp / "file",
                gitops / "keep"]
        for path in keep:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("keep\n", encoding="utf-8")
        for site in (".", self.tmp, "docs", "factory/out", "build", "build/site-docs", "build/site-docs/x", gitops,
                     gitops / "out", self.tmp / "full", self.tmp / "file"):
            with self.subTest(site=str(site)):
                self.refused(build(repo, "--gitops", gitops, "--site-dir", site), "build_site: refusing --site-dir (")
        for path in [*keep, repo / "BUNDLE.md"]:
            self.assertTrue(path.is_file(), path)

    def test_refused_gitops(self):
        repo, gitops = self.repo(), self.gitops()
        (self.tmp / "outside").write_text("not for publishing\n", encoding="utf-8")
        for source in (repo, repo / "build" / "site-docs", self.tmp / "absent", self.tmp / "outside"):
            with self.subTest(source=str(source)):
                result = build(repo, "--gitops", source, "--site-dir", self.tmp / "out")
                self.refused(result, "build_site: refusing --")
        for name, target in (("leaves", self.tmp / "outside"), ("broken", gitops / "absent"),
                             ("folder", self.tmp)):
            with self.subTest(link=name):
                link = gitops / name
                link.symlink_to(target)
                result = build(repo, "--gitops", gitops, "--site-dir", self.tmp / "out")
                self.refused(result, "build_site: refusing --gitops (")
                link.unlink()
        self.assertFalse((repo / "build").exists())
        self.assertFalse((self.tmp / "out").exists())


class FunctionTests(Temporary):
    def test_published_files(self):
        root = self.tmp / "gitops"
        for name in ("a.yaml", ".env", ".hidden/b.yaml", "real/c.txt"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x\n", encoding="utf-8")
        (root / "file-link").symlink_to("a.yaml")
        (root / "folder-link").symlink_to("real")
        (root / "to-hidden").symlink_to(".env")
        self.assertEqual(sorted(name for name, _ in build_site.gitops_files(str(root), [])),
                         ["a.yaml", "file-link", "real/c.txt"])
        os.mkfifo(root / "pipe")
        with self.assertRaises(build_site.Failure):
            build_site.gitops_files(str(root), [])

    def test_link_rewriting(self):
        page, copied = "rules/a.md", {"rules/istio.md"}
        lines = [
            "[`x` tool](../tools/check_bundle.py#top) and [kept](istio.md#a) [web](https://example.com/) [here](#b)",
            "`[code](../tools/check_bundle.py)` ![image](<../tools> \"title\") [gone](missing.md)",
            "",
            "A [link over",
            "two lines](../tools/",
            ") then [[nested](../BUNDLE.md)](istio.md).",
            "",
            "```",
            "[fenced](../BUNDLE.md)",
            "```",
        ]
        self.assertEqual(build_site.rewrite_links(lines, page, copied), [
            "`x` tool (`tools/check_bundle.py`) and [kept](istio.md#a) [web](https://example.com/) [here](#b)",
            "`[code](../tools/check_bundle.py)` image (`tools/`) [gone](missing.md)",
            "",
            "A link over",
            "two lines (`tools/`) then [nested (`BUNDLE.md`)](istio.md).",
            "",
            "```",
            "[fenced](../BUNDLE.md)",
            "```",
        ])

    def test_site_tool_files_are_public_safe_and_linked(self):
        # check_bundle skips every directory named "site", so tools/site/ is checked from a copy here.
        copy = self.tmp / "copy"
        shutil.copytree(ROOT / "tools" / "site", copy, ignore=shutil.ignore_patterns("__pycache__"))
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "check_bundle.py"), "--root", str(copy),
                                 "--only", "public-safety"], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for _, target in check_bundle.link_targets((copy / "README.md").read_text(encoding="utf-8").split("\n")):
            if not re.match(r"[a-z]+:|#", target):
                self.assertTrue((ROOT / "tools" / "site" / target.partition("#")[0]).exists(), target)


if __name__ == "__main__":
    unittest.main()
