"""Tests for multi-dataset transitive alignment planning and auto-preconditioned entity linking."""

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
    LinkDiagnostics,
    LinkIntegrityError,
    SchemaAlignmentError,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def test_plan_alignment_three_dataset_transitive_clustering_and_unit_separation(
    tmp_path: Path,
) -> None:
    siemens_csv = tmp_path / "siemens.csv"
    siemens_csv.write_text(
        "subject_id,site,hippocampus_vol [mm3],TR (ms),siemens_coil\n"
        "0042,SiteA,3520.5,2000,32ch\n"
        "0105,SiteA,3410.0,2100,32ch\n",
        encoding="utf-8",
    )
    ge_json = tmp_path / "ge.json"
    ge_json.write_text(
        json.dumps(
            [
                {
                    "subject_code": "SUB-0218",
                    "site": "SiteB",
                    "hippocampal_volume": 3390.0,
                    "acq": {"tr": 2.0},
                    "ge_sar": 1.4,
                },
                {
                    "subject_code": "SUB-0309",
                    "site": "SiteB",
                    "hippocampal_volume": 3480.0,
                    "acq": {"tr": 2.1},
                    "ge_sar": 1.5,
                },
            ]
        ),
        encoding="utf-8",
    )
    ge_sidecar = tmp_path / "ge_sidecar.json"
    ge_sidecar.write_text(
        json.dumps(
            {
                "hippocampal_volume": {"Units": "mm³"},
                "acq.tr": {"Units": "s"},
            }
        ),
        encoding="utf-8",
    )
    philips_csv = tmp_path / "philips.csv"
    philips_csv.write_text(
        "participant_id,site,hipp_vol [mm3],TR (ms),philips_sense\n"
        "0411,SiteC,3610.0,2050,2.0\n"
        "0512,SiteC,3550.0,2150,2.0\n",
        encoding="utf-8",
    )

    with FabricWorkspace(":memory:") as ws:
        (s_ds,) = ws.add_dataset(siemens_csv, name="siemens")
        (g_ds,) = ws.add_dataset(ge_json, name="ge", sidecar_path=ge_sidecar)
        (p_ds,) = ws.add_dataset(philips_csv, name="philips")

        # Default dataset_ids=None selects all 3 datasets and produces a JSON-serializable plan.
        plan = ws.plan_alignment()
        encoded = json.dumps(plan)
        assert encoded
        spec = AlignmentSpec.model_validate(plan["spec"])
        assert spec.dataset_ids == (s_ds.dataset_id, g_ds.dataset_id, p_ds.dataset_id)
        assert plan["can_materialize"] is True

        concepts_by_name = {c["concept_name"]: c for c in plan["aligned_concepts"]}
        # Every concept maps at most 1 column per dataset and clusters transitively across all 3.
        for concept in plan["aligned_concepts"]:
            assert len(concept["sources"]) == len(set(concept["sources"].keys()))

        # subject_id / subject_code / participant_id clustered across all 3 datasets.
        id_concepts = [
            c
            for c in plan["aligned_concepts"]
            if c["sources"]
            == {
                s_ds.dataset_id: "subject_id",
                g_ds.dataset_id: "subject_code",
                p_ds.dataset_id: "participant_id",
            }
        ]
        assert len(id_concepts) == 1

        # site and hippocampal volume clustered across all 3 datasets.
        assert concepts_by_name["site"]["sources"] == {
            s_ds.dataset_id: "site",
            g_ds.dataset_id: "site",
            p_ds.dataset_id: "site",
        }
        vol_concepts = [
            c
            for c in plan["aligned_concepts"]
            if set(c["sources"]) == {s_ds.dataset_id, g_ds.dataset_id, p_ds.dataset_id}
            and c["unit"] == "mm3"
        ]
        assert len(vol_concepts) == 1

        # Compatible TR (ms) across siemens + philips aligns cleanly while ge acq.tr (s) is
        # reported in unit_conflicts and preserved unmapped!
        assert "tr" in concepts_by_name
        assert concepts_by_name["tr"]["sources"] == {
            s_ds.dataset_id: "tr_ms",
            p_ds.dataset_id: "tr_ms",
        }
        assert concepts_by_name["tr"]["unit"] == "ms"
        assert len(plan["unit_conflicts"]) == 1
        conflict = plan["unit_conflicts"][0]
        assert conflict["distinct_units"] == ["ms", "s"]
        assert conflict["overridden"] is False
        assert g_ds.dataset_id in conflict["sources"]
        assert "acq_tr" in plan["unmapped_attributes"][g_ds.dataset_id]

        # Materializing safe plan succeeds immediately with 6 stacked rows & preserved exclusives.
        safe_view = ws.auto_align_datasets()
        assert safe_view.row_count == 6
        assert "acq_tr" in safe_view.attribute_coverage
        assert "siemens_coil" in safe_view.attribute_coverage
        assert "ge_sar" in safe_view.attribute_coverage
        assert "philips_sense" in safe_view.attribute_coverage

        # Explicit allow_unit_mismatch=True merges all 3 TR columns without unit conversion.
        override_plan = ws.plan_alignment(allow_unit_mismatch=True)
        assert override_plan["unit_conflicts"][0]["overridden"] is True
        override_concepts = {c["concept_name"]: c for c in override_plan["aligned_concepts"]}
        assert override_concepts["tr"]["sources"] == {
            s_ds.dataset_id: "tr_ms",
            g_ds.dataset_id: "acq_tr",
            p_ds.dataset_id: "tr_ms",
        }
        assert override_concepts["tr"]["allow_unit_mismatch"] is True
        override_view = ws.auto_align_datasets(allow_unit_mismatch=True)
        assert override_view.target_id != safe_view.target_id  # unique auto view_id
        assert any("Unit mismatch explicitly allowed" in w for w in override_view.warnings)
        rows = ws.query_rows(override_view.target_id, limit=20)
        ge_trs = [r["tr"] for r in rows if r["_lb_dataset_id"] == g_ds.dataset_id]
        assert ge_trs == [2.0, 2.1]  # raw values preserved, zero silent conversion


