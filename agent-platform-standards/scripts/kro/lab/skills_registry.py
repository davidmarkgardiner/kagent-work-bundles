"""Read-only OCI distribution endpoint for the lab skill image: serves one repository's manifest and blobs from a
mounted ConfigMap (written by skills_oci.py), answers GET and HEAD only, refuses every push. Lab only."""
import http.server
import os
import re

ROOT = os.environ.get("SKILLS_BLOBS", "/blobs")
REPOSITORY = "uk8s-skills"
MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
PATH = re.compile(r"^/v2/" + REPOSITORY + r"/(manifests|blobs)/(sha256:[0-9a-f]{64}|latest)$")


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "uk8s-skills-registry"
    sys_version = ""

    def _send(self, status, body=b"", headers=(), head=False):
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header("Docker-Distribution-API-Version", "registry/2.0")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _blob(self, digest):
        try:
            with open(os.path.join(ROOT, digest.replace(":", "-")), "rb") as handle:
                return handle.read()
        except OSError:
            return None

    def _serve(self, head):
        path = self.path.partition("?")[0]
        if path == "/healthz":
            return self._send(200, b"ok\n", head=head)
        if path == "/v2/":
            return self._send(200, b"{}", [("Content-Type", "application/json")], head)
        match = PATH.match(path)
        if not match:
            return self._send(404, b'{"errors":[{"code":"NAME_UNKNOWN"}]}', [("Content-Type", "application/json")], head)
        kind, ref = match.groups()
        if ref == "latest":
            if kind != "manifests":
                return self._send(404, head=head)
            with open(os.path.join(ROOT, "manifest"), encoding="utf-8") as handle:
                ref = handle.read().strip()
        data = self._blob(ref)
        if data is None:
            return self._send(404, b'{"errors":[{"code":"BLOB_UNKNOWN"}]}', [("Content-Type", "application/json")], head)
        kind_type = MANIFEST_TYPE if kind == "manifests" else "application/octet-stream"
        return self._send(200, data, [("Content-Type", kind_type), ("Docker-Content-Digest", ref)], head)

    def do_GET(self):
        self._serve(False)

    def do_HEAD(self):
        self._serve(True)

    def _refuse(self):
        self._send(405, b"read-only\n")

    do_POST = do_PUT = do_PATCH = do_DELETE = _refuse

    def log_message(self, fmt, *args):
        print("%s %s" % (self.client_address[0], fmt % args), flush=True)


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("SKILLS_PORT", "5000"))), Handler).serve_forever()
