#!/usr/bin/env bash
# Removes only what scripts/admission/up.sh added: the ValidatingAdmissionPolicies and bindings labelled
# app.kubernetes.io/part-of=uk8s-admission. Touches nothing else.
# Usage: ADMISSION_CONTEXT=<KIND_CONTEXT> bash scripts/admission/down.sh
set -euo pipefail
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
source "$here/lib.sh"

preflight
say "removing the uk8s admission policies from $ADMISSION_CONTEXT"
"${K[@]}" delete validatingadmissionpolicybindings.admissionregistration.k8s.io -l "$OWNER_LABEL" --ignore-not-found
"${K[@]}" delete validatingadmissionpolicies.admissionregistration.k8s.io -l "$OWNER_LABEL" --ignore-not-found
say "removed"
