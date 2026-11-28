# shellcheck shell=bash
# Source once, then call stop_port_forwards from the caller's EXIT trap.
forward_pids=()

stop_port_forward() {
  local pid=$1
  # Check the shell's job table before signalling, in case the child already exited.
  if [[ $'\n'$(jobs -pr)$'\n' == *$'\n'"$pid"$'\n'* ]]; then
    kill -- "$pid" 2>/dev/null || true
  fi
  wait "$pid" 2>/dev/null || true
}

stop_port_forwards() {
  local pid
  for pid in "${forward_pids[@]}"; do stop_port_forward "$pid"; done
}

# start_port_forward LOG LOCAL_VARIABLE REMOTE COMMAND [ARG...]
# COMMAND must be the external kubectl command, so $! is its PID.
# Ask kubectl to bind an OS-assigned port if the preferred port is occupied.
start_port_forward() {
  local log=$1 output_var=$2 remote=$3 preferred retry pid remaining bound
  shift 3
  preferred=${!output_var}
  if [[ ! "$preferred" =~ ^[0-9]{1,5}$ ]] || (( 10#$preferred < 1 || 10#$preferred > 65535 )); then
    printf 'port-forward: %s must be a local port from 1 to 65535\n' "$output_var" >&2
    return 1
  fi
  preferred=$((10#$preferred))
  for retry in "$preferred" ''; do
    LC_ALL=C "$@" --address 127.0.0.1 "$retry:$remote" >"$log" 2>&1 &
    pid=$!
    forward_pids+=("$pid")
    for (( remaining=120; remaining>0; remaining-- )); do
      bound=$(sed -nE 's/^Forwarding from 127\.0\.0\.1:([0-9]+) -> [0-9]+$/\1/p' "$log")
      if [[ "$bound" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
        printf -v "$output_var" '%s' "$bound"
        return 0
      fi
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.25
    done
    stop_port_forward "$pid"
    unset 'forward_pids[-1]'
    if [[ -n "$retry" ]] && grep -Fqi 'address already in use' "$log"; then
      printf 'port-forward: local port %s is in use, trying an OS-assigned port\n' "$preferred" >&2
      if command -v ss >/dev/null; then
        ss -Hltnp "sport = :$preferred" >&2 || true
      fi
    else
      return 1
    fi
  done
  return 1
}