def test_plan_alignment_suppresses_false_positives_on_fixtures_and_guards_min_datasets() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        # Fewer than 2 datasets must raise SchemaAlignmentError.
        with pytest.raises(SchemaAlignmentError, match="At least 2 datasets"):
            ws.plan_alignment()

        (ge,) = ws.add_dataset(
            FIXTURES_DIR / "ge_mri.json",
            sidecar_path=FIXTURES_DIR / "ge_mri_sidecar.json",
        )
        ws.add_dataset(
            FIXTURES_DIR / "clinical_cohort.xlsx",
            all_sheets=True,
            name="clinical",
        )
        (sensor,) = ws.add_dataset(FIXTURES_DIR / "sensor_edge_cases.tsv")

        plan = ws.plan_alignment()
        # No noisy matches: site <-> visit, notes <-> analyte, scan_date <-> enrolled_date,
        # or sensor_id <-> subject_id must NOT be merged.
        for concept in plan["aligned_concepts"]:
            srcs = set(concept["sources"].values())
            assert not ({"site", "visit"} <= srcs)
            assert not ({"scan_date", "enrolled_date"} <= srcs)
            assert not ({"notes", "analyte_ug_ml"} <= srcs)
            assert not ({"subject_id", "sensor_id"} <= srcs)
            assert sensor.dataset_id not in concept["sources"]

        # Exact 2-dataset alignment of siemens + ge reports TR unit conflict cleanly.
        mri_plan = ws.plan_alignment([siemens.dataset_id, ge.dataset_id])
        assert len(mri_plan["aligned_concepts"]) == 4
        assert len(mri_plan["unit_conflicts"]) == 1
        assert mri_plan["unit_conflicts"][0]["distinct_units"] == ["ms", "s"]


