#!/usr/bin/env bash
set -euo pipefail

MODE="--staged"
STRICT_FLAG=""

for arg in "$@"; do
  case "$arg" in
    --all) MODE="--all" ;;
    --staged) MODE="--staged" ;;
    --strict) STRICT_FLAG="--strict" ;;
    *)
      echo "Usage: $0 [--staged|--all] [--strict]" >&2
      exit 2
      ;;
  esac
done

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

echo "=== LabBoard Codebase Hygiene ($MODE${STRICT_FLAG:+ $STRICT_FLAG}) ==="

if [[ -n "$STRICT_FLAG" ]]; then
  bash scripts/hygiene/check-secrets.sh "$MODE" "$STRICT_FLAG"
else
  bash scripts/hygiene/check-secrets.sh "$MODE"
fi
python3 scripts/hygiene/check-files.py "$MODE"
bash scripts/hygiene/check-lint.sh "$MODE"
bash scripts/hygiene/check-tests.sh
if [[ -n "$STRICT_FLAG" ]]; then
  bash scripts/hygiene/check-vulns.sh "$MODE" "$STRICT_FLAG"
else
  bash scripts/hygiene/check-vulns.sh "$MODE"
fi

echo "=== All hygiene checks passed ==="
