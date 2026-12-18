#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

chmod +x .githooks/pre-commit .githooks/pre-push scripts/setup-hooks.sh scripts/hygiene/*.sh scripts/hygiene/*.py
git config core.hooksPath .githooks

echo "Configured git hooks path: $(git config core.hooksPath)"
echo ""
echo "Toolchain check:"
for tool in git python3 ruff pytest node npm; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf "  [ok]      %s (%s)\n" "$tool" "$(command -v "$tool")"
  else
    printf "  [missing] %s\n" "$tool"
  fi
done
for tool in gitleaks uv pip-audit shellcheck; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf "  [ok]      %s (%s) [optional]\n" "$tool" "$(command -v "$tool")"
  else
    printf "  [info]    %s not installed [optional]\n" "$tool"
  fi
done
echo ""
echo "Done. Pre-commit and pre-push hooks are now active."
