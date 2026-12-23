"""Tests for ingestion performance metrics, optimizations, expanded formats, and edge cases."""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
from pathlib import Path

import openpyxl
import pytest

from labboard_fabric import (
    FabricCatalog,
    FabricWorkspace,
    IngestionError,
    IngestionMetrics,
    UnitHint,
    ingest_bytes,
    ingest_file,
    run_ingestion_benchmark_suite,
)


def test_gzip_compressed_formats_and_bomb_protection(tmp_path: Path) -> None:
    csv_gz = tmp_path / "scans.csv.gz"
    csv_gz.write_bytes(
        gzip.compress(b"subject_id,TR (ms),signal\n0042,2000,1.5\n0105,2100,0.0\n", mtime=0)
    )

    tsv_gz = tmp_path / "participants.tsv.gz"
    tsv_gz.write_bytes(
        gzip.compress(b"# Study: Neuro\nsubject_id\tsite\n0042\tSiteA\n0105\tSiteB\n", mtime=0)
    )

    jsonl_gz = tmp_path / "events.jsonl.gz"
    jsonl_gz.write_bytes(
        gzip.compress(
            b'{"event_id": "001", "val": 10}\n{"event_id": "002", "val": 20}\n',
            mtime=0,
        )
    )

    json_gz = tmp_path / "records.json.gz"
    json_gz.write_bytes(
        gzip.compress(
            json.dumps([{"id": "009", "score": 3.5}]).encode("utf-8"),
            mtime=0,
        )
    )

    with FabricWorkspace(":memory:") as ws:
        (ds_csv,) = ws.add_dataset(csv_gz)
        assert ds_csv.name == "scans"
        assert ds_csv.source_format == "csv"
        assert ds_csv.sidecar_metadata["compression"] == "gzip"
        assert ws.catalog.resolve_attribute(ds_csv, "subject_id").sqlite_type == "TEXT"
        assert ws.catalog.resolve_attribute(ds_csv, "TR (ms)").unit_hint.normalized_unit == "ms"

        (ds_tsv,) = ws.add_dataset(tsv_gz)
        assert ds_tsv.name == "participants"
        assert ds_tsv.source_format == "tsv"
        assert ds_tsv.sidecar_metadata["preamble_comments"] == ["Study: Neuro"]

        (ds_jsonl,) = ws.add_dataset(jsonl_gz)
        assert ds_jsonl.name == "events"
        assert ds_jsonl.row_count == 2

        (ds_json,) = ws.add_dataset(json_gz)
        assert ds_json.name == "records"
        assert ds_json.row_count == 1

    # Corrupt gzip archive rejected cleanly.
    bad_gz = tmp_path / "corrupt.csv.gz"
    bad_gz.write_bytes(b"not-a-valid-gzip-stream")
    with pytest.raises(IngestionError, match="Corrupt gzip"):
        ingest_file(bad_gz)

    # Unsupported inner extension in gzip rejected unless format_override given.
    bad_inner = tmp_path / "notes.txt.gz"
    bad_inner.write_bytes(gzip.compress(b"a,b\n1,2\n", mtime=0))
    with pytest.raises(IngestionError, match="Unsupported gzipped"):
        ingest_file(bad_inner)
    (override_ds,) = ingest_file(bad_inner, format_override="csv")
    assert override_ds.row_count == 1

    # Gzip decompression bomb guard rejects oversized uncompressed payloads.
    bomb_bytes = gzip.compress(b"a,b\n" + (b"1,2\n" * 2000), mtime=0)
    with pytest.raises(IngestionError, match="exceeds limit"):
        ingest_bytes(bomb_bytes, source_name="bomb.csv.gz", max_decompressed_bytes=1024)


