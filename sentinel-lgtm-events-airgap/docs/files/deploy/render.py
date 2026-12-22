#!/usr/bin/env python3
"""Render selected, sanitized workplace templates without cluster access."""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKEN = re.compile(r"\{\{([A-Z_]+)\}\}")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
FQDN = rf"{LABEL}(?:\.{LABEL})+"
DIGEST = r"sha256:[0-9a-f]{64}"
NAMES = {"EVENT_NAMESPACE", "GATEWAY_CLASS", "CONTROLLER_NAMESPACE", "CONTROLLER_SERVICE", "FIXTURE_NAMESPACE",
         "FIXTURE_WORKLOAD", "ISTIO_NAMESPACE"}


def validate(key, value):
    if key == "CONTROLLER_PORT":
        if type(value) is not int or not 1 <= value <= 65535:
            raise ValueError("CONTROLLER_PORT must be an integer between 1 and 65535")
        return
    if not isinstance(value, str) or not value or "{{" in value or "}}" in value:
        raise ValueError(f"Set {key} in the private values file")
    patterns = {
        "AGENT_PATH": rf"/agents/{LABEL}/{LABEL}",
        "EVENT_HOST": FQDN,
        "REGISTRY": rf"{FQDN}(?::[0-9]{{1,5}})?",
        "GATEWAY_DIGEST": DIGEST,
        "EVENT_IMAGE": rf"{FQDN}(?::[0-9]{{1,5}})?/[a-z0-9._/-]+@{DIGEST}",
        "FIXTURE_IMAGE": rf"{FQDN}(?::[0-9]{{1,5}})?/[a-z0-9._/-]+@{DIGEST}",
        "ISTIO_GATEWAY": rf"{LABEL}/{LABEL}",
        "GATEWAY_REPOSITORY": r"[a-z0-9]+(?:[._/-][a-z0-9]+)*",
        "GATEWAY_TAG": r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}",
        "PROMETHEUS_UID": r"[A-Za-z0-9_-]{1,40}",
        "GRAFANA_ALERTNAME": r"[A-Za-z_][A-Za-z0-9_]{0,100}",
    }
    pattern = LABEL if key in NAMES else patterns.get(key)
    if pattern and not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid value for {key}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("values", type=Path)
    parser.add_argument("output", type=Path, help="A new private output directory")
    parser.add_argument("--istio", action="store_true")
    parser.add_argument("--publisher", action="store_true")
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--controller-network-policy", action="store_true")
    args = parser.parse_args()
    values = json.loads(args.values.read_text())
    validate("EVENT_NAMESPACE", values.get("EVENT_NAMESPACE"))
    values["GATEWAY_FQDN"] = f"sentinel-events.{values['EVENT_NAMESPACE']}.svc.cluster.local"
    values["EVENT_SENDER_URL"] = None
    if args.publisher:
        validate("EVENT_HOST", values.get("EVENT_HOST"))
        values["EVENT_SENDER_URL"] = f"https://{values['EVENT_HOST']}/sentinel"

    files = ["gateway.yaml"]
    files += ["istio.yaml"] if args.istio else []
    files += ["publisher-job.yaml"] if args.publisher else []
    files += ["fixture.yaml"] if args.fixture else []
    files += ["controller-access.yaml"] if args.controller_network_policy else []

    def replace(match):
        key = match.group(1)
        value = values.get(key)
        validate(key, value)
        return json.dumps(value)

    rendered = {name: TOKEN.sub(replace, (HERE / name).read_text()) for name in files}
    rule = json.loads((HERE.parent / "lab" / "grafana-rule.json").read_text())
    for key in ("PROMETHEUS_UID", "FIXTURE_NAMESPACE", "FIXTURE_WORKLOAD", "GRAFANA_ALERTNAME"):
        validate(key, values.get(key))
    query = 'kube_deployment_status_replicas_available{namespace="%s",deployment="%s"}' % (
        values["FIXTURE_NAMESPACE"], values["FIXTURE_WORKLOAD"]
    )
    first = rule["data"][0]
    first["datasourceUid"] = first["model"]["datasource"]["uid"] = values["PROMETHEUS_UID"]
    first["model"]["expr"] = query
    rule.update(uid="sentinel-event-pilot-whisky", folderUID="sentinel-event-pilot",
                ruleGroup="sentinel-event-pilot", title=values["GRAFANA_ALERTNAME"])
    rule["notification_settings"]["receiver"] = "sentinel-event-pilot"
    rule["labels"]["lab"] = "sentinel-event-pilot"
    rule["annotations"]["summary"] = "The configured pilot deployment has no available replicas"
    rendered["grafana-rule.json"] = json.dumps(rule, indent=2) + "\n"

    args.output.mkdir(mode=0o700, parents=False, exist_ok=False)
    for name, content in rendered.items():
        (args.output / name).write_text(content)
    print(f"Rendered {len(rendered)} files in {args.output}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as error:
        raise SystemExit(str(error)) from error
