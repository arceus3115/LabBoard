#!/usr/bin/env bash
set -euo pipefail

MODE="staged"
STRICT=0

for arg in "$@"; do
  case "$arg" in
    --all) MODE="all" ;;
    --staged) MODE="staged" ;;
    --strict) STRICT=1 ;;
  esac
done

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
CHECKED_ANY=0

# 1. Node/npm vulnerability audit
NODE_MANIFEST_CHANGED="$(printf '%s\n' "$FILES" | grep -E '(^|/)(package\.json|package-lock\.json|npm-shrinkwrap\.json)$' || true)"
if [[ -f "package-lock.json" ]] && { [[ "$MODE" == "all" ]] || [[ -n "$NODE_MANIFEST_CHANGED" ]]; }; then
  CHECKED_ANY=1
  echo "[vulns] Running npm audit (--audit-level=high)..."
  set +e
  AUDIT_OUT="$(npm audit --audit-level=high 2>&1)"
  AUDIT_CODE=$?
  set -e
  if [[ "$AUDIT_CODE" -ne 0 ]]; then
    if printf '%s' "$AUDIT_OUT" | grep -Eqi 'ENOTFOUND|EAI_AGAIN|ETIMEDOUT|ECONNREFUSED|network|fetch failed'; then
      if [[ "$STRICT" -eq 1 ]]; then
        echo "[vulns] ERROR: npm audit could not reach registry in strict mode." >&2
        echo "$AUDIT_OUT" >&2
        FAILED=1
      else
        echo "[vulns] WARN: npm audit skipped (offline / registry unreachable). Will be enforced in CI (--strict)." >&2
      fi
    else
      echo "$AUDIT_OUT" >&2
      FAILED=1
    fi
  fi
fi

# 2. Python vulnerability audit (pip-audit)
PY_MANIFEST_CHANGED="$(printf '%s\n' "$FILES" | grep -E '(^|/)(pyproject\.toml|requirements.*\.txt|uv\.lock)$' || true)"
HAS_PY_MANIFEST=0
if [[ -f "pyproject.toml" ]] || [[ -f "requirements.txt" ]] || [[ -f "uv.lock" ]]; then
  HAS_PY_MANIFEST=1
fi

if [[ "$HAS_PY_MANIFEST" -eq 1 ]] && { [[ "$MODE" == "all" ]] || [[ -n "$PY_MANIFEST_CHANGED" ]]; }; then
  CHECKED_ANY=1
  echo "[vulns] Running Python dependency audit (pip-audit)..."
  AUDIT_CMD=()
  if command -v pip-audit >/dev/null 2>&1; then
    AUDIT_CMD=(pip-audit)
  elif command -v uvx >/dev/null 2>&1; then
    AUDIT_CMD=(uvx pip-audit)
  fi

  if [[ "${#AUDIT_CMD[@]}" -eq 0 ]]; then
    if [[ "$STRICT" -eq 1 ]]; then
      echo "[vulns] ERROR: pip-audit is not installed (required in strict mode)." >&2
      FAILED=1
    else
      echo "[vulns] WARN: pip-audit not installed; install via 'pip install pip-audit' or 'uv tool install pip-audit'." >&2
    fi
  else
    AUDIT_ARGS=()
    if [[ -f "requirements.txt" ]]; then
      AUDIT_ARGS=(-r requirements.txt)
    fi
    set +e
    PY_AUDIT_OUT="$("${AUDIT_CMD[@]}" ${AUDIT_ARGS[@]+"${AUDIT_ARGS[@]}"} 2>&1)"
    PY_AUDIT_CODE=$?
    set -e
    if [[ "$PY_AUDIT_CODE" -ne 0 ]]; then
      if printf '%s' "$PY_AUDIT_OUT" | grep -Eqi 'ConnectionError|NameResolutionError|Failed to establish|Temporary failure|offline|Failed to fetch|Failed to download|dns error|Operation not permitted|network'; then
        if [[ "$STRICT" -eq 1 ]]; then
          echo "[vulns] ERROR: pip-audit could not reach PyPI/OSV in strict mode." >&2
          echo "$PY_AUDIT_OUT" >&2
          FAILED=1
        else
          echo "[vulns] WARN: pip-audit skipped (offline). Will be enforced in CI (--strict)." >&2
        fi
      else
        echo "$PY_AUDIT_OUT" >&2
        FAILED=1
      fi
    fi
  fi
fi

if [[ "$FAILED" -ne 0 ]]; then
  echo "[vulns] FAILED: high/critical vulnerabilities detected." >&2
  exit 1
fi

if [[ "$CHECKED_ANY" -eq 0 ]]; then
  echo "[vulns] No lockfiles/dependency manifests in scope yet; auto-activates when added."
else
  echo "[vulns] OK"
fi