def test_utf16_bom_and_cp1252_encoding_resilience(tmp_path: Path) -> None:
    # Excel "Unicode Text" UTF-16LE with BOM (contains 0x00 bytes in raw representation).
    utf16le_tsv = tmp_path / "excel_unicode_le.tsv"
    utf16le_tsv.write_bytes("sample_id\tconc (µg/mL)\n0042\t1.5\n0105\t0.0\n".encode("utf-16"))

    # UTF-16BE with BOM.
    utf16be_csv = tmp_path / "excel_unicode_be.csv"
    utf16be_csv.write_bytes(
        b"\xfe\xff" + "sample_id,temp (°C)\n0010,37.0\n0020,22.5\n".encode("utf-16-be")
    )

    # Windows-1252 CSV containing 0xb5 (µ) and 0xb0 (°) bytes.
    cp1252_csv = tmp_path / "biotek_win1252.csv"
    cp1252_csv.write_bytes(
        "sample_id,conc (\xb5g/mL),temp (\xb0C)\n0042,4.2,37.0\n0105,0.0,36.5\n".encode("latin-1")
    )

    with FabricWorkspace(":memory:") as ws:
        (ds_le,) = ws.add_dataset(utf16le_tsv)
        assert ds_le.sidecar_metadata["detected_encoding"] == "utf-16"
        assert [r["sample_id"] for r in ws.query_rows(ds_le.dataset_id)] == ["0042", "0105"]
        assert (
            ws.catalog.resolve_attribute(ds_le, "conc (µg/mL)").unit_hint.normalized_unit == "ug/mL"
        )

        (ds_be,) = ws.add_dataset(utf16be_csv)
        assert ds_be.sidecar_metadata["detected_encoding"] == "utf-16"
        assert ws.catalog.resolve_attribute(ds_be, "temp (°C)").unit_hint.normalized_unit == "degC"

        (ds_win,) = ws.add_dataset(cp1252_csv)
        assert ds_win.sidecar_metadata["detected_encoding"] == "cp1252"
        assert (
            ws.catalog.resolve_attribute(ds_win, "conc (µg/mL)").unit_hint.normalized_unit
            == "ug/mL"
        )
        assert ws.catalog.resolve_attribute(ds_win, "temp (°C)").unit_hint.normalized_unit == "degC"

    # Raw NUL byte in non-UTF-16 file must still be rejected as corrupt.
    with pytest.raises(IngestionError, match="NUL"):
        ingest_bytes(b"a,b\n1\x00,2\n", source_name="nul.csv")


def test_semicolon_quoted_comma_trailing_ghost_columns_and_preamble() -> None:
    # Semicolon CSV whose header contains a quoted comma.
    semi_payload = (
        b"# Instrument: Shimadzu LC-20\n"
        b"# Operator: LabTech\n"
        b'sample_id;"Signal (AU, raw)";conc (mg/mL)\n'
        b"0010;12.5;1.25\n"
        b"0020;0.0;2.50\n"
    )
    with FabricWorkspace(":memory:") as ws:
        (ds,) = ws.add_dataset_bytes(semi_payload, source_name="euro_semicolon.csv")
        assert ds.sidecar_metadata["preamble_comments"] == [
            "Instrument: Shimadzu LC-20",
            "Operator: LabTech",
        ]
        assert len(ds.attributes) == 3
        assert ws.catalog.resolve_attribute(ds, "Signal (AU, raw)").sqlite_type == "REAL"
        assert ws.catalog.resolve_attribute(ds, "conc (mg/mL)").unit_hint.normalized_unit == "mg/mL"

        # Trailing empty comma columns trimmed while preserving interior unnamed columns.
        trailing_csv = b"id,val,,,\n001,2.5,,,\n002,3.5,,,\n"
        (ds_trim,) = ws.add_dataset_bytes(trailing_csv, source_name="trailing_commas.csv")
        assert [a.column_name for a in ds_trim.attributes] == ["id", "val"]

        interior_empty = b"id,,val\n001,note_a,2.5\n002,note_b,3.5\n"
        (ds_mid,) = ws.add_dataset_bytes(interior_empty, source_name="interior_empty.csv")
        assert [a.column_name for a in ds_mid.attributes] == ["id", "col_2", "val"]


def test_sqlite_64bit_integer_overflow_guard_preserves_lossless_text() -> None:
    payload = (
        b"barcode_id,measurement\n"
        b"99999999999999999999,1.25\n"
        b"-99999999999999999999,2.50\n"
        b"100000000000000000000,3.75\n"
    )
    with FabricWorkspace(":memory:") as ws:
        (ds,) = ws.add_dataset_bytes(payload, source_name="barcodes.csv")
        bc = ws.catalog.resolve_attribute(ds, "barcode_id")
        assert bc.sqlite_type == "TEXT"
        assert bc.logical_type == "identifier"
        assert bc.is_candidate_key is True
        assert any("64-bit SQLite INTEGER overflow" in w for w in bc.coercion_warnings)
        rows = ws.query_rows(ds.dataset_id)
        assert [r["barcode_id"] for r in rows] == [
            "99999999999999999999",
            "-99999999999999999999",
            "100000000000000000000",
        ]


