#!/usr/bin/env python3
"""Screenshot the agent map page in light and dark with headless Chromium (MAP-005).

Usage: screenshot.py PAGE OUT_DIR
Writes OUT_DIR/agent-map-light.png, agent-map-dark.png and screenshots.json. Chromium is $AGENT_MAP_CHROMIUM when
set, else `chromium` on PATH. It runs with --no-sandbox, so give it only a page this repository generated.
Python 3.11 or later, standard library only. Exit codes: 0 written, 2 anything else. See README.md here.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile

USAGE = "screenshot.py PAGE OUT_DIR"
WINDOW = "1280,900"
BEFORE_PROFILE = ("--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars")
SIZE_FLAG = f"--window-size={WINDOW}"
SCHEMES = {"light": (), "dark": ("--force-dark-mode",)}
TIMEOUT = 60
TAIL = 10  # stderr lines shown on failure


class Failed(Exception):
    pass


def image_name(scheme):
    return f"agent-map-{scheme}.png"


def _run(command):
    """(exit code or None on timeout, stdout, last stderr lines). Output goes to files, so no child can hang us."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        try:
            code = process.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            if process.returncode is None:  # kill the browser's whole process group
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        out.seek(0)
        err.seek(0)
        lines = err.read().decode("utf-8", errors="replace").splitlines()
        return code, out.read().decode("utf-8", errors="replace"), "\n".join(lines[-TAIL:])


def _failure(what, command, code, tail):
    status = f"timeout after {TIMEOUT} seconds" if code is None else f"exit code {code}"
    return Failed(f"{what}: {status}\ncommand: {shlex.join(command)}\nstderr (last lines):\n{tail}")


def _recorded_page(page):
    """PAGE as written to screenshots.json: never an absolute path."""
    if not os.path.isabs(page):
        return page
    relative = os.path.relpath(page)
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        return os.path.basename(page)
    return relative.replace(os.sep, "/")


def capture(chromium, page, out_dir):
    if not os.path.isfile(page):
        raise Failed("PAGE is not a file")
    command = [chromium, "--version"]
    code, version, tail = _run(command)
    if code != 0:
        raise _failure("chromium --version failed", command, code, tail)
    with open(page, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    os.makedirs(out_dir, exist_ok=True)
    record = os.path.join(out_dir, "screenshots.json")
    # Old results are removed first, so a failed run cannot leave them looking current.
    for name in [record] + [os.path.join(out_dir, image_name(scheme)) for scheme in SCHEMES]:
        if os.path.lexists(name):
            os.unlink(name)
    url = pathlib.Path(os.path.abspath(page)).as_uri()  # file://<absolute PAGE>, percent-encoded where needed
    for scheme, extra in SCHEMES.items():
        image = os.path.join(os.path.abspath(out_dir), image_name(scheme))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            command = [chromium, *BEFORE_PROFILE, f"--user-data-dir={profile}", SIZE_FLAG, *extra,
                       f"--screenshot={image}", url]
            code, _, tail = _run(command)
        if code != 0:
            raise _failure(f"chromium failed ({scheme})", command, code, tail)
        if not os.path.isfile(image):
            raise _failure(f"chromium wrote no PNG ({scheme})", command, code, tail)
    data = {"page": _recorded_page(page), "page_sha256": digest, "chromium": version.strip(),
            "window": WINDOW.replace(",", "x"), "flags": [*BEFORE_PROFILE, SIZE_FLAG],
            "images": {scheme: image_name(scheme) for scheme in SCHEMES}}
    with open(record, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(data, indent=2, sort_keys=True) + "\n")


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    try:
        if len(arguments) != 2:
            raise Failed(f"bad arguments; usage: {USAGE}")
        chromium = shutil.which(os.environ.get("AGENT_MAP_CHROMIUM") or "chromium")
        if chromium is None:
            raise Failed("chromium not found (set AGENT_MAP_CHROMIUM)")
        capture(chromium, *arguments)
        return 0
    except Failed as error:
        message = str(error)
    except (OSError, ValueError) as error:
        message = f"failed ({type(error).__name__})"
    print(f"screenshot: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
