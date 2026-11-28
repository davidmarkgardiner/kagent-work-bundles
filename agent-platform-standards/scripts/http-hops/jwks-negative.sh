#!/usr/bin/env bash
# Optional lab step http-hops: prove the agentgateway controller refuses a JWKS endpoint signed by a CA it was not told
# to trust (wrong-CA negative, evidence/http-hops.md). Applies jwks-negative.yaml with a throwaway CA's public
# certificate (its key stays in a private temporary directory), waits for the controller's fetch, checks its log, then
# removes the three objects by name. No traffic is affected: the policy's target route does not exist.
#   jwks-negative.sh <kind-context>      exit 0 refused as expected, 1 not refused or not observed
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
need_context "${1:-}"
need_memory
work=$(mktemp -d)
chmod 700 "$work"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=uk8s-http-hops-throwaway-ca \
  -keyout "$work/key.pem" -out "$work/ca.crt" 2>/dev/null
since=$(date -u +%FT%TZ)
python3 -I - "$HOPS/jwks-negative.yaml" "$work/ca.crt" <<'PY' | "${K[@]}" apply -f - >/dev/null
import sys
template, cert = open(sys.argv[1]).read(), open(sys.argv[2]).read().strip()
print(template.replace("<THROWAWAY_CA_CERT>", cert.replace("\n", "\n    ")))
PY
sleep 20
log=$("${K[@]}" logs -n agentgateway-system deploy/agentgateway --since-time="$since" | grep '"error fetching jwks"' || true)
"${K[@]}" -n "$GATEWAY_NS" delete agentgatewaypolicy uk8s-http-hops-negative --ignore-not-found >/dev/null
"${K[@]}" -n "$GATEWAY_NS" delete agentgatewaybackend uk8s-http-hops-neg-wrong-ca --ignore-not-found >/dev/null
"${K[@]}" -n "$GATEWAY_NS" delete configmap uk8s-http-hops-wrong-ca --ignore-not-found >/dev/null
if grep -q 'certificate signed by unknown authority' <<<"$log"; then
  say "PASS wrong-CA JWKS endpoint refused by the controller: x509: certificate signed by unknown authority"
  exit 0
fi
say "FAIL the controller did not refuse the wrong-CA JWKS endpoint in 20 s"
exit 1