def test_xlsm_extension_and_excel_time_cells() -> None:
    wb = openpyxl.Workbook()
    ws_sheet = wb.active
    assert ws_sheet is not None
    ws_sheet.title = "kinetics"
    ws_sheet.append(["well_id", "elapsed_time", "signal (AU)"])
    ws_sheet.append(["0001", dt.time(0, 15, 30), 12.5])
    ws_sheet.append(["0002", dt.time(0, 30, 0), 24.0])
    bio = io.BytesIO()
    wb.save(bio)
    wb.close()

    with FabricWorkspace(":memory:") as ws:
        (ds,) = ws.add_dataset_bytes(bio.getvalue(), source_name="assay_macro.xlsm")
        assert ds.source_format == "xlsx"
        assert ds.sheet_name == "kinetics"
        elapsed = ws.catalog.resolve_attribute(ds, "elapsed_time")
        assert elapsed.logical_type == "temporal"
        assert elapsed.role == "temporal"
        assert [r["elapsed_time"] for r in ws.query_rows(ds.dataset_id)] == [
            "00:15:30",
            "00:30:00",
        ]


def test_ingest_bytes_sidecar_data_and_lazy_rows_compatibility() -> None:
    raw = b"subject_id,hipp_vol\n0042,3520.5\n0105,3410.0\n"
    sidecar = {"hipp_vol": {"Units": "mm3", "Description": "Hippocampus volume"}}
    (parsed,) = ingest_bytes(raw, source_name="mri.csv", sidecar_data=sidecar)
    assert parsed.row_count == 2
    # Lazy .rows property materializes exact dicts matching legacy ParsedDataset API.
    assert parsed.rows == (
        {"subject_id": "0042", "hipp_vol": 3520.5},
        {"subject_id": "0105", "hipp_vol": 3410.0},
    )
    assert parsed.columns[1].unit_hint == UnitHint(
        raw_unit="mm3", normalized_unit="mm3", source="sidecar"
    )


def test_atomic_rollback_on_mid_registration_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    with FabricCatalog(":memory:") as catalog:
        original_profile = catalog.profile_relation_columns

        def _boom(*args, **kwargs):
            raise RuntimeError("Simulated profiling failure")

        monkeypatch.setattr(catalog, "profile_relation_columns", _boom)
        with pytest.raises(RuntimeError, match="Simulated profiling failure"):
            catalog.register_bytes(b"id,val\n001,10\n", source_name="fail_case.csv")

        # Zero orphaned raw__* tables or _lb_datasets rows should remain.
        assert catalog.list_datasets() == []
        tables = [
            row["name"]
            for row in catalog.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'raw__%'"
            ).fetchall()
        ]
        assert tables == []
        monkeypatch.setattr(catalog, "profile_relation_columns", original_profile)


def test_ingestion_metrics_and_benchmark_suite_query_efficiency() -> None:
    results = run_ingestion_benchmark_suite(repeats=1, scale=0.02, measure_memory=True)
    assert len(results) == 5
    by_id = {wl_id: m for wl_id, _desc, m in results}

    csv_metrics = by_id["csv_10k_mixed"]
    assert isinstance(csv_metrics, IngestionMetrics)
    assert csv_metrics.total_rows == 200
    assert csv_metrics.total_columns == 25
    assert csv_metrics.total_cells == 5000
    assert csv_metrics.total_ms > 0
    assert csv_metrics.rows_per_second > 0
    assert csv_metrics.cells_per_second > 0
    assert csv_metrics.peak_memory_mib is not None and csv_metrics.peak_memory_mib > 0
    assert (
        csv_metrics.memory_amplification_ratio is not None
        and csv_metrics.memory_amplification_ratio > 0
    )
    # Optimized batched profiling + window COUNT(*) OVER () runs <= 55 queries on 25 cols (was 96).
    assert csv_metrics.sqlite_query_count <= 55
