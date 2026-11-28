"""The docs site palette: palette.css, its place in mkdocs.yml, the rendered pixels and the committed screenshots.

The render tests need the pinned mkdocs and Chromium (on PATH, or named by AGENT_MAP_CHROMIUM). Without them they
fail; they are never skipped. The screenshot script serves the built site on 127.0.0.1 only while it renders.
"""

import hashlib
import http.client
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools" / "agent-map"), str(ROOT / "tools" / "site")]

import png  # noqa: E402
import screenshot  # noqa: E402
import screenshot_site  # noqa: E402
from test_site import build, copy_repo  # noqa: E402

SHEET = ROOT / "docs-site" / "stylesheets" / "palette.css"
SHOTS = ROOT / "docs" / "screenshots"
IMAGES = {"light": "site-light.png", "dark": "site-dark.png"}
RECORD = "site-screenshots.json"
FLAGS = ["--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--window-size=1280,900",
         "--remote-debugging-pipe", "--disable-background-networking", "--no-proxy-server",
         "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]
# D1, the deck tokens, and D2, the night tokens of the fieldnotes theme.
D1 = {"#ffffff", "#e7e6e2", "#141414", "#383838", "#666462", "#e3e1dc", "#f6f5f2", "#e60000", "#c90000", "#fff0f0",
      "#1f5fa6"}
D2 = {"#171a1e", "#202328", "#eee9df", "#b4afa7", "#4c4b4b", "#131519"}
# Material variable: (light "default", dark "slate")
TABLE = {
    "--md-primary-fg-color": ("#ffffff", "#202328"),
    "--md-primary-bg-color": ("#141414", "#eee9df"),
    "--md-default-bg-color": ("#ffffff", "#202328"),
    "--md-default-fg-color": ("#141414", "#eee9df"),
    "--md-typeset-color": ("#383838", "#eee9df"),
    "--md-default-fg-color--light": ("#666462", "#b4afa7"),
    "--md-typeset-a-color": ("#1f5fa6", "#eee9df"),
    "--md-accent-fg-color": ("#c90000", "#b4afa7"),
    "--md-code-bg-color": ("#f6f5f2", "#131519"),
    "--md-code-fg-color": ("#141414", "#eee9df"),
    "--md-footer-bg-color": ("#141414", "#171a1e"),
    "--md-footer-fg-color": ("#ffffff", "#eee9df"),
}
SCHEMES = ("default", "slate")
ACCENT = "#e60000"
# (scheme, foreground, background); a name is a variable of that scheme. Text needs 4.5:1, a mark 3:1 (D3).
TEXT_PAIRS = [
    ("default", "--md-default-fg-color", "--md-default-bg-color"),
    ("default", "--md-code-fg-color", "--md-code-bg-color"),
    ("default", "--md-primary-bg-color", "--md-primary-fg-color"),
    ("default", "--md-typeset-color", "--md-default-bg-color"),
    ("default", "--md-typeset-color", "--md-code-bg-color"),
    ("default", "--md-default-fg-color--light", "--md-default-bg-color"),
    ("default", "--md-typeset-a-color", "--md-default-bg-color"),
    ("default", "--md-typeset-a-color", "--md-code-bg-color"),
    ("default", "--md-accent-fg-color", "--md-default-bg-color"),
    ("default", "--md-footer-fg-color", "--md-footer-bg-color"),
    *[("slate", foreground, background)
      for foreground in ("--md-default-fg-color", "--md-typeset-color", "--md-typeset-a-color",
                         "--md-primary-bg-color", "--md-code-fg-color", "--md-footer-fg-color",
                         "--md-default-fg-color--light", "--md-accent-fg-color")
      for background in ("--md-default-bg-color", "--md-footer-bg-color", "--md-code-bg-color")],
]
MARK_PAIRS = [("default", ACCENT, "--md-default-bg-color"), ("slate", ACCENT, "--md-default-bg-color")]
DARK_TEXT = ("--md-default-fg-color", "--md-typeset-color", "--md-typeset-a-color", "--md-accent-fg-color",
             "--md-primary-bg-color", "--md-code-fg-color", "--md-footer-fg-color")
# Fixed sample points at 1280x900, with the reason each one is stable (also in tools/site/README.md):
PIXELS = {
    "accent bar": (8, 2),      # inside the 4px top border of the header, which spans the full width
    "header": (1270, 28),      # in the header, right of Material's 1220px grid (it ends at x=1250): never content
    "page": (1270, 450),       # right of the grid, well below the header and above the footer of the short home page
    "search box": (1200, 28),  # inside the search box (x 1012 to 1245), right of the "Search" placeholder
}
# Light only (David, 28 Nov 2026): the forced-dark image must show the same white page as the light one.
_LIGHT = {"accent bar": (0xE6, 0, 0), "header": (255, 255, 255), "page": (255, 255, 255),
          "search box": (0xF6, 0xF5, 0xF2)}  # --aps-panel, set on the search form in stylesheets/catalog.css
EXPECTED = {"light": _LIGHT, "dark": _LIGHT}
PLACEHOLDER_AREA = (range(1056, 1120), range(16, 40))  # where the "Search" placeholder is drawn
PLACEHOLDER = {"light": "#141414", "dark": "#141414"}


def blocks():
    """{selector: {property: value}} of the flat sheet, comments removed."""
    text = re.sub(r"/\*.*?\*/", "", SHEET.read_text(encoding="utf-8"), flags=re.DOTALL)
    found = {}
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        declarations = found.setdefault(selector.strip(), {})
        for declaration in filter(str.strip, body.split(";")):
            name, value = declaration.split(":", 1)
            declarations[name.strip()] = value.strip()
    assert not re.sub(r"[^{}]+\{[^{}]*\}", "", text).strip() and "@" not in text, "the sheet must stay flat"
    return found


def resolved(scheme):
    """The variables of one scheme block with var(--aps-*) replaced by the :root value."""
    sheet = blocks()
    tokens = sheet[":root"]
    return {name: re.sub(r"var\((--aps-[\w-]+)\)", lambda match: tokens[match.group(1)], value)
            for name, value in sheet[f'[data-md-color-scheme="{scheme}"]'].items()}


def luminance(colour):  # D3, WCAG 2.2 relative luminance
    channels = [int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    red, green, blue = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first, second):  # D3
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CssTests(unittest.TestCase):
    def test_table_values(self):
        for index, scheme in enumerate(SCHEMES):
            values = resolved(scheme)
            for name, expected in TABLE.items():
                with self.subTest(scheme=scheme, name=name):
                    self.assertEqual(values.get(name), expected[index])
        sheet = blocks()
        self.assertEqual(sheet[".md-header"], {"border-top": f"4px solid {ACCENT}"})
        self.assertEqual(sheet['[data-md-color-scheme="slate"] .md-typeset a'], {"text-decoration": "underline"})
        self.assertEqual(sheet[":root"]["--md-text-font"],
                         'system-ui, "Segoe UI", "Helvetica Neue", Arial, sans-serif')
        self.assertEqual(sheet[":root"]["--md-code-font"], "ui-monospace, Consolas, monospace")

    def test_only_deck_and_night_colours(self):
        text = SHEET.read_text(encoding="utf-8")
        hexes = {value.lower() for value in re.findall(r"#[0-9a-fA-F]{3,8}\b", text)}
        self.assertLessEqual(hexes, D1 | D2)
        allowed = {tuple(int(value[i:i + 2], 16) for i in (1, 3, 5)) for value in D1 | D2}
        for call in re.findall(r"rgba\(([^)]*)\)", text):
            self.assertIn(tuple(int(part) for part in call.split(",")[:3]), allowed, call)
        # No other way to write a colour: apart from the font stacks, only these words may appear in a value.
        for selector, declarations in blocks().items():
            for name, value in declarations.items():
                if name in ("--md-text-font", "--md-code-font"):
                    continue
                rest = re.sub(r"var\([^)]*\)|#[0-9a-fA-F]+\b|\d+(\.\d+)?(px)?", " ", value)
                words = set(re.findall(r"[A-Za-z][\w-]*", rest))
                self.assertLessEqual(words, {"rgba", "transparent", "solid", "underline"}, f"{selector} {name}")

    def test_decorative_variables(self):
        for scheme, rule, accent in (("default", "#e3e1dc", "rgba(201, 0, 0, 0.1)"),
                                     ("slate", "#4c4b4b", "rgba(180, 175, 167, 0.1)")):
            values = resolved(scheme)
            self.assertEqual(values["--md-default-fg-color--lighter"], rule)
            self.assertEqual(values["--md-default-fg-color--lightest"], rule)
            self.assertEqual(values["--md-accent-fg-color--transparent"], accent)
            # Material would draw these as text in the decorative colour; the search placeholder is set too.
            self.assertEqual(values["--md-primary-bg-color--light"], values["--md-primary-bg-color"])

    def test_contrast(self):
        for pairs, least in ((TEXT_PAIRS, 4.5), (MARK_PAIRS, 3.0)):
            for scheme, foreground, background in pairs:
                values = resolved(scheme)
                with self.subTest(scheme=scheme, foreground=foreground, background=background):
                    ratio = contrast(values.get(foreground, foreground), values[background])
                    self.assertGreaterEqual(ratio, least)

    def test_red_is_never_dark_text(self):
        values = resolved("slate")
        for name in DARK_TEXT:
            self.assertNotIn(values[name], (ACCENT, "#c90000"), name)


class ConfigTests(unittest.TestCase):
    def test_palette_and_stylesheet(self):
        # tools/naming_yaml.py refuses mkdocs.yml (YamlError: tag, the !!python/object/apply slugify), so the exact
        # lines are asserted instead.
        config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
        # Light only (David, 28 Nov 2026): one palette, no toggle, so a dark browser setting keeps the white page.
        self.assertIn('''
  palette:
    scheme: default
    primary: custom
    accent: custom
''', config)
        self.assertNotIn("slate", config)
        self.assertIn("\nextra_css:\n  - stylesheets/palette.css\n  - stylesheets/catalog.css\n\n", config)
        self.assertLess(config.index("\ntheme:\n"), config.index("\n  palette:\n"))
        self.assertLess(config.index("\n  palette:\n"), config.index("\nextra_css:\n"))


def hex_colour(rgb):
    return "#%02x%02x%02x" % rgb


class ScreenshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        tmp = pathlib.Path(folder.name).resolve()
        cls.repo, cls.site = copy_repo(tmp / "repo"), tmp / "site"
        result = build(cls.repo, "--site-dir", cls.site)
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)

    def shoot(self, repo, *args):
        script = repo / "tools" / "site" / "screenshot_site.py"
        return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], capture_output=True, text=True,
                              timeout=200)

    def assert_search_shown(self, folder):
        """The search box and its placeholder are in both images, and the placeholder reads on the box."""
        for scheme, name in IMAGES.items():
            _, _, pixel = png.read_png(folder / name)
            box = pixel(*PIXELS["search box"])
            self.assertEqual(box, EXPECTED[scheme]["search box"], scheme)
            columns, rows = PLACEHOLDER_AREA
            solid = sum(hex_colour(pixel(x, y)) == PLACEHOLDER[scheme] for x in columns for y in rows)
            self.assertGreater(solid, 20, f"no settled placeholder text ({scheme})")
            self.assertGreaterEqual(contrast(PLACEHOLDER[scheme], hex_colour(box)), 4.5, scheme)

    def test_rendered_pixels_and_record(self):
        with tempfile.TemporaryDirectory() as folder:
            out = pathlib.Path(folder).resolve() / "shots"
            result = self.shoot(self.repo, self.site, out)
            self.assertEqual(result.returncode, 0, result.stderr)
            for scheme, name in IMAGES.items():
                width, height, pixel = png.read_png(out / name)
                self.assertEqual((width, height), (1280, 900))
                for place, point in PIXELS.items():
                    with self.subTest(scheme=scheme, place=place):
                        self.assertEqual(pixel(*point), EXPECTED[scheme][place])
            self.assert_search_shown(out)
            text = (out / RECORD).read_text(encoding="utf-8")
            data = json.loads(text)
            self.assertEqual(text, json.dumps(data, indent=2, sort_keys=True) + "\n")
            self.assertTrue(data.pop("chromium").strip())
            self.assertEqual(data, {"window": "1280x900", "flags": FLAGS, "images": IMAGES,
                                    "scheme_flags": {"light": [], "dark": ["--force-dark-mode"]},
                                    "served_by": "python3 -m http.server on 127.0.0.1",
                                    "image_sha256": {scheme: digest(out / name) for scheme, name in IMAGES.items()},
                                    "mkdocs": "1.6.1", "mkdocs_material": "9.8.2",
                                    "palette_css_sha256": digest(SHEET)})

    def test_server_is_loopback_only_and_stopped(self):
        started = []
        popen = subprocess.Popen

        def record(command, **kwargs):
            started.append((command, popen(command, **kwargs)))
            return started[-1][1]

        with mock.patch.object(screenshot_site.subprocess, "Popen", record):
            with self.assertRaises(KeyError), screenshot_site.serve(self.site) as port:
                raise KeyError("a failure while serving")
        (command, server), = started
        self.assertEqual(command[1:], ["-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory",
                                       str(self.site)])
        self.assertIsNotNone(server.returncode)
        with self.assertRaises(ConnectionRefusedError):
            http.client.HTTPConnection("127.0.0.1", port, timeout=5).connect()

    def test_hidden_search_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = pathlib.Path(folder).resolve()
            site, out = tmp / "site", tmp / "shots"
            shutil.copytree(self.site, site)
            page = site / "index.html"
            page.write_text(page.read_text(encoding="utf-8").replace(
                "</head>", "<style>.md-search{display:none}</style></head>"), encoding="utf-8")
            chromium = shutil.which(os.environ.get("AGENT_MAP_CHROMIUM") or "chromium")
            self.assertIsNotNone(chromium, "chromium not found")
            with mock.patch.object(screenshot, "TIMEOUT", 15):
                with self.assertRaisesRegex(screenshot.Failed, "a visible search input"):
                    screenshot_site.capture(chromium, site, out)
            self.assertEqual(list(out.iterdir()), [])

    def test_unusable_site_exits_2(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = pathlib.Path(folder).resolve()
            result = self.shoot(ROOT, tmp, tmp / "shots")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertTrue(result.stderr.startswith("screenshot_site: "), result.stderr)
            self.assertFalse((tmp / "shots").exists())

    def test_committed_screenshots_are_current(self):
        text = (SHOTS / RECORD).read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(data["palette_css_sha256"], digest(SHEET),
                         "docs/screenshots is stale: see tools/site/README.md, Screenshots")
        self.assertEqual(data["images"], IMAGES)
        self.assertEqual(data["flags"], FLAGS)
        self.assertEqual(data["served_by"], "python3 -m http.server on 127.0.0.1")
        for scheme, name in IMAGES.items():
            self.assertEqual(data["image_sha256"][scheme], digest(SHOTS / name), f"{name} is not the recorded image")
            self.assertEqual(png.read_png(SHOTS / name)[:2], (1280, 900))
        self.assert_search_shown(SHOTS)
        self.assertNotIn(os.path.expanduser("~"), text)
        self.assertNotIn(tempfile.gettempdir() + "/", text)


if __name__ == "__main__":
    unittest.main()
