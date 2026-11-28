"""The agent map page (MAP-005): content, palette, contrast, escaping, screenshots and the drift check.

The render test needs Chromium on PATH, or named by AGENT_MAP_CHROMIUM. Without it the test fails; it is never skipped.
"""

import contextlib
import hashlib
import html
import io
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock
from urllib.parse import unquote

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "agent-map"))

import agent_map  # noqa: E402
import png  # noqa: E402
import screenshot  # noqa: E402

TOOL = ROOT / "tools" / "agent-map" / "agent_map.py"
SCREENSHOT = ROOT / "tools" / "agent-map" / "screenshot.py"
EXAMPLE = ROOT / "examples" / "gitops"
DOCS = ROOT / "docs" / "agent-map"
PAGE = DOCS / "index.html"
SUPPORT = "agents/support-triage/agent.yaml"
DESCRIPTION = "      description: Reads a support ticket and adds a triage note."
CSP = ('<meta http-equiv="Content-Security-Policy" '
       'content="default-src \'none\'; style-src \'unsafe-inline\'">')
REGENERATE = "python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map"
STALE_PAGE = f"agent-map: docs/agent-map/index.html: MAP-004: stale, run {REGENERATE}"
STALE_SHOTS = ("agent-map: docs/agent-map/screenshots.json: MAP-005: screenshots are stale, run python3 "
               "tools/agent-map/screenshot.py docs/agent-map/index.html docs/agent-map")
# token: (light, dark)
TOKENS = {
    "--backdrop": ("#e7e6e2", "#171a1e"), "--surface": ("#ffffff", "#202328"), "--panel": ("#f6f5f2", "#131519"),
    "--text": ("#141414", "#eee9df"), "--body-text": ("#383838", "#eee9df"), "--muted": ("#666462", "#b4afa7"),
    "--border": ("#e3e1dc", "#4c4b4b"), "--accent": ("#e60000", "#e60000"), "--accent-dark": ("#c90000", "#c90000"),
    "--on-accent": ("#ffffff", "#ffffff"), "--link": ("#1f5fa6", "#eee9df"),
}
FONTS = {"--font": 'system-ui,"Segoe UI","Helvetica Neue",Arial,sans-serif',
         "--code-font": "ui-monospace,Consolas,monospace"}
SHOTS = {"light": "agent-map-light.png", "dark": "agent-map-dark.png"}
FLAGS = ["--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--window-size=1280,900"]
HEX = re.compile(r"(?<!&)#[0-9a-fA-F]{3,8}\b")
ROOT_BLOCK = re.compile(r":root\s*\{([^}]*)\}")


def run(script, *args, cwd=ROOT, **env):
    environment = {key: value for key, value in os.environ.items() if key != "APS_DENYLIST"}
    return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], capture_output=True, text=True,
                          env={**environment, **env}, cwd=cwd, timeout=200)


def style(page):
    return page.split("<style>", 1)[1].split("</style>", 1)[0]


def roots(page):
    """The declarations of the light and of the dark :root block."""
    blocks = ROOT_BLOCK.findall(style(page))
    assert len(blocks) == 2, blocks
    return [dict((name, text.strip()) for name, text in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block))
            for block in blocks]


