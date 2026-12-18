#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

FAILED=0
RAN_ANY=0

# 1. Python test suite (pytest)
HAS_PY_TESTS="$(find . -maxdepth 4 \( -path './.git' -o -path './node_modules' -o -path './.venv' -o -path './venv' \) -prune -o -type f \( -name 'test_*.py' -o -name '*_test.py' \) -print | head -n 1 || true)"
if [[ -n "$HAS_PY_TESTS" ]]; then
  RAN_ANY=1
  echo "[tests] Running Python test suite (pytest)..."
  if command -v pytest >/dev/null 2>&1; then
    if ! pytest -q; then
      FAILED=1
    fi
  elif command -v uv >/dev/null 2>&1; then
    if ! uv run pytest -q; then
      FAILED=1
    fi
  else
    echo "[tests] ERROR: Python tests found, but 'pytest' is not installed." >&2
    FAILED=1
  fi
fi

# 2. JavaScript / TypeScript test suite (npm test)
if [[ -f "package.json" ]]; then
  HAS_REAL_JS_TEST="$(node -e "
    const p = require('./package.json');
    const t = p.scripts && p.scripts.test;
    if (!t || t.includes('no test specified')) process.exit(1);
    process.exit(0);
  " && echo "yes" || echo "no")"

  if [[ "$HAS_REAL_JS_TEST" == "yes" ]]; then
    RAN_ANY=1
    echo "[tests] Running JS/TS test suite (npm test)..."
    if ! CI=true npm test; then
      FAILED=1
    fi
  fi
fi

if [[ "$FAILED" -ne 0 ]]; then
  echo "[tests] FAILED" >&2
  exit 1
fi

if [[ "$RAN_ANY" -eq 0 ]]; then
  echo "[tests] No test suites discovered yet; skipping."
else
  echo "[tests] OK"
fi
