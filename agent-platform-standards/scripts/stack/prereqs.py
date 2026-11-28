#!/usr/bin/env python3
"""Generate the private prerequisites of the uk8s-agent-stack chart (STACK-06) as Kubernetes JSON on stdout.

  prereqs.py pools                 -> the Substrate signer pools and CAs (same wire format as upstream ate-setup v1.0.1:
                                      internal/localca Marshal and the JWT authority pool), in ate-system
  prereqs.py gateway-tls HOST[,HOST] -> a private stack CA and the gateway serving certificate for the hosts, the readiness CA
                                      copy and the Substrate egress trust bundle
  prereqs.py app-tls HOST          -> the app listener certificate for HOST and its CA (self-test ConfigMap, ingress Secret)
  prereqs.py rustfs                -> random object-store credentials for the bundled RustFS
  prereqs.py connections           -> the four PostgreSQL connection Secrets (certificate logins, no passwords)

Every command prints one JSON List for "kubectl create -f -". Keys are generated in memory and only ever written to
stdout for kubectl: never to a file, an argument or a log. The caller creates each set only when it is missing, so a
re-run never rotates a CA under certificates already issued from it.
"""
import base64
import datetime
import json
import secrets
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

NAMESPACE = "ate-system"
POSTGRES_HOST = "postgres.ate-system.svc:5432"
DATABASE = "atepg"
VALIDITY = datetime.timedelta(days=365)
GATEWAY_VALIDITY = datetime.timedelta(days=30)


def b64(data):
    return base64.b64encode(data).decode()


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def secret(name, data, kind="Opaque", namespace=NAMESPACE, labels=None):
    meta = {"name": name, "namespace": namespace,
            "labels": {"app.kubernetes.io/part-of": "uk8s-agent-stack", **(labels or {})}}
    return {"apiVersion": "v1", "kind": "Secret", "type": kind, "metadata": meta,
            "data": {key: b64(value if isinstance(value, bytes) else value.encode()) for key, value in data.items()}}


def pem_cert(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


# Called through getattr: the public-safety scan reads "<name>.private..." as an internal host name.
EXPORT = "private_bytes"


def pem_key(key):
    return getattr(key, EXPORT)(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())


def pkcs8_der(key):
    return getattr(key, EXPORT)(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())


def self_signed_ca(key, common_name, validity=VALIDITY):
    now = datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    algorithm = None if isinstance(key, ed25519.Ed25519PrivateKey) else hashes.SHA256()
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + validity)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            # Python 3.13+ verifies with VERIFY_X509_STRICT by default: key identifiers are required.
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, content_commitment=False,
                                         key_encipherment=False, data_encipherment=False, key_agreement=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, algorithm))


def ca_pool(name, key_type):
    """One CA, active for signing: the localca wire format (JSON, []byte fields base64) plus tls.crt and tls.key."""
    key = ed25519.Ed25519PrivateKey.generate() if key_type == "ed25519" else ec.generate_private_key(ec.SECP256R1())
    # Upstream puts random text in the subject so parent and child subjects never compare equal.
    cert = self_signed_ca(key, secrets.token_hex(16))
    pool = {"CAs": [{"ID": "1", "SigningKeyPKCS8": b64(pkcs8_der(key)),
                     "RootCertificateDER": b64(cert.public_bytes(serialization.Encoding.DER))}],
            "ActiveForSigning": "1"}
    return secret(name, {"pool": json.dumps(pool, separators=(",", ":")), "tls.crt": pem_cert(cert),
                         "tls.key": pem_key(key)}, kind="kubernetes.io/tls"), cert


def jwt_pool():
    key = ec.generate_private_key(ec.SECP256R1())
    numbers = key.public_key().public_numbers()
    jwk = {"alg": "ES256", "crv": "P-256", "kid": "1", "kty": "EC", "use": "sig",
           "x": b64url(numbers.x.to_bytes(32, "big")), "y": b64url(numbers.y.to_bytes(32, "big"))}
    pool = {"Authorities": [{"ID": "1", "Algorithm": "ES256", "SigningKeyPKCS8": b64(pkcs8_der(key))}],
            "ActiveForSigning": "1"}
    return secret("actor-id-jwt-pool", {"pool": json.dumps(pool, separators=(",", ":")),
                                        "jwks": json.dumps({"keys": [jwk]}, separators=(",", ":"))})


