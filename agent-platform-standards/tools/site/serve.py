#!/usr/bin/env python3
"""Real-time docs and map server (rules MAP, docs).

Serves the built site and rebuilds it within seconds of a change, so the docs and the agent map never lag the code:
  - code: it watches a git ref (default main) of a repository; a new commit is exported, built and swapped in atomically;
  - live: with --live-cmd it re-runs a collector every --live-every seconds and swaps in its output when it changes;
  - browser: every open page reloads itself on a change (server-sent events), and /__status shows what is built and any error.
A failed build never replaces a good site: the old site keeps serving and the error is shown in /__status and a page banner.
Standard library only. Binds to 127.0.0.1 unless told otherwise. Reads the repository, never writes to it, contacts a cluster
only through the --live-cmd you give it.

  python3 tools/site/serve.py --repo . [--ref main] [--port 8088] [--site-dir build/live-site]
      [--build-cmd "python3 tools/site/build_site.py --site-dir {out}"]
      [--live-cmd "python3 tools/agent-map/live_map.py --context CTX --out {out}" --live-every 5]
"""
import argparse, hashlib, http.server, json, os, queue, shlex, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

SNIPPET = ('<script>(function(){try{var s=new EventSource("/__events");s.addEventListener("reload",function(){location.reload()});'
           's.addEventListener("error-state",function(e){var b=document.getElementById("__rt");if(!b){b=document.createElement("div");'
           'b.id="__rt";b.style.cssText="position:fixed;bottom:0;left:0;right:0;background:#c00;color:#fff;padding:6px 12px;font:13px system-ui;z-index:99";'
           'document.body.appendChild(b)}b.textContent="Build failed, showing the last good version: "+e.data})}catch(e){}})();</script>')


def inject(html: bytes) -> bytes:
    """Add the reload snippet before </body>; pages without one are returned unchanged."""
    i = html.lower().rfind(b"</body>")
    return html if i < 0 else html[:i] + SNIPPET.encode() + html[i:]


def tree_hash(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(d.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(d)).encode()); h.update(p.read_bytes())
    return h.hexdigest()


class State:
    def __init__(self, site_dir: Path):
        self.site_dir = site_dir; self.rev = None; self.built_at = None; self.live_at = None
        self.error = None; self.version = 0; self.lock = threading.Lock(); self.clients = []

    def status(self):
        return {"rev": self.rev, "built_at": self.built_at, "live_at": self.live_at, "error": self.error, "version": self.version}

    def notify(self, event, data=""):
        for q in list(self.clients):
            q.put((event, data))


def run(cmd, cwd, env=None):
    p = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True, env=env, timeout=600)
    return p.returncode, (p.stdout + p.stderr).strip()


def rebuild(state: State, repo: Path, ref: str, build_cmd: str, force=False):
    """Export the ref, build it, swap the result in. Returns True when the site changed."""
    rc, rev = run(["git", "-C", str(repo), "rev-parse", "--verify", ref + "^{commit}"], repo)
    if rc != 0:
        state.error = "cannot resolve ref %s: %s" % (ref, rev[-200:]); state.notify("error-state", state.error); return False
    if rev == state.rev and not force:
        return False
    tmp = Path(tempfile.mkdtemp(prefix="rt-src-")); out = Path(tempfile.mkdtemp(prefix="rt-site-"))
    try:
        arc = subprocess.run(["git", "-C", str(repo), "archive", rev], capture_output=True)
        if arc.returncode != 0:
            raise RuntimeError("git archive failed")
        subprocess.run(["tar", "-x", "-C", str(tmp)], input=arc.stdout, check=True)
        rc, log = run(build_cmd.format(out=shlex.quote(str(out))), tmp)
        if rc != 0 or not any(out.iterdir()):
            raise RuntimeError(log[-400:] or "build produced no files")
        with state.lock:
            live = state.site_dir / "live"
            keep = None
            if live.exists():
                keep = Path(tempfile.mkdtemp(prefix="rt-live-")) / "live"; shutil.copytree(live, keep)
            new = state.site_dir.parent / (state.site_dir.name + ".new")
            shutil.rmtree(new, ignore_errors=True); shutil.copytree(out, new)
            if keep is not None:
                shutil.copytree(keep, new / "live", dirs_exist_ok=True)
            old = state.site_dir.parent / (state.site_dir.name + ".old")
            shutil.rmtree(old, ignore_errors=True)
            if state.site_dir.exists():
                state.site_dir.rename(old)
            new.rename(state.site_dir)
            shutil.rmtree(old, ignore_errors=True)
        state.rev = rev; state.built_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()); state.error = None; state.version += 1
        state.notify("reload", rev[:8]); return True
    except Exception as e:  # keep serving the last good site
        state.error = "%s: %s" % (rev[:8], e); state.notify("error-state", state.error[-300:]); return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True); shutil.rmtree(out, ignore_errors=True)


