"""Which stack a live suite runs against (STACK-12): the workbench lab or a cluster built by the chart path.

  lab    kind-kagent-lab, built by the legacy steps: caller and agent tokens are minted from the lab issuer key, the
         front door is the platform gateway (HTTPS 8443 with the lab CA, HTTP 8080 redirect), the tool server is
         uk8s-kubernetes-readonly-mcp in uk8s-platform-tools, JWKS from the lab issuer pod (over TLS on 8443, proven
         from the AgentgatewayPolicy references and the controller's fetch log), the replica uk8s-hello.
  chart  a cluster built by scripts/stack/up.sh and catalog-up.sh: the application issuer is the API server, so caller
         tokens come from the TokenRequest API for the caller's own service account (no private key anywhere); the
         front door is the HTTPS app listener uk8s-stack-app (port 8443, CA in ConfigMap uk8s-stack-checks/
         uk8s-stack-app-ca, no plain listener); the catalog tool server is uk8s-k8s-reader-mcp in uk8s-tools-k8s; agent
         (actor) tokens come only from Substrate's IdP inside a sandbox, so a suite cannot mint them and reports the
         cells that need one as SKIPPED.

The profile is chosen from the settings file (catalog-up.sh writes GATEWAY_NAME=uk8s-stack-app) or forced with
SUITE_PROFILE=lab|chart. Used by tests/attack/execute.py and tests/connectivity/lab.py.
"""

import base64
import json
import os
import re

LAB = {
    "name": "lab", "issuer_key": True, "actor_tokens": True,
    "https_port": 8443, "http_port": 8080, "ca": "lab-tls-script",
    "k8s_server": "uk8s-kubernetes-readonly-mcp", "tool_agent": "uk8s-assay-evaluator",
    "jwks_service": "uk8s-platform-jwks", "jwks_plaintext": False,  # JWKS over TLS on 8443 (http-hops)
    "replica": ("uk8s-agents", "uk8s-hello"), "model_endpoint": "ai-gateway",
}
CHART = {
    "name": "chart", "issuer_key": False, "actor_tokens": False,
    "https_port": 8443, "http_port": None, "ca": ("uk8s-stack-checks", "uk8s-stack-app-ca", "ca.crt"),
    "k8s_server": "uk8s-k8s-reader-mcp", "tool_agent": "uk8s-overseer-health",
    "jwks_service": None, "jwks_plaintext": False,
    "replica": None, "model_endpoint": "uk8s-stack-gateway",
}
PROFILES = {"lab": LAB, "chart": CHART}
CHART_GATEWAY = "uk8s-stack-app"
NO_ACTOR_TOKEN = ("needs an agent (actor) token: on the chart path only Substrate's IdP signs them, for a sandbox, and "
                  "no suite holds a signing key; the agents' own tool calls are proven by the function proof instead")
SUBJECT = re.compile(r"system:serviceaccount:(uk8s-[a-z0-9-]+):([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)")


def select(settings, override=None):
    """The profile for these settings: SUITE_PROFILE wins, else chart when the settings name the chart app listener."""
    name = override if override is not None else os.environ.get("SUITE_PROFILE", "")
    if name:
        if name not in PROFILES:
            raise ValueError("SUITE_PROFILE must be lab or chart, not %r" % name)
        return PROFILES[name]
    return CHART if settings.get("GATEWAY_NAME") == CHART_GATEWAY else LAB


def subject_parts(subject):
    """(namespace, name) of a uk8s-* service account subject, or ValueError."""
    match = SUBJECT.fullmatch(subject or "")
    if not match:
        raise ValueError("not a uk8s-* service account subject: %r" % subject)
    return match.group(1), match.group(2)


def token_request_argv(subject, audience, minutes=10):
    """kubectl arguments (after --context) for a TokenRequest; the token is written to stdout, never to argv."""
    namespace, name = subject_parts(subject)
    if not audience or any(c.isspace() for c in audience):
        raise ValueError("bad audience")
    return ["create", "token", name, "-n", namespace, "--audience", audience, "--duration", "%dm" % max(10, minutes)]


def b64url_decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def claims_of(token):
    return json.loads(b64url_decode(token.split(".")[1]))


def header_of(token):
    return json.loads(b64url_decode(token.split(".")[0]))


def _der_len(n):
    if n < 0x80:
        return bytes([n])
    body = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(body)]) + body


def _der(tag, body):
    return bytes([tag]) + _der_len(len(body)) + body


def _der_int(value):
    body = value.to_bytes((value.bit_length() + 8) // 8, "big")  # a leading zero keeps it positive
    return _der(0x02, body)


def jwk_to_pem(jwk):
    """The PEM SubjectPublicKeyInfo of an RSA JWK (standard library only): what the HS256 confusion forgery keys with."""
    if jwk.get("kty") != "RSA":
        raise ValueError("only RSA keys")
    n = int.from_bytes(b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(b64url_decode(jwk["e"]), "big")
    rsa = _der(0x30, _der_int(n) + _der_int(e))
    algorithm = _der(0x30, _der(0x06, bytes.fromhex("2a864886f70d010101")) + b"\x05\x00")
    spki = _der(0x30, algorithm + _der(0x03, b"\x00" + rsa))
    text = base64.b64encode(spki).decode()
    return ("-----BEGIN PUBLIC KEY-----\n" + "\n".join(text[i:i + 64] for i in range(0, len(text), 64))
            + "\n-----END PUBLIC KEY-----\n").encode()
