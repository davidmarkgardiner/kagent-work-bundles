# scripts/stack/guard.sh: sourced by scripts/stack/frontdoor-probe.sh and scripts/catalog/migrate.sh.
#
# kind_target NAME CONTEXT: succeed only when CONTEXT reaches a disposable kind cluster NAME on this machine:
#   - CONTEXT is kind-NAME, NAME is not the shared workbench (kagent-lab) and CONTEXT is not listed in the required,
#     readable private protected-contexts file (create it with one context per line or leave it empty;
#     KIND_TARGET_PROTECTED overrides the default path);
#   - "kind get clusters" lists NAME and its control-plane container carries kind's cluster label for NAME;
#   - the kubeconfig entry has the same API server and CA as "kind get kubeconfig --name NAME";
#   - that API server is loopback (published from the control-plane container's 6443) or the container's own address;
#   - that CA is the control-plane node's own /etc/kubernetes/pki/ca.crt;
#   - every node the API server lists is a node of NAME;
#   - a read using --context CONTEXT finds uk8s-stack-system/uk8s-stack-owner with
#     data.createdBy equal to scripts/stack/up.sh.
# A work or other non-kind context fails at least one of these. Prints the reason on stderr.
#
# untrusted_ca_refused URL RESOLVE CAFILE: succeed only when curl without the private CA fails with exit 60
#   (certificate verification) while the listener answers HTTP with the private CA before and after. A refused
#   connection (7), a timeout (28) or a dead listener never passes. Prints one line.

kind_target() {
  local name=$1 ctx=$2 q actual expected server ca host port node label ips published nodes n protected contexts
  local refuse="kind-target: refusing $ctx:"
  [[ "$name" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ ]] || { echo "$refuse bad kind cluster name" >&2; return 1; }
  [[ "$ctx" == "kind-$name" ]] || { echo "$refuse not the context kind-$name" >&2; return 1; }
  [[ "$name" != kagent-lab ]] || { echo "$refuse the shared workbench is never a target" >&2; return 1; }
  protected=${KIND_TARGET_PROTECTED:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/protected-contexts.txt}
  if [[ ! -f "$protected" || ! -r "$protected" ]] ||
     ! contexts=$(sed 's/#.*//; s/[[:space:]]//g' "$protected" 2>/dev/null); then
    echo "$refuse cannot read protected-contexts file $protected. Create it with one protected context per line (empty if none), or set KIND_TARGET_PROTECTED to a readable file." >&2
    return 1
  fi
  if [[ $'\n'$contexts$'\n' == *$'\n'"$ctx"$'\n'* ]]; then
    echo "$refuse listed as protected" >&2; return 1
  fi
  kind get clusters 2>/dev/null | grep -qxF -- "$name" || { echo "$refuse no local kind cluster $name" >&2; return 1; }
  node="$name-control-plane"
  label=$(docker inspect -f '{{index .Config.Labels "io.x-k8s.kind.cluster"}}' "$node" 2>/dev/null) || label=''
  [[ "$label" == "$name" ]] || { echo "$refuse $node is not a container of kind cluster $name" >&2; return 1; }
  q='jsonpath={.clusters[0].cluster.server}{" "}{.clusters[0].cluster.certificate-authority-data}'
  actual=$(kubectl config view --raw --context "$ctx" --minify -o "$q" 2>/dev/null) || actual=''
  expected=$(kind get kubeconfig --name "$name" 2>/dev/null \
    | kubectl config view --raw --kubeconfig /dev/stdin --context "$ctx" --minify -o "$q" 2>/dev/null) || expected=''
  [[ -n "$expected" && "$actual" == "$expected" ]] || { echo "$refuse API server or CA differs from kind's own kubeconfig" >&2; return 1; }
  server=${actual%% *} ca=${actual#* }
  [[ "$server" =~ ^https://(\[[0-9a-fA-F:]+\]|[^/:]+):([0-9]+)/?$ ]] || { echo "$refuse unreadable API server URL" >&2; return 1; }
  host=${BASH_REMATCH[1]} port=${BASH_REMATCH[2]}
  case $host in
    127.0.0.1|localhost|'[::1]')
      published=$(docker port "$node" 6443/tcp 2>/dev/null) || published=''
      grep -qE ":$port\$" <<<"$published" || { echo "$refuse loopback port $port is not published by $node" >&2; return 1; } ;;
    *)
      ips=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$node" 2>/dev/null) || ips=''
      [[ " $ips " == *" $host "* ]] || { echo "$refuse API server $host is neither loopback nor $node" >&2; return 1; } ;;
  esac
  [[ -n "$ca" && "$(base64 -d <<<"$ca" 2>/dev/null)" == "$(docker exec "$node" cat /etc/kubernetes/pki/ca.crt 2>/dev/null)" ]] \
    || { echo "$refuse CA is not the kind node's own cluster CA" >&2; return 1; }
  nodes=$(kubectl --context "$ctx" get nodes -o jsonpath='{.items[*].metadata.name}' 2>/dev/null) || nodes=''
  [[ -n "$nodes" ]] || { echo "$refuse no nodes listed" >&2; return 1; }
  for n in $nodes; do
    [[ "$n" == "$name"-* ]] || { echo "$refuse node $n is not part of kind cluster $name" >&2; return 1; }
  done
  if ! (
    set -o pipefail
    kubectl --context "$ctx" -n uk8s-stack-system get configmap uk8s-stack-owner \
      -o jsonpath='{.data.createdBy}' 2>/dev/null | cmp -s - <(printf '%s' scripts/stack/up.sh)
  ); then
    echo "$refuse expected uk8s-stack-system/uk8s-stack-owner with data.createdBy=scripts/stack/up.sh" >&2
    return 1
  fi
}

_listener_answers() { # URL RESOLVE CAFILE
  local code
  code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 --cacert "$3" --resolve "$2" "$1" 2>/dev/null) || true
  [[ "$code" =~ ^[1-5][0-9][0-9]$ ]]
}

untrusted_ca_refused() { # URL RESOLVE CAFILE
  local rc=0
  _listener_answers "$@" || { echo "listener did not answer with the private CA before the check (control)"; return 1; }
  env -u CURL_CA_BUNDLE -u SSL_CERT_FILE -u SSL_CERT_DIR curl -sS -o /dev/null --max-time 10 --resolve "$2" "$1" 2>/dev/null || rc=$?
  _listener_answers "$@" || { echo "listener did not answer with the private CA after the check (control); curl exit $rc"; return 1; }
  [[ "$rc" == 60 ]] || { echo "curl exit $rc without the private CA, want 60 (certificate verification failure)"; return 1; }
  echo "curl exit 60 without the private CA; the listener answered with it before and after"
}
