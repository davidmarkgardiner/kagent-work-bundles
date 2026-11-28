#!/usr/bin/env python3
"""Build the lab skills as one OCI image (a single uncompressed tar layer holding skills/<name>/...) without a registry
or a network, so its digest is known before anything is served and can be pinned in the settings.

kagent 1.0.1 accepts an OCI skill source only pinned by digest (AgentTemplateSkill.source.oci, pattern
"<ref>@sha256:<64 hex>"); Substrate's atelet pulls it outside the sandbox and mounts the image filesystem at
/run/kagent/artifacts/<id>/, where the agent runtime reads source.path (lab finding 2026-11-28, evidence/team-complete.md).
Everything is deterministic: sorted entries, owner 0:0, fixed modes and mtime, USTAR format, no compression.

Usage: skills_oci.py digest <skills dir>            prints the manifest digest (sha256:<hex>)
       skills_oci.py configmap <skills dir> <name> <namespace>
                                                  prints a ConfigMap (JSON) holding every blob and the manifest
"""
import base64
import hashlib
import io
import json
import os
import sys
import tarfile

MTIME = 1795824000  # 2026-11-28T00:00:00Z
REPOSITORY = "uk8s-skills"
MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
CONFIG_TYPE = "application/vnd.oci.image.config.v1+json"
LAYER_TYPE = "application/vnd.oci.image.layer.v1.tar"


def files(skills_dir):
    """Map archive path (skills/<name>/<rel>) to the file on disk; regular files under uk8s-* directories only."""
    out = {}
    for name in sorted(os.listdir(skills_dir)):
        root = os.path.join(skills_dir, name)
        if not os.path.isdir(root) or not name.startswith("uk8s-"):
            continue
        for base, dirs, names in os.walk(root):
            dirs.sort()
            for n in sorted(names):
                path = os.path.join(base, n)
                if os.path.isfile(path) and not os.path.islink(path):
                    out["skills/" + os.path.relpath(path, skills_dir).replace(os.sep, "/")] = path
    if not out:
        raise SystemExit("skills_oci.py: no skills under " + skills_dir)
    return dict(sorted(out.items()))


def _entry(name, kind, data=b""):
    info = tarfile.TarInfo(name)
    info.type = kind
    info.mode = 0o755 if kind == tarfile.DIRTYPE else 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = MTIME
    info.size = len(data)
    return info


def layer(skills_dir):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        seen = set()
        for archive_path, path in files(skills_dir).items():
            parts = archive_path.split("/")
            for i in range(1, len(parts)):
                d = "/".join(parts[:i]) + "/"
                if d not in seen:
                    seen.add(d)
                    tar.addfile(_entry(d, tarfile.DIRTYPE))
            with open(path, "rb") as handle:
                data = handle.read()
            tar.addfile(_entry(archive_path, tarfile.REGTYPE, data), io.BytesIO(data))
    return buf.getvalue()


def _digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def build(skills_dir):
    """Return (manifest digest, {digest: bytes}) for the manifest, the config and the layer."""
    tar = layer(skills_dir)
    config = _json({"architecture": "amd64", "os": "linux", "config": {},
                    "rootfs": {"type": "layers", "diff_ids": [_digest(tar)]}})
    manifest = _json({"schemaVersion": 2, "mediaType": MANIFEST_TYPE,
                      "config": {"mediaType": CONFIG_TYPE, "digest": _digest(config), "size": len(config)},
                      "layers": [{"mediaType": LAYER_TYPE, "digest": _digest(tar), "size": len(tar)}],
                      "annotations": {"org.opencontainers.image.title": REPOSITORY}})
    blobs = {_digest(b): b for b in (manifest, config, tar)}
    return _digest(manifest), blobs


def configmap(skills_dir, name, namespace):
    digest, blobs = build(skills_dir)
    return {"apiVersion": "v1", "kind": "ConfigMap",
            "metadata": {"name": name, "namespace": namespace,
                         "labels": {"app.kubernetes.io/name": "uk8s-skills-registry"},
                         "annotations": {"uk8s.io/skills-digest": digest}},
            "data": {"manifest": digest},
            "binaryData": {d.replace(":", "-"): base64.b64encode(b).decode() for d, b in blobs.items()}}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "digest":
        print(build(sys.argv[2])[0])
    elif len(sys.argv) == 5 and sys.argv[1] == "configmap":
        print(json.dumps(configmap(*sys.argv[2:])))
    else:
        raise SystemExit(__doc__)
