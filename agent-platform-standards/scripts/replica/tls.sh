#!/usr/bin/env bash
# The lab's gateway TLS: a local CA kept only as the in-cluster Secret uk8s-pki/uk8s-lab-ca, and serving
# certificates it signs for a gateway's placeholder hostnames. Keys are made in a private temporary directory
# (mode 700, removed on exit), go straight into Secrets and are never printed or written to the repository.
#
#   tls.sh serve <namespace> <secret> <dns-name> [<dns-name> ...]   ensure a kubernetes.io/tls Secret for those names
#   tls.sh ca-cert <file>                                             write the CA's public certificate (for --cacert)
#
# The context is REPLICA_CONTEXT (a kind-* context), as for up.sh. Idempotent: an existing serving Secret is kept
# when it verifies against the current CA and covers every name; otherwise it is reissued.
# Lab-proven 2026-11-27: evidence/mesh-tls.md.
set -euo pipefail
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

PKI_NAMESPACE=uk8s-pki
CA_SECRET_NAME=uk8s-lab-ca

preflight
work=$(mktemp -d)
chmod 700 "$work"
trap 'rm -rf "$work"' EXIT
umask 077

ensure_ca() {
  "${K[@]}" create namespace "$PKI_NAMESPACE" --dry-run=client -o yaml \
    | "${K[@]}" label --local -f - app.kubernetes.io/part-of=uk8s-pki app.kubernetes.io/name=uk8s-pki \
        uk8s.io/mesh=enabled pod-security.kubernetes.io/warn=restricted pod-security.kubernetes.io/audit=restricted -o yaml \
    | "${K[@]}" apply -f - >/dev/null
  if ! "${K[@]}" -n "$PKI_NAMESPACE" get secret "$CA_SECRET_NAME" >/dev/null 2>&1; then
    openssl req -x509 -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 \
      -subj "/O=uk8s lab/CN=uk8s lab gateway CA" \
      -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
      -keyout "$work/ca.key" -out "$work/ca.crt" 2>/dev/null
    "${K[@]}" -n "$PKI_NAMESPACE" create secret generic "$CA_SECRET_NAME" \
      --from-file=ca.crt="$work/ca.crt" --from-file=ca.key="$work/ca.key" >/dev/null
    say "created the lab CA in Secret $PKI_NAMESPACE/$CA_SECRET_NAME"
  fi
  "${K[@]}" -n "$PKI_NAMESPACE" get secret "$CA_SECRET_NAME" -o jsonpath='{.data.ca\.crt}' | base64 -d > "$work/ca.crt"
}

ca_key() {
  "${K[@]}" -n "$PKI_NAMESPACE" get secret "$CA_SECRET_NAME" -o jsonpath='{.data.ca\.key}' | base64 -d > "$work/ca.key"
}

serve() {
  local ns=$1 secret=$2 name san="" current_ok=yes
  shift 2
  [[ $# -ge 1 ]] || die "usage: tls.sh serve <namespace> <secret> <dns-name> [<dns-name> ...]"
  ensure_ca
  if "${K[@]}" -n "$ns" get secret "$secret" -o jsonpath='{.data.tls\.crt}' 2>/dev/null | base64 -d > "$work/current.crt" \
      && [[ -s "$work/current.crt" ]] && openssl verify -CAfile "$work/ca.crt" "$work/current.crt" >/dev/null 2>&1 \
      && openssl x509 -in "$work/current.crt" -noout -checkend 604800 >/dev/null; then
    for name in "$@"; do
      openssl x509 -in "$work/current.crt" -noout -checkhost "$name" | grep -q 'does match' || current_ok=no
    done
  else
    current_ok=no
  fi
  if [[ $current_ok == yes ]]; then
    say "serving certificate $ns/$secret is current"
    return 0
  fi
  for name in "$@"; do san="${san:+$san,}DNS:$name"; done
  ca_key
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/O=uk8s lab/CN=$1" \
    -keyout "$work/tls.key" -out "$work/tls.csr" 2>/dev/null
  printf 'subjectAltName=%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n' \
    "$san" > "$work/ext.cnf"
  openssl x509 -req -in "$work/tls.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" -CAcreateserial -days 90 -sha256 \
    -extfile "$work/ext.cnf" -out "$work/tls.crt" 2>/dev/null
  "${K[@]}" -n "$ns" create secret tls "$secret" --cert="$work/tls.crt" --key="$work/tls.key" --dry-run=client -o yaml \
    | "${K[@]}" label --local -f - app.kubernetes.io/name="$secret" app.kubernetes.io/part-of=uk8s-pki -o yaml \
    | "${K[@]}" apply -f - >/dev/null
  say "issued serving certificate $ns/$secret for $*"
}

case "${1:-}" in
  serve) shift; serve "$@" ;;
  ca-cert)
    [[ -n "${2:-}" ]] || die "usage: tls.sh ca-cert <file>"
    "${K[@]}" -n "$PKI_NAMESPACE" get secret "$CA_SECRET_NAME" -o jsonpath='{.data.ca\.crt}' | base64 -d > "$2"
    openssl x509 -in "$2" -noout >/dev/null || die "no lab CA certificate in $PKI_NAMESPACE/$CA_SECRET_NAME (run tls.sh serve)"
    ;;
  *) die "usage: tls.sh serve <namespace> <secret> <dns-name>... | tls.sh ca-cert <file>" ;;
esac
