#!/usr/bin/env bash
# Install the repository hooks (once per clone): git config core.hooksPath .githooks
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
git config core.hooksPath .githooks && echo "hooks installed: pre-commit keeps docs and map in step; pre-push runs the agent review gate"