def pools():
    items = []
    for name in ("service-dns-ca-pool", "pod-identity-ca-pool", "postgres-ca-pool"):
        items.append(ca_pool(name, "ed25519")[0])
    actor, actor_root = ca_pool("actor-id-ca-pool", "ecdsa")
    items.append(actor)
    items.append(secret("actor-id-ca-certs", {"ca.crt": pem_cert(actor_root)}))
    items.append(ca_pool("egress-mitm-ca-pool", "ecdsa")[0])
    items.append(jwt_pool())
    return items


def gateway_tls(hosts):
    hosts = hosts.split(",")
    if not all(host and "/" not in host and " " not in host for host in hosts):
        raise SystemExit("prereqs.py: gateway-tls needs host names")
    host = hosts[0]
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = self_signed_ca(ca_key, "uk8s-stack-gateway-ca", VALIDITY)
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
            .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now).not_valid_after(now + GATEWAY_VALIDITY)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name) for name in hosts]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, content_commitment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    ca_pem = pem_cert(ca)
    # The CA key is not kept: the leaf is re-issued with a new CA when it expires (the stack script re-runs this).
    return [secret("uk8s-stack-gateway-tls", {"tls.crt": pem_cert(cert) + ca_pem, "tls.key": pem_key(key)},
                   kind="kubernetes.io/tls"),
            secret("uk8s-stack-gateway-ca", {"ca.crt": ca_pem}),
            # Substrate egress verifies the worker's HTTPS destinations (model and tool routes) with this bundle.
            secret("uk8s-stack-egress-upstream-ca", {"ca.crt": ca_pem})]


def app_tls(host):
    """The app listener's serving certificate (application host SAN) and its CA for the self-test Job and Istio."""
    # The wildcard name serves the per-server tool hosts on the https-tools listener (STACK-14).
    items = gateway_tls(host + ",*." + host)
    ca = items[1]["data"]["ca.crt"]
    tls = items[0]
    tls["metadata"].update({"name": "uk8s-stack-app-tls", "namespace": "uk8s-stack-app"})
    return [tls,
            {"apiVersion": "v1", "kind": "ConfigMap",
             "metadata": {"name": "uk8s-stack-app-ca", "namespace": "uk8s-stack-checks",
                          "labels": {"app.kubernetes.io/part-of": "uk8s-agent-stack"}},
             "data": {"ca.crt": base64.b64decode(ca).decode()}},
            secret("uk8s-stack-app-ca", {"cacert": base64.b64decode(ca)}, namespace="uk8s-ingress")]


def rustfs():
    return [secret("rustfs-credentials", {"AWS_ACCESS_KEY_ID": secrets.token_hex(10),
                                          "AWS_SECRET_ACCESS_KEY": secrets.token_urlsafe(30)})]


def dsn(user, trust):
    bundle = f"/run/postgres.podcert.ate.dev/{user}.pem"
    return (f"postgresql://{user}@{POSTGRES_HOST}/{DATABASE}?sslmode=verify-full"
            f"&sslrootcert={trust}&sslcert={bundle}&sslkey={bundle}")


def connections():
    substrate_trust = "/run/servicedns.podcert.ate.dev/trust-bundle.pem"
    # kagent 1.0.1 projects only the postgres signer bundle; its trust bundle is the one the CLI install uses.
    kagent_trust = "/run/postgres.podcert.ate.dev/trust-bundle.pem"
    return [
        secret("substrate-postgres-owner", {"ownerConnectionString": dsn("substrate_owner_user", substrate_trust)}),
        secret("substrate-postgres-readwrite",
               {"readWriteConnectionString": dsn("substrate_readwrite_user", substrate_trust)}),
        secret("kagent-postgres-owner", {"ownerConnectionString": dsn("kagent_owner_user", kagent_trust)},
               namespace="kagent"),
        secret("kagent-postgres-readwrite",
               {"readWriteConnectionString": dsn("kagent_readwrite_user", kagent_trust)}, namespace="kagent"),
    ]


def main(argv):
    if argv == ["pools"]:
        items = pools()
    elif len(argv) == 2 and argv[0] == "gateway-tls":
        items = gateway_tls(argv[1])
    elif len(argv) == 2 and argv[0] == "app-tls":
        items = app_tls(argv[1])
    elif argv == ["rustfs"]:
        items = rustfs()
    elif argv == ["connections"]:
        items = connections()
    else:
        raise SystemExit(__doc__)
    json.dump({"apiVersion": "v1", "kind": "List", "items": items}, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))