def test_plan_alignment_view_id_collision_avoidance_and_explicit_replacement() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (ge,) = ws.add_dataset(
            FIXTURES_DIR / "ge_mri.json",
            sidecar_path=FIXTURES_DIR / "ge_mri_sidecar.json",
        )

        # Colliding with an existing dataset_id auto-increments to _2 by default.
        ds_collision_plan = ws.plan_alignment(view_id=siemens.dataset_id)
        assert ds_collision_plan["view_id"] == f"{siemens.dataset_id}_2"

        # Explicit replace_existing=True cannot overwrite an immutable dataset.
        with pytest.raises(SchemaAlignmentError, match="collides with an existing"):
            ws.plan_alignment(view_id=siemens.dataset_id, replace_existing=True)

        v1 = ws.auto_align_datasets(view_id="study_mri")
        assert v1.target_id == "study_mri"

        # Default replace_existing=False allocates _2, _3 without clobbering existing views.
        v2 = ws.auto_align_datasets(view_id="study_mri")
        v3 = ws.auto_align_datasets(view_id="study_mri")
        assert v2.target_id == "study_mri_2"
        assert v3.target_id == "study_mri_3"

        # Explicit replace_existing=True cleanly replaces the existing view_id.
        replaced = ws.auto_align_datasets(
            view_id="study_mri",
            title="Updated Study MRI",
            replace_existing=True,
        )
        assert replaced.target_id == "study_mri"
        assert replaced.title == "Updated Study MRI"


def test_create_aligned_view_hardening_dependent_views_empty_dataset_and_special_concepts(
    tmp_path: Path,
) -> None:
    empty_csv = tmp_path / "empty_mri.csv"
    empty_csv.write_text("subject_id,hippocampus_vol [mm3]\n", encoding="utf-8")

    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (empty_ds,) = ws.add_dataset(empty_csv, name="empty_mri")
        demo, _ = ws.add_dataset(
            FIXTURES_DIR / "clinical_cohort.xlsx",
            all_sheets=True,
            name="clinical",
        )

        # 1. Special characters in concept names + 0-row dataset preserves numeric type/summary!
        special_spec = AlignmentSpec(
            view_id="hardened_mri",
            title="Hardened MRI",
            dataset_ids=(siemens.dataset_id, empty_ds.dataset_id),
            aligned_attributes=(
                AttributeAlignmentItem(
                    concept_name="subject_id",
                    sources={siemens.dataset_id: "subject_id", empty_ds.dataset_id: "subject_id"},
                ),
                AttributeAlignmentItem(
                    concept_name='Temp "Vol" / mm³ (a/b)',
                    sources={
                        siemens.dataset_id: "hippocampus_vol [mm3]",
                        empty_ds.dataset_id: "hippocampus_vol [mm3]",
                    },
                ),
                AttributeAlignmentItem(
                    concept_name="select",
                    sources={siemens.dataset_id: "site"},
                ),
            ),
            include_unmapped_attributes=True,
        )
        desc = ws.create_aligned_view(special_spec)
        measures_by_name = {m.column_name: m for m in desc.measures}
        assert 'Temp "Vol" / mm³ (a/b)' in measures_by_name
        vol_attr = measures_by_name['Temp "Vol" / mm³ (a/b)']
        assert vol_attr.sqlite_type == "REAL"
        assert vol_attr.numeric_summary is not None
        assert vol_attr.numeric_summary.max == pytest.approx(3520.5)

        rows = ws.query_rows("hardened_mri", limit=10)
        assert len(rows) == 5
        assert rows[0]["select"] == "SiteA"

        # 2. Build a downstream linked view depending on hardened_mri.
        linked = ws.create_linked_view(
            EntityLinkSpec(
                view_id="linked_from_hardened",
                title="Dependent Linked View",
                left_id="hardened_mri",
                right_id=demo.dataset_id,
                left_keys=("subject_id",),
                right_keys=("participant_id",),
            )
        )
        assert linked.row_count == 5

        # 3. Schema-compatible update of hardened_mri keeps dependent view alive and queryable.
        ws.create_aligned_view(special_spec.model_copy(update={"title": "Hardened MRI v2"}))
        assert ws.get_view("linked_from_hardened").row_count == 5
        assert len(ws.query_rows("linked_from_hardened", limit=10)) == 5

        # 4. Schema-breaking update (removing 'select' column) cleans up stale dependent view
        # safely instead of crashing subsequent workspace operations!
        breaking_spec = AlignmentSpec(
            view_id="hardened_mri",
            title="Hardened MRI Minimal",
            dataset_ids=(siemens.dataset_id, empty_ds.dataset_id),
            aligned_attributes=(
                AttributeAlignmentItem(
                    concept_name="subject_id",
                    sources={siemens.dataset_id: "subject_id", empty_ds.dataset_id: "subject_id"},
                ),
            ),
            include_unmapped_attributes=False,
        )
        updated = ws.create_aligned_view(breaking_spec)
        assert any("linked_from_hardened" in w for w in updated.warnings)
        with pytest.raises(CatalogNotFoundError):
            ws.get_view("linked_from_hardened")
        # Subsequent link discovery across all remaining views works without crashing!
        assert isinstance(
            ws.suggest_entity_links([updated.target_id, demo.dataset_id]),
            list,
        )


