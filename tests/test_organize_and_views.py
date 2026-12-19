"""Tests for attribute alignment, entity linking, dashboard descriptors, and workspace."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from labboard_fabric import (
    AlignmentSpec,
    AttributeAlignmentItem,
    CatalogNotFoundError,
    EntityLinkSpec,
    FabricWorkspace,
    LinkIntegrityError,
    SchemaAlignmentError,
    UnitConflictError,
    create_aligned_view,
    create_linked_view,
    describe_for_dashboard,
    preview_entity_link,
    suggest_attribute_alignments,
    suggest_entity_links,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _bucket_names(descriptor) -> dict[str, set[str]]:
    return {
        "identifiers": {a.column_name for a in descriptor.identifiers},
        "dimensions": {a.column_name for a in descriptor.dimensions},
        "measures": {a.column_name for a in descriptor.measures},
        "temporals": {a.column_name for a in descriptor.temporals},
        "metadata_attributes": {a.column_name for a in descriptor.metadata_attributes},
    }


def test_advisory_suggestions_on_synthetic_fixtures_are_non_mutating() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (ge,) = ws.add_dataset(
            FIXTURES_DIR / "ge_mri.json",
            sidecar_path=FIXTURES_DIR / "ge_mri_sidecar.json",
        )
        demo, bio = ws.add_dataset(
            FIXTURES_DIR / "clinical_cohort.xlsx",
            all_sheets=True,
            name="clinical",
        )

        align_suggestions = ws.suggest_attribute_alignments([siemens.dataset_id, ge.dataset_id])
        assert align_suggestions
        # Sorted descending by similarity_score.
        scores = [s.similarity_score for s in align_suggestions]
        assert scores == sorted(scores, reverse=True)

        by_pair = {(s.left_attribute, s.right_attribute): s for s in align_suggestions}
        assert ("scan_date", "scan_date") in by_pair
        assert ("site", "site") in by_pair
        assert ("hippocampus_vol_mm3", "hippocampal_volume") in by_pair
        assert by_pair[("hippocampus_vol_mm3", "hippocampal_volume")].unit_compatible is True
        assert ("subject_id", "subject_code") in by_pair
        assert ("tr_ms", "acq_tr") in by_pair
        assert by_pair[("tr_ms", "acq_tr")].unit_compatible is False
        assert any("ms" in r and "s" in r for r in by_pair[("tr_ms", "acq_tr")].rationale)
        # Incompatible types (boolean vs json_nested) must not be suggested.
        assert ("qc_passed", "qc_flags") not in by_pair

        link_suggestions = ws.suggest_entity_links(
            [siemens.dataset_id, demo.dataset_id, bio.dataset_id]
        )
        assert link_suggestions
        link_by_pair = {
            (s.left_id, s.left_key, s.right_id, s.right_key): s for s in link_suggestions
        }
        siemens_demo = link_by_pair[
            (siemens.dataset_id, "subject_id", demo.dataset_id, "participant_id")
        ]
        assert siemens_demo.exact_overlap_ratio == pytest.approx(0.8)
        assert siemens_demo.requires_normalization is False
        assert siemens_demo.estimated_cardinality == "1:1"

        siemens_bio = link_by_pair[
            (siemens.dataset_id, "subject_id", bio.dataset_id, "participant_id")
        ]
        assert siemens_bio.exact_overlap_ratio == pytest.approx(1.0)
        assert siemens_bio.estimated_cardinality == "1:N"

        # Advisory helpers must NEVER mutate catalog state.
        assert ws.list_views() == []


def test_unit_conflict_rejected_and_explicit_override_preserves_raw_values() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (ge,) = ws.add_dataset(
            FIXTURES_DIR / "ge_mri.json",
            sidecar_path=FIXTURES_DIR / "ge_mri_sidecar.json",
        )

        conflicting_spec = AlignmentSpec(
            view_id="mri_tr_conflict",
            title="Conflicting TR Units",
            dataset_ids=(siemens.dataset_id, ge.dataset_id),
            aligned_attributes=(
                AttributeAlignmentItem(
                    concept_name="subject",
                    sources={siemens.dataset_id: "subject_id", ge.dataset_id: "subject_code"},
                ),
                AttributeAlignmentItem(
                    concept_name="repetition_time",
                    sources={siemens.dataset_id: "TR (ms)", ge.dataset_id: "acq.tr"},
                ),
            ),
        )
        with pytest.raises(UnitConflictError, match="ms.*s|s.*ms"):
            ws.create_aligned_view(conflicting_spec)

        # Failed alignment must not leave a stray SQLite view or catalog record.
        assert ws.list_views() == []
        stray = ws.catalog.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='view' AND name='view__mri_tr_conflict'"
        ).fetchone()
        assert stray is None

        # Explicit allow_unit_mismatch=True succeeds with warning and ZERO silent unit conversion.
        override_spec = AlignmentSpec(
            view_id="mri_tr_override",
            title="Allowed TR Unit Override",
            dataset_ids=(siemens.dataset_id, ge.dataset_id),
            aligned_attributes=(
                AttributeAlignmentItem(
                    concept_name="subject",
                    sources={siemens.dataset_id: "subject_id", ge.dataset_id: "subject_code"},
                ),
                AttributeAlignmentItem(
                    concept_name="repetition_time",
                    sources={siemens.dataset_id: "TR (ms)", ge.dataset_id: "acq.tr"},
                    allow_unit_mismatch=True,
                ),
                AttributeAlignmentItem(
                    concept_name="hippocampal_volume",
                    sources={
                        siemens.dataset_id: "hippocampus_vol [mm3]",
                        ge.dataset_id: "hippocampal_volume",
                    },
                ),
            ),
        )
        desc = ws.create_aligned_view(override_spec)
        assert desc.kind == "aligned_union"
        assert desc.row_count == 9
        assert any("repetition_time" in w and "ms" in w and "s" in w for w in desc.warnings)

        measures_by_name = {m.column_name: m for m in desc.measures}
        assert measures_by_name["repetition_time"].unit_hint.normalized_unit is None
        assert measures_by_name["hippocampal_volume"].unit_hint.normalized_unit == "mm3"

        rows = ws.query_rows("mri_tr_override", limit=50)
        siemens_trs = [
            r["repetition_time"] for r in rows if r["_lb_dataset_id"] == siemens.dataset_id
        ]
        ge_trs = [r["repetition_time"] for r in rows if r["_lb_dataset_id"] == ge.dataset_id]
        assert siemens_trs == [2000, 2100, 2000, 2200, 2000]
        assert ge_trs == [2.0, 2.1, 2.0, 2.2]


def test_aligned_view_machine_exclusive_attributes_coverage_and_disambiguation(
    tmp_path: Path,
) -> None:
    siemens_csv = tmp_path / "siemens.csv"
    siemens_csv.write_text(
        "subject_id,site,hipp_vol [mm3],coil_channels,scanner_note,region\n"
        "0042,SiteA,3520.5,32,S-note-1,left\n"
        "0105,SiteA,3410.0,32,S-note-2,right\n"
        "0218,SiteB,NA,64,S-note-3,left\n",
        encoding="utf-8",
    )
    ge_json = tmp_path / "ge.json"
    ge_json.write_text(
        json.dumps(
            [
                {
                    "participant_code": "0309",
                    "site": "SiteC",
                    "hippocampal_volume": 3600.0,
                    "sar_w_kg": 1.45,
                    "scanner_note": "G-note-1",
                },
                {
                    "participant_code": "0512",
                    "site": "SiteC",
                    "hippocampal_volume": 3490.0,
                    "sar_w_kg": 1.62,
                    "scanner_note": "G-note-2",
                },
            ]
        ),
        encoding="utf-8",
    )
    ge_sidecar = tmp_path / "ge_sidecar.json"
    ge_sidecar.write_text(
        json.dumps({"hippocampal_volume": {"Units": "mm³", "Description": "Hippocampus volume"}}),
        encoding="utf-8",
    )

    with FabricWorkspace(":memory:") as ws:
        (s_ds,) = ws.add_dataset(siemens_csv, name="siemens")
        (g_ds,) = ws.add_dataset(ge_json, name="ge", sidecar_path=ge_sidecar)

        spec = AlignmentSpec(
            view_id="multi_scanner_mri",
            title="Multi-Scanner MRI Union",
            dataset_ids=(s_ds.dataset_id, g_ds.dataset_id),
            aligned_attributes=(
                AttributeAlignmentItem(
                    concept_name="subject_id",
                    sources={s_ds.dataset_id: "subject_id", g_ds.dataset_id: "participant_code"},
                ),
                AttributeAlignmentItem(
                    concept_name="region",
                    sources={s_ds.dataset_id: "site", g_ds.dataset_id: "site"},
                ),
                AttributeAlignmentItem(
                    concept_name="hippocampal_volume",
                    sources={
                        s_ds.dataset_id: "hipp_vol [mm3]",
                        g_ds.dataset_id: "hippocampal_volume",
                    },
                ),
            ),
            include_unmapped_attributes=True,
        )
        desc = ws.create_aligned_view(spec)
        assert desc.row_count == 5
        assert desc.source_dataset_ids == (s_ds.dataset_id, g_ds.dataset_id)

        # Machine-exclusive columns preserved with exact 1.0 vs 0.0 per-dataset coverage.
        assert desc.attribute_coverage["coil_channels"] == {
            s_ds.dataset_id: pytest.approx(1.0),
            g_ds.dataset_id: pytest.approx(0.0),
        }
        assert desc.attribute_coverage["sar_w_kg"] == {
            s_ds.dataset_id: pytest.approx(0.0),
            g_ds.dataset_id: pytest.approx(1.0),
        }
        assert desc.attribute_coverage["hippocampal_volume"] == {
            s_ds.dataset_id: pytest.approx(2 / 3),
            g_ds.dataset_id: pytest.approx(1.0),
        }

        # Colliding unmapped columns across datasets and with aligned concept disambiguated.
        assert "siemens__scanner_note" in desc.attribute_coverage
        assert "ge__scanner_note" in desc.attribute_coverage
        assert "siemens__region" in desc.attribute_coverage
        assert desc.attribute_coverage["siemens__scanner_note"] == {
            s_ds.dataset_id: pytest.approx(1.0),
            g_ds.dataset_id: pytest.approx(0.0),
        }
        assert desc.attribute_coverage["ge__scanner_note"] == {
            s_ds.dataset_id: pytest.approx(0.0),
            g_ds.dataset_id: pytest.approx(1.0),
        }

        # Provenance columns _lb_dataset_id, _lb_dataset_name, _lb_source_row emitted on rows.
        rows = ws.query_rows("multi_scanner_mri", limit=20)
        assert len(rows) == 5
        assert [r["_lb_dataset_id"] for r in rows] == ["siemens", "siemens", "siemens", "ge", "ge"]
        assert [r["_lb_dataset_name"] for r in rows] == [
            "siemens",
            "siemens",
            "siemens",
            "ge",
            "ge",
        ]
        assert [r["_lb_source_row"] for r in rows] == [1, 2, 3, 1, 2]
        assert [r["coil_channels"] for r in rows] == [32, 32, 64, None, None]
        assert [r["sar_w_kg"] for r in rows] == [None, None, None, 1.45, 1.62]

        # include_unmapped_attributes=False drops unmapped machine-exclusive columns.
        aligned_only_spec = AlignmentSpec(
            view_id="multi_scanner_aligned_only",
            title="Aligned Columns Only",
            dataset_ids=(s_ds.dataset_id, g_ds.dataset_id),
            aligned_attributes=spec.aligned_attributes,
            include_unmapped_attributes=False,
        )
        compact_desc = ws.create_aligned_view(aligned_only_spec)
        assert set(compact_desc.attribute_coverage.keys()) == {
            "subject_id",
            "region",
            "hippocampal_volume",
        }


def test_end_to_end_aligned_mri_linked_to_clinical_cohort_and_dashboard_descriptor() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (ge,) = ws.add_dataset(
            FIXTURES_DIR / "ge_mri.json",
            sidecar_path=FIXTURES_DIR / "ge_mri_sidecar.json",
        )
        demo, bio = ws.add_dataset(
            FIXTURES_DIR / "clinical_cohort.xlsx",
            all_sheets=True,
            name="clinical",
        )

        mri_view = ws.create_aligned_view(
            AlignmentSpec(
                view_id="aligned_mri",
                title="Aligned Multi-Site MRI",
                dataset_ids=(siemens.dataset_id, ge.dataset_id),
                aligned_attributes=(
                    AttributeAlignmentItem(
                        concept_name="subject_id",
                        sources={siemens.dataset_id: "subject_id", ge.dataset_id: "subject_code"},
                    ),
                    AttributeAlignmentItem(
                        concept_name="scan_date",
                        sources={siemens.dataset_id: "scan_date", ge.dataset_id: "scan_date"},
                    ),
                    AttributeAlignmentItem(
                        concept_name="site",
                        sources={siemens.dataset_id: "site", ge.dataset_id: "site"},
                    ),
                    AttributeAlignmentItem(
                        concept_name="hippocampal_volume",
                        sources={
                            siemens.dataset_id: "hippocampus_vol [mm3]",
                            ge.dataset_id: "hippocampal_volume",
                        },
                    ),
                ),
            )
        )

        # LEFT JOIN Aligned MRI View <-> Clinical Demographics.
        left_spec = EntityLinkSpec(
            view_id="mri_with_clinical_left",
            title="MRI + Clinical Demographics (LEFT)",
            left_id=mri_view.target_id,
            right_id=demo.dataset_id,
            left_keys=("subject_id",),
            right_keys=("participant_id",),
            join_type="left",
            normalize_keys=True,
        )
        left_diag = ws.preview_entity_link(left_spec)
        assert left_diag.cardinality == "1:1"
        assert left_diag.left_rows == 9
        assert left_diag.right_rows == 5
        assert left_diag.left_matched_rows == 4
        assert left_diag.left_unmatched_rows == 5
        assert left_diag.left_coverage_ratio == pytest.approx(4 / 9)
        assert left_diag.result_rows == 9
        assert left_diag.right_distinct_keys == 5
        assert left_diag.right_matched_keys == 4
        assert left_diag.right_unmatched_keys == 1
        assert left_diag.sample_unmatched_right_keys == ("0512",)
        assert "0411" in left_diag.sample_unmatched_left_keys
        assert "sub-0042" in left_diag.sample_unmatched_left_keys
        assert left_diag.fan_out_detected is False

        left_linked = ws.create_linked_view(left_spec)
        assert left_linked.kind == "entity_link"
        assert left_linked.row_count == 9
        assert left_linked.link_diagnostics == left_diag
        assert left_linked.source_dataset_ids == (
            siemens.dataset_id,
            ge.dataset_id,
            demo.dataset_id,
        )
        # Siemens had 4/5 matched with demographics, GE had 0/4 due to SUB- prefix.
        assert left_linked.attribute_coverage["cohort"][siemens.dataset_id] == pytest.approx(0.8)
        assert left_linked.attribute_coverage["cohort"][ge.dataset_id] == pytest.approx(0.0)

        # INNER JOIN Aligned MRI View <-> Clinical Demographics.
        inner_spec = EntityLinkSpec(
            view_id="mri_with_clinical_inner",
            title="MRI + Clinical Demographics (INNER)",
            left_id=mri_view.target_id,
            right_id=demo.dataset_id,
            left_keys=("subject_id",),
            right_keys=("participant_id",),
            join_type="inner",
            normalize_keys=True,
        )
        inner_linked = ws.create_linked_view(inner_spec)
        assert inner_linked.row_count == 4
        assert inner_linked.link_diagnostics is not None
        assert inner_linked.link_diagnostics.result_rows == 4

        # 1:N join (Siemens MRI <-> longitudinal Biomarkers) detects fan-out and allows view.
        one_to_many_spec = EntityLinkSpec(
            view_id="siemens_with_biomarkers",
            title="Siemens MRI + Longitudinal Biomarkers",
            left_id=siemens.dataset_id,
            right_id=bio.dataset_id,
            left_keys=("subject_id",),
            right_keys=("participant_id",),
            join_type="left",
        )
        bio_view = ws.create_linked_view(one_to_many_spec)
        assert bio_view.link_diagnostics is not None
        assert bio_view.link_diagnostics.cardinality == "1:N"
        assert bio_view.link_diagnostics.fan_out_detected is True
        assert bio_view.link_diagnostics.result_rows == 6
        assert bio_view.row_count == 6
        assert any("fan-out" in w.lower() for w in bio_view.warnings)

        # Uniform describe_for_dashboard on raw dataset, aligned view, and linked view.
        raw_desc = ws.describe_for_dashboard(siemens.dataset_id)
        aligned_desc = ws.describe_for_dashboard(mri_view.target_id)
        linked_desc = ws.describe_for_dashboard(left_linked.target_id)

        assert raw_desc.kind == "dataset"
        assert raw_desc.row_count == 5
        raw_buckets = _bucket_names(raw_desc)
        assert "subject_id" in raw_buckets["identifiers"]
        assert {"site", "qc_passed"} <= raw_buckets["dimensions"]
        assert {"tr_ms", "hippocampus_vol_mm3"} <= raw_buckets["measures"]
        assert "scan_date" in raw_buckets["temporals"]
        assert "notes" in raw_buckets["metadata_attributes"]
        assert raw_desc.attribute_coverage["hippocampus_vol_mm3"] == {
            siemens.dataset_id: pytest.approx(0.8)
        }

        assert aligned_desc.kind == "aligned_union"
        assert aligned_desc == mri_view
        aligned_buckets = _bucket_names(aligned_desc)
        assert "subject_id" in aligned_buckets["identifiers"]
        assert "site" in aligned_buckets["dimensions"]
        assert "hippocampal_volume" in aligned_buckets["measures"]
        assert "scan_date" in aligned_buckets["temporals"]
        assert "qc_flags" in aligned_buckets["metadata_attributes"]

        assert linked_desc.kind == "entity_link"
        assert linked_desc == left_linked
        linked_buckets = _bucket_names(linked_desc)
        assert {"subject_id", "participant_id"} <= linked_buckets["identifiers"]
        assert {"site", "cohort"} <= linked_buckets["dimensions"]
        assert {"hippocampal_volume", "age_years", "baseline_score"} <= linked_buckets["measures"]
        assert {"scan_date", "enrolled_date"} <= linked_buckets["temporals"]
        assert "qc_flags" in linked_buckets["metadata_attributes"]


def test_key_normalization_and_right_column_prefixing(tmp_path: Path) -> None:
    left_csv = tmp_path / "left_messy.csv"
    left_csv.write_text(
        "sample_code,site,value\n"
        '" sub-01 ",LabA,10.5\n'
        '" sub-02 ",LabB,20.0\n'
        '" sub-03 ",LabA,30.0\n',
        encoding="utf-8",
    )
    right_csv = tmp_path / "right_clean.csv"
    right_csv.write_text(
        "sample_code,site,group_label\nSUB-01,ClinicX,Treatment\nSUB-02,ClinicY,Control\n",
        encoding="utf-8",
    )

    with FabricWorkspace(":memory:") as ws:
        (left_ds,) = ws.add_dataset(left_csv, name="left_messy")
        (right_ds,) = ws.add_dataset(right_csv, name="right_clean")

        # Advisory link discovery flags requires_normalization=True.
        suggestions = ws.suggest_entity_links([left_ds.dataset_id, right_ds.dataset_id])
        assert suggestions
        top = suggestions[0]
        assert top.left_key == "sample_code"
        assert top.right_key == "sample_code"
        assert top.exact_overlap_ratio == pytest.approx(0.0)
        assert top.normalized_overlap_ratio == pytest.approx(1.0)
        assert top.requires_normalization is True
        assert top.estimated_cardinality == "1:1"

        # Without normalize_keys, exact match finds 0 overlap.
        exact_spec = EntityLinkSpec(
            view_id="norm_test_exact",
            title="Exact Link",
            left_id=left_ds.dataset_id,
            right_id=right_ds.dataset_id,
            left_keys=("sample_code",),
            right_keys=("sample_code",),
            normalize_keys=False,
        )
        exact_diag = ws.preview_entity_link(exact_spec)
        assert exact_diag.cardinality == "empty"
        assert exact_diag.left_matched_rows == 0

        # With normalize_keys=True, " sub-01 " <-> "SUB-01" matches cleanly without mutating keys.
        norm_spec = EntityLinkSpec(
            view_id="norm_test_linked",
            title="Normalized Link",
            left_id=left_ds.dataset_id,
            right_id=right_ds.dataset_id,
            left_keys=("sample_code",),
            right_keys=("sample_code",),
            join_type="left",
            normalize_keys=True,
            right_prefix="clin__",
        )
        linked = ws.create_linked_view(norm_spec)
        assert linked.link_diagnostics is not None
        assert linked.link_diagnostics.cardinality == "1:1"
        assert linked.link_diagnostics.left_matched_rows == 2
        assert linked.link_diagnostics.left_unmatched_rows == 1
        assert linked.link_diagnostics.sample_unmatched_left_keys == ("sub-03",)

        rows = ws.query_rows("norm_test_linked")
        # Colliding right columns prefixed with 'clin__'; non-colliding 'group_label' unprefixed.
        assert "clin__sample_code" in rows[0]
        assert "clin__site" in rows[0]
        assert "group_label" in rows[0]
        # Raw key values preserved (note: CSV ingest trims outer whitespace, preserves case).
        assert [r["sample_code"] for r in rows] == ["sub-01", "sub-02", "sub-03"]
        assert [r["clin__sample_code"] for r in rows] == ["SUB-01", "SUB-02", None]
        assert [r["group_label"] for r in rows] == ["Treatment", "Control", None]

        # Default right_prefix=None uses '<right_id>__' on colliding columns.
        default_prefix_spec = EntityLinkSpec(
            view_id="norm_test_default_prefix",
            title="Default Prefix Link",
            left_id=left_ds.dataset_id,
            right_id=right_ds.dataset_id,
            left_keys=("sample_code",),
            right_keys=("sample_code",),
            join_type="left",
            normalize_keys=True,
        )
        ws.create_linked_view(default_prefix_spec)
        default_rows = ws.query_rows("norm_test_default_prefix")
        assert f"{right_ds.dataset_id}__sample_code" in default_rows[0]
        assert f"{right_ds.dataset_id}__site" in default_rows[0]

        # Verify SQLite TRIM handles literal leading/trailing spaces stored in raw columns.
        update_sql = f'UPDATE "{left_ds.table_name}" SET "sample_code" = ? WHERE "sample_code" = ?'  # noqa: S608
        with ws.catalog.connection:
            ws.catalog.connection.execute(update_sql, (" sub-01 ", "sub-01"))
        trimmed_diag = ws.preview_entity_link(norm_spec)
        assert trimmed_diag.cardinality == "1:1"
        assert trimmed_diag.left_matched_rows == 2
        trimmed_rows = ws.query_rows("norm_test_linked")
        assert trimmed_rows[0]["sample_code"] == " sub-01 "
        assert trimmed_rows[0]["group_label"] == "Treatment"


def test_many_to_many_fan_out_blocked_by_default_and_allowed_explicitly(tmp_path: Path) -> None:
    scans_csv = tmp_path / "longitudinal_scans.csv"
    scans_csv.write_text(
        "subject_id,visit,volume\n0042,V1,3500.0\n0042,V2,3480.0\n0105,V1,3300.0\n",
        encoding="utf-8",
    )
    assays_csv = tmp_path / "longitudinal_assays.csv"
    assays_csv.write_text(
        "subject_id,visit,biomarker\n0042,V1,1.2\n0042,V2,1.5\n0042,V3,1.8\n0105,V1,2.4\n",
        encoding="utf-8",
    )

    with FabricWorkspace(":memory:") as ws:
        (scans,) = ws.add_dataset(scans_csv, name="scans")
        (assays,) = ws.add_dataset(assays_csv, name="assays")

        mn_spec = EntityLinkSpec(
            view_id="blocked_mn",
            title="Blocked M:N Join",
            left_id=scans.dataset_id,
            right_id=assays.dataset_id,
            left_keys=("subject_id",),
            right_keys=("subject_id",),
            join_type="left",
            allow_many_to_many=False,
        )
        diag = ws.preview_entity_link(mn_spec)
        assert diag.cardinality == "M:N"
        assert diag.left_rows == 3
        assert diag.result_rows == 7  # 2*3 for 0042 + 1*1 for 0105
        assert diag.fan_out_detected is True
        assert any("M:N" in w for w in diag.warnings)

        with pytest.raises(LinkIntegrityError) as exc_info:
            ws.create_linked_view(mn_spec)
        assert exc_info.value.diagnostics == diag
        # Must NOT have created any SQLite view or registered catalog view.
        assert ws.list_views() == []
        stray = ws.catalog.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='view' AND name='view__blocked_mn'"
        ).fetchone()
        assert stray is None

        # Explicit allow_many_to_many=True succeeds with full diagnostics attached.
        allowed_spec = EntityLinkSpec(
            view_id="allowed_mn",
            title="Explicit M:N Join",
            left_id=scans.dataset_id,
            right_id=assays.dataset_id,
            left_keys=("subject_id",),
            right_keys=("subject_id",),
            join_type="left",
            allow_many_to_many=True,
        )
        allowed_view = ws.create_linked_view(allowed_spec)
        assert allowed_view.row_count == 7
        assert allowed_view.link_diagnostics == diag

        # Composite key (subject_id, visit) resolves M:N down to clean 1:1 with no fan-out!
        composite_spec = EntityLinkSpec(
            view_id="clean_composite",
            title="Composite Key 1:1 Join",
            left_id=scans.dataset_id,
            right_id=assays.dataset_id,
            left_keys=("subject_id", "visit"),
            right_keys=("subject_id", "visit"),
            join_type="left",
        )
        composite_view = ws.create_linked_view(composite_spec)
        assert composite_view.link_diagnostics is not None
        assert composite_view.link_diagnostics.cardinality == "1:1"
        assert composite_view.link_diagnostics.fan_out_detected is False
        assert composite_view.row_count == 3
        assert composite_view.link_diagnostics.sample_unmatched_right_keys == ("0042 | V3",)


def test_null_join_keys_unmatched_sample_cap_and_workspace_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "fabric.sqlite"
    left_csv = tmp_path / "many_unmatched_left.csv"
    left_lines = ["id,val", "0001,10", "NA,20"] + [f"L{i:02d},{i}" for i in range(15)]
    left_csv.write_text("\n".join(left_lines) + "\n", encoding="utf-8")

    right_csv = tmp_path / "many_unmatched_right.csv"
    right_lines = ["id,label", "0001,matched", "NA,missing"] + [f"R{i:02d},r{i}" for i in range(12)]
    right_csv.write_text("\n".join(right_lines) + "\n", encoding="utf-8")

    with FabricWorkspace(db_path) as ws:
        (l_ds,) = ws.add_dataset(left_csv, name="left_many")
        (r_ds,) = ws.add_dataset(right_csv, name="right_many")

        spec = EntityLinkSpec(
            view_id="null_and_cap_view",
            title="Nulls & Sample Cap",
            left_id=l_ds.dataset_id,
            right_id=r_ds.dataset_id,
            left_keys=("id",),
            right_keys=("id",),
            join_type="left",
        )
        linked = ws.create_linked_view(spec)
        diag = linked.link_diagnostics
        assert diag is not None
        assert diag.cardinality == "1:1"
        # NULL keys MUST NOT match each other.
        assert diag.left_matched_rows == 1
        assert diag.left_unmatched_rows == 16
        assert len(diag.sample_unmatched_left_keys) == 10
        assert len(diag.sample_unmatched_right_keys) == 10
        assert any("NULL" in w for w in diag.warnings)

        # Pagination via query_rows.
        page = ws.query_rows("null_and_cap_view", limit=5, offset=2)
        assert len(page) == 5

    # Reopen persisted SQLite workspace and verify datasets, views, and dashboard descriptors.
    with FabricWorkspace(db_path) as reopened:
        assert [d.dataset_id for d in reopened.list_datasets()] == ["left_many", "right_many"]
        assert reopened.get_dataset("left_many").row_count == 17
        assert [v.target_id for v in reopened.list_views()] == ["null_and_cap_view"]
        reloaded_view = reopened.get_view("null_and_cap_view")
        assert reloaded_view.row_count == 17
        assert reopened.describe_for_dashboard("null_and_cap_view") == reloaded_view
        assert reopened.describe_for_dashboard("left_many").kind == "dataset"


def test_role_override_chained_views_and_empty_dataset_edge_cases(tmp_path: Path) -> None:
    empty_csv = tmp_path / "empty_scanner.csv"
    empty_csv.write_text("subject_id,score\n", encoding="utf-8")

    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (empty_ds,) = ws.add_dataset(empty_csv, name="empty_scanner")
        demo, bio = ws.add_dataset(
            FIXTURES_DIR / "clinical_cohort.xlsx",
            all_sheets=True,
            name="clinical",
        )

        # Aligned view with an empty dataset + explicit role_override.
        aligned = ws.create_aligned_view(
            AlignmentSpec(
                view_id="siemens_plus_empty",
                title="Siemens + Empty Scanner",
                dataset_ids=(siemens.dataset_id, empty_ds.dataset_id),
                aligned_attributes=(
                    AttributeAlignmentItem(
                        concept_name="subject_id",
                        sources={
                            siemens.dataset_id: "subject_id",
                            empty_ds.dataset_id: "subject_id",
                        },
                    ),
                    AttributeAlignmentItem(
                        concept_name="tr_category",
                        sources={siemens.dataset_id: "TR (ms)"},
                        role_override="dimension",
                    ),
                ),
            )
        )
        assert aligned.row_count == 5
        assert "tr_category" in _bucket_names(aligned)["dimensions"]
        assert aligned.attribute_coverage["subject_id"] == {
            siemens.dataset_id: pytest.approx(1.0),
            empty_ds.dataset_id: pytest.approx(0.0),
        }

        # Empty left dataset link produces cardinality='empty' cleanly.
        empty_diag = ws.preview_entity_link(
            EntityLinkSpec(
                view_id="empty_link",
                title="Empty Link",
                left_id=empty_ds.dataset_id,
                right_id=demo.dataset_id,
                left_keys=("subject_id",),
                right_keys=("participant_id",),
            )
        )
        assert empty_diag.cardinality == "empty"
        assert empty_diag.left_rows == 0
        assert empty_diag.left_coverage_ratio == pytest.approx(0.0)
        assert empty_diag.result_rows == 0
        assert empty_diag.fan_out_detected is False

        # Chained views: aligned view -> linked demographics -> linked biomarkers.
        step1 = ws.create_linked_view(
            EntityLinkSpec(
                view_id="chain_step1",
                title="Aligned + Demo",
                left_id=aligned.target_id,
                right_id=demo.dataset_id,
                left_keys=("subject_id",),
                right_keys=("participant_id",),
                join_type="inner",
            )
        )
        step2 = ws.create_linked_view(
            EntityLinkSpec(
                view_id="chain_step2",
                title="Aligned + Demo + Bio",
                left_id=step1.target_id,
                right_id=bio.dataset_id,
                left_keys=("subject_id",),
                right_keys=("participant_id",),
                join_type="left",
            )
        )
        assert step2.row_count == 5  # 4 matched subjects, with 0042 having 2 visits
        assert step2.source_dataset_ids == (
            siemens.dataset_id,
            empty_ds.dataset_id,
            demo.dataset_id,
            bio.dataset_id,
        )
        assert ws.describe_for_dashboard("chain_step2") == step2


def test_validation_errors_for_alignment_linking_and_dashboard() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (ge,) = ws.add_dataset(FIXTURES_DIR / "ge_mri.json")

        # Missing dataset/target errors.
        with pytest.raises(CatalogNotFoundError):
            suggest_attribute_alignments(ws.catalog, ["missing_a", siemens.dataset_id])
        with pytest.raises(CatalogNotFoundError):
            suggest_entity_links(ws.catalog, ["missing_a", siemens.dataset_id])
        with pytest.raises(CatalogNotFoundError):
            describe_for_dashboard(ws.catalog, "does_not_exist")

        # Invalid AlignmentSpec cases.
        with pytest.raises(SchemaAlignmentError):
            create_aligned_view(
                ws.catalog,
                AlignmentSpec(
                    view_id="empty_ds", title="Empty", dataset_ids=(), aligned_attributes=()
                ),
            )
        with pytest.raises(SchemaAlignmentError):
            create_aligned_view(
                ws.catalog,
                AlignmentSpec(
                    view_id="dup_ds",
                    title="Dup DS",
                    dataset_ids=(siemens.dataset_id, siemens.dataset_id),
                    aligned_attributes=(),
                ),
            )
        with pytest.raises(SchemaAlignmentError):
            create_aligned_view(
                ws.catalog,
                AlignmentSpec(
                    view_id="dup_concept",
                    title="Dup Concept",
                    dataset_ids=(siemens.dataset_id, ge.dataset_id),
                    aligned_attributes=(
                        AttributeAlignmentItem(
                            concept_name="site",
                            sources={siemens.dataset_id: "site", ge.dataset_id: "site"},
                        ),
                        AttributeAlignmentItem(
                            concept_name="SITE",
                            sources={siemens.dataset_id: "scan_date", ge.dataset_id: "scan_date"},
                        ),
                    ),
                ),
            )
        with pytest.raises(SchemaAlignmentError):
            create_aligned_view(
                ws.catalog,
                AlignmentSpec(
                    view_id="bad_source_ds",
                    title="Bad Source DS",
                    dataset_ids=(siemens.dataset_id,),
                    aligned_attributes=(
                        AttributeAlignmentItem(
                            concept_name="site",
                            sources={ge.dataset_id: "site"},
                        ),
                    ),
                ),
            )
        with pytest.raises(CatalogNotFoundError):
            create_aligned_view(
                ws.catalog,
                AlignmentSpec(
                    view_id="bad_attr",
                    title="Bad Attr",
                    dataset_ids=(siemens.dataset_id,),
                    aligned_attributes=(
                        AttributeAlignmentItem(
                            concept_name="missing",
                            sources={siemens.dataset_id: "no_such_col"},
                        ),
                    ),
                ),
            )

        # Invalid EntityLinkSpec cases.
        with pytest.raises(SchemaAlignmentError):
            preview_entity_link(
                ws.catalog,
                EntityLinkSpec(
                    view_id="empty_keys",
                    title="Empty Keys",
                    left_id=siemens.dataset_id,
                    right_id=ge.dataset_id,
                    left_keys=(),
                    right_keys=(),
                ),
            )
        with pytest.raises(SchemaAlignmentError):
            preview_entity_link(
                ws.catalog,
                EntityLinkSpec(
                    view_id="mismatched_keys",
                    title="Mismatched Keys",
                    left_id=siemens.dataset_id,
                    right_id=ge.dataset_id,
                    left_keys=("subject_id", "site"),
                    right_keys=("subject_code",),
                ),
            )
        with pytest.raises(SchemaAlignmentError):
            create_linked_view(
                ws.catalog,
                EntityLinkSpec(
                    view_id=siemens.dataset_id,
                    title="Colliding View ID",
                    left_id=siemens.dataset_id,
                    right_id=ge.dataset_id,
                    left_keys=("subject_id",),
                    right_keys=("subject_code",),
                ),
            )
