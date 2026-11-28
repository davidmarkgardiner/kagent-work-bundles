# TLS checks of a gateway's HTTPS listener, sourced by scripts/replica/smoke.sh and scripts/kro/prove.sh after they
# define check() (name, expected, actual) and $work, and port-forward the HTTPS port and the plain HTTP port.
# Every call verifies the server certificate (curl --cacert, never -k). Lab-proven 2026-11-27: evidence/mesh-tls.md.
# shellcheck shell=bash

# curl_tls <host> <port> <cafile> <path> -> "<http code>" on success, "curl-<exit code>" when curl fails
curl_tls() {
  local code rc=0
  code=$(curl --noproxy '*' -s -o /dev/null -w '%{http_code}' --max-time 10 --cacert "$3" \
    --resolve "$1:$2:127.0.0.1" "https://$1:$2$4" 2>/dev/null) || rc=$?
  if (( rc )); then echo "curl-$rc"; else echo "$code"; fi
}

# plaintext_answer <port> <path> -> how the HTTPS listener answered a plaintext HTTP request (Sol A4):
#   tls-alert-<level>-<description>  the listener spoke TLS back (a TLS alert record): the listener refused plaintext
#   forward-failure                   nothing listening (curl 7): the port-forward or the gateway is down, not a refusal
#   timeout                           no answer in 10 s (curl 28), not a refusal
#   empty-reply | http-<status> | curl-<rc> | bytes-<hex>  anything else, reported as itself
plaintext_answer() {
  local rc=0 hex
  hex=$(curl --noproxy '*' --http0.9 -s --max-time 10 "http://127.0.0.1:$1$2" 2>/dev/null | head -c 7 | od -An -tx1 | tr -d ' \n') || true
  curl --noproxy '*' --http0.9 -s -o /dev/null --max-time 10 "http://127.0.0.1:$1$2" >/dev/null 2>&1 || rc=$?
  case "$rc:$hex" in
    7:*) echo forward-failure ;;
    28:*) echo timeout ;;
    *:150303*|*:150301*|*:150302*|*:150304*) echo "tls-alert-$((16#${hex:10:2}))-$((16#${hex:12:2}))" ;;
    52:*|0:) echo empty-reply ;;
    0:485454502f*) echo "http-answer" ;;
    *) if [ -n "$hex" ]; then echo "bytes-$hex"; else echo "curl-$rc"; fi ;;
  esac
}

# tls_checks <host> <https port> <http port> [path]
tls_checks() {
  local host=$1 port=$2 plain=$3 path=${4:-/} out rc
  # A CA nobody trusts: a fresh self-signed certificate (its key stays in the private $work and is removed with it).
  (umask 077 && openssl req -x509 -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 \
    -subj "/CN=uk8s untrusted test CA" -keyout "$work/wrong-ca.key" -out "$work/wrong-ca.crt" 2>/dev/null)
  check "TLS: caller to gateway, certificate verified for $host (no token: the gateway answers 401)" 401 \
    "$(curl_tls "$host" "$port" "$work/ca.crt" "$path")"
  out=$(openssl s_client -connect "127.0.0.1:$port" -servername "$host" -CAfile "$work/ca.crt" -verify_return_error \
    -brief </dev/null 2>&1 | grep -E '^(Protocol version|Verification):' | tr '\n' ' ' || true)
  check "TLS: negotiated protocol and chain verification" "Protocol version: TLSv1.3 Verification: OK" "${out% }"
  check "TLS: wrong CA rejected by the caller" curl-60 "$(curl_tls "$host" "$port" "$work/wrong-ca.crt" "$path")"
  check "TLS: name mismatch rejected by the caller" curl-60 "$(curl_tls uk8s-wrong-name.invalid "$port" "$work/ca.crt" "$path")"
  # The listener answers plaintext with a fatal TLS alert (level 2, decode_error 50: agentgateway v1.7.0, observed
  # 2026-11-28). Listener health is checked on both sides of the probe, so a dead forward is never read as a refusal.
  local healthy_before healthy_after answer
  healthy_before=$(curl_tls "$host" "$port" "$work/ca.crt" "$path")
  answer=$(plaintext_answer "$port" "$path")
  healthy_after=$(curl_tls "$host" "$port" "$work/ca.crt" "$path")
  check "TLS: plain HTTP to the HTTPS port refused by the TLS listener (fatal TLS alert; listener healthy before and after)" \
    "401 tls-alert-2-50 401" "$healthy_before $answer $healthy_after"
  out=$(curl --noproxy '*' -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 10 -H "Host: $host" \
    "http://127.0.0.1:$plain$path" 2>/dev/null || true)
  check "TLS: plain HTTP listener only redirects to HTTPS" "301 https://$host:8443$path" "$out"
}