def luminance(colour):
    channels = [int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    red, green, blue = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


class Case(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = pathlib.Path(os.path.realpath(temporary.name))

    def generate(self, edits=()):
        """Copy the example to <tmp>/gitops, apply (file, old, new) edits and write <tmp>/out."""
        gitops, out = self.tmp / "gitops", self.tmp / "out"
        shutil.copytree(EXAMPLE, gitops)
        for relative, old, new in edits:
            text = (gitops / relative).read_text(encoding="utf-8")
            self.assertIn(old, text)
            (gitops / relative).write_text(text.replace(old, new, 1), encoding="utf-8")
        result = run(TOOL, gitops, "--out", out)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        return (out / "index.html").read_text(encoding="utf-8")


class RenderTest(Case):
    def test_screenshots_of_the_committed_page(self):
        out = self.tmp / "shots"
        result = run(SCREENSHOT, "docs/agent-map/index.html", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        for scheme, surface, backdrop in (("light", (255, 255, 255), (0xE7, 0xE6, 0xE2)),
                                          ("dark", (0x20, 0x23, 0x28), (0x17, 0x1A, 0x1E))):
            with self.subTest(scheme=scheme):
                width, height, pixel = png.read_png(out / SHOTS[scheme])
                self.assertEqual((width, height), (1280, 900))
                self.assertEqual(pixel(8, 2), (0xE6, 0, 0))
                self.assertEqual(pixel(1270, 120), surface)
                self.assertEqual(pixel(4, 400), backdrop)
        text = (out / "screenshots.json").read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(text, json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.assertTrue(data.pop("chromium").strip())
        self.assertEqual(data, {"page": "docs/agent-map/index.html", "window": "1280x900", "flags": FLAGS,
                                "images": SHOTS, "page_sha256": hashlib.sha256(PAGE.read_bytes()).hexdigest()})

    def test_committed_screenshots(self):
        for name in SHOTS.values():
            self.assertEqual(png.read_png(DOCS / name)[:2], (1280, 900))
        text = (DOCS / "screenshots.json").read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(data["page"], "docs/agent-map/index.html")
        self.assertEqual(data["page_sha256"], hashlib.sha256(PAGE.read_bytes()).hexdigest())
        self.assertNotIn(os.path.expanduser("~"), text)
        self.assertNotIn(tempfile.gettempdir() + "/", text)


class ScreenshotToolTest(Case):
    def chromium(self, body):
        """A stand-in Chromium: a shell script that answers --version and then runs body."""
        script = self.tmp / "fake-chromium"
        script.write_text(f'#!/bin/sh\nif [ "$1" = --version ]; then echo "Fake 1 "; exit 0; fi\n{body}\n',
                          encoding="utf-8")
        script.chmod(0o755)
        return str(script)

    def shoot(self, chromium, page=PAGE):
        return run(SCREENSHOT, page, self.tmp / "shots", AGENT_MAP_CHROMIUM=chromium)

    def test_missing_chromium(self):
        result = self.shoot(str(self.tmp / "nowhere"))
        self.assertEqual((result.returncode, result.stderr),
                         (2, "screenshot: chromium not found (set AGENT_MAP_CHROMIUM)\n"))
        self.assertFalse((self.tmp / "shots").exists())

    def test_failures_exit_2_and_leave_no_old_result(self):
        shots = self.tmp / "shots"
        shots.mkdir()
        for body, expected in (("echo broken >&2; exit 7", ("chromium failed (light): exit code 7", "broken")),
                               ("exit 0", ("chromium wrote no PNG (light): exit code 0",))):
            with self.subTest(body=body):
                for name in [*SHOTS.values(), "screenshots.json"]:
                    (shots / name).write_bytes(b"old")
                result = self.shoot(self.chromium(body))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertTrue(result.stderr.startswith("screenshot: "), result.stderr)
                for part in (*expected, "command: ", "--headless=new"):
                    self.assertIn(part, result.stderr)
                self.assertEqual(list(shots.iterdir()), [])
        result = self.shoot(self.chromium("exit 0"), page=self.tmp / "no-page.html")
        self.assertEqual((result.returncode, result.stderr), (2, "screenshot: PAGE is not a file\n"))
        self.assertEqual(run(SCREENSHOT, PAGE).returncode, 2)

    def test_timeout_exits_2(self):
        stderr = io.StringIO()
        with mock.patch.object(screenshot, "TIMEOUT", 1), contextlib.redirect_stderr(stderr), mock.patch.dict(
                os.environ, {"AGENT_MAP_CHROMIUM": self.chromium("sleep 30")}):
            self.assertEqual(screenshot.main([str(PAGE), str(self.tmp / "shots")]), 2)
        self.assertIn("screenshot: chromium failed (light): timeout after 1 seconds\ncommand: ", stderr.getvalue())
        self.assertFalse((self.tmp / "shots" / "screenshots.json").exists())

    def test_command_line_and_recorded_page(self):
        log = self.tmp / "log"
        fake = self.chromium(f'echo "$@" >> "{log}"\n'
                             'for a; do case "$a" in --screenshot=*) : > "${a#--screenshot=}";; esac; done')
        page = self.tmp / "page.html"
        page.write_text("x", encoding="utf-8")
        result = self.shoot(fake, page=page)  # an absolute PAGE outside the current directory
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.tmp / "shots" / "screenshots.json").read_text(encoding="utf-8"))
        self.assertEqual((data["page"], data["chromium"]), ("page.html", "Fake 1"))
        light, dark = [line.split(" ") for line in log.read_text(encoding="utf-8").splitlines()]
        profiles = []
        for scheme, words, extra in (("light", light, []), ("dark", dark, ["--force-dark-mode"])):
            profiles.append(words[4])
            self.assertTrue(words[4].startswith("--user-data-dir="))
            self.assertEqual(words[:4] + words[5:],
                             FLAGS + extra + [f"--screenshot={self.tmp / 'shots' / SHOTS[scheme]}",
                                              f"file://{page}"])
        self.assertNotEqual(*profiles)


def make_png(rows, colour, filters, interlace=0):
    """A PNG of rows of pixel tuples, each row encoded with its filter type."""
    step = 3 if colour == 2 else 4
    raw, previous = b"", bytes(len(rows[0]) * step)
    for row, kind in zip(rows, filters):
        line = bytes(value for pixel in row for value in pixel)
        encoded = bytearray()
        for index, value in enumerate(line):
            left = line[index - step] if index >= step else 0
            corner = previous[index - step] if index >= step else 0
            up = previous[index]
            guess = left + up - corner
            paeth = min((left, up, corner), key=lambda near: abs(guess - near))
            encoded.append((value - (0, left, up, (left + up) // 2, paeth)[kind]) & 0xFF)
        raw += bytes([kind]) + encoded
        previous = line

    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    packed = zlib.compress(raw)
    header = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, colour, 0, 0, interlace)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", packed[:7])
            + chunk(b"IDAT", packed[7:]) + chunk(b"IEND", b""))


class PngTest(Case):
    def test_all_filters_and_both_colour_types(self):
        for colour, step in ((2, 3), (6, 4)):
            rows = [[tuple((x * 61 + y * 97 + c * 149 + x * y * 13) % 256 for c in range(step)) for x in range(5)]
                    for y in range(10)]
            path = self.tmp / "a.png"
            path.write_bytes(make_png(rows, colour, [0, 1, 2, 3, 4] * 2))
            width, height, pixel = png.read_png(path)
            self.assertEqual((width, height), (5, 10))
            self.assertEqual([[pixel(x, y) for x in range(5)] for y in range(10)],
                             [[value[:3] for value in row] for row in rows])
            self.assertRaises(IndexError, pixel, 5, 0)

    def test_other_formats_are_value_errors(self):
        good = make_png([[(1, 2, 3)]], 2, [0])
        path = self.tmp / "a.png"
        for data in (b"text", good[:20], good[:-12], make_png([[(1, 2, 3)]], 2, [0], interlace=1),
                     make_png([[(1, 2, 3)]], 0, [0])):
            path.write_bytes(data)
            self.assertRaises(ValueError, png.read_png, path)


class PaletteTest(unittest.TestCase):
    def setUp(self):
        self.page = PAGE.read_text(encoding="utf-8")
        self.light, self.dark = roots(self.page)

    def test_tokens_equal_the_table(self):
        self.assertEqual(self.light, {**{name: pair[0] for name, pair in TOKENS.items()}, **FONTS})
        self.assertEqual(self.dark, {name: pair[1] for name, pair in TOKENS.items()})
        self.assertRegex(style(self.page), r"@media \(prefers-color-scheme: dark\) \{\s*:root \{")

    def test_no_other_colour(self):
        rest = ROOT_BLOCK.sub("", self.page)
        self.assertEqual(HEX.findall(rest), [])
        self.assertNotIn("style=", rest)
        css = ROOT_BLOCK.sub("", style(self.page))
        self.assertNotRegex(css, r"\b(rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix|light-dark)\(")
        painted = re.findall(r"(?<![\w-])((?:color|background|outline|border(?:-top|-left)?)(?:-color)?)\s*:\s*([^;}]+)",
                             css)
        self.assertGreater(len(painted), 10)
        for name, text in painted:
            with self.subTest(declaration=f"{name}: {text}"):
                self.assertRegex(text.strip(), r"^(0|(\d+px solid )?var\(--[\w-]+\))$")

    def test_contrast(self):
        for index, scheme in enumerate(("light", "dark")):
            def ratio(first, second):
                return contrast(TOKENS[first][index], TOKENS[second][index])

            for text in ("--text", "--body-text", "--muted", "--link"):
                for ground in ("--surface", "--panel", "--backdrop"):
                    with self.subTest(scheme=scheme, text=text, ground=ground):
                        self.assertGreaterEqual(ratio(text, ground), 4.5)
            self.assertGreaterEqual(ratio("--on-accent", "--accent-dark"), 4.5)
            for ground in ("--surface", "--backdrop"):
                self.assertGreaterEqual(ratio("--accent", ground), 3)
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21)

    def test_accent_is_never_a_text_colour(self):
        css = style(self.page)
        self.assertNotRegex(css, r"(?<![\w-])color\s*:\s*var\(--accent\)")
        used = set(re.findall(r"(?<![\w-])color\s*:\s*var\((--[\w-]+)\)", css))
        self.assertLessEqual(used, {"--text", "--body-text", "--muted", "--link", "--on-accent"})


class PageTest(unittest.TestCase):
    def setUp(self):
        self.page = PAGE.read_text(encoding="utf-8")
        self.cards = re.findall(r'<section class="agent">.*?</section>', self.page, re.S)

    def text(self, fragment):
        return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())

    def test_document(self):
        self.assertTrue(self.page.startswith('<!doctype html>\n<html lang="en">\n'))
        for part in ('<meta charset="utf-8">', '<meta name="viewport" ', CSP,
                     '<meta name="color-scheme" content="light dark">', "a:focus { outline: 3px solid var(--accent);",
                     "text-decoration: underline;", "<body>\n<header>"):
            self.assertIn(part, self.page)
        self.assertEqual(self.page.count("<style"), 1)
        for part in ("<script", "<img", "<link", "@import", "@font-face", "url(", "http://", "https://"):
            self.assertNotIn(part, self.page)
        header = self.text(self.page.split("<header>")[1].split("</header>")[0])
        self.assertEqual(header, "Agent map 9 agents \u00b7 4 skills \u00b7 11 tool servers "
                                 "Generated from the committed GitOps manifests by tools/agent-map")

    def test_cards(self):
        self.assertEqual(len(self.cards), 9)  # two hand-written agents and seven rendered owner requests
        expected = (
            ("release-notes", "uk8s-release-notes-agent", "uk8s-release-change-summary", "uk8s-release-changes-mcp",
             "1 of 2 tools granted", "agenttemplate.yaml"),
            ("support-triage", "uk8s-support-triage-agent", "uk8s-support-ticket-triage", "uk8s-support-tickets-mcp",
             "2 of 3 tools granted", "agent.yaml"))
        written = [card for card in self.cards if "Installed by" not in card]
        for card, (folder, name, skill, server, count, owner) in zip(written, expected):
            with self.subTest(agent=name):
                namespace = f"uk8s-{folder}"  # the directory is file layout, the namespace a platform name
                self.assertIn(f'<h2>{name} <span class="badge">{namespace}</span></h2>', card)
                shown = self.text(card)
                for part in ("Model route", f"{namespace}-model", "provider OpenAI", "model <MODEL_NAME>", skill,
                             server, count, f"Source: agents/{folder}/agent.yaml:1",
                             f"agents/{folder}/modelconfig.yaml:1", f"agents/{folder}/{owner}:1",
                             f"agents/{folder}/remotemcpserver.yaml:1", f"skills/{skill}/SKILL.md:1"):
                    self.assertIn(part, shown)
                self.assertNotIn("Sub-agents", shown)
        self.assertIn("Template uk8s-release-notes-template", self.text(written[0]))
        self.assertNotIn("Template", self.text(written[1]))
        self.assertIn('<p class="muted">Not granted: <code>close_ticket</code></p>', written[1])

    def test_rendered_cards_name_their_owner_request(self):
        rendered = [self.text(card) for card in self.cards if "Installed by" in card]
        self.assertEqual(len(rendered), 7)
        self.assertIn("Installed by uk8s-lookout-review (SecureAgent, rendered) secure-agents/lookout.yaml:3",
                      " ".join(rendered))

    def test_skills_and_tool_servers_section(self):
        bottom = self.text(self.page.split("Skills and tool servers</h2>")[1])
        for part in ("uk8s-release-change-summary", "uk8s-support-tickets-mcp",
                     "Used by: uk8s-release-notes/uk8s-release-notes-agent",
                     "Used by: uk8s-support-triage/uk8s-support-triage-agent"):
            self.assertIn(part, bottom)

    def test_every_link_resolves(self):
        links = re.findall(r'<a href="([^"]*)">([^<]*)</a>', self.page)
        self.assertEqual(len(links), self.page.count("<a "))
        self.assertGreater(len(links), 10)
        for target, label in links:
            self.assertTrue(target.startswith("../../examples/gitops/"), target)
            self.assertTrue((DOCS / unquote(target)).is_file(), target)
            if ":" in label:
                self.assertEqual(label.rsplit(":", 1)[0], target.removeprefix("../../examples/gitops/"))

    def test_committed_page_is_the_render_of_the_example(self):
        data, findings = agent_map.build_map(EXAMPLE, [])
        self.assertEqual(findings, [])
        self.assertEqual(agent_map.render_page(data, str(EXAMPLE), str(DOCS)), self.page)


class OutputTest(Case):
    def test_security(self):
        hostile = '<script>alert(1)</script> "><img src=x>'
        page = self.generate([(SUPPORT, DESCRIPTION, f"      description: {hostile}")])
        self.assertIn(html.escape(hostile, quote=True), page)
        for part in ("<script", "<img", "http://", "https://", 'href="/', "file:", str(self.tmp),
                     os.path.expanduser("~"), tempfile.gettempdir() + "/"):
            self.assertNotIn(part, page)
        self.assertIn(CSP, page)
        self.assertIn('href="../gitops/agents/support-triage/agent.yaml"', page)

    def test_urls_in_values_and_every_value_escaped(self):
        scheme = "https:" + "//"
        page = self.generate([(SUPPORT, DESCRIPTION, f"      description: See {scheme}example.com now")])
        self.assertNotIn(scheme, page)
        self.assertIn("See https&#58;//example.com now", page)
        data, _ = agent_map.build_map(self.tmp / "gitops", [])

        def poison(node):
            if isinstance(node, dict):
                return {key: poison(child) for key, child in node.items()}
            if isinstance(node, list):
                return [poison(child) for child in node]
            return node + '<i a="\'">' if isinstance(node, str) else node

        data["agents"][1]["subAgents"] = [{"name": "helper", "template": "a/b", "source": {"path": SUPPORT, "line": 1}}]
        page = agent_map.render_page(poison(data), str(self.tmp / "gitops"), str(self.tmp / "out"))
        self.assertNotIn("<i", page)
        self.assertNotRegex(page, r'href="[^"]*[<\'][^"]*"')
        self.assertIn("Sub-agents", page)

    def test_empty_lists_and_unused_entries(self):
        empty = agent_map.render_page({"agents": [], "skills": [], "toolServers": []}, "gitops", "out")
        self.assertEqual(empty.count('<span class="muted">None</span>'), 3)
        data, _ = agent_map.build_map(EXAMPLE, [])
        data["agents"][0].update(skills=[], grants=[])
        data["skills"][0]["usedBy"] = []
        page = agent_map.render_page(data, str(EXAMPLE), str(DOCS))
        self.assertIn('<dt>Skills</dt>\n<dd><span class="muted">None</span></dd>', page)
        self.assertIn('<dt>Tool servers and grants</dt>\n<dd><span class="muted">None</span></dd>', page)
        self.assertIn('<p class="muted">unused</p>', page)

    def test_deterministic_and_nothing_without_out(self):
        first = self.generate()
        again = run(TOOL, self.tmp / "gitops", "--out", self.tmp / "second")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual((self.tmp / "second" / "index.html").read_text(encoding="utf-8"), first)
        self.assertEqual((self.tmp / "out" / "agent-map.json").read_bytes(), (DOCS / "agent-map.json").read_bytes())
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertEqual(run(TOOL, self.tmp / "gitops", cwd=empty).returncode, 0)
        self.assertEqual(list(empty.iterdir()), [])

    def test_neither_file_changes_on_failure(self):
        self.generate()
        gitops, out = self.tmp / "gitops", self.tmp / "out"
        (out / "agent-map.json").write_bytes(b"previous\n")
        (out / "index.html").unlink()
        (out / "index.html").mkdir()
        result = run(TOOL, gitops, "--out", out)
        self.assertEqual((result.returncode, result.stderr),
                         (2, "agent-map: error: cannot write the output (IsADirectoryError)\n"))
        self.assertEqual((out / "agent-map.json").read_bytes(), b"previous\n")
        self.assertEqual(sorted(path.name for path in out.iterdir()), ["agent-map.json", "index.html"])
        (out / "index.html").rmdir()
        (out / "index.html").write_bytes(b"old page\n")
        (gitops / "agents" / "support-triage" / "modelconfig.yaml").unlink()
        self.assertEqual(run(TOOL, gitops, "--out", out).returncode, 1)
        self.assertEqual((out / "agent-map.json").read_bytes(), b"previous\n")
        self.assertEqual((out / "index.html").read_bytes(), b"old page\n")


class BundleCheckTest(Case):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "root"
        for relative in ("examples/gitops", "docs/agent-map", "templates"):
            shutil.copytree(ROOT / relative, self.root / relative)
        self.docs = self.root / "docs" / "agent-map"

    def check(self, only="agent-map"):
        result = run(ROOT / "tools" / "check_bundle.py", "--root", self.root, "--only", only)
        return result.returncode, result.stdout.splitlines()[:-1]

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_stale_page_and_screenshots(self):
        self.assertEqual(self.check(), (0, []))
        page = self.docs / "index.html"
        original = page.read_bytes()
        page.write_bytes(original + b"\n")
        before = self.files()
        self.assertEqual(self.check(), (1, [STALE_PAGE, STALE_SHOTS]))
        self.assertEqual(self.files(), before)
        page.unlink()
        self.assertEqual(self.check(), (1, [STALE_PAGE]))
        page.write_bytes(original)
        record = self.docs / "screenshots.json"
        for content in (b'{"page_sha256": "0"}', b"not json", b"[]", None):
            with self.subTest(content=content):
                record.unlink() if content is None else record.write_bytes(content)
                self.assertEqual(self.check(), (1, [STALE_SHOTS]))
        shutil.rmtree(self.root / "examples")
        (self.root / "examples" / "gitops").mkdir(parents=True)
        self.assertIn(STALE_SHOTS, self.check()[1])

    def test_png_is_binary(self):
        # A private address after the NUL bytes of a real PNG is not scanned; the same text alone, named .png, is.
        address = ".".join(["10", "1", "2", "3"])
        image = self.docs / "agent-map-light.png"
        image.write_bytes(image.read_bytes() + f"\n{address}\n".encode())
        self.assertEqual(self.check("public-safety"), (0, []))
        (self.docs / "text.png").write_text(address + "\n", encoding="utf-8")
        code, lines = self.check("public-safety")
        self.assertEqual((code, len(lines)), (1, 1), lines)
        self.assertIn("docs/agent-map/text.png", lines[0])


if __name__ == "__main__":
    unittest.main()
