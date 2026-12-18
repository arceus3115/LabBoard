#!/usr/bin/env bash
set -euo pipefail

MODE="--staged"
STRICT=0

for arg in "$@"; do
  case "$arg" in
    --all) MODE="--all" ;;
    --staged) MODE="--staged" ;;
    --strict) STRICT=1 ;;
  esac
done

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

FAILED=0

# 1. Built-in zero-dependency secrets scanner (scans exact staged git blobs in --staged mode)
if ! python3 scripts/hygiene/check-secrets.py "$MODE"; then
  FAILED=1
fi

# 2. Optional Gitleaks engine (runs automatically when installed locally or in CI)
if command -v gitleaks >/dev/null 2>&1; then
  GITLEAKS_CONFIG_ARGS=()
  if [[ -f ".gitleaks.toml" ]]; then
    GITLEAKS_CONFIG_ARGS=(--config .gitleaks.toml)
  fi
  if [[ "$MODE" == "--staged" ]]; then
    echo "[secrets] Running gitleaks on staged changes..."
    if ! gitleaks protect --staged --redact --no-banner "${GITLEAKS_CONFIG_ARGS[@]}"; then
      FAILED=1
    fi
  else
    echo "[secrets] Running gitleaks across repository working tree..."
    if ! gitleaks detect --source . --no-git --redact --no-banner "${GITLEAKS_CONFIG_ARGS[@]}"; then
      FAILED=1
    fi
  fi
elif [[ "$STRICT" -eq 1 ]]; then
  echo "[secrets] WARN: gitleaks not installed; ran built-in Python secrets scanner only." >&2
fi

if [[ "$FAILED" -ne 0 ]]; then
  exit 1
fi
