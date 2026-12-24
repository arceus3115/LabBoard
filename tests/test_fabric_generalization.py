"""Tests for generalized profiling: dimensions, discrete/temporal axes, and censored assays."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from labboard_fabric import (
    AlignmentSpec,
    AttributeAlignmentItem,
    AttributeProfile,
    FabricCatalog,
    FabricWorkspace,
    UnitHint,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _csv_bytes(headers: list[str], rows: list[list[object]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def test_high_cardinality_categorical_dimensions_vs_identifiers_and_prose() -> None:
    # 142 Gapminder-style countries across 12 years = 1,704 rows (uniqueness = 0.0833).
    sample_names = [
        "Afghanistan",
        "Bosnia and Herzegovina",
        "Central African Republic",
        "Congo, Dem. Rep.",
        "United States",
    ]
    countries = sample_names + [f"Country_{i:03d}" for i in range(137)]
    assert len(countries) == 142
    years = list(range(1952, 2008, 5))
    assert len(years) == 12

    gap_rows: list[list[object]] = []
    for c_idx, country in enumerate(countries):
        continent = ("Asia", "Europe", "Africa", "Americas", "Oceania")[c_idx % 5]
        for year in years:
            gap_rows.append([country, continent, year, 45.0 + (year - 1952) * 0.4, 1000 + c_idx])

    payload = _csv_bytes(["country", "continent", "year", "lifeExp", "pop"], gap_rows)

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_bytes(payload, source_name="gapminder_synth.csv")
        assert ds.row_count == 1704

        country_attr = catalog.resolve_attribute(ds, "country")
        assert country_attr.sqlite_type == "TEXT"
        assert country_attr.logical_type == "categorical"
        assert country_attr.role == "dimension"
        assert country_attr.n_distinct == 142
        assert country_attr.is_candidate_key is False
        assert country_attr.is_discrete_groupable is True

        continent_attr = catalog.resolve_attribute(ds, "continent")
        assert continent_attr.logical_type == "categorical"
        assert continent_attr.role == "dimension"
        assert continent_attr.is_discrete_groupable is True

        year_attr = catalog.resolve_attribute(ds, "year")
        assert year_attr.sqlite_type == "INTEGER"
        assert year_attr.logical_type == "integer"
        assert year_attr.role == "measure"
        assert year_attr.numeric_summary is not None
        assert year_attr.is_temporal_axis is True
        assert year_attr.is_discrete_groupable is True

        pop_attr = catalog.resolve_attribute(ds, "pop")
        assert pop_attr.role == "measure"
        assert pop_attr.is_discrete_groupable is False
        assert pop_attr.is_temporal_axis is False


def test_50_states_96_wells_unique_ids_and_prose_boundaries() -> None:
    # 50 states repeated 4x (200 rows), 96 well positions repeated 3x (288 rows).
    states = [f"State_{i:02d}" for i in range(50)]
    wells = [f"{row_ch}{col_no:02d}" for row_ch in "ABCDEFGH" for col_no in range(1, 13)]
    assert len(wells) == 96

    rows: list[list[object]] = []
    long_note_a = (
        "Patient reported mild dizziness during acquisition and requested a five minute break."
    )
    long_note_b = "Baseline anatomical sequence completed without visible motion artifact or drift."
    for i in range(288):
        rows.append(
            [
                f"{i + 1:04d}",  # leading-zero unique ID
                f"RUN-{i + 1:04d}",  # compact alphanumeric unique code
                states[i % 50],  # 50 distinct compact labels (uniqueness = 50/288 = 0.174)
                wells[i % 96],  # 96 distinct plate well coordinates (uniqueness = 96/288 = 0.333)
                long_note_a if i % 2 == 0 else long_note_b,  # repeated long prose
                f"Line one\nLine two {i % 3}",  # repeated multiline text
                f"wordlabel_{i}" if i < 260 else "wordlabel_0",  # > 0.85 uniqueness ratio
            ]
        )

    payload = _csv_bytes(
        [
            "record_id",
            "acquisition_tag",
            "state",
            "plate_well",
            "clinical_notes",
            "multiline_log",
            "near_unique_words",
        ],
        rows,
    )

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_bytes(payload, source_name="plate_and_states.csv")

        rec_id = catalog.resolve_attribute(ds, "record_id")
        assert rec_id.logical_type == "identifier"
        assert rec_id.role == "identifier"
        assert rec_id.is_candidate_key is True
        assert rec_id.is_discrete_groupable is False

        acq_tag = catalog.resolve_attribute(ds, "acquisition_tag")
        assert acq_tag.logical_type == "identifier"
        assert acq_tag.role == "identifier"
        assert acq_tag.is_candidate_key is True

        state = catalog.resolve_attribute(ds, "state")
        assert state.logical_type == "categorical"
        assert state.role == "dimension"
        assert state.n_distinct == 50
        assert state.is_discrete_groupable is True

        well = catalog.resolve_attribute(ds, "plate_well")
        assert well.logical_type == "categorical"
        assert well.role == "dimension"
        assert well.n_distinct == 96
        assert well.is_discrete_groupable is True

        notes = catalog.resolve_attribute(ds, "clinical_notes")
        assert notes.logical_type == "text"
        assert notes.role == "metadata"
        assert notes.is_discrete_groupable is False

        multiline = catalog.resolve_attribute(ds, "multiline_log")
        assert multiline.logical_type == "text"
        assert multiline.role == "metadata"

        near_unique = catalog.resolve_attribute(ds, "near_unique_words")
        assert near_unique.uniqueness_ratio > 0.85
        assert near_unique.logical_type == "text"
        assert near_unique.role == "metadata"


def test_discrete_integer_groupability_preserves_measure_role_and_summary() -> None:
    rows: list[list[object]] = []
    for i in range(60):
        rows.append(
            [
                f"W{i:03d}",
                3 + (i % 6),  # quality: 6 distinct integers (3..8), repeated 10x each
                1 + (i % 3),  # visit: 3 distinct integers
                100 + i,  # high_card_int: 60 distinct integers (n_distinct > 15)
                (0.5, 1.0, 2.0)[i % 3],  # float dose (not integer)
                "true" if i % 2 == 0 else "false",
                "red" if i % 2 == 0 else "white",
                12.5 + (i % 7) * 0.3,
            ]
        )

    payload = _csv_bytes(
        [
            "wine_id",
            "quality",
            "visit",
            "batch_rank",
            "dose_mg",
            "passed_qc",
            "wine_type",
            "alcohol",
        ],
        rows,
    )

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_bytes(payload, source_name="wine_synth.csv")

        quality = catalog.resolve_attribute(ds, "quality")
        assert quality.sqlite_type == "INTEGER"
        assert quality.logical_type == "integer"
        assert quality.role == "measure"
        assert quality.numeric_summary is not None
        assert quality.numeric_summary.min == pytest.approx(3.0)
        assert quality.numeric_summary.max == pytest.approx(8.0)
        assert quality.is_discrete_groupable is True
        assert quality.is_temporal_axis is False

        visit = catalog.resolve_attribute(ds, "visit")
        assert visit.role == "measure"
        assert visit.is_discrete_groupable is True

        batch_rank = catalog.resolve_attribute(ds, "batch_rank")
        assert batch_rank.role == "measure"
        assert batch_rank.is_discrete_groupable is False

        dose = catalog.resolve_attribute(ds, "dose_mg")
        assert dose.sqlite_type == "REAL"
        assert dose.is_discrete_groupable is False

        passed = catalog.resolve_attribute(ds, "passed_qc")
        assert passed.logical_type == "boolean"
        assert passed.is_discrete_groupable is True

        wine_type = catalog.resolve_attribute(ds, "wine_type")
        assert wine_type.role == "dimension"
        assert wine_type.is_discrete_groupable is True

        # Non-repeated integer table (n_non_null == n_distinct == 4) is NOT discrete groupable.
        non_rep = _csv_bytes(["grade", "val"], [[3, 1.0], [4, 2.0], [5, 3.0], [6, 4.0]])
        (ds_nr,) = catalog.register_bytes(non_rep, source_name="non_repeated.csv")
        assert catalog.resolve_attribute(ds_nr, "grade").is_discrete_groupable is False


def test_temporal_axis_detection_and_false_positive_guards() -> None:
    rows = [
        [
            "2025-01-01",
            2007,
            2021,
            1,
            0.0,
            10,
            0.5,
            2,
            1.0,
            15,
            3,
            34,
            2000,
            2.0,
            0.03,
            1.5,
            37.0,
            1.96,
        ],
        [
            "2025-01-02",
            2008,
            2022,
            2,
            30.0,
            20,
            1.0,
            4,
            2.0,
            30,
            7,
            41,
            2100,
            2.1,
            0.035,
            2.0,
            37.2,
            2.15,
        ],
        [
            "2025-01-03",
            2009,
            2023,
            3,
            60.0,
            30,
            1.5,
            6,
            3.0,
            45,
            14,
            52,
            2200,
            2.2,
            0.04,
            2.5,
            36.8,
            -1.42,
        ],
    ]
    headers = [
        "scan_date",
        "year",
        "study_yr",
        "year_index",
        "elapsed_time (s)",
        "t (ms)",
        "timepoint (h)",
        "incubation (h)",
        "follow_up (years)",
        "time_min",
        "day",
        "age (years)",
        "TR (ms)",
        "acq.tr",
        "acq.te",
        "step_size (mm)",
        "day_temp (degC)",
        "t",
    ]
    sidecar = {
        "acq.tr": {"Units": "s", "Description": "Repetition time"},
        "acq.te": {"Units": "ms", "Description": "Echo time"},
    }
    payload = _csv_bytes(headers, rows)

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_bytes(
            payload, source_name="temporal_matrix.csv", sidecar_data=sidecar
        )

        # True temporal axes (keeping role="measure" for numeric columns).
        assert catalog.resolve_attribute(ds, "scan_date").is_temporal_axis is True
        assert catalog.resolve_attribute(ds, "scan_date").role == "temporal"

        for col_ref in (
            "year",
            "study_yr",
            "elapsed_time (s)",
            "t (ms)",
            "timepoint (h)",
            "incubation (h)",
            "follow_up (years)",
            "time_min",
            "day",
        ):
            attr = catalog.resolve_attribute(ds, col_ref)
            assert attr.role == "measure", f"Expected role='measure' for {col_ref}"
            assert attr.is_temporal_axis is True, f"Expected is_temporal_axis=True for {col_ref}"

        # False-positive guards: must NOT be marked is_temporal_axis=True.
        for col_ref in (
            "year_index",  # values 1..3 outside 1800..2200
            "age (years)",  # demographic age
            "TR (ms)",  # MRI repetition time
            "acq.tr",  # MRI repetition time (sidecar s)
            "acq.te",  # MRI echo time (sidecar ms)
            "step_size (mm)",  # non-temporal unit mm
            "day_temp (degC)",  # non-temporal unit degC
            "t",  # bare t-statistic with no time unit
        ):
            attr = catalog.resolve_attribute(ds, col_ref)
            assert attr.is_temporal_axis is False, f"Unexpected is_temporal_axis=True for {col_ref}"


def test_censored_numeric_summary_preserves_raw_text_and_warnings() -> None:
    # 1. Existing fixture sensor_edge_cases.tsv: Analyte [ug/mL] has 3 floats + "<LOD", "ND".
    with FabricCatalog(":memory:") as catalog:
        (sensor,) = catalog.register_file(FIXTURES_DIR / "sensor_edge_cases.tsv")
        analyte = catalog.resolve_attribute(sensor, "Analyte [ug/mL]")
        assert analyte.sqlite_type == "TEXT"
        assert analyte.logical_type == "text"
        assert analyte.role == "metadata"
        assert analyte.numeric_summary is None
        assert any("<LOD" in w and "Mixed numeric" in w for w in analyte.coercion_warnings)
        assert analyte.n_censored == 2
        assert analyte.censored_numeric_summary is not None

        expected = np.array([1.2, 3.4, 5.1], dtype=np.float64)
        assert analyte.censored_numeric_summary.min == pytest.approx(float(np.min(expected)))
        assert analyte.censored_numeric_summary.p25 == pytest.approx(
            float(np.percentile(expected, 25))
        )
        assert analyte.censored_numeric_summary.median == pytest.approx(
            float(np.percentile(expected, 50))
        )
        assert analyte.censored_numeric_summary.mean == pytest.approx(float(np.mean(expected)))
        assert analyte.censored_numeric_summary.p75 == pytest.approx(
            float(np.percentile(expected, 75))
        )
        assert analyte.censored_numeric_summary.max == pytest.approx(float(np.max(expected)))
        assert analyte.censored_numeric_summary.stddev == pytest.approx(
            float(np.std(expected, ddof=1))
        )

        # Raw SQLite storage remains completely untouched.
        rows = catalog.fetch_rows(sensor.dataset_id)
        assert [r[analyte.column_name] for r in rows] == ["1.2", "3.4", "<LOD", "5.1", "ND"]

    # 2. Thresholds, zero counting, NULL separation, and diverse censoring tokens.
    assay_payload = _csv_bytes(
        [
            "sample_id",
            "assay_full [mg/l]",
            "assay_half",
            "assay_below_half",
            "assay_one_num",
        ],
        [
            ["0001", "0.0", "1.0", "1.0", "1.5"],
            ["0002", "0.45", "3.0", "2.0", "<LOD"],
            ["0003", "<0.05", "<LOD", "alpha", "NA"],
            ["0004", "BLOQ", "ND", "beta", ""],
            ["0005", "1.20", "NA", "gamma", "NA"],
            ["0006", ">ULOQ", "", "NA", "NA"],
            ["0007", "0.80", "NA", "NA", "NA"],
            ["0008", "NA", "NA", "NA", "NA"],
        ],
    )

    with FabricCatalog(":memory:") as catalog:
        (ds,) = catalog.register_bytes(assay_payload, source_name="censored_edges.csv")

        full = catalog.resolve_attribute(ds, "assay_full [mg/l]")
        assert full.sqlite_type == "TEXT"
        assert full.unit_hint == UnitHint(raw_unit="mg/l", normalized_unit="mg/L", source="header")
        assert full.n_null == 1
        assert full.n_non_null == 7
        assert full.n_zero == 1  # "0.0" counted accurately alongside censored tokens
        assert full.n_censored == 3  # "<0.05", "BLOQ", ">ULOQ"
        assert full.numeric_summary is None
        assert full.censored_numeric_summary is not None
        assert full.censored_numeric_summary.min == pytest.approx(0.0)
        assert full.censored_numeric_summary.max == pytest.approx(1.20)
        assert full.censored_numeric_summary.mean == pytest.approx(np.mean([0.0, 0.45, 1.20, 0.80]))
        assert any("Mixed numeric" in w for w in full.coercion_warnings)

        # Exactly 50% finite numeric (2 numeric, 2 censored, 4 NULL) -> computed!
        half = catalog.resolve_attribute(ds, "assay_half")
        assert half.sqlite_type == "TEXT"
        assert half.n_non_null == 4
        assert half.n_censored == 2
        assert half.censored_numeric_summary is not None
        assert half.censored_numeric_summary.mean == pytest.approx(2.0)

        # Below 50% numeric (2 numeric, 3 non-numeric = 40%) -> suppressed.
        below = catalog.resolve_attribute(ds, "assay_below_half")
        assert below.sqlite_type == "TEXT"
        assert below.n_censored == 0
        assert below.censored_numeric_summary is None
        assert any("Mixed numeric" in w for w in below.coercion_warnings)

        # Only 1 finite numeric value -> suppressed (requires >= 2 numeric values).
        one_num = catalog.resolve_attribute(ds, "assay_one_num")
        assert one_num.sqlite_type == "TEXT"
        assert one_num.n_censored == 0
        assert one_num.censored_numeric_summary is None


def test_censored_numeric_summary_works_on_aligned_views() -> None:
    ds_a_bytes = _csv_bytes(
        ["subject_id", "crp [mg/L]"],
        [["0001", 1.2], ["0002", 3.4], ["0003", 5.6]],
    )
    ds_b_bytes = _csv_bytes(
        ["subject_id", "crp [mg/l]"],
        [["0004", "<LOD"], ["0005", "ND"]],
    )
    with FabricWorkspace(":memory:") as ws:
        (ds_a,) = ws.add_dataset_bytes(ds_a_bytes, source_name="lab_a.csv")
        (ds_b,) = ws.add_dataset_bytes(ds_b_bytes, source_name="lab_b.csv")

        view = ws.create_aligned_view(
            AlignmentSpec(
                view_id="combined_crp",
                title="Combined CRP",
                dataset_ids=(ds_a.dataset_id, ds_b.dataset_id),
                aligned_attributes=(
                    AttributeAlignmentItem(
                        concept_name="subject_id",
                        sources={ds_a.dataset_id: "subject_id", ds_b.dataset_id: "subject_id"},
                    ),
                    AttributeAlignmentItem(
                        concept_name="crp",
                        sources={ds_a.dataset_id: "crp [mg/L]", ds_b.dataset_id: "crp [mg/l]"},
                    ),
                ),
            )
        )
        crp = next(a for a in view.metadata_attributes if a.column_name == "crp")
        assert crp.sqlite_type == "TEXT"
        assert crp.unit_hint.normalized_unit == "mg/L"
        assert crp.n_censored == 2
        assert crp.censored_numeric_summary is not None
        assert crp.censored_numeric_summary.mean == pytest.approx(np.mean([1.2, 3.4, 5.6]))


def test_attribute_profile_defaults_and_strict_frozen_contract() -> None:
    legacy_profile = AttributeProfile(
        attribute_id="ds:col",
        dataset_id="ds",
        original_name="col",
        column_name="col",
        sqlite_type="INTEGER",
        logical_type="integer",
        role="measure",
        n_total=10,
        n_non_null=10,
        n_null=0,
        n_zero=0,
        n_distinct=5,
        null_ratio=0.0,
        uniqueness_ratio=0.5,
        is_candidate_key=False,
    )
    assert legacy_profile.is_discrete_groupable is False
    assert legacy_profile.is_temporal_axis is False
    assert legacy_profile.n_censored == 0
    assert legacy_profile.censored_numeric_summary is None

    with pytest.raises(ValidationError):
        legacy_profile.is_temporal_axis = True  # type: ignore[misc]
