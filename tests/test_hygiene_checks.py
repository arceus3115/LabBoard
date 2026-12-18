"""Tests for LabBoard's repository hygiene checks."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "hygiene" / "check-files.py"
SPEC = importlib.util.spec_from_file_location("check_files", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
check_files = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_files)


def test_clean_text_file_passes(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("clean content\n", encoding="utf-8")
    assert check_files.check_file("notes.txt", tmp_path) == []


def test_missing_trailing_newline_fails(tmp_path: Path) -> None:
    target = tmp_path / "no_newline.txt"
    target.write_text("missing newline", encoding="utf-8")
    errors = check_files.check_file("no_newline.txt", tmp_path)
    assert any("trailing newline" in err for err in errors)


def test_merge_conflict_marker_fails(tmp_path: Path) -> None:
    target = tmp_path / "conflict.txt"
    target.write_text("<<<<<<< HEAD\nfoo\n=======\nbar\n>>>>>>> main\n", encoding="utf-8")
    errors = check_files.check_file("conflict.txt", tmp_path)
    assert any("merge conflict" in err for err in errors)


def test_secret_pattern_detected(tmp_path: Path) -> None:
    target = tmp_path / "config.py"
    # Construct synthetic token dynamically so this test file itself stays clean
    fake_aws = "AKIA" + "0123456789ABCDEF"
    target.write_text(f'AWS_KEY = "{fake_aws}"\n', encoding="utf-8")
    errors = check_files.check_file("config.py", tmp_path)
    assert any("AWS Access Key ID" in err for err in errors)


def test_invalid_json_fails(tmp_path: Path) -> None:
    target = tmp_path / "bad.json"
    target.write_text('{"a": 1,}\n', encoding="utf-8")
    errors = check_files.check_file("bad.json", tmp_path)
    assert any("invalid JSON" in err for err in errors)


def test_invalid_toml_fails(tmp_path: Path) -> None:
    target = tmp_path / "bad.toml"
    target.write_text("[broken\n", encoding="utf-8")
    errors = check_files.check_file("bad.toml", tmp_path)
    assert any("invalid TOML" in err for err in errors)


def test_raw_lab_data_blocked_outside_fixtures(tmp_path: Path) -> None:
    bad_xlsx = tmp_path / "plate_export.xlsx"
    bad_xlsx.write_bytes(b"PK\x03\x04fake")
    errors = check_files.check_file("plate_export.xlsx", tmp_path)
    assert any("raw lab data" in err for err in errors)

    fixture_dir = tmp_path / "tests" / "fixtures"
    fixture_dir.mkdir(parents=True)
    ok_xlsx = fixture_dir / "synthetic_plate.xlsx"
    ok_xlsx.write_bytes(b"PK\x03\x04fake")
    assert check_files.check_file("tests/fixtures/synthetic_plate.xlsx", tmp_path) == []


def test_env_file_blocked_but_example_allowed(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET=value\n", encoding="utf-8")
    errors = check_files.check_file(".env", tmp_path)
    assert any("blocked environment" in err for err in errors)

    example_file = tmp_path / ".env.example"
    example_file.write_text("EXAMPLE=value\n", encoding="utf-8")
    assert check_files.check_file(".env.example", tmp_path) == []