def test_plan_entity_link_composite_key_resolves_many_to_many_to_one_to_one(
    tmp_path: Path,
) -> None:
    scans_csv = tmp_path / "longitudinal_scans.csv"
    scans_csv.write_text(
        "subject_id,visit,volume\n0042,V1,3500.0\n0042,V2,3480.0\n0105,V1,3300.0\n0105,V2,3290.0\n",
        encoding="utf-8",
    )
    assays_csv = tmp_path / "longitudinal_assays.csv"
    assays_csv.write_text(
        "subject_id,visit,biomarker\n"
        "0042,v1,1.2\n"
        "0042,v2,1.5\n"
        "0042,v3,1.8\n"
        "0105,v1,2.4\n"
        "0105,v2,2.6\n",
        encoding="utf-8",
    )

    with FabricWorkspace(":memory:") as ws:
        (scans,) = ws.add_dataset(scans_csv, name="scans")
        (assays,) = ws.add_dataset(assays_csv, name="assays")

        plan = ws.plan_entity_link(scans.dataset_id, assays.dataset_id)
        assert json.dumps(plan)
        spec = EntityLinkSpec.model_validate(plan["spec"])
        diag = LinkDiagnostics.model_validate(plan["diagnostics"])

        assert spec.left_keys == ("subject_id", "visit")
        assert spec.right_keys == ("subject_id", "visit")
        assert spec.normalize_keys is True  # V1 vs v1 auto-normalized
        assert diag.cardinality == "1:1"
        assert diag.fan_out_detected is False
        assert diag.left_coverage_ratio == pytest.approx(1.0)
        assert plan["can_materialize"] is True
        assert any("composite key" in d.lower() for d in plan["auto_decisions"])

        view = ws.create_auto_linked_view(scans.dataset_id, assays.dataset_id)
        assert view.row_count == 4
        assert view.link_diagnostics is not None
        assert view.link_diagnostics.cardinality == "1:1"
        rows = ws.query_rows(view.target_id, limit=10)
        assert [r["biomarker"] for r in rows] == [1.2, 1.5, 2.4, 2.6]


