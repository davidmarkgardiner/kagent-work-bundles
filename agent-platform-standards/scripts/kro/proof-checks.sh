# Check helpers sourced by scripts/kro/prove.sh (and tests/test_proof_checks.py). Sol A4: a refusal counts only when
# the matched positive control succeeded first and the refusal carries the specific expected decision text; any other
# failure (a timeout, a broken forward, an unrelated API error) is a FAIL, never a PASS.
# shellcheck shell=bash
failures=${failures:-0}
control_ok=${control_ok:-no}
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; failures=$((failures + 1)); }
check() { if [ "$2" = "$3" ]; then pass "$1: $3"; else fail "$1: expected $2, got $3"; fi; }

# positive_control <what> <command...>: the same request shape, valid, must be accepted before refusals count.
positive_control() {
  local what=$1 out rc=0; shift
  out=$("$@" 2>&1) || rc=$?
  if (( rc == 0 )); then control_ok=yes; pass "control accepted: $what"
  else control_ok=no; fail "control not accepted: $what ($(tr '\n' ' ' <<<"$out" | cut -c1-200))"; fi
}

# refuse <what> <expected text> <command...>: PASS only when the control passed, the command failed, and its output
# contains the expected field-specific text (fixed string).
refuse() {
  local what=$1 want=$2 out rc=0; shift 2
  if [ "$control_ok" != yes ]; then fail "refusal not attributable, the positive control failed: $what"; return; fi
  out=$("$@" 2>&1) || rc=$?
  if (( rc == 0 )); then fail "not refused: $what"
  elif grep -qF -- "$want" <<<"$out"; then pass "refused: $what ($want)"
  else fail "refused for another reason: $what (expected '$want', got: $(tr '\n' ' ' <<<"$out" | cut -c1-200))"; fi
}

# refuse_any <what> <n> <expected 1> ... <expected n> <command...>: for a request that several admission policies each
# refuse correctly (the API server reports whichever ValidatingAdmissionPolicy it evaluates first, and that order is
# not stable). Each expected text must start with the policy's own name ("<policy>: ..."); PASS only when the control
# passed, the command failed, and the output carries one expected text AND the API server's attribution of the denial
# to that same policy ("ValidatingAdmissionPolicy '<policy>'"). Anything else, including a third policy, is a FAIL.
refuse_any() {
  local what=$1 n=$2 out rc=0 want policy i; shift 2
  local -a wants=("${@:1:n}"); shift "$n"
  for want in "${wants[@]}"; do
    [[ "$want" =~ ^(uk8s-[a-z0-9-]+):\  ]] || { fail "refuse_any: expected text does not name its policy: $want"; return; }
  done
  if [ "$control_ok" != yes ]; then fail "refusal not attributable, the positive control failed: $what"; return; fi
  out=$("$@" 2>&1) || rc=$?
  if (( rc == 0 )); then fail "not refused: $what"; return; fi
  for (( i = 0; i < n; i++ )); do
    want=${wants[i]}; policy=${want%%:*}
    if grep -qF -- "$want" <<<"$out" && grep -qF -- "ValidatingAdmissionPolicy '$policy'" <<<"$out"; then
      pass "refused: $what ($want)"; return
    fi
  done
  fail "refused for another reason: $what (expected one of: ${wants[*]}; got: $(tr '\n' ' ' <<<"$out" | cut -c1-200))"
}

# refused_after <what> <control result> <expected control> <expected refusal> <actual refusal>: a refusal probe counts
# only when its matched control (same route, same session shape) returned the expected success.
refused_after() {
  if [ "$2" != "$3" ]; then fail "$1: not attributable, the control returned $2 (expected $3)"; return; fi
  check "$1" "$4" "$5"
}
