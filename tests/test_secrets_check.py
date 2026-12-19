"""Tests for LabBoard's dedicated secrets protection pre-commit scanner."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "hygiene" / "check-secrets.py"
SPEC = importlib.util.spec_from_file_location("check_secrets", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
check_secrets = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_secrets)


def test_blocked_credential_files_and_allowed_examples() -> None:
    assert any("blocked environment" in f for f in check_secrets.scan_content(".env", b"A=1\n"))
    assert any(
        "blocked environment" in f for f in check_secrets.scan_content(".env.production", b"A=1\n")
    )
    assert any("private key" in f for f in check_secrets.scan_content("certs/server.pem", b"x\n"))
    assert any(
        "service-account" in f
        for f in check_secrets.scan_content("service-account-prod.json", b"{}\n")
    )
    assert any(
        "_authToken" in f
        for f in check_secrets.scan_content(".npmrc", b"//registry.npmjs.org/:_authToken=abc\n")
    )

    assert check_secrets.scan_content(".env.example", b"API_KEY=your_api_key_here\n") == []
    assert check_secrets.scan_content(".env.template", b"API_KEY=\n") == []


def test_provider_tokens_detected_and_redacted() -> None:
    # Assemble synthetic test tokens dynamically so this test file itself stays clean.
    fake_aws = "AKIA" + "0123456789ABCDEF"
    fake_gh = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
    fake_stripe = "sk_" + "live_" + "51AbCdEfGhIjKlMnOpQrStUvWxYz"
    fake_db = "postgres://" + "admin:Sup3rS3cretPass!@db.internal:5432/lab"
    fake_pem = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"

    for label_substr, token in [
        ("AWS Access Key ID", fake_aws),
        ("GitHub token", fake_gh),
        ("Stripe live secret key", fake_stripe),
        ("Connection URI", fake_db),
        ("Private key block", fake_pem),
    ]:
        findings = check_secrets.scan_content("app.py", f'VAL = "{token}"\n'.encode())
        assert any(label_substr in item for item in findings), f"Missed {label_substr}"
        assert all(token not in item for item in findings), "Raw secret leaked in scanner output!"


def test_high_entropy_assignment_detected_and_placeholders_ignored() -> None:
    high_entropy_val = "9fK2mP8qR4vW7xZ1bN6cT3yH5jL0sD"
    findings = check_secrets.scan_content(
        "settings.ts",
        f'const api_key = "{high_entropy_val}";\n'.encode(),
    )
    assert any("high-entropy secret assignment" in item for item in findings)
    assert all(high_entropy_val not in item for item in findings)

    clean_lines = (
        b'const api_key = "your_api_key_placeholder_value";\n'
        b'const secret_key = "${MY_SECRET_ENV_VAR}";\n'
        b'const password = "aaaaaaaaaaaaaaaaaaaa";\n'
    )
    assert check_secrets.scan_content("settings.ts", clean_lines) == []


def test_inline_allowlist_marker_skips_line() -> None:
    fake_aws = "AKIA" + "0123456789ABCDEF"
    content = f'DEMO_KEY = "{fake_aws}"  # hygiene: allow-secret\n'.encode()
    assert check_secrets.scan_content("docs/example.py", content) == []


def test_staged_mode_scans_exact_git_index_blob(tmp_path: Path) -> None:
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=clean_env, check=True)
    secret_file = tmp_path / "leak.py"
    fake_gh = "ghp_" + "ZyXwVuTsRqPoNmLkJiHgFeDcBa9876543210"
    secret_file.write_text(f'TOKEN = "{fake_gh}"\n', encoding="utf-8")
    subprocess.run(["git", "add", "leak.py"], cwd=tmp_path, env=clean_env, check=True)

    # Remove secret in working tree WITHOUT re-staging: staged blob still has the secret!
    secret_file.write_text('TOKEN = ""\n', encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--staged"],
        cwd=tmp_path,
        env=clean_env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "GitHub token" in result.stdout
    assert fake_gh not in result.stdout
