# Shared by the ci/ scripts. Source it; don't run it.
REGISTRY="${REGISTRY:-localhost:8082}"            # Nexus Docker hosted repo
REPO="${REPO:-agent-manifests}"
CREDS="${NEXUS_CREDS:?set NEXUS_CREDS=user:password for Nexus}"
RAW="${REGISTRY_URL:-http://localhost:8081/repository/agent-registry}"
OCI="oci://$REGISTRY/$REPO"
KEYS="${COSIGN_KEY_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/.keys}"
EVAL_CTX="kind-${EVAL_CLUSTER:-flux-oci-eval}"
PREPROD="${PREPROD_CONTEXT:-kind-flux-oci-demo}"
PROD="${PROD_CONTEXT:-kind-flux-oci-prod}"
export COSIGN_PASSWORD="${COSIGN_PASSWORD:-}"
COSIGN_FLAGS=(--allow-http-registry --allow-insecure-registry)   # demo Nexus is plain HTTP

die() { echo "$*" >&2; exit 1; }

# Digest behind a tag. Prints it and returns 0; returns 3 if the tag doesn't
# exist; returns 1 on any other failure, so callers never mistake "Nexus is
# down" for "no such tag".
oci_digest() {
  local hdr code d
  hdr="$(mktemp)"
  code="$(curl -s --max-time 15 -o /dev/null -D "$hdr" -w '%{http_code}' -I -u "$CREDS" \
    -H 'Accept: application/vnd.oci.image.manifest.v1+json' "http://$REGISTRY/v2/$REPO/manifests/$1")" || code=000
  d="$(tr -d '\r' < "$hdr" | awk -F': ' 'tolower($1)=="docker-content-digest"{print $2}')"; rm -f "$hdr"
  [ "$code" = 404 ] && return 3
  [ "$code" = 200 ] && [[ "$d" =~ ^sha256:[0-9a-f]{64}$ ]] || return 1
  echo "$d"
}

# Move TAG to DIGEST, then read it back.
oci_tag() {
  flux tag artifact "$OCI@$2" --tag "$1" --creds="$CREDS" >/dev/null || return 1
  [ "$(oci_digest "$1")" = "$2" ]
}

# Registry entries (Nexus raw repo). reg_get returns 3 when the entry is missing.
reg_get() {
  local out code
  out="$(mktemp)"
  code="$(curl -s --max-time 15 -o "$out" -w '%{http_code}' -u "$CREDS" "$RAW/$1")" || code=000
  [ "$code" = 404 ] && { rm -f "$out"; return 3; }
  [ "$code" = 200 ] || { rm -f "$out"; return 1; }
  cat "$out"; rm -f "$out"
}
reg_put() { curl -sf --max-time 30 -u "$CREDS" --upload-file "$1" "$RAW/$2" >/dev/null; }

# One holder at a time (GitLab: resource_group does this). mkdir is atomic.
lock() {
  local dir="${TMPDIR:-/tmp}/flux-oci-demo-$1.lock" end=$((SECONDS + ${LOCK_WAIT:-900}))
  until mkdir "$dir" 2>/dev/null; do
    if [ -f "$dir/pid" ] && ! kill -0 "$(cat "$dir/pid")" 2>/dev/null; then rm -rf "$dir"; continue; fi
    (( SECONDS < end )) || die "BLOCKED: another $1 is still running"
    sleep 5
  done
  echo $$ > "$dir/pid"
  LOCKS+=("$dir")
}
release_locks() { local d; for d in "${LOCKS[@]:-}"; do [ -n "$d" ] && rm -rf "$d"; done; }
LOCKS=()

# Render an overlay with an environment's cluster-vars, as Flux would.
render() {   # render OVERLAY_DIR CLUSTER_VARS_FILE
  python3 - "$1" "$2" <<'PY'
import re, subprocess, sys
vals = dict(re.findall(r"^  ([A-Z_]+): (\S+)", open(sys.argv[2]).read(), re.M))
out = subprocess.run(["kubectl", "kustomize", sys.argv[1]], capture_output=True, text=True, check=True).stdout
missing = sorted(set(re.findall(r"\$\{([A-Z_]+)\}", out)) - set(vals))
if missing:
    sys.exit(f"cluster-vars has no value for {missing}")
print(re.sub(r"\$\{([A-Z_]+)\}", lambda m: vals[m.group(1)], out))
PY
}