def test_plan_entity_link_auto_normalization_guard_and_canonical_id_core(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "canonical_persist.sqlite"

    # 1. Prefix drift: "SUB-0042" vs "0042" AND integer vs leading-zero: "0042" vs 42.
    prefixed_csv = tmp_path / "prefixed.csv"
    prefixed_csv.write_text(
        "subject_code,scan_vol\nSUB-0042,3500.0\nSUB-0105,3400.0\nSUB-0512,3300.0\n",
        encoding="utf-8",
    )
    padded_csv = tmp_path / "padded.csv"
    padded_csv.write_text(
        "participant_id,age_years,cohort\n0042,42,Control\n0105,55,Treatment\n0512,61,Control\n",
        encoding="utf-8",
    )
    int_id_csv = tmp_path / "int_ids.csv"
    int_id_csv.write_text(
        "subject_id,score\n42,88.5\n105,91.0\n512,77.2\n",
        encoding="utf-8",
    )

    with FabricWorkspace(db_path) as ws:
        (pref_ds,) = ws.add_dataset(prefixed_csv, name="prefixed")
        (pad_ds,) = ws.add_dataset(padded_csv, name="padded")
        (int_ds,) = ws.add_dataset(int_id_csv, name="int_ids")

        # SUB-0042 <-> 0042 auto-uses canonical ID core (and does NOT match age_years=42!).
        plan_pref = ws.plan_entity_link(pref_ds.dataset_id, pad_ds.dataset_id)
        assert plan_pref["spec"]["left_keys"] == ["subject_code"]
        assert plan_pref["spec"]["right_keys"] == ["participant_id"]
        assert plan_pref["key_match_mode"] == "canonical"
        assert plan_pref["canonicalize_keys"] is True
        assert plan_pref["diagnostics"]["cardinality"] == "1:1"
        assert plan_pref["diagnostics"]["left_coverage_ratio"] == pytest.approx(1.0)
        assert plan_pref["can_materialize"] is True

        v_pref = ws.create_auto_linked_view(
            pref_ds.dataset_id, pad_ds.dataset_id, view_id="canon_pref_pad"
        )
        assert v_pref.row_count == 3
        rows = ws.query_rows("canon_pref_pad", limit=10)
        # Raw key strings MUST remain untouched!
        assert [r["subject_code"] for r in rows] == ["SUB-0042", "SUB-0105", "SUB-0512"]
        assert [r["participant_id"] for r in rows] == ["0042", "0105", "0512"]
        assert [r["cohort"] for r in rows] == ["Control", "Treatment", "Control"]

        # "0042" (TEXT) <-> 42 (INTEGER) auto-uses canonical ID core.
        plan_int = ws.plan_entity_link(pad_ds.dataset_id, int_ds.dataset_id)
        assert plan_int["key_match_mode"] == "canonical"
        assert plan_int["diagnostics"]["cardinality"] == "1:1"
        assert plan_int["diagnostics"]["left_coverage_ratio"] == pytest.approx(1.0)
        v_int = ws.create_auto_linked_view(
            pad_ds.dataset_id, int_ds.dataset_id, view_id="canon_pad_int"
        )
        assert [r["score"] for r in ws.query_rows(v_int.target_id, limit=10)] == [
            88.5,
            91.0,
            77.2,
        ]

    # Reopen persisted SQLite DB in a fresh connection: pure SQLite canonical views work cleanly!
    with FabricWorkspace(db_path) as reopened:
        persisted_rows = reopened.query_rows("canon_pref_pad", limit=10)
        assert len(persisted_rows) == 3
        assert [r["cohort"] for r in persisted_rows] == ["Control", "Treatment", "Control"]


def test_canonical_prefix_collision_guard_and_mn_block_preserved(tmp_path: Path) -> None:
    # Two distinct entity prefixes ('A-01' and 'B-01') must NOT collapse into '1'!
    left_ab = tmp_path / "left_ab.csv"
    left_ab.write_text("sample_id,val\nA-01,10\nB-01,20\n", encoding="utf-8")
    right_num = tmp_path / "right_num.csv"
    right_num.write_text("sample_id,label\n01,only_one\n", encoding="utf-8")

    # Normalization must NOT be enabled when exact already matches and normalization adds fan-out.
    case_left = tmp_path / "case_left.csv"
    case_left.write_text("code,x\nabc,1\nABC,2\n", encoding="utf-8")
    case_right = tmp_path / "case_right.csv"
    case_right.write_text("code,y\nabc,10\nABC,20\n", encoding="utf-8")

    # Unresolvable M:N join (no secondary distinguishing column) MUST remain blocked!
    mn_left = tmp_path / "mn_left.csv"
    mn_left.write_text("group_id,x\nG1,1.1\nG1,2.2\nG2,3.3\n", encoding="utf-8")
    mn_right = tmp_path / "mn_right.csv"
    mn_right.write_text("group_id,y\nG1,9.1\nG1,9.2\nG2,8.1\n", encoding="utf-8")

    with FabricWorkspace(":memory:") as ws:
        (ab_ds,) = ws.add_dataset(left_ab, name="left_ab")
        (num_ds,) = ws.add_dataset(right_num, name="right_num")
        (cl_ds,) = ws.add_dataset(case_left, name="case_left")
        (cr_ds,) = ws.add_dataset(case_right, name="case_right")
        (mnl_ds,) = ws.add_dataset(mn_left, name="mn_left")
        (mnr_ds,) = ws.add_dataset(mn_right, name="mn_right")

        # Prefix collision blocked -> canonicalize_keys stays False, cardinality empty.
        ab_plan = ws.plan_entity_link(ab_ds.dataset_id, num_ds.dataset_id)
        assert ab_plan["canonicalize_keys"] is False
        assert ab_plan["diagnostics"]["cardinality"] == "empty"
        assert ab_plan["can_materialize"] is False

        # Exact already gives 1:1 100% match -> normalize_keys stays False (no M:N collapse).
        case_plan = ws.plan_entity_link(cl_ds.dataset_id, cr_ds.dataset_id)
        assert case_plan["key_match_mode"] == "exact"
        assert case_plan["spec"]["normalize_keys"] is False
        assert case_plan["diagnostics"]["cardinality"] == "1:1"

        # M:N remains hard-blocked by default, and allowed only when allow_many_to_many=True.
        mn_plan = ws.plan_entity_link(mnl_ds.dataset_id, mnr_ds.dataset_id)
        assert mn_plan["diagnostics"]["cardinality"] == "M:N"
        assert mn_plan["can_materialize"] is False
        with pytest.raises(LinkIntegrityError):
            ws.create_auto_linked_view(mnl_ds.dataset_id, mnr_ds.dataset_id)

        mn_override = ws.create_auto_linked_view(
            mnl_ds.dataset_id,
            mnr_ds.dataset_id,
            allow_many_to_many=True,
        )
        assert mn_override.row_count == 5


def test_fixtures_end_to_end_auto_align_then_auto_link_canonical_n_to_1() -> None:
    with FabricWorkspace(":memory:") as ws:
        (siemens,) = ws.add_dataset(FIXTURES_DIR / "siemens_mri.csv")
        (ge,) = ws.add_dataset(
            FIXTURES_DIR / "ge_mri.json",
            sidecar_path=FIXTURES_DIR / "ge_mri_sidecar.json",
        )
        demo, _ = ws.add_dataset(
            FIXTURES_DIR / "clinical_cohort.xlsx",
            all_sheets=True,
            name="clinical",
        )

        # 1-click align Siemens + GE (skips TR unit conflict safely, aligns 4 compatible concepts).
        mri_view = ws.auto_align_datasets([siemens.dataset_id, ge.dataset_id])
        assert mri_view.row_count == 9

        # 1-click link Aligned MRI -> Clinical Demographics auto-detects canonical ID core
        # matching both Siemens ("0042") and GE ("SUB-0042") as clean N:1 without fan-out!
        link_plan = ws.plan_entity_link(mri_view.target_id, demo.dataset_id)
        assert link_plan["key_match_mode"] == "canonical"
        assert link_plan["diagnostics"]["cardinality"] == "N:1"
        assert link_plan["diagnostics"]["fan_out_detected"] is False
        assert link_plan["diagnostics"]["left_matched_rows"] == 7
        assert link_plan["diagnostics"]["left_rows"] == 9
        assert link_plan["can_materialize"] is True

        linked = ws.create_auto_linked_view(mri_view.target_id, demo.dataset_id)
        assert linked.row_count == 9
        # Both Siemens (4/5 = 0.8) and GE (3/4 = 0.75) scans now carry matched clinical cohort!
        assert linked.attribute_coverage["cohort"][siemens.dataset_id] == pytest.approx(0.8)
        assert linked.attribute_coverage["cohort"][ge.dataset_id] == pytest.approx(0.75)


def test_composite_canonical_key_low_uniqueness_fk_and_cycle_guard(tmp_path: Path) -> None:
    # 1. Composite key + canonical ID prefix drift together (SUB-0042 + V1 <-> 0042 + v1).
    scans_csv = tmp_path / "pref_scans.csv"
    scans_csv.write_text(
        "subject_code,visit,vol\n"
        "SUB-0042,V1,3500\n"
        "SUB-0042,V2,3480\n"
        "SUB-0105,V1,3300\n"
        "SUB-0105,V2,3280\n",
        encoding="utf-8",
    )
    assays_csv = tmp_path / "pad_assays.csv"
    assays_csv.write_text(
        "participant_id,visit,crp\n0042,v1,1.1\n0042,v2,1.3\n0105,v1,2.2\n0105,v2,2.5\n",
        encoding="utf-8",
    )

    # 2. Low-uniqueness repeated foreign key (e.g. country across many years) -> lookup N:1.
    panel_lines = ["country,year,life_exp"]
    for country, base in (("Alpha", 72.0), ("Beta", 68.0), ("Gamma", 75.0)):
        for yr in range(2000, 2010):
            panel_lines.append(f"{country},{yr},{base + (yr - 2000) * 0.3:.1f}")
    panel_csv = tmp_path / "panel.csv"
    panel_csv.write_text("\n".join(panel_lines) + "\n", encoding="utf-8")

    lookup_csv = tmp_path / "country_meta.csv"
    lookup_csv.write_text(
        "country,region\nAlpha,North\nBeta,South\nGamma,East\n",
        encoding="utf-8",
    )

    with FabricWorkspace(":memory:") as ws:
        (scans,) = ws.add_dataset(scans_csv, name="pref_scans")
        (assays,) = ws.add_dataset(assays_csv, name="pad_assays")
        (panel,) = ws.add_dataset(panel_csv, name="panel")
        (lookup,) = ws.add_dataset(lookup_csv, name="country_meta")

        comp_plan = ws.plan_entity_link(scans.dataset_id, assays.dataset_id)
        assert comp_plan["spec"]["left_keys"] == ["subject_code", "visit"]
        assert comp_plan["spec"]["right_keys"] == ["participant_id", "visit"]
        assert comp_plan["key_match_mode"] == "canonical"
        assert comp_plan["diagnostics"]["cardinality"] == "1:1"
        assert comp_plan["can_materialize"] is True

        comp_view = ws.create_auto_linked_view(
            scans.dataset_id, assays.dataset_id, view_id="comp_canon"
        )
        assert comp_view.row_count == 4
        assert [r["crp"] for r in ws.query_rows("comp_canon", limit=10)] == [1.1, 1.3, 2.2, 2.5]

        # Explicit canonicalize_keys=False disables canonical matching cleanly.
        no_canon = ws.create_auto_linked_view(
            scans.dataset_id,
            assays.dataset_id,
            left_keys=("subject_code", "visit"),
            right_keys=("participant_id", "visit"),
            canonicalize_keys=False,
        )
        assert no_canon.link_diagnostics is not None
        assert no_canon.link_diagnostics.cardinality == "empty"

        # Repeated foreign key (uniqueness_ratio = 3/30 = 0.10 < 0.5) resolves cleanly as N:1!
        fk_plan = ws.plan_entity_link(panel.dataset_id, lookup.dataset_id)
        assert fk_plan["spec"]["left_keys"] == ["country"]
        assert fk_plan["spec"]["right_keys"] == ["country"]
        assert fk_plan["diagnostics"]["cardinality"] == "N:1"
        assert fk_plan["diagnostics"]["fan_out_detected"] is False
        assert fk_plan["diagnostics"]["left_coverage_ratio"] == pytest.approx(1.0)
        assert fk_plan["can_materialize"] is True

        # Input validation guards.
        with pytest.raises(SchemaAlignmentError, match="distinct targets"):
            ws.plan_entity_link(panel.dataset_id, panel.dataset_id)
        with pytest.raises(SchemaAlignmentError, match="Provide both left_keys"):
            ws.plan_entity_link(panel.dataset_id, lookup.dataset_id, left_keys=("country",))

        # Circular view dependency guard prevents clobbering an ancestor view into a cycle.
        v1 = ws.create_auto_linked_view(panel.dataset_id, lookup.dataset_id, view_id="chain_v1")
        v2 = ws.create_auto_linked_view(
            v1.target_id, lookup.dataset_id, view_id="chain_v2", right_prefix="r2__"
        )
        with pytest.raises(SchemaAlignmentError, match="circular view dependency"):
            ws.create_linked_view(
                EntityLinkSpec(
                    view_id=v1.target_id,
                    title="Cycle Attempt",
                    left_id=v2.target_id,
                    right_id=lookup.dataset_id,
                    left_keys=("country",),
                    right_keys=("country",),
                )
            )
        # Original chain_v1 remains intact after rejected cycle!
        assert ws.get_view("chain_v1").row_count == 30
