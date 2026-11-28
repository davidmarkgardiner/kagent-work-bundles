#!/usr/bin/env python3
"""Stage the installable chart from local pinned Helm archives."""
import argparse
import io
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import yaml

SOURCE = Path(__file__).resolve().parent
CRDS = {
    "agentgateway-crds": "agentgateway",
    "kagent-crds": "kagent",
    "substrate-crds": "substrate",
}


def prepare_substrate_egress(data):
    """Let the operator mount the upstream TLS trust bundle used for actor egress."""
    substitutions = {
        b"root: /etc/ssl/certs/ca-certificates.crt": (
            b"root: {{ ternary \"/run/upstream-ca/ca.crt\" \"/etc/ssl/certs/ca-certificates.crt\" "
            b"(not (empty .Values.atenetEgress.upstreamCaSecret)) }}"
        ),
        b"        volumeMounts:\n": (
            b"        volumeMounts:\n"
            b"        {{- if .Values.atenetEgress.upstreamCaSecret }}\n"
            b"        - name: upstream-ca\n"
            b"          mountPath: /run/upstream-ca\n"
            b"          readOnly: true\n"
            b"        {{- end }}\n"
        ),
        b"      volumes:\n": (
            b"      volumes:\n"
            b"      {{- if .Values.atenetEgress.upstreamCaSecret }}\n"
            b"      - name: upstream-ca\n"
            b"        secret:\n"
            b"          secretName: {{ .Values.atenetEgress.upstreamCaSecret | quote }}\n"
            b"          items:\n"
            b"          - key: ca.crt\n"
            b"            path: ca.crt\n"
            b"      {{- end }}\n"
        ),
    }
    for original, replacement in substitutions.items():
        if data.count(original) != 1:
            raise ValueError("Substrate egress template differs from the pinned chart")
        data = data.replace(original, replacement)
    return data


def prepare_rustfs_credentials(data):
    fields = (b"accessKey", b"secretKey")
    keys = dict(zip(fields, (b"AWS_ACCESS_KEY_ID", b"AWS_SECRET_ACCESS_KEY")))

    def secret_ref(match):
        indent, field = match.groups()
        return b"\n".join(
            indent + line for line in (
                b"valueFrom:",
                b"  secretKeyRef:",
                b'    name: {{ required "rustfs.existingCredentialsSecret is required" .Values.rustfs.existingCredentialsSecret | quote }}',
                b"    key: " + keys[field],
            )
        )
    return re.sub(rb"(?m)^([ ]*)value: {{ \.Values\.rustfs\.(accessKey|secretKey) \| quote }}$",
                  secret_ref, data)


def stage_dependency(name, archive, destination):
    """Adapt the pinned upstream archives for use as subcharts."""
    with tarfile.open(archive) as source, tarfile.open(destination, "w:gz") as target:
        for member in source.getmembers():
            body = source.extractfile(member) if member.isfile() else None
            if name == "substrate-atelet" and body is not None and member.name.startswith("substrate-atelet/templates/"):
                # Helm registers named helpers globally. The atelet and Substrate storage
                # helpers use incompatible values and would otherwise override each other.
                contents = body.read().replace(b'"substrate.', b'"stack-atelet.')
                member.size = len(contents)
                body = io.BytesIO(contents)
            if name == "substrate" and member.name == "substrate/templates/atenet-egress.yaml":
                contents = prepare_substrate_egress(body.read())
                member.size = len(contents)
                body = io.BytesIO(contents)
            if name == "substrate" and member.name in {
                "substrate/templates/_helpers.tpl", "substrate/templates/rustfs.yaml"
            }:
                contents = prepare_rustfs_credentials(body.read())
                member.size = len(contents)
                body = io.BytesIO(contents)
            target.addfile(member, body)


def stage(cache, destination):
    chart = yaml.safe_load((SOURCE / "Chart.yaml").read_text())
    archives = {}
    for archive in sorted(cache.rglob("*")):
        if archive.suffix not in {".chart", ".tgz"}:
            continue
        with tarfile.open(archive) as package:
            # Nested dependencies are not candidates.
            metadata = next(member for member in package.getmembers()
                            if member.name.count("/") == 1 and member.name.endswith("/Chart.yaml"))
            data = yaml.safe_load(package.extractfile(metadata))
            archives[(data["name"], data["version"])] = archive
    versions = {dep["name"]: dep["version"] for dep in chart["dependencies"]}
    artifacts = {**versions, **{name: versions[component] for name, component in CRDS.items()}}
    missing = [(name, version) for name, version in artifacts.items() if (name, version) not in archives]
    if missing:
        raise ValueError(f"missing local chart archives: {missing}")
    shutil.copytree(SOURCE, destination, ignore=shutil.ignore_patterns("charts", "crds", "__pycache__"))
    shared = SOURCE.parents[1] / "tools/catalog/self_test.py"
    shutil.copyfile(shared, destination / "files/self_test.py")
    (destination / "charts").mkdir()
    (destination / "crds").mkdir()
    for name, version in artifacts.items():
        local = destination / "charts" / f"{name}-{version}.tgz"
        archive = archives[(name, version)]
        if name in {"substrate-atelet", "substrate"}:
            stage_dependency(name, archive, local)
        else:
            shutil.copyfile(archive, local)
        if name in CRDS:
            rendered = subprocess.check_output(["helm", "template", name, str(local)], text=True)
            documents = list(yaml.safe_load_all(rendered))
            if not documents or any(doc is None or doc["kind"] != "CustomResourceDefinition" for doc in documents):
                raise ValueError(f"{name} contains unexpected objects")
            (destination / "crds" / f"{name}.yaml").write_text(rendered)
            local.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    stage(args.archives, args.destination)
