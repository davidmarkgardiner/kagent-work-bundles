#!/usr/bin/env python3
"""Write the private stack values for scripts/stack/up.sh: values.py OUT key=value ... (no secrets: references only)."""
import json
import sys

ALLOWED = {"model.name", "model.upstreamHost", "model.upstreamPort", "model.upstreamPathPrefix", "model.gatewayHost",
           "istio.revision", "probe.issuer", "readiness.image", "actor.jwksPath", "actor.modelNamespaces"}
# Chart-path hardening switches (STACK-15, STACK-16): optional, on by default; "0" or "false" turns one off.
OPTIONAL = {"hardening.kagentFence": "1", "hardening.controllerMtls": "1"}


def switch(value, key):
    if value in ("1", "true"):
        return True
    if value in ("0", "false"):
        return False
    raise SystemExit(f"values.py: {key} must be 1, 0, true or false")


def controller_sidecar(revision):
    """The kagent controller's pod-template label and annotations for its Istio sidecar (STACK-16): the revision's
    injector selects this pod by label; only inbound 8083 is captured and nothing outbound (the controller's calls to
    PostgreSQL, Substrate and the API server are unchanged); the app waits for the proxy."""
    return {"podLabels": {"istio.io/rev": revision},
            "podAnnotations": {"traffic.sidecar.istio.io/includeInboundPorts": "8083",
                               "traffic.sidecar.istio.io/includeOutboundIPRanges": "",
                               "proxy.istio.io/config": '{"holdApplicationUntilProxyStarts": true}'}}


def build(given):
    given = {**OPTIONAL, **given}
    unknown = set(given) - ALLOWED - set(OPTIONAL)
    missing = ALLOWED - set(given)
    if unknown or missing:
        raise SystemExit(f"values.py: unknown {sorted(unknown)} missing {sorted(missing)}")
    if not given["readiness.image"].split("@sha256:")[-1].isalnum() or "@sha256:" not in given["readiness.image"]:
        raise SystemExit("values.py: readiness.image must be pinned by digest")
    fence = switch(given["hardening.kagentFence"], "hardening.kagentFence")
    mtls = switch(given["hardening.controllerMtls"], "hardening.controllerMtls")
    values = {
        "model": {"name": given["model.name"], "upstreamHost": given["model.upstreamHost"],
                  "upstreamPort": int(given["model.upstreamPort"]),
                  "upstreamPathPrefix": given["model.upstreamPathPrefix"], "gatewayHost": given["model.gatewayHost"],
                  "existingSecret": "uk8s-stack-model-key"},
        "gateway": {
            "existingTlsSecret": "uk8s-stack-gateway-tls",
            "istioCaAddress": f"https://istiod-{given['istio.revision']}.istio-system.svc:15012",
            "actorIssuer": "https://idp.ate-system.svc",
            "actorJwksBackend": {"host": "idp.ate-system.svc", "port": 443, "path": given["actor.jwksPath"],
                                 "caConfigMap": "uk8s-stack-servicedns-ca"},
            "readinessActorNamespace": "kagent",
            "modelActorNamespaces": [ns for ns in given["actor.modelNamespaces"].split(",") if ns],
            "probeIssuer": given["probe.issuer"],
            "probeJwksBackend": {"host": "kubernetes.default.svc.cluster.local", "port": 443,
                                 "path": "/openid/v1/jwks", "caConfigMap": "kube-root-ca.crt"},
            "probeSubject": "system:serviceaccount:kagent:uk8s-stack-readiness",
        },
        "readiness": {"image": given["readiness.image"], "existingCredentialsSecret": "uk8s-stack-readiness"},
        "substrate": {"atenetEgress": {"upstreamCaSecret": "uk8s-stack-egress-upstream-ca"}},
        "hardening": {"kagentFence": fence, "controllerMtls": mtls},
    }
    if mtls:
        values["kagent"] = {"controller": controller_sidecar(given["istio.revision"])}
    return values


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    given = dict(item.split("=", 1) for item in argv[1:])
    with open(argv[0], "w", encoding="utf-8") as out:
        json.dump(build(given), out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))