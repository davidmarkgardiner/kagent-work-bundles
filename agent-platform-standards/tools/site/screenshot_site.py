#!/usr/bin/env python3
"""Screenshot the built docs site's home page in light and dark with headless Chromium.

Usage: screenshot_site.py SITE_DIR OUT_DIR
Writes OUT_DIR/site-light.png, site-dark.png and site-screenshots.json. SITE_DIR is the output of build_site.py.
SITE_DIR is served by `python3 -m http.server` on 127.0.0.1 only while the screenshots are taken, because Material
hides search on a page opened as a file. Chromium is driven over its DevTools pipe (no debugging port): each page is
captured once search has loaded, the search input is visible and nothing is moving. The page is not changed.
Chromium is $AGENT_MAP_CHROMIUM when set, else `chromium` on PATH. It runs with --no-sandbox, so give it only a site
this repository built. Python 3.11 or later on Linux, standard library only. Exit codes: 0 written, 2 anything else.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import pathlib
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(os.path.realpath(__file__)).parents[1] / "agent-map"))

import screenshot  # noqa: E402

USAGE = "screenshot_site.py SITE_DIR OUT_DIR"
RECORD = "site-screenshots.json"
SHEET = ("stylesheets", "palette.css")
GENERATOR = re.compile(r'<meta name="generator" content="mkdocs-([\w.]+), mkdocs-material-([\w.]+)">')
HOST = "127.0.0.1"
# Added to the map's flags: the DevTools pipe, and no name but the loopback address resolves.
EXTRA_FLAGS = ("--remote-debugging-pipe", "--disable-background-networking", "--no-proxy-server",
               f"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE {HOST}")
# The site is light only (David, 28 Nov 2026): the dark image proves a dark browser setting still gets the light page.
MATERIAL_SCHEMES = {"light": "default", "dark": "default"}
STILL = 1.0  # seconds the settled page must stay unchanged: four times Material's 0.25s colour transition
POLL = 0.1
# Read only: what the page shows now. `waiting` lists what is not yet true.
PROBE = """(() => {
  const find = selector => document.querySelector(selector);
  const input = find("input.md-search__input"), form = find(".md-search__form"), header = find(".md-header");
  const meta = find(".md-search-result__meta"), config = find("#__config");
  if (document.readyState !== "complete" || !input || !form || !header || !meta || !config)
    return {waiting: ["the page and its search elements"]};
  const box = input.getBoundingClientRect();
  const style = element => getComputedStyle(element);
  const state = {
    dark: matchMedia("(prefers-color-scheme: dark)").matches,
    scheme: document.body.getAttribute("data-md-color-scheme"),
    viewport: [innerWidth, innerHeight],
    input: [box.x, box.y, box.width, box.height].map(Math.round),
    placeholder: input.placeholder,
    placeholder_color: getComputedStyle(input, "::placeholder").color,
    form_background: style(form).backgroundColor,
    header_background: style(header).backgroundColor,
    header: [header.offsetWidth, header.offsetHeight],
    title: style(find(".md-header__title")).color,
  };
  const waiting = [];
  const shown = input.checkVisibility({opacityProperty: true, visibilityProperty: true}) && box.width > 0 &&
    box.height > 0 && box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight &&
    document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === input;
  if (!shown) waiting.push("a visible search input");
  const ready = JSON.parse(config.textContent).translations["search.result.placeholder"];
  if (meta.textContent.trim() !== ready) waiting.push("search to load");
  if (document.fonts.status !== "loaded") waiting.push("fonts");
  if (document.getAnimations().some(item => item.pending || item.playState === "running"))
    waiting.push("transitions to end");
  return {waiting, state};
})()"""


def image_name(scheme):
    return f"site-{scheme}.png"


def _answers(port, expected):
    connection = http.client.HTTPConnection(HOST, port, timeout=5)
    try:
        connection.request("GET", "/index.html")
        return connection.getresponse().read() == expected
    except OSError:
        return False
    finally:
        connection.close()


@contextlib.contextmanager
def serve(site_dir):
    """Serve site_dir on a free port of 127.0.0.1 and yield the port. The server is always stopped on the way out."""
    directory = pathlib.Path(os.path.abspath(site_dir))
    expected = (directory / "index.html").read_bytes()
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory() as empty:  # -m imports from the working directory first, so it is empty
        server = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", HOST, "--directory", str(directory)],
            cwd=empty, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + screenshot.TIMEOUT
            while not (server.poll() is None and _answers(port, expected)):
                if server.poll() is not None or time.monotonic() > deadline:
                    raise screenshot.Failed(f"http.server did not serve SITE_DIR on {HOST}")
                time.sleep(POLL)
            yield port
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


class Browser:
    """Headless Chromium on its DevTools pipe: it reads commands on fd 3 and writes NUL-ended JSON on fd 4."""

    def __init__(self, command):
        their_read, self.write = os.pipe()
        self.read, their_write = os.pipe()
        # Copies above 3 and 4, so that placing one on its number cannot overwrite the other.
        high = [fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, 10) for end in (their_read, their_write)]
        os.close(their_read)
        os.close(their_write)
        actions = [(os.POSIX_SPAWN_OPEN, 0, os.devnull, os.O_RDONLY, 0),
                   (os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0),
                   (os.POSIX_SPAWN_OPEN, 2, os.devnull, os.O_WRONLY, 0),
                   (os.POSIX_SPAWN_DUP2, high[0], 3), (os.POSIX_SPAWN_DUP2, high[1], 4)]
        try:
            self.pid = os.posix_spawn(command[0], command, os.environ, file_actions=actions, setpgroup=0)
        except OSError:
            os.close(self.write)
            os.close(self.read)
            raise
        finally:
            os.close(high[0])
            os.close(high[1])
        self.buffer, self.count, self.session = b"", 0, None

    def call(self, method, **params):
        self.count += 1
        message = {"id": self.count, "method": method, "params": params}
        if self.session:
            message["sessionId"] = self.session
        data = json.dumps(message).encode() + b"\0"
        while data:
            data = data[os.write(self.write, data):]
        deadline = time.monotonic() + screenshot.TIMEOUT
        while True:
            while b"\0" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\0", 1)
                reply = json.loads(raw)
                if reply.get("id") == self.count:  # events and other messages are dropped
                    if "error" in reply:
                        raise screenshot.Failed(f"chromium refused {method}: {reply['error'].get('message')}")
                    return reply["result"]
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.read], [], [], left)[0]:
                raise screenshot.Failed(f"chromium did not answer {method} in {screenshot.TIMEOUT} seconds")
            chunk = os.read(self.read, 1 << 16)
            if not chunk:
                raise screenshot.Failed(f"chromium closed its pipe during {method}")
            self.buffer += chunk

    def close(self):
        """Kill the whole process group: the profile is temporary, so there is nothing to save."""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        os.close(self.write)
        os.close(self.read)


def _settled(browser, scheme):
    """Wait until PROBE finds nothing to wait for and the same state for STILL seconds; return that state."""
    deadline = time.monotonic() + screenshot.TIMEOUT
    state, since = None, 0.0
    while True:
        found = browser.call("Runtime.evaluate", expression=PROBE, returnByValue=True)
        value = found.get("result", {}).get("value")
        if "exceptionDetails" in found or value is None:
            raise screenshot.Failed(f"the page probe failed ({scheme})")
        now = time.monotonic()
        if value["waiting"] or value.get("state") != state:
            state, since = None if value["waiting"] else value["state"], now
        elif now - since >= STILL:
            return state
        if now > deadline:
            what = ", ".join(value["waiting"]) or "the page to stop changing"
            raise screenshot.Failed(f"timed out ({scheme}) waiting for {what}")
        time.sleep(POLL)


def render(chromium, url, image, scheme):
    """Write the screenshot of the settled page to image in one scheme, with a fresh profile; return its state."""
    width, height = map(int, screenshot.WINDOW.split(","))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        browser = Browser([chromium, *screenshot.BEFORE_PROFILE, f"--user-data-dir={profile}", screenshot.SIZE_FLAG,
                           *screenshot.SCHEMES[scheme], *EXTRA_FLAGS, "about:blank"])
        try:
            pages = [t for t in browser.call("Target.getTargets")["targetInfos"] if t["type"] == "page"]
            target = pages[0]["targetId"] if pages else browser.call("Target.createTarget", url="about:blank")["targetId"]
            browser.session = browser.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
            # The window size is the outer window; this makes the page itself that size.
            browser.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1,
                         mobile=False)
            error = browser.call("Page.navigate", url=url).get("errorText")
            if error:
                raise screenshot.Failed(f"chromium could not open the page ({scheme}): {error}")
            state = _settled(browser, scheme)
            expected = (scheme == "dark", MATERIAL_SCHEMES[scheme], [width, height])
            if (state["dark"], state["scheme"], state["viewport"]) != expected:
                raise screenshot.Failed(f"the page is not in the {scheme} scheme at {width}x{height}: {state}")
            shot = browser.call("Page.captureScreenshot", format="png")
        finally:
            browser.close()
    pathlib.Path(image).write_bytes(base64.b64decode(shot["data"]))
    return state


def capture(chromium, site_dir, out_dir):
    """Write the screenshots and their record; return {scheme: the settled state of the page}."""
    page = pathlib.Path(os.path.abspath(site_dir), "index.html")
    sheet = pathlib.Path(os.path.abspath(site_dir), *SHEET)
    if not page.is_file() or not sheet.is_file():
        raise screenshot.Failed("SITE_DIR has no index.html or stylesheets/palette.css")
    generator = GENERATOR.search(page.read_text(encoding="utf-8"))
    if generator is None:
        raise screenshot.Failed("index.html has no MkDocs Material generator meta")
    command = [chromium, "--version"]
    code, version, tail = screenshot._run(command)
    if code != 0:
        raise screenshot._failure("chromium --version failed", command, code, tail)
    digest = hashlib.sha256(sheet.read_bytes()).hexdigest()
    out = pathlib.Path(os.path.abspath(out_dir))
    out.mkdir(parents=True, exist_ok=True)
    images = {scheme: image_name(scheme) for scheme in screenshot.SCHEMES}
    # Old results are removed first, so a failed run cannot leave them looking current.
    for name in (RECORD, *images.values()):
        (out / name).unlink(missing_ok=True)
    with serve(site_dir) as port:
        states = {scheme: render(chromium, f"http://{HOST}:{port}/", out / name, scheme)
                  for scheme, name in images.items()}
    data = {"chromium": version.strip(), "window": screenshot.WINDOW.replace(",", "x"),
            "flags": [*screenshot.BEFORE_PROFILE, screenshot.SIZE_FLAG, *EXTRA_FLAGS],
            "scheme_flags": {scheme: list(flags) for scheme, flags in screenshot.SCHEMES.items()},
            "served_by": f"python3 -m http.server on {HOST}", "images": images,
            "image_sha256": {scheme: hashlib.sha256((out / name).read_bytes()).hexdigest()
                             for scheme, name in images.items()},
            "mkdocs": generator.group(1), "mkdocs_material": generator.group(2), "palette_css_sha256": digest}
    (out / RECORD).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return states


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    try:
        if len(arguments) != 2:
            raise screenshot.Failed(f"bad arguments; usage: {USAGE}")
        chromium = shutil.which(os.environ.get("AGENT_MAP_CHROMIUM") or "chromium")
        if chromium is None:
            raise screenshot.Failed("chromium not found (set AGENT_MAP_CHROMIUM)")
        capture(chromium, *arguments)
        return 0
    except screenshot.Failed as error:
        message = str(error)
    except (OSError, ValueError) as error:
        message = f"failed ({type(error).__name__})"
    print(f"screenshot_site: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
