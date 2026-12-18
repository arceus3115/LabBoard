#!/usr/bin/env python3
"""Dedicated secrets protection scanner for LabBoard pre-commit, pre-push, and CI.

Scans staged git index blobs (--staged) or all tracked files (--all) for:
  - Blocked secret/key filenames (.env*, private keys, cloud credentials)
  - High-signal provider secret patterns (AWS, GitHub, OpenAI, Anthropic, Google,
    Slack, Stripe, PyPI, npm, Hugging Face, JWTs, DB URIs with passwords, PEM keys)
  - High-entropy literals assigned to secret-like variable names
"""

from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
from pathlib import Path

BLOCKED_FILENAMES = {
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    ".env.test",
    ".pypirc",
    ".netrc",
    "id_rsa",
    "id_dsa",
    "id_ed25519",
    "credentials.json",
}

ALLOWED_ENV_FILENAMES = {
    ".env.example",
    ".env.sample",
    ".env.template",
}

BLOCKED_EXTENSIONS = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
}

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

ALLOWLIST_MARKERS = ("hygiene: allow-secret", "gitleaks:allow", "pragma: allowlist secret")

PLACEHOLDER_SUBSTRINGS = (
    "example",
    "placeholder",
    "changeme",
    "your_",
    "your-",
    "replace_me",
    "replace-me",
    "dummy",
    "fake",
    "redacted",
    "xxxxxxxx",
    "00000000",
    "12345678",
)

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Private key block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"),
    ),
    ("AWS Access Key ID", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "AWS Secret Access Key",
        re.compile(r"""(?i)\baws_secret_access_key\s*[:=]\s*['"]?[A-Za-z0-9/+=]{40}['"]?"""),
    ),
    (
        "GitHub token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{22,})\b"),
    ),
    (
        "OpenAI API key",
        re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b"),
    ),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    (
        "Slack webhook URL",
        re.compile(r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"),
    ),
    ("Stripe live secret key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{24,}\b")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{24,}\b")),
    ("PyPI API token", re.compile(r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{20,}\b")),
    ("npm access token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b")),
    (
        "JSON Web Token (JWT)",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    (
        "Connection URI with embedded password",
        re.compile(
            r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?)://[^/\s:@]+:[^/\s@]{6,}@[^\s]+"
        ),
    ),
    (
        "Hardcoded Bearer token",
        re.compile(r"""(?i)\bAuthorization\s*[:=]\s*['"]?Bearer\s+[A-Za-z0-9._\-+/=]{24,}"""),
    ),
]

SUSPICIOUS_ASSIGNMENT_RE = re.compile(
    r"""(?i)\b(?:api_?key|secret_?key|access_?token|auth_?token|private_?key|client_?secret|webhook_?secret|signing_?secret|db_?password|password|passwd|bearer_?token)\s*[:=]\s*['"]([A-Za-z0-9_\-/+=.]{16,})['"]"""
)

SELF_SKIP_PATHS = {
    "scripts/hygiene/check-secrets.py",
}


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def redact(secret: str) -> str:
    if len(secret) <= 8:
        return "****"
    return f"{secret[:4]}****{secret[-4:]}"


def is_placeholder(value: str) -> bool:
    lower = value.lower()
    if any(marker in lower for marker in PLACEHOLDER_SUBSTRINGS):
        return True
    if value.startswith(("${", "$", "{{", "<")) or value.endswith(("}", ">")):
        return True
    return False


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
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def read_blob(rel_path: str, mode: str, repo_root: Path) -> bytes | None:
    if mode == "staged":
        result = subprocess.run(
            ["git", "show", f":{rel_path}"],
            cwd=repo_root,
            capture_output=True,
        )
        if result.returncode != 0:
            return None
        return result.stdout

    full_path = repo_root / rel_path
    if not full_path.is_file():
        return None
    return full_path.read_bytes()


def is_binary_bytes(path: Path, raw: bytes) -> bool:
    if path.suffix.lower() in BINARY_EXTENSIONS:
        return True
    return b"\x00" in raw[:8192]


def scan_content(rel_path: str, raw: bytes) -> list[str]:
    findings: list[str] = []
    posix_rel = rel_path.replace(os.sep, "/")
    path_obj = Path(posix_rel)
    name = path_obj.name
    suffix = path_obj.suffix.lower()

    # 1. Blocked secret filenames & extensions
    if name in BLOCKED_FILENAMES or (
        name.startswith(".env.") and name not in ALLOWED_ENV_FILENAMES
    ):
        findings.append(f"{posix_rel}: blocked environment/credential file")
    if suffix in BLOCKED_EXTENSIONS:
        findings.append(f"{posix_rel}: blocked private key/certificate extension '{suffix}'")
    if name.startswith("service-account") and suffix == ".json":
        findings.append(f"{posix_rel}: blocked service-account credential JSON")

    if posix_rel in SELF_SKIP_PATHS:
        return findings

    if is_binary_bytes(path_obj, raw):
        return findings

    text = raw.decode("utf-8", errors="replace")

    # Special check for .npmrc auth tokens
    if name == ".npmrc" and "_authToken" in text:
        findings.append(f"{posix_rel}: contains npm _authToken")

    # 2. Line-by-line pattern & entropy scanning
    for line_no, line in enumerate(text.splitlines(), start=1):
        if any(marker in line for marker in ALLOWLIST_MARKERS):
            continue

        matched_pattern = False
        for label, pattern in SECRET_PATTERNS:
            match = pattern.search(line)
            if match:
                token = match.group(0)
                findings.append(f"{posix_rel}:{line_no}: {label} detected ({redact(token)})")
                matched_pattern = True

        if matched_pattern:
            continue

        for match in SUSPICIOUS_ASSIGNMENT_RE.finditer(line):
            candidate = match.group(1)
            if is_placeholder(candidate):
                continue
            entropy = shannon_entropy(candidate)
            if len(candidate) >= 20 and entropy >= 3.5:
                findings.append(
                    f"{posix_rel}:{line_no}: high-entropy secret assignment "
                    f"(entropy={entropy:.2f}, value={redact(candidate)})"
                )

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run LabBoard secrets protection checks.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--staged",
        action="store_true",
        help="Scan exact staged git index blobs (used by pre-commit).",
    )
    group.add_argument("--all", action="store_true", help="Scan all git-tracked files.")
    parser.add_argument("files", nargs="*", help="Explicit relative file paths to scan.")
    args = parser.parse_args(argv)

    repo_root = get_repo_root()
    if args.files:
        mode = "files"
        targets = args.files
    else:
        mode = "all" if args.all else "staged"
        targets = get_target_files(mode, repo_root)

    if not targets:
        print("[secrets] No files in scope; skipping.")
        return 0

    all_findings: list[str] = []
    scanned = 0
    for rel_path in targets:
        raw = read_blob(rel_path, mode, repo_root)
        if raw is None:
            continue
        scanned += 1
        all_findings.extend(scan_content(rel_path, raw))

    if all_findings:
        print("[secrets] FAILED — potential secret(s) blocked before commit:")
        for item in all_findings:
            print(f"  - {item}")
        print(
            "  Tip: Remove the secret, rotate it if already exposed, or add "
            "'# hygiene: allow-secret' only for verified synthetic fixtures."
        )
        return 1

    print(f"[secrets] OK ({scanned} file(s) scanned)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
