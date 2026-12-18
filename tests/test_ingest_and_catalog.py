"""Comprehensive tests for data-agnostic ingestion and Schema-on-Read SQLite catalog."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import openpyxl
import pytest
from pydantic import ValidationError

from labboard_fabric import (
    AttributeProfile,
    CatalogNotFoundError,
    FabricCatalog,
    IngestionError,
    LinkDiagnostics,
    LinkIntegrityError,
    OrganizedViewDescriptor,
    UnitHint,
    ingest_file,
    quote_ident,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def test_csv_ingest_catalog_profiling_and_invariants() -> None:
    csv_path = FIXTURES_DIR / "siemens_mri.csv"
    expected_sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()

    with FabricCatalog(":memory:") as catalog:
        records = catalog.register_file(csv_path)
        assert len(records) == 1
        ds = records[0]

        assert ds.dataset_id == "siemens_mri"
        assert ds.table_name == "raw__siemens_mri"
        assert ds.source_format == "csv"
        assert ds.sheet_name is None
        assert ds.sha256 == expected_sha
        assert ds.row_count == 5

        # Leading-zero string IDs MUST remain TEXT identifiers and candidate keys.
        subj = catalog.resolve_attribute(ds, "subject_id")
        assert subj.sqlite_type == "TEXT"
        assert subj.logical_type == "identifier"
        assert subj.role == "identifier"
        assert subj.is_candidate_key is True
        assert subj.n_null == 0
        assert subj.n_distinct == 5

        rows = catalog.fetch_rows(ds.dataset_id)
        assert [r["subject_id"] for r in rows] == ["0042", "0105", "0218", "0309", "0411"]
        assert [r["_lb_source_row"] for r in rows] == [1, 2, 3, 4, 5]
        assert all(r["_lb_dataset_id"] == ds.dataset_id for r in rows)

        # Header unit extraction keeps original_name intact and never silently converts.
        tr_attr = catalog.resolve_attribute(ds, "TR (ms)")
        assert tr_attr == catalog.resolve_attribute(ds, "tr_ms")
        assert tr_attr.original_name == "TR (ms)"
        assert tr_attr.sqlite_type == "INTEGER"
        assert tr_attr.logical_type == "integer"
        assert tr_attr.role == "measure"
        assert tr_attr.is_candidate_key is False
        assert tr_attr.unit_hint == UnitHint(raw_unit="ms", normalized_unit="ms", source="header")

        # Float measure: 0.0 is preserved as numeric zero (n_zero=1), NA -> SQL NULL (n_null=1).
        vol_attr = catalog.resolve_attribute(ds, "hippocampus_vol [mm3]")
        assert vol_attr.sqlite_type == "REAL"
        assert vol_attr.logical_type == "float"
        assert vol_attr.role == "measure"
        assert vol_attr.unit_hint == UnitHint(
            raw_unit="mm3", normalized_unit="mm3", source="header"
        )
        assert vol_attr.n_total == 5
        assert vol_attr.n_non_null == 4
        assert vol_attr.n_null == 1
        assert vol_attr.n_zero == 1
        assert vol_attr.null_ratio == pytest.approx(0.2)

        # Verify NumPy summary accuracy on non-null values [3520.5, 3410.0, 3285.2, 0.0].
        expected_vals = np.array([3520.5, 3410.0, 3285.2, 0.0], dtype=np.float64)
        assert vol_attr.numeric_summary is not None
        assert vol_attr.numeric_summary.min == pytest.approx(float(np.min(expected_vals)))
        assert vol_attr.numeric_summary.p25 == pytest.approx(
            float(np.percentile(expected_vals, 25))
        )
        assert vol_attr.numeric_summary.median == pytest.approx(
            float(np.percentile(expected_vals, 50))
        )
        assert vol_attr.numeric_summary.mean == pytest.approx(float(np.mean(expected_vals)))
        assert vol_attr.numeric_summary.p75 == pytest.approx(
            float(np.percentile(expected_vals, 75))
        )
        assert vol_attr.numeric_summary.max == pytest.approx(float(np.max(expected_vals)))
        assert vol_attr.numeric_summary.stddev == pytest.approx(
            float(np.std(expected_vals, ddof=0))
        )

        # Temporal, categorical, boolean, and free-text roles.
        scan_date = catalog.resolve_attribute(ds, "scan_date")
        assert scan_date.logical_type == "temporal"
        assert scan_date.role == "temporal"

        site = catalog.resolve_attribute(ds, "site")
        assert site.logical_type == "categorical"
        assert site.role == "dimension"
        assert site.top_values[0].value == "SiteA"
        assert site.top_values[0].count == 3
        assert site.top_values[0].ratio == pytest.approx(0.6)

        qc = catalog.resolve_attribute(ds, "qc_passed")
        assert qc.logical_type == "boolean"
        assert qc.role == "dimension"
        assert qc.numeric_summary is None

        notes = catalog.resolve_attribute(ds, "notes")
        assert notes.logical_type == "text"
        assert notes.role == "metadata"


def test_json_wrapper_flattening_nested_and_bids_sidecar() -> None:
    json_path = FIXTURES_DIR / "ge_mri.json"
    sidecar_path = FIXTURES_DIR / "ge_mri_sidecar.json"

    with FabricCatalog(":memory:") as catalog:
        records = catalog.register_file(json_path, sidecar_path=sidecar_path)
        assert len(records) == 1
        ds = records[0]

        assert ds.source_format == "json"
        assert ds.row_count == 4
        assert ds.sidecar_metadata["Manufacturer"] == "GE Medical Systems"
        assert ds.sidecar_metadata["MagneticFieldStrength"] == 3.0
        assert ds.sidecar_metadata["study"] == "MultiSiteMRI"

        # Single-level nested dict flattened to acq.tr and acq.te with sidecar Units + Description.
        tr_attr = catalog.resolve_attribute(ds, "acq.tr")
        assert tr_attr.column_name == "acq_tr"
        assert tr_attr.sqlite_type == "REAL"
        assert tr_attr.logical_type == "float"
        assert tr_attr.unit_hint == UnitHint(raw_unit="s", normalized_unit="s", source="sidecar")
        assert tr_attr.description == "Repetition time in seconds"

        # Sidecar unit "mm³" normalizes to "mm3" without altering data values.
        hipp = catalog.resolve_attribute(ds, "hippocampal_volume")
        assert hipp.unit_hint == UnitHint(raw_unit="mm³", normalized_unit="mm3", source="sidecar")
        assert hipp.description == "Bilateral hippocampal volume"
        assert hipp.n_null == 1

        # Nested list serialized losslessly as JSON string.
        flags = catalog.resolve_attribute(ds, "qc_flags")
        assert flags.sqlite_type == "TEXT"
        assert flags.logical_type == "json_nested"
        assert flags.role == "metadata"
        rows = catalog.fetch_rows(ds.dataset_id)
        assert json.loads(rows[0]["qc_flags"]) == ["motion_ok", "snr_pass"]
        assert json.loads(rows[3]["qc_flags"]) == []


def test_sidecar_header_unit_conflict_emits_warning_without_converting(tmp_path: Path) -> None:
    csv_file = tmp_path / "conflict.csv"
    csv_file.write_text("id,TR (ms)\n001,2000\n002,2100\n", encoding="utf-8")
    sidecar = tmp_path / "conflict_sidecar.json"
    sidecar.write_text(
        json.dumps({"TR": {"Units": "s", "Description": "Conflicting sidecar unit"}}),
        encoding="utf-8",
    )

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_file(csv_file, sidecar_path=sidecar)
        tr = catalog.resolve_attribute(ds, "TR (ms)")
        assert tr.unit_hint == UnitHint(raw_unit="s", normalized_unit="s", source="sidecar")
        assert tr.description == "Conflicting sidecar unit"
        assert any("Unit conflict" in w and "ms" in w and "s" in w for w in tr.coercion_warnings)
        # Raw values must NOT be silently converted from ms to s.
        rows = catalog.fetch_rows(ds.dataset_id)
        assert [r[tr.column_name] for r in rows] == [2000, 2100]


def test_json_array_and_jsonl_ndjson_formats(tmp_path: Path) -> None:
    arr_path = tmp_path / "array.json"
    arr_path.write_text(
        json.dumps(
            [
                {"sample_id": "001", "val": 10, "meta": {"a": 1, "deep": {"k": "v"}}},
                {"sample_id": "002", "val": 20, "meta": {"a": 2, "deep": {"k": "w"}}},
            ]
        ),
        encoding="utf-8",
    )

    jsonl_path = tmp_path / "events.jsonl"
    jsonl_path.write_text(
        '{"event_id": "009", "score": 1.5}\n{"event_id": "010", "score": 2.5}\n',
        encoding="utf-8",
    )

    single_ndjson = tmp_path / "single.ndjson"
    single_ndjson.write_text('{"run_id": "007", "temp": 37.0}\n', encoding="utf-8")

    with FabricCatalog(":memory:") as catalog:
        (ds_arr,) = catalog.register_file(arr_path)
        assert ds_arr.row_count == 2
        assert catalog.resolve_attribute(ds_arr, "sample_id").sqlite_type == "TEXT"
        assert catalog.resolve_attribute(ds_arr, "meta.a").sqlite_type == "INTEGER"
        deep_attr = catalog.resolve_attribute(ds_arr, "meta.deep")
        assert deep_attr.logical_type == "json_nested"
        assert json.loads(catalog.fetch_rows(ds_arr.dataset_id)[0][deep_attr.column_name]) == {
            "k": "v"
        }

        (ds_jsonl,) = catalog.register_file(jsonl_path)
        assert ds_jsonl.row_count == 2
        assert catalog.resolve_attribute(ds_jsonl, "event_id").logical_type == "identifier"

        (ds_single,) = catalog.register_file(single_ndjson)
        assert ds_single.row_count == 1
        assert catalog.resolve_attribute(ds_single, "run_id").sqlite_type == "TEXT"


def test_xlsx_single_sheet_and_all_sheets() -> None:
    xlsx_path = FIXTURES_DIR / "clinical_cohort.xlsx"

    with FabricCatalog(":memory:") as catalog:
        # Single sheet by name.
        single = catalog.register_file(xlsx_path, sheet_name="demographics")
        assert len(single) == 1
        demo = single[0]
        assert demo.source_format == "xlsx"
        assert demo.sheet_name == "demographics"
        # Trailing blank rows and blank column trimmed -> 5 rows, 5 columns.
        assert demo.row_count == 5
        assert len(demo.attributes) == 5

        pid = catalog.resolve_attribute(demo, "participant_id")
        assert pid.sqlite_type == "TEXT"
        assert pid.logical_type == "identifier"
        assert pid.is_candidate_key is True
        assert [r["participant_id"] for r in catalog.fetch_rows(demo.dataset_id)] == [
            "0042",
            "0105",
            "0218",
            "0309",
            "0512",
        ]

        enrolled = catalog.resolve_attribute(demo, "enrolled_date")
        assert enrolled.logical_type == "temporal"
        assert enrolled.role == "temporal"

        score = catalog.resolve_attribute(demo, "baseline_score")
        assert score.n_zero == 1
        assert score.n_null == 1

        # Multi-sheet ingestion with all_sheets=True.
        multi = catalog.register_file(xlsx_path, all_sheets=True, name="cohort")
        assert len(multi) == 2
        assert [d.sheet_name for d in multi] == ["demographics", "biomarkers"]

        bio = multi[1]
        bio_pid = catalog.resolve_attribute(bio, "participant_id")
        # Repeated participant_id ("0042" appears twice) -> identifier, NOT candidate key.
        assert bio_pid.logical_type == "identifier"
        assert bio_pid.role == "identifier"
        assert bio_pid.is_candidate_key is False
        assert bio_pid.n_distinct == 4
        assert bio_pid.n_total == 5

        crp = catalog.resolve_attribute(bio, "crp [mg/L]")
        assert crp.unit_hint == UnitHint(raw_unit="mg/L", normalized_unit="mg/L", source="header")
        assert crp.n_zero == 1
        assert crp.n_null == 1


def test_tsv_weird_headers_mixed_tokens_and_zero_vs_null() -> None:
    tsv_path = FIXTURES_DIR / "sensor_edge_cases.tsv"

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_file(tsv_path)
        assert ds.source_format == "tsv"
        assert ds.row_count == 5

        # Leading-zero IDs preserved.
        sid = catalog.resolve_attribute(ds, "sensor_id")
        assert sid.sqlite_type == "TEXT"
        assert sid.logical_type == "identifier"
        assert sid.is_candidate_key is True

        # Weird column names with %, /, brackets, and embedded double quotes resolve cleanly.
        sig = catalog.resolve_attribute(ds, "Signal % (a/b)")
        assert sig.sqlite_type == "REAL"
        assert sig.n_zero == 1
        assert sig.n_null == 2
        assert sig.n_non_null == 3

        temp = catalog.resolve_attribute(ds, 'Temp "Probe" / C (degC)')
        assert temp.sqlite_type == "REAL"
        assert temp.unit_hint == UnitHint(raw_unit="degC", normalized_unit="degC", source="header")
        assert temp.n_null == 1

        # Mixed numeric + "<LOD" / "ND" MUST stay TEXT and keep tokens intact with warning.
        analyte = catalog.resolve_attribute(ds, "Analyte [ug/mL]")
        assert analyte.sqlite_type == "TEXT"
        assert analyte.logical_type == "text"
        assert analyte.role == "metadata"
        assert analyte.n_null == 0
        assert analyte.n_non_null == 5
        assert any("<LOD" in w and "Mixed numeric" in w for w in analyte.coercion_warnings)

        rows = catalog.fetch_rows(ds.dataset_id)
        assert [r[analyte.column_name] for r in rows] == ["1.2", "3.4", "<LOD", "5.1", "ND"]

        # Zero Count: 0 preserved as numeric zero, NA -> NULL.
        zcount = catalog.resolve_attribute(ds, "Zero Count")
        assert zcount.sqlite_type == "INTEGER"
        assert zcount.n_zero == 2
        assert zcount.n_null == 1
        assert zcount.n_non_null == 4


def test_utf8_bom_and_semicolon_csv(tmp_path: Path) -> None:
    bom_csv = tmp_path / "euro_export.csv"
    bom_csv.write_bytes(b"\xef\xbb\xbfsample_id;conc (mg/mL)\n0010;1.25\n0020;0.0\n")

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_file(bom_csv)
        assert catalog.resolve_attribute(ds, "sample_id").sqlite_type == "TEXT"
        conc = catalog.resolve_attribute(ds, "conc (mg/mL)")
        assert conc.sqlite_type == "REAL"
        assert conc.n_zero == 1
        assert conc.unit_hint.normalized_unit == "mg/mL"


def test_quote_ident_safety() -> None:
    assert quote_ident("plain") == '"plain"'
    assert quote_ident('weird "col" [1]') == '"weird ""col"" [1]"'
    assert quote_ident("select") == '"select"'
    with pytest.raises(ValueError):
        quote_ident("")
    with pytest.raises(ValueError):
        quote_ident("bad\x00name")


def test_catalog_persistence_pagination_and_view_registry(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.sqlite"
    csv_path = FIXTURES_DIR / "siemens_mri.csv"

    with FabricCatalog(db_path) as catalog:
        (ds1,) = catalog.register_file(csv_path)
        (ds2,) = catalog.register_file(csv_path)
        assert ds1.dataset_id == "siemens_mri"
        assert ds2.dataset_id == "siemens_mri_2"

        # Pagination via fetch_rows.
        page = catalog.fetch_rows(ds1.dataset_id, limit=2, offset=1)
        assert [r["subject_id"] for r in page] == ["0105", "0218"]
        tail = catalog.fetch_rows(ds1.dataset_id, offset=3)
        assert [r["subject_id"] for r in tail] == ["0309", "0411"]

        # Create an actual SQLite VIEW and test profile_relation_columns + register_view.
        view_sql = (
            'CREATE VIEW "view__high_tr" AS '
            'SELECT "subject_id", "tr_ms" AS "tr" FROM "raw__siemens_mri" WHERE "tr_ms" >= 2100'
        )
        with catalog.connection:
            catalog.connection.execute(view_sql)

        view_profiles = catalog.profile_relation_columns(
            "view__high_tr",
            "high_tr",
            [
                {"column_name": "subject_id", "original_name": "subject_id"},
                {
                    "column_name": "tr",
                    "original_name": "TR",
                    "unit_hint": UnitHint(raw_unit="ms", normalized_unit="ms", source="header"),
                    "role_override": "measure",
                },
            ],
        )
        assert view_profiles[0].sqlite_type == "TEXT"
        assert view_profiles[0].is_candidate_key is True
        assert view_profiles[1].sqlite_type == "INTEGER"
        assert view_profiles[1].role == "measure"
        assert view_profiles[1].numeric_summary is not None
        assert view_profiles[1].numeric_summary.min == pytest.approx(2100.0)

        descriptor = OrganizedViewDescriptor(
            target_id="high_tr",
            title="High TR Scans",
            kind="aligned_union",
            relation_name="view__high_tr",
            row_count=2,
            source_dataset_ids=(ds1.dataset_id,),
            identifiers=(view_profiles[0],),
            dimensions=(),
            measures=(view_profiles[1],),
            temporals=(),
            metadata_attributes=(),
            attribute_coverage={"tr": {ds1.dataset_id: 1.0}},
        )
        catalog.register_view("high_tr", "aligned_union", "view__high_tr", descriptor, view_sql)
        assert catalog.get_relation_name("high_tr") == "view__high_tr"
        assert len(catalog.fetch_rows("high_tr")) == 2

    # Re-open from disk and verify full metadata round-trip.
    with FabricCatalog(db_path) as reopened:
        assert [d.dataset_id for d in reopened.list_datasets()] == ["siemens_mri", "siemens_mri_2"]
        assert reopened.get_dataset("siemens_mri").row_count == 5
        assert [v.target_id for v in reopened.list_views()] == ["high_tr"]
        loaded_view = reopened.get_view_descriptor("high_tr")
        assert loaded_view.title == "High TR Scans"
        assert reopened.get_relation_name("siemens_mri") == "raw__siemens_mri"


def test_models_are_frozen_and_link_integrity_error_stores_diagnostics() -> None:
    unit = UnitHint(raw_unit="ms", normalized_unit="ms", source="header")
    with pytest.raises(ValidationError):
        unit.raw_unit = "s"  # type: ignore[misc]

    with pytest.raises(ValidationError):
        AttributeProfile(  # type: ignore[call-arg]
            attribute_id="a:b",
            dataset_id="a",
            original_name="b",
            column_name="b",
            sqlite_type="TEXT",
            logical_type="text",
            role="metadata",
            n_total=1,
            n_non_null=1,
            n_null=0,
            n_zero=0,
            n_distinct=1,
            null_ratio=0.0,
            uniqueness_ratio=1.0,
            is_candidate_key=False,
            unexpected_extra_field=True,
        )

    diag = LinkDiagnostics(
        left_id="ds_a",
        right_id="ds_b",
        cardinality="M:N",
        left_rows=10,
        right_rows=10,
        result_rows=40,
        left_matched_rows=10,
        left_unmatched_rows=0,
        left_coverage_ratio=1.0,
        right_distinct_keys=5,
        right_matched_keys=5,
        right_unmatched_keys=0,
        fan_out_detected=True,
        warnings=("Many-to-many join blocked",),
    )
    err = LinkIntegrityError("Fan-out detected", diagnostics=diag)
    assert err.diagnostics == diag
    assert "Fan-out" in str(err)


def test_error_cases_for_ingestion_and_catalog(tmp_path: Path) -> None:
    # Missing file and directory path.
    with pytest.raises(IngestionError):
        ingest_file(tmp_path / "does_not_exist.csv")
    with pytest.raises(IngestionError):
        ingest_file(tmp_path)

    # Unsupported extension.
    bad_ext = tmp_path / "notes.txt"
    bad_ext.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(bad_ext)

    # Empty CSV and corrupt CSV (unclosed quote, NUL byte, misaligned row).
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("   \n", encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(empty_csv)

    bad_quote = tmp_path / "bad_quote.csv"
    bad_quote.write_text('a,b\n"unclosed,2\n', encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(bad_quote)

    nul_csv = tmp_path / "nul.csv"
    nul_csv.write_bytes(b"a,b\n1\x00,2\n")
    with pytest.raises(IngestionError):
        ingest_file(nul_csv)

    ragged_csv = tmp_path / "ragged.csv"
    ragged_csv.write_text("a,b\n1,2,extra\n", encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(ragged_csv)

    # Corrupt JSON & empty JSON array.
    bad_json = tmp_path / "corrupt.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(bad_json)

    empty_json = tmp_path / "empty.json"
    empty_json.write_text("[]", encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(empty_json)

    # Corrupt XLSX, missing sheet, conflicting options, empty workbook.
    bad_xlsx = tmp_path / "corrupt.xlsx"
    bad_xlsx.write_bytes(b"not a zip workbook")
    with pytest.raises(IngestionError):
        ingest_file(bad_xlsx)

    empty_wb_path = tmp_path / "empty.xlsx"
    wb = openpyxl.Workbook()
    wb.save(empty_wb_path)
    wb.close()
    with pytest.raises(IngestionError):
        ingest_file(empty_wb_path)

    xlsx_path = FIXTURES_DIR / "clinical_cohort.xlsx"
    with pytest.raises(IngestionError):
        ingest_file(xlsx_path, sheet_name="nonexistent")
    with pytest.raises(IngestionError):
        ingest_file(xlsx_path, sheet_name="demographics", all_sheets=True)

    # Missing or invalid sidecar.
    with pytest.raises(IngestionError):
        ingest_file(FIXTURES_DIR / "siemens_mri.csv", sidecar_path=tmp_path / "missing.json")
    bad_sidecar = tmp_path / "bad_sidecar.json"
    bad_sidecar.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(IngestionError):
        ingest_file(FIXTURES_DIR / "siemens_mri.csv", sidecar_path=bad_sidecar)

    # CatalogNotFoundError cases.
    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_file(FIXTURES_DIR / "siemens_mri.csv")
        with pytest.raises(CatalogNotFoundError):
            catalog.get_dataset("missing_ds")
        with pytest.raises(CatalogNotFoundError):
            catalog.get_view_descriptor("missing_view")
        with pytest.raises(CatalogNotFoundError):
            catalog.get_relation_name("missing_target")
        with pytest.raises(CatalogNotFoundError):
            catalog.fetch_rows("missing_target")
        with pytest.raises(CatalogNotFoundError):
            catalog.resolve_attribute(ds, "nonexistent_column")
