"""Local test issuer for the kro lab (copied from scripts/replica/jwt.py of the cluster-replica work, commit c50c748):
a JWKS from an RSA key, and RS256 tokens.

Usage:
  python3 -I jwt.py jwks <PRIVATE_KEY_PEM>
  python3 -I jwt.py mint <PRIVATE_KEY_PEM> <ISSUER> <AUDIENCE> <SUBJECT> [<TTL_SECONDS>]

The key never leaves the caller's temporary file; openssl does the signing.
RS256 and the JWK RSA members follow RFC 7518 sections 3.3 and 6.3
(https://www.rfc-editor.org/rfc/rfc7518, checked 2026-11-27). Standard library only.
"""
import base64
import hashlib
import json
import subprocess
import sys
import time


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def modulus(key):
    out = subprocess.run(["openssl", "rsa", "-in", key, "-noout", "-modulus"],
                         check=True, capture_output=True, text=True).stdout.strip()
    return bytes.fromhex(out.split("=", 1)[1])


def jwk(key):
    n = modulus(key)
    return {"kty": "RSA", "use": "sig", "alg": "RS256",
            "kid": hashlib.sha256(n).hexdigest()[:16], "n": b64url(n), "e": "AQAB"}


# Sol 6 (scan-fixes 2026-11-28): caller tokens default to five minutes (was 600 s).
DEFAULT_TTL = 300


def mint(key, issuer, audience, subject, ttl=DEFAULT_TTL):
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT", "kid": jwk(key)["kid"]}
    claims = {"iss": issuer, "aud": audience, "sub": subject, "iat": now, "nbf": now, "exp": now + int(ttl)}
    signing_input = ".".join(b64url(json.dumps(part, separators=(",", ":")).encode()) for part in (header, claims))
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key], input=signing_input.encode(),
                               check=True, capture_output=True).stdout
    return signing_input + "." + b64url(signature)


def main(argv):
    if len(argv) == 3 and argv[1] == "jwks":
        print(json.dumps({"keys": [jwk(argv[2])]}, separators=(",", ":")))
    elif len(argv) in (6, 7) and argv[1] == "mint":
        print(mint(*argv[2:]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
