"""Verify link diagnostics, entity-overlap UpSet, and schema matrix against raw-input oracles.

Every expected value below is computed from the raw Python/NumPy input lists, never from
``labboard_fabric.organize`` internals.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pytest

from labboard_fabric import EntityLinkSpec, FabricWorkspace, LinkIntegrityError

# --------------------------------------------------------------------------- oracle helpers


def _csv_bytes(header: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(["" if cell is None else cell for cell in row])
    return buf.getvalue().encode("utf-8")


def _exact(value: str) -> str:
    return value


def _normalized(value: str) -> str:
    return value.strip().lower()


_CANON_RE = re.compile(r"^[a-z_\-: ]*([0-9]+)$")


def _canonical(value: str) -> str:
    norm = value.strip().lower()
    match = _CANON_RE.match(norm)
    if match:
        return match.group(1).lstrip("0") or "0"
    return norm


def _bucket(n_right: int) -> str:
    if n_right <= 2:
        return str(n_right)
    return "3_5" if n_right <= 5 else "6_plus"


def _oracle_link(
    left: Sequence[str | None],
    right: Sequence[str | None],
    key_fn: Callable[[str], str],
) -> dict[str, Any]:
    """Left-join accounting from raw key lists using NumPy for the per-row multiplicities."""
    right_tokens = np.array([key_fn(v) for v in right if v is not None], dtype=object)
    right_counts = Counter(right_tokens.tolist())
    left_null = sum(v is None for v in left)
    per_row = np.array(
        [right_counts.get(key_fn(v), 0) for v in left if v is not None], dtype=np.int64
    )
    matched = int((per_row > 0).sum())
    buckets = {"0": left_null, "1": 0, "2": 0, "3_5": 0, "6_plus": 0}
    for n in per_row.tolist():
        buckets[_bucket(n)] += 1
    result_rows = int(np.maximum(per_row, 1).sum()) + left_null
    return {
        "left_rows": len(left),
        "left_null": left_null,
        "matched": matched,
        "orphans": len(per_row) - matched,
        "right_null": sum(v is None for v in right),
        "result_rows": result_rows,
        "multiplier": round(result_rows / len(left), 4),
        "buckets": buckets,
    }


def _make_link_workspace(
    left: Sequence[str | None],
    right: Sequence[str | None],
    *,
    key: str = "sample_id",
) -> tuple[FabricWorkspace, str, str]:
    ws = FabricWorkspace()
    left_bytes = _csv_bytes([key, "reading"], [(v, idx + 0.5) for idx, v in enumerate(left)])
    right_bytes = _csv_bytes([key, "assay"], [(v, f"a{idx}") for idx, v in enumerate(right)])
    left_id = ws.add_dataset_bytes(left_bytes, source_name="left.csv")[0].dataset_id
    right_id = ws.add_dataset_bytes(right_bytes, source_name="right.csv")[0].dataset_id
    return ws, left_id, right_id


def _spec(
    left_id: str, right_id: str, *, normalize: bool, key: str = "sample_id"
) -> EntityLinkSpec:
    return EntityLinkSpec(
        view_id="diag_view",
        title="diag",
        left_id=left_id,
        right_id=right_id,
        left_keys=(key,),
        right_keys=(key,),
        normalize_keys=normalize,
        allow_many_to_many=True,
    )


# --------------------------------------------------------------------------- link diagnostics


def test_null_keys_vs_non_null_orphans_accounting_invariant() -> None:
    left = ["A", "A", "B", None, None, "C", "D", "d "]
    right = ["A", "B", "B", "Z", None]
    ws, left_id, right_id = _make_link_workspace(left, right)

    for normalize, key_fn in ((False, _exact), (True, _normalized)):
        diag = ws.preview_entity_link(_spec(left_id, right_id, normalize=normalize))
        oracle = _oracle_link(left, right, key_fn)

        assert diag.left_rows == oracle["left_rows"]
        assert diag.left_null_key_rows == oracle["left_null"] == 2
        assert diag.left_matched_rows == oracle["matched"]
        assert diag.left_non_null_unmatched_rows == oracle["orphans"]
        assert diag.right_null_key_rows == oracle["right_null"] == 1
        assert (
            diag.left_matched_rows + diag.left_null_key_rows + diag.left_non_null_unmatched_rows
            == diag.left_rows
        )
        # NULL-key rows are reported as unmatched but are distinct from orphan keys.
        assert diag.left_unmatched_rows == oracle["left_null"] + oracle["orphans"]
        assert diag.result_rows == oracle["result_rows"]
        assert diag.row_multiplier == oracle["multiplier"]
        assert diag.multiplicity_buckets == oracle["buckets"]
        assert sum(diag.multiplicity_buckets.values()) == diag.left_rows

    exact = ws.preview_entity_link(_spec(left_id, right_id, normalize=False))
    assert exact.left_non_null_unmatched_rows == 3  # "C", "D", "d " are orphan keys
    normalized = ws.preview_entity_link(_spec(left_id, right_id, normalize=True))
    assert normalized.left_non_null_unmatched_rows == 3  # same orphans after trim/lowercase


def test_null_and_zero_left_rows_degenerate_multiplier_defaults() -> None:
    left: list[str | None] = ["A", None]
    right: list[str | None] = ["Q", "R"]
    ws, left_id, right_id = _make_link_workspace(left, right)
    diag = ws.preview_entity_link(_spec(left_id, right_id, normalize=False))
    assert diag.left_matched_rows == 0
    assert diag.left_null_key_rows == 1
    assert diag.left_non_null_unmatched_rows == 1
    assert diag.row_multiplier == 1.0
    assert diag.key_match_breakdown == {"exact": 0, "normalized": 0, "canonical": 0}
    assert diag.multiplicity_buckets == {"0": 2, "1": 0, "2": 0, "3_5": 0, "6_plus": 0}


def test_skewed_one_to_many_multiplicity_buckets() -> None:
    right_multiplicity = {"K1": 1, "K2": 2, "K3": 3, "K4": 5, "K5": 6, "K6": 9, "K7": 1}
    right: list[str | None] = [k for k, n in right_multiplicity.items() for _ in range(n)]
    right.append(None)
    # K0 never appears on the right; K7 appears twice on the left; one NULL-key left row.
    left: list[str | None] = ["K0", "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K7", None]
    ws, left_id, right_id = _make_link_workspace(left, right)

    diag = ws.preview_entity_link(_spec(left_id, right_id, normalize=False))
    oracle = _oracle_link(left, right, _exact)

    assert oracle["buckets"] == {"0": 2, "1": 3, "2": 1, "3_5": 2, "6_plus": 2}
    assert diag.multiplicity_buckets == oracle["buckets"]
    assert sum(diag.multiplicity_buckets.values()) == diag.left_rows == len(left)
    assert diag.result_rows == oracle["result_rows"]
    assert diag.row_multiplier == oracle["multiplier"] > 1.0
    assert diag.fan_out_detected is True
    assert diag.left_null_key_rows == 1
    assert diag.left_non_null_unmatched_rows == 1


def test_key_match_tier_breakdown_exact_normalized_canonical() -> None:
    left: list[str | None] = ["P001", "P001", "P002", " p003", "7", "12", None, "orphan"]
    right: list[str | None] = ["P001", "P002", "P003", "P007", "P012", "Q500"]
    ws, left_id, right_id = _make_link_workspace(left, right)

    plan = ws.plan_entity_link(left_id, right_id, left_keys=["sample_id"], right_keys=["sample_id"])
    diag = plan["diagnostics"]
    assert plan["key_match_mode"] == "canonical"

    exact = _oracle_link(left, right, _exact)
    normalized = _oracle_link(left, right, _normalized)
    canonical = _oracle_link(left, right, _canonical)
    assert (exact["matched"], normalized["matched"], canonical["matched"]) == (3, 4, 6)

    assert diag["left_matched_rows"] == canonical["matched"]
    assert diag["key_match_breakdown"] == {
        "exact": exact["matched"],
        "normalized": normalized["matched"] - exact["matched"],
        "canonical": canonical["matched"] - normalized["matched"],
    }
    assert sum(diag["key_match_breakdown"].values()) == diag["left_matched_rows"]
    assert diag["left_null_key_rows"] == canonical["left_null"] == 1
    assert diag["left_non_null_unmatched_rows"] == canonical["orphans"] == 1
    assert diag["multiplicity_buckets"] == canonical["buckets"]
    assert diag["row_multiplier"] == canonical["multiplier"]

    # Same left/right, explicit exact vs normalized specs report their own tiers.
    exact_diag = ws.preview_entity_link(_spec(left_id, right_id, normalize=False))
    assert exact_diag.key_match_breakdown == {
        "exact": exact["matched"],
        "normalized": 0,
        "canonical": 0,
    }
    norm_diag = ws.preview_entity_link(_spec(left_id, right_id, normalize=True))
    assert norm_diag.key_match_breakdown == {
        "exact": exact["matched"],
        "normalized": normalized["matched"] - exact["matched"],
        "canonical": 0,
    }


def test_composite_key_tier_breakdown() -> None:
    ws = FabricWorkspace()
    left_rows = [("P001", "T1", 1), ("p002 ", "T1", 2), ("P003", "T2", 3), ("P004", "T9", 4)]
    right_rows = [("P001", "T1", "x"), ("P002", "t1", "y"), ("P003", "T1", "z")]
    ws.add_dataset_bytes(
        _csv_bytes(["subject_id", "timepoint", "val"], left_rows), source_name="cl.csv"
    )
    ws.add_dataset_bytes(
        _csv_bytes(["subject_id", "timepoint", "assay"], right_rows), source_name="cr.csv"
    )
    spec = EntityLinkSpec(
        view_id="comp_view",
        title="comp",
        left_id="cl",
        right_id="cr",
        left_keys=("subject_id", "timepoint"),
        right_keys=("subject_id", "timepoint"),
        normalize_keys=True,
    )
    diag = ws.preview_entity_link(spec)

    def exact_key(row: tuple[Any, ...]) -> tuple[str, str]:
        return (row[0], row[1])

    def norm_key(row: tuple[Any, ...]) -> tuple[str, str]:
        return (row[0].strip().lower(), row[1].strip().lower())

    right_exact = {exact_key(r) for r in right_rows}
    right_norm = {norm_key(r) for r in right_rows}
    exact_matched = sum(exact_key(r) in right_exact for r in left_rows)
    norm_matched = sum(norm_key(r) in right_norm for r in left_rows)
    assert (exact_matched, norm_matched) == (1, 2)

    assert diag.left_matched_rows == norm_matched
    assert diag.key_match_breakdown == {
        "exact": exact_matched,
        "normalized": norm_matched - exact_matched,
        "canonical": 0,
    }
    assert diag.left_non_null_unmatched_rows == len(left_rows) - norm_matched
    assert diag.multiplicity_buckets == {"0": 2, "1": 2, "2": 0, "3_5": 0, "6_plus": 0}
    assert diag.row_multiplier == 1.0


def test_canonical_collision_is_refused_instead_of_silent_fan_out() -> None:
    left: list[str | None] = ["SUB-01", "SUB-02", "01", "03"]
    right: list[str | None] = ["SUB-01", "SUB-02", "PAT-01"]
    ws, left_id, right_id = _make_link_workspace(left, right)

    # Oracle: canonicalizing would collapse SUB-01/PAT-01 onto core "1" and fan out the left.
    right_cores = Counter(_canonical(v) for v in right if v is not None)
    assert right_cores["1"] == 2
    would_be = _oracle_link(left, right, _canonical)
    assert would_be["multiplier"] > 1.0

    plan = ws.plan_entity_link(left_id, right_id, left_keys=["sample_id"], right_keys=["sample_id"])
    diag = plan["diagnostics"]
    assert plan["key_match_mode"] != "canonical"
    assert diag["key_match_breakdown"]["canonical"] == 0

    safe = _oracle_link(left, right, _exact)
    assert diag["left_matched_rows"] == safe["matched"] == 2
    assert diag["result_rows"] == safe["result_rows"] == len(left)
    assert diag["row_multiplier"] == safe["multiplier"] == 1.0
    assert diag["fan_out_detected"] is False
    assert diag["left_non_null_unmatched_rows"] == safe["orphans"] == 2


# --------------------------------------------------------------------------- entity-overlap UpSet


def _oracle_partition(
    sets_by_dataset: dict[str, set[str]],
) -> dict[tuple[str, ...], int]:
    union = set().union(*sets_by_dataset.values())
    regions: Counter[tuple[str, ...]] = Counter()
    for entity in union:
        regions[tuple(sorted(d for d, s in sets_by_dataset.items() if entity in s))] += 1
    return dict(regions)


def _add_id_dataset(ws: FabricWorkspace, name: str, column: str, ids: Sequence[str]) -> str:
    payload = _csv_bytes([column, "value"], [(v, float(i) + 0.25) for i, v in enumerate(ids)])
    return ws.add_dataset_bytes(payload, source_name=f"{name}.csv")[0].dataset_id


def test_upset_four_datasets_partition_sum_invariant_canonical() -> None:
    raw = {
        "ds_a": ["0001", "0002", "0003", "0004", "0005", "0006"],
        "ds_b": ["SUB-0002", "SUB-0003", "SUB-0007", "SUB-0008"],
        "ds_c": ["3", "4", "7", "9", "10"],
        "ds_d": ["P-0001", "P-0003", "P-0009", "P-0011"],
    }
    columns = {
        "ds_a": "subject_id",
        "ds_b": "participant_id",
        "ds_c": "patient_id",
        "ds_d": "sample_id",
    }
    ws = FabricWorkspace()
    for name, ids in raw.items():
        _add_id_dataset(ws, name, columns[name], ids)

    result = ws.compute_entity_overlap_upset()
    json.dumps(result)  # must be JSON serializable

    oracle_sets = {name: {_canonical(v) for v in ids} for name, ids in raw.items()}
    # Oracle precondition: canonicalization causes no within-dataset collision here.
    assert all(len(oracle_sets[n]) == len(raw[n]) for n in raw)
    expected_regions = _oracle_partition(oracle_sets)
    expected_union = set().union(*oracle_sets.values())

    assert result["match_mode"] == "canonical"
    assert result["total_union_entities"] == len(expected_union)
    assert [d["dataset_id"] for d in result["datasets"]] == list(raw)
    for entry in result["datasets"]:
        assert entry["key_column"] == columns[entry["dataset_id"]]
        assert entry["distinct_entities"] == len(oracle_sets[entry["dataset_id"]])

    got = {tuple(sorted(i["dataset_ids"])): i["count"] for i in result["intersections"]}
    assert len(expected_regions) <= 16
    assert got == expected_regions
    assert sum(i["count"] for i in result["intersections"]) == len(expected_union)
    for item in result["intersections"]:
        assert item["degree"] == len(item["dataset_ids"])
        assert item["count"] >= 1
        assert len(item["sample_entities"]) == min(item["count"], 10)
    order = [(-i["count"], -i["degree"], i["dataset_ids"]) for i in result["intersections"]]
    assert order == sorted(order)

    # The all-four intersection is exactly the raw set intersection.
    four_way = set.intersection(*oracle_sets.values())
    four_key = tuple(sorted(raw))
    assert got.get(four_key, 0) == len(four_way)


def test_upset_refuses_canonical_when_it_collides_within_a_dataset() -> None:
    raw = {
        "ds_a": ["SUB-01", "PAT-01", "SUB-02", "SUB-03"],
        "ds_b": ["sub-01 ", "SUB-02", "SUB-09"],
    }
    ws = FabricWorkspace()
    for name, ids in raw.items():
        _add_id_dataset(ws, name, "subject_id", ids)

    # Oracle: canonical would merge SUB-01 and PAT-01 (both core "1") inside ds_a.
    assert len({_canonical(v) for v in raw["ds_a"]}) < len(raw["ds_a"])

    result = ws.compute_entity_overlap_upset(["ds_a", "ds_b"])
    oracle_sets = {n: {_normalized(v) for v in ids} for n, ids in raw.items()}
    assert all(len(oracle_sets[n]) == len(raw[n]) for n in raw)
    assert result["match_mode"] == "normalized"
    assert result["total_union_entities"] == len(set().union(*oracle_sets.values())) == 5
    distinct = {d["dataset_id"]: d["distinct_entities"] for d in result["datasets"]}
    assert distinct == {"ds_a": 4, "ds_b": 3}
    got = {tuple(i["dataset_ids"]): i["count"] for i in result["intersections"]}
    assert got == _oracle_partition(oracle_sets)
    assert sum(got.values()) == result["total_union_entities"]


def test_upset_falls_back_to_exact_and_respects_max_datasets() -> None:
    raw = {
        "ds_a": ["ID-1", "id-1", "ID-2"],
        "ds_b": ["ID-1", "ID-3"],
        "ds_c": ["ID-2", "ID-3"],
    }
    ws = FabricWorkspace()
    for name, ids in raw.items():
        _add_id_dataset(ws, name, "subject_id", ids)

    full = ws.compute_entity_overlap_upset()
    assert full["match_mode"] == "exact"
    exact_sets = {n: set(ids) for n, ids in raw.items()}
    assert {tuple(i["dataset_ids"]): i["count"] for i in full["intersections"]} == (
        _oracle_partition(exact_sets)
    )

    capped = ws.compute_entity_overlap_upset(max_datasets=2)
    assert [d["dataset_id"] for d in capped["datasets"]] == ["ds_a", "ds_b"]
    assert capped["total_union_entities"] == len(exact_sets["ds_a"] | exact_sets["ds_b"])

    empty = FabricWorkspace().compute_entity_overlap_upset()
    assert empty["datasets"] == []
    assert empty["intersections"] == []
    assert empty["total_union_entities"] == 0


# --------------------------------------------------------------------------- schema matrix


def _raw_column(rows: Sequence[dict[str, str]], column: str) -> list[str]:
    return [r.get(column, "") for r in rows]


def test_schema_matrix_asymmetric_three_dataset_coverage_and_flags() -> None:
    header_a = ["subject_id", "hippocampus_vol [mm3]", "score", "conc [ng/mL]", "scanner_coil"]
    rows_a = [
        ["0001", "3500.5", "1", "1.5", "c32"],
        ["0002", "", "2", "<LOD", "c32"],
        ["0003", "3400.0", "3", "2.5", ""],
        ["0004", "3300.0", "4", "3.5", "c64"],
    ]
    header_b = ["subject_id", "hippocampus_vol [mL]", "score", "conc [ng/mL]", "batch_lot"]
    rows_b = [["0011", "3.5", "1.5", "1.0", "L1"], ["0012", "3.4", "2.5", "2.0", "L2"]]
    header_c = ["subject_id", "hippocampus_vol [mm3]", "score", "conc [ng/mL]"]
    rows_c = [
        ["0021", "3100.0", "5", "<LOD"],
        ["0022", "", "6", "2.2"],
        ["0023", "3000.0", "7", ""],
        ["0024", "3050.0", "8", "3.1"],
        ["0025", "", "9", "4.0"],
    ]
    ws = FabricWorkspace()
    ids = []
    for name, header, rows in (
        ("ds_a", header_a, rows_a),
        ("ds_b", header_b, rows_b),
        ("ds_c", header_c, rows_c),
    ):
        ids.append(ws.add_dataset_bytes(_csv_bytes(header, rows), source_name=f"{name}.csv")[0])
    ds_ids = [r.dataset_id for r in ids]
    plan = ws.plan_alignment(ds_ids)
    matrix = plan["schema_matrix"]
    json.dumps(matrix)

    assert matrix["datasets"] == [
        {"dataset_id": "ds_a", "name": "ds_a", "row_count": 4},
        {"dataset_id": "ds_b", "name": "ds_b", "row_count": 2},
        {"dataset_id": "ds_c", "name": "ds_c", "row_count": 5},
    ]

    rows = matrix["rows"]
    flags = [(r["is_aligned"], r["is_exclusive"]) for r in rows]
    assert all(r["is_aligned"] != r["is_exclusive"] for r in rows)
    assert flags == sorted(flags, key=lambda f: not f[0])  # aligned first, exclusive after
    by_name = {r["concept_name"]: r for r in rows}

    def raw_cov(raw_rows: list[list[str]], idx: int) -> float:
        col = np.array([r[idx] != "" for r in raw_rows], dtype=float)
        return round(float(col.mean()), 4)

    # Partial coverage + present/absent cells for the aligned volume concept.
    vol = by_name["hippocampus_vol"]
    assert vol["is_aligned"] and not vol["is_exclusive"]
    assert vol["unit_conflict"] is False
    assert vol["resolved_unit"] == "mm3"
    assert vol["cells"]["ds_a"]["coverage_ratio"] == raw_cov(rows_a, 1) == 0.75
    assert vol["cells"]["ds_c"]["coverage_ratio"] == raw_cov(rows_c, 1) == 0.6
    assert vol["cells"]["ds_b"] == {
        "source_column": None,
        "present": False,
        "coverage_ratio": 0.0,
        "sqlite_type": None,
        "unit": None,
        "n_censored": 0,
    }

    # mL volume is NOT merged with mm3 volume: it stays a machine-exclusive unit conflict.
    ml_row = by_name["hippocampus_vol_ml"]
    assert ml_row["is_exclusive"] and ml_row["unit_conflict"] is True
    assert ml_row["resolved_unit"] == "mL"
    assert [d for d, c in ml_row["cells"].items() if c["present"]] == ["ds_b"]
    assert ml_row["cells"]["ds_b"]["coverage_ratio"] == 1.0

    # INTEGER + REAL promotes to REAL without losing the per-dataset source types.
    score = by_name["score"]
    assert score["type_promoted"] is True
    assert score["resolved_type"] == "REAL"
    assert [score["cells"][d]["sqlite_type"] for d in ds_ids] == ["INTEGER", "REAL", "INTEGER"]
    assert all(score["cells"][d]["coverage_ratio"] == 1.0 for d in ds_ids)

    # '<LOD' censored tokens are flagged and counted, not coerced.
    conc = by_name["conc"]
    assert conc["has_censored"] is True
    raw_censored_a = sum(v.startswith("<") for v in (r[3] for r in rows_a))
    raw_censored_c = sum(v.startswith("<") for v in (r[3] for r in rows_c))
    assert conc["cells"]["ds_a"]["n_censored"] == raw_censored_a == 1
    assert conc["cells"]["ds_c"]["n_censored"] == raw_censored_c == 1
    assert conc["cells"]["ds_b"]["present"] is False

    # Machine-exclusive columns get a single present cell with exact coverage.
    exclusive_names = {r["concept_name"] for r in rows if r["is_exclusive"]}
    assert {"scanner_coil", "batch_lot", "hippocampus_vol_ml"} <= exclusive_names
    coil = by_name["scanner_coil"]
    assert coil["unit_conflict"] is False and coil["type_promoted"] is False
    assert coil["cells"]["ds_a"]["coverage_ratio"] == raw_cov(rows_a, 4) == 0.75
    assert not coil["cells"]["ds_b"]["present"] and not coil["cells"]["ds_c"]["present"]
    assert by_name["batch_lot"]["cells"]["ds_b"]["coverage_ratio"] == 1.0

    # Every dataset appears in every row's cells.
    assert all(set(r["cells"]) == set(ds_ids) for r in rows)

    # Explicit override aligns the mL/mm3 concept and flags the unit conflict row.
    overridden = ws.plan_alignment(ds_ids, allow_unit_mismatch=True)["schema_matrix"]["rows"]
    conflict_rows = [r for r in overridden if r["unit_conflict"]]
    assert conflict_rows
    assert all(r["is_aligned"] for r in conflict_rows)
    assert all(r["resolved_unit"] is None for r in conflict_rows)
    assert not any(r["concept_name"] == "hippocampus_vol_ml" for r in overridden)


def test_mn_cartesian_explosion_safety_cap_blocks_plan_and_creation() -> None:
    # Two 600-row datasets sharing one constant key would produce 360,000 rows (> 250,000 cap).
    rows_a = [["K", str(i)] for i in range(600)]
    rows_b = [["K", str(i * 2)] for i in range(600)]
    ws = FabricWorkspace()
    ws.add_dataset_bytes(_csv_bytes(["grp", "val_a"], rows_a), source_name="wide_a.csv")
    ws.add_dataset_bytes(_csv_bytes(["grp", "val_b"], rows_b), source_name="wide_b.csv")

    plan = ws.plan_entity_link(
        "wide_a",
        "wide_b",
        left_keys=["grp"],
        right_keys=["grp"],
        allow_many_to_many=True,
    )
    assert plan["diagnostics"]["cardinality"] == "M:N"
    assert plan["diagnostics"]["result_rows"] == 360_000
    assert plan["mn_cap_exceeded"] is True
    assert plan["can_materialize"] is False
    assert plan["max_mn_result_rows"] == 250_000

    with pytest.raises(LinkIntegrityError, match="safety cap"):
        ws.create_auto_linked_view(
            "wide_a",
            "wide_b",
            left_keys=["grp"],
            right_keys=["grp"],
            allow_many_to_many=True,
        )

    # Smaller M:N joins under the 250,000-row cap continue to materialize cleanly when allowed.
    small_a = [["K", str(i)] for i in range(10)]
    small_b = [["K", str(i)] for i in range(10)]
    ws.add_dataset_bytes(_csv_bytes(["grp", "val_a"], small_a), source_name="small_a.csv")
    ws.add_dataset_bytes(_csv_bytes(["grp", "val_b"], small_b), source_name="small_b.csv")
    small_plan = ws.plan_entity_link(
        "small_a",
        "small_b",
        left_keys=["grp"],
        right_keys=["grp"],
        allow_many_to_many=True,
    )
    assert small_plan["mn_cap_exceeded"] is False
    assert small_plan["can_materialize"] is True
    desc = ws.create_auto_linked_view(
        "small_a",
        "small_b",
        left_keys=["grp"],
        right_keys=["grp"],
        allow_many_to_many=True,
    )
    assert desc.row_count == 100