def refresh_live(state: State, live_cmd: str, cwd: Path):
    """Run the live collector into a temp dir and swap site/live when its content changed."""
    out = Path(tempfile.mkdtemp(prefix="rt-live-out-"))
    try:
        rc, log = run(live_cmd.format(out=shlex.quote(str(out))), cwd)
        if rc != 0:
            state.error = "live collector failed: " + log[-300:]; state.notify("error-state", state.error); return False
        dest = state.site_dir / "live"
        if dest.exists() and tree_hash(dest) == tree_hash(out):
            return False
        with state.lock:
            shutil.rmtree(dest, ignore_errors=True); shutil.copytree(out, dest)
        state.live_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()); state.version += 1
        state.notify("reload", "live"); return True
    except Exception as e:
        state.error = "live: %s" % e; return False
    finally:
        shutil.rmtree(out, ignore_errors=True)


def make_handler(state: State):
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(state.site_dir), **k)

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/__status":
                b = json.dumps(state.status()).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            if self.path == "/__events":
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache"); self.end_headers()
                q = queue.Queue(); state.clients.append(q)
                try:
                    if state.error:
                        q.put(("error-state", state.error[-300:]))
                    while True:
                        try:
                            ev, data = q.get(timeout=15)
                            self.wfile.write(("event: %s\ndata: %s\n\n" % (ev, data.replace("\n", " "))).encode())
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except Exception:
                    pass
                finally:
                    state.clients.remove(q)
                return
            path = self.translate_path(self.path.split("?")[0])
            if os.path.isdir(path):
                path = os.path.join(path, "index.html")
            if path.endswith(".html") and os.path.isfile(path):
                body = inject(Path(path).read_bytes()); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body); return
            super().do_GET()
    return H


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default="."); ap.add_argument("--ref", default="main"); ap.add_argument("--port", type=int, default=8088)
    ap.add_argument("--bind", default="127.0.0.1"); ap.add_argument("--site-dir", default="build/live-site")
    ap.add_argument("--build-cmd", default="python3 tools/site/build_site.py --site-dir {out}")
    ap.add_argument("--live-cmd", default=""); ap.add_argument("--live-every", type=float, default=5.0)
    ap.add_argument("--poll", type=float, default=1.0); ap.add_argument("--once", action="store_true", help="build once and exit (for tests)")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve(); site = Path(a.site_dir).resolve(); site.parent.mkdir(parents=True, exist_ok=True)
    state = State(site)
    ok = rebuild(state, repo, a.ref, a.build_cmd, force=True)
    if a.once:
        print(json.dumps(state.status())); return 0 if ok else 1
    srv = http.server.ThreadingHTTPServer((a.bind, a.port), make_handler(state)); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("serving %s on http://%s:%d (rev %s)" % (site, a.bind, a.port, (state.rev or "none")[:8]), flush=True)
    last_live = 0.0
    while True:
        time.sleep(a.poll)
        rebuild(state, repo, a.ref, a.build_cmd)
        if a.live_cmd and time.time() - last_live >= a.live_every:
            last_live = time.time(); refresh_live(state, a.live_cmd, repo)


if __name__ == "__main__":
    sys.exit(main())
