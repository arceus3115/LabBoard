#!/usr/bin/env bash
set -euo pipefail

MODE="staged"
if [[ "${1:-}" == "--all" ]]; then
  MODE="all"
fi

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

get_files() {
  if [[ "$MODE" == "all" ]]; then
    git ls-files
  else
    git diff --cached --name-only --diff-filter=ACMR
  fi
}

FILES="$(get_files)"
FAILED=0

# 1. Shell script syntax checks
SHELL_FILES="$(printf '%s\n' "$FILES" | grep -E '(^|/)\.githooks/|\.sh$' || true)"
if [[ -n "$SHELL_FILES" ]]; then
  echo "[lint] Checking shell scripts..."
  while IFS= read -r f; do
    [[ -f "$f" ]] || continue
    if ! bash -n "$f"; then
      FAILED=1
    fi
    if command -v shellcheck >/dev/null 2>&1; then
      if ! shellcheck "$f"; then
        FAILED=1
      fi
    fi
  done <<< "$SHELL_FILES"
fi

# 2. Python lint & format checks (Ruff)
PY_FILES="$(printf '%s\n' "$FILES" | grep -E '\.py$' || true)"
if [[ -n "$PY_FILES" ]]; then
  echo "[lint] Checking Python files with ruff..."
  RUFF_CMD=()
  if command -v ruff >/dev/null 2>&1; then
    RUFF_CMD=(ruff)
  elif command -v uv >/dev/null 2>&1; then
    RUFF_CMD=(uv run ruff)
  else
    echo "[lint] ERROR: Python files changed, but 'ruff' is not installed." >&2
    exit 1
  fi

  PY_LIST=()
  while IFS= read -r f; do
    [[ -f "$f" ]] && PY_LIST+=("$f")
  done <<< "$PY_FILES"

  if [[ "${#PY_LIST[@]}" -gt 0 ]]; then
    if ! "${RUFF_CMD[@]}" check "${PY_LIST[@]}"; then
      FAILED=1
    fi
    if ! "${RUFF_CMD[@]}" format --check "${PY_LIST[@]}"; then
      echo "[lint] Tip: run 'ruff format' to auto-format Python files." >&2
      FAILED=1
    fi
  fi
fi

# 3. JavaScript / TypeScript lint, format & typecheck
JS_FILES="$(printf '%s\n' "$FILES" | grep -E '\.(ts|tsx|js|jsx|mjs|cjs|css)$|^package\.json$|^tsconfig.*\.json$' || true)"
if [[ -f "package.json" ]] && { [[ "$MODE" == "all" ]] || [[ -n "$JS_FILES" ]]; }; then
  has_npm_script() {
    node -e "const p=require('./package.json'); process.exit(p.scripts && p.scripts['$1'] ? 0 : 1)"
  }

  if has_npm_script "lint"; then
    echo "[lint] Running npm run lint..."
    if ! npm run lint; then
      FAILED=1
    fi
  fi

  if has_npm_script "format:check"; then
    echo "[lint] Running npm run format:check..."
    if ! npm run format:check; then
      FAILED=1
    fi
  fi

  if has_npm_script "typecheck"; then
    echo "[lint] Running npm run typecheck..."
    if ! npm run typecheck; then
      FAILED=1
    fi
  elif [[ -f "tsconfig.json" ]] && [[ -x "node_modules/.bin/tsc" ]]; then
    echo "[lint] Running tsc --noEmit..."
    if ! ./node_modules/.bin/tsc --noEmit; then
      FAILED=1
    fi
  fi
fi

if [[ "$FAILED" -ne 0 ]]; then
  echo "[lint] FAILED" >&2
  exit 1
fi

echo "[lint] OK"
