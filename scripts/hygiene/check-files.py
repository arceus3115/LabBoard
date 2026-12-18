#!/usr/bin/env python3
"""Repository file, syntax, secret, and lab-data hygiene checks for LabBoard."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024  # 2 MiB

BLOCKED_FILENAMES = {
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    ".env.test",
    "id_rsa",
    "id_dsa",
    "id_ed25519",
}

BLOCKED_EXTENSIONS = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
}

# Raw lab data extensions blocked outside explicit synthetic fixture directories
RESTRICTED_DATA_EXTENSIONS = {
    ".xlsx",
    ".xls",
    ".parquet",
    ".fcs",
    ".raw",
}

ALLOWED_DATA_PREFIXES = (
    "tests/fixtures/",
    "examples/",
)

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".pdf",
    ".xlsx",
    ".xls",
    ".wasm",
    ".arrow",
    ".parquet",
    ".zip",
    ".gz",
    ".tar",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Private key block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    ("AWS Access Key ID", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "GitHub personal/OAuth token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{22,})\b"),
    ),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    (
        "Hardcoded secret/token assignment",
        re.compile(
            r"""(?i)\b(?:api_key|apikey|secret_key|access_token|auth_token|private_key)\s*[:=]\s*['"][A-Za-z0-9_\-/+=]{24,}['"]"""
        ),
    ),
]

CONFLICT_START_RE = re.compile(r"^(?:<{7} |>{7} |\|{7} )", re.MULTILINE)
CONFLICT_MID_RE = re.compile(r"^={7}$", re.MULTILINE)


def get_repo_root() -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(result.stdout.strip())


def get_target_files(mode: str, repo_root: Path) -> list[str]:
    if mode == "staged":
        cmd = ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
    else:
        cmd = ["git", "ls-files"]
    result = subprocess.run(
        cmd,
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )
    files = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return [f for f in files if (repo_root / f).is_file()]


def is_binary_file(path: Path, raw: bytes) -> bool:
    if path.suffix.lower() in BINARY_EXTENSIONS:
        return True
    return b"\x00" in raw[:8192]


def check_file(rel_path: str, repo_root: Path) -> list[str]:
    errors: list[str] = []
    full_path = repo_root / rel_path
    name = full_path.name
    suffix = full_path.suffix.lower()
    posix_rel = rel_path.replace(os.sep, "/")

    # 1. Blocked secret/env filenames and extensions
    if name in BLOCKED_FILENAMES or (name.startswith(".env.") and name != ".env.example"):
        errors.append(f"{posix_rel}: blocked environment/key file (must not be committed)")
    if suffix in BLOCKED_EXTENSIONS:
        errors.append(f"{posix_rel}: blocked key/certificate extension '{suffix}'")

    # 2. Lab data privacy guard
    if suffix in RESTRICTED_DATA_EXTENSIONS and not posix_rel.startswith(ALLOWED_DATA_PREFIXES):
        errors.append(
            f"{posix_rel}: raw lab data files ({suffix}) are only allowed under "
            f"{', '.join(ALLOWED_DATA_PREFIXES)} (synthetic fixtures only)"
        )

    # 3. File size check
    size = full_path.stat().st_size
    if size > MAX_FILE_SIZE_BYTES:
        mb = size / (1024 * 1024)
        errors.append(
            f"{posix_rel}: file size {mb:.2f} MiB exceeds limit of "
            f"{MAX_FILE_SIZE_BYTES // (1024 * 1024)} MiB"
        )

    raw = full_path.read_bytes()
    if is_binary_file(full_path, raw):
        return errors

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        errors.append(f"{posix_rel}: not valid UTF-8 ({exc})")
        return errors

    # 4. Line ending & final newline checks
    if "\r\n" in text:
        errors.append(f"{posix_rel}: contains CRLF line endings (expected LF)")
    if text and not text.endswith("\n"):
        errors.append(f"{posix_rel}: missing trailing newline at end of file")

    # 5. Merge conflict markers
    if CONFLICT_START_RE.search(text):
        errors.append(f"{posix_rel}: contains unresolved git merge conflict markers")
    elif CONFLICT_MID_RE.search(text) and ("<<<<<<<" in text or ">>>>>>>" in text):
        errors.append(f"{posix_rel}: contains unresolved git merge conflict markers")

    # 6. Secret pattern scanning (skip this checker script itself)
    if posix_rel != "scripts/hygiene/check-files.py":
        for line_no, line in enumerate(text.splitlines(), start=1):
            if "hygiene: allow-secret" in line:
                continue
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    errors.append(f"{posix_rel}:{line_no}: potential secret detected ({label})")

    # 7. Structured config syntax checks
    if suffix == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            errors.append(f"{posix_rel}: invalid JSON ({exc})")
    elif suffix == ".toml":
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            errors.append(f"{posix_rel}: invalid TOML ({exc})")
    elif suffix in {".yml", ".yaml"}:
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError:
            yaml = None
        if yaml is not None:
            try:
                yaml.safe_load(text)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{posix_rel}: invalid YAML ({exc})")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run LabBoard file & secret hygiene checks.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="Check staged git files only.")
    group.add_argument("--all", action="store_true", help="Check all git-tracked files.")
    parser.add_argument("files", nargs="*", help="Explicit relative file paths to check.")
    args = parser.parse_args(argv)

    repo_root = get_repo_root()
    if args.files:
        targets = [f for f in args.files if (repo_root / f).is_file()]
    else:
        mode = "all" if args.all else "staged"
        targets = get_target_files(mode, repo_root)

    if not targets:
        print("[files] No files in scope; skipping.")
        return 0

    all_errors: list[str] = []
    for rel_path in targets:
        all_errors.extend(check_file(rel_path, repo_root))

    if all_errors:
        print("[files] FAILED:")
        for err in all_errors:
            print(f"  - {err}")
        return 1

    print(f"[files] OK ({len(targets)} file(s) checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
