"""Tests for the vectorized visibility API, suggestion caching, and align/link diagnostics."""

from __future__ import annotations

import json
import math
import time
import uuid
from typing import Any

import numpy as np
import pytest

from labboard_fabric.benchmarks import build_default_workloads
from labboard_fabric.server import LabBoardMiddleware

# ----------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------


def _multipart(
    files: list[tuple[str, bytes]],
    fields: list[tuple[str, str]] | None = None,
) -> tuple[str, bytes]:
    boundary = f"----lb{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for name, value in fields or []:
        header = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        parts.append(f"{header}{value}\r\n".encode())
    for filename, content in files:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
                "Content-Type: text/csv\r\n\r\n"
            ).encode()
            + content
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}", b"".join(parts)


def _upload(
    mw: LabBoardMiddleware,
    files: list[tuple[str, str]],
    *,
    fields: list[tuple[str, str]] | None = None,
    query: str = "",
) -> dict[str, Any]:
    ctype, body = _multipart([(n, c.encode()) for n, c in files], fields)
    resp = mw.dispatch("POST", f"/api/datasets/upload{query}", {"Content-Type": ctype}, body)
    assert resp.status == 201, resp.body
    return json.loads(resp.body)


def _post(mw: LabBoardMiddleware, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    resp = mw.dispatch(
        "POST", path, {"Content-Type": "application/json"}, json.dumps(payload).encode()
    )
    return resp.status, json.loads(resp.body)


def _get(mw: LabBoardMiddleware, path: str) -> dict[str, Any]:
    resp = mw.dispatch("GET", path, {})
    assert resp.status == 200, resp.body
    return json.loads(resp.body)


def _csv(header: list[str], rows: list[list[Any]]) -> str:
    def cell(v: Any) -> str:
        return "" if v is None else str(v)

    return "\n".join([",".join(header), *(",".join(cell(v) for v in r) for r in rows)]) + "\n"


# Independent reference oracle: pure-Python ranks + closed-form OLS (no engine code reused).


def _oracle_avg_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def _oracle_pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 1e-12 or syy <= 1e-12:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / math.sqrt(sxx * syy)


def _oracle_pair(
    col_x: list[float | None], col_y: list[float | None]
) -> dict[str, float | int | None]:
    pairs = [(x, y) for x, y in zip(col_x, col_y, strict=True) if x is not None and y is not None]
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    out: dict[str, float | int | None] = {"n": len(pairs), "r": None, "rho": None}
    r = _oracle_pearson(xs, ys)
    if r is None:
        return out
    out["r"] = r
    out["rho"] = _oracle_pearson(_oracle_avg_ranks(xs), _oracle_avg_ranks(ys))
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sum(
        (x - mx) ** 2 for x in xs
    )
    out["slope"] = slope
    out["intercept"] = my - slope * mx
    return out


def _oracle_group(
    groups: list[str | None], values: list[float | None]
) -> tuple[float, dict[str, list[float]]]:
    buckets: dict[str, list[float]] = {}
    for g, v in zip(groups, values, strict=True):
        if g is not None and v is not None:
            buckets.setdefault(g, []).append(v)
    allv = [v for b in buckets.values() for v in b]
    grand = sum(allv) / len(allv)
    ss_total = sum((v - grand) ** 2 for v in allv)
    ss_between = sum(len(b) * (sum(b) / len(b) - grand) ** 2 for b in buckets.values())
    return (ss_between / ss_total if ss_total > 0 else 0.0), buckets


# ----------------------------------------------------------------------------------------------
# vectorized statistics vs oracle
# ----------------------------------------------------------------------------------------------


def _messy_table(n: int = 360) -> tuple[str, dict[str, list[Any]]]:
    rng = np.random.default_rng(11)
    cols: dict[str, list[Any]] = {k: [] for k in ("grp", "a", "b", "c", "d", "e", "lod")}
    for i in range(n):
        grp = ("alpha", "beta", "gamma")[i % 3]
        a = round(rng.normal(50, 10), 2)
        b = round(0.6 * a + rng.normal(0, 8), 2) if i % 13 else None  # NULLs
        c = float(rng.integers(0, 10))  # heavy ties, includes 0
        d = round(-0.4 * a + 3 * (i % 3) + rng.normal(0, 5), 3) if i % 17 else None
        e = 7.0  # constant measure -> no fit
        lod = "<LOD" if i % 11 == 0 else (None if i % 19 == 0 else round(rng.uniform(1, 90), 2))
        for k, v in zip(cols, (grp, a, b, c, d, e, lod), strict=True):
            cols[k].append(v)
    rows = [[cols[k][i] for k in cols] for i in range(n)]
    return _csv(list(cols), rows), cols


def test_vectorized_pearson_spearman_ols_eta_match_independent_oracle() -> None:
    csv_text, cols = _messy_table()
    mw = LabBoardMiddleware(":memory:")
    try:
        _upload(mw, [("messy.csv", csv_text)])
        vis = _get(mw, "/api/targets/messy/visibility")
        numeric = {(a["x_col"], a["y_col"]): a for a in vis["numeric_associations"]}
        assert len(numeric) >= 6

        def values(col: str) -> list[float | None]:
            return [
                float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
                for v in cols[col]
            ]

        checked = 0
        for (x_col, y_col), item in numeric.items():
            expected = _oracle_pair(values(x_col), values(y_col))
            assert item["n_paired"] == expected["n"], (x_col, y_col)
            assert item["n_excluded_null"] == len(cols["a"]) - expected["n"]
            if expected["r"] is None:
                assert item["fit_available"] is False
                assert item["r"] is None and item["spearman_rho"] is None
                continue
            assert item["fit_available"] is True
            assert item["r"] == pytest.approx(expected["r"], abs=2e-4)
            assert item["spearman_rho"] == pytest.approx(expected["rho"], abs=2e-4)
            assert item["slope"] == pytest.approx(expected["slope"], rel=1e-4, abs=1e-5)
            assert item["intercept"] == pytest.approx(expected["intercept"], rel=1e-4, abs=1e-4)
            checked += 1
        assert checked >= 4

        # Pairs with the constant measure are present but never fit.
        const_pairs = [a for (x, y), a in numeric.items() if "e" in (x, y)]
        assert const_pairs and all(not a["fit_available"] for a in const_pairs)

        # Heavy ties + NULLs must still produce tie-aware rho (not equal to r in general).
        a_c = numeric[("a", "c")]
        assert a_c["spearman_rho"] is not None and a_c["spearman_rho"] != a_c["r"]

        # Mixed <LOD TEXT column participates through its numeric subset only.
        lod_pairs = [a for (x, y), a in numeric.items() if "lod" in (x, y)]
        assert lod_pairs
        n_numeric_lod = sum(isinstance(v, float) for v in cols["lod"])
        for item in lod_pairs:
            other = item["y_col"] if item["x_col"] == "lod" else item["x_col"]
            assert item["n_paired"] == _oracle_pair(values("lod"), values(other))["n"]
            assert item["n_paired"] <= n_numeric_lod
        assert vis["histograms"]["lod"]["is_censored"] is True
        assert vis["histograms"]["lod"]["n_censored"] == sum(v == "<LOD" for v in cols["lod"])

        # Grouped eta^2 + box stats.
        grouped = {(g["group_col"], g["measure_col"]): g for g in vis["grouped_associations"]}
        for meas in ("a", "b", "c", "d"):
            item = grouped[("grp", meas)]
            eta, buckets = _oracle_group(cols["grp"], values(meas))
            assert item["eta_squared"] == pytest.approx(eta, abs=2e-4)
            assert item["n_valid"] == sum(len(b) for b in buckets.values())
            for grp in item["groups"]:
                ref = np.asarray(buckets[grp["group"]])
                assert grp["n"] == ref.size
                assert grp["min"] == pytest.approx(ref.min(), abs=1e-3)
                assert grp["max"] == pytest.approx(ref.max(), abs=1e-3)
                assert grp["q25"] == pytest.approx(np.percentile(ref, 25), abs=1e-3)
                assert grp["median"] == pytest.approx(np.median(ref), abs=1e-3)
                assert grp["q75"] == pytest.approx(np.percentile(ref, 75), abs=1e-3)
                assert grp["mean"] == pytest.approx(ref.mean(), abs=1e-3)

        # Histograms: 16 bins, counts equal the number of finite values.
        hist_a = vis["histograms"]["a"]
        assert len(hist_a["bins"]) == 16
        assert sum(b["count"] for b in hist_a["bins"]) == 360

        # Scatter points are deterministic, bounded, and drawn from paired rows only.
        for item in vis["numeric_associations"]:
            assert len(item["points"]) <= 320
            assert all(len(p) == 2 for p in item["points"])
        again = _get(mw, "/api/targets/messy/visibility")
        assert again["numeric_associations"] == vis["numeric_associations"]
    finally:
        mw.close()


def test_preview_rows_are_bounded_and_totals_are_exact() -> None:
    n = 900
    rows = [[i, i % 7, (i * 37) % 101] for i in range(n)]
    mw = LabBoardMiddleware(":memory:")
    try:
        _upload(mw, [("wide.csv", _csv(["idx", "bucket", "val"], rows))])
        vis = _get(mw, "/api/targets/wide/visibility")
        assert vis["total_rows"] == n
        assert vis["returned_rows"] == len(vis["rows"]) == 500
        assert vis["rows_sampled"] is True
        small = _get(mw, "/api/targets/wide/visibility?limit=20&offset=10")
        assert [r["idx"] for r in small["rows"]] == list(range(10, 30))
        assert small["total_rows"] == n
    finally:
        mw.close()


# ----------------------------------------------------------------------------------------------
# aligned-union diagnostics: Simpson's paradox and scale shift
# ----------------------------------------------------------------------------------------------


def _align(mw: LabBoardMiddleware, ds_ids: list[str]) -> str:
    status, data = _post(mw, "/api/views/align", {"dataset_ids": ds_ids})
    assert status == 201, data
    return str(data["descriptor"]["target_id"])


def test_simpson_paradox_flags_sign_reversal_and_hidden_within_source_trend() -> None:
    rng = np.random.default_rng(5)
    # Within each site y rises with x, but site B sits at higher x and much lower y.
    site_a = [[x, round(0.8 * x + rng.normal(0, 0.6), 3)] for x in range(1, 25)]
    site_b = [[x, round(0.8 * x - 80 + rng.normal(0, 0.6), 3)] for x in range(30, 54)]
    mw = LabBoardMiddleware(":memory:")
    try:
        _upload(
            mw,
            [
                ("site_a.csv", _csv(["x", "y"], site_a)),
                ("site_b.csv", _csv(["x", "y"], site_b)),
            ],
        )
        view_id = _align(mw, ["site_a", "site_b"])
        vis = _get(mw, f"/api/targets/{view_id}/visibility")
        diag = vis["alignment_diagnostics"]
        assert [s["dataset_id"] for s in diag["sources"]] == ["site_a", "site_b"]
        assert [s["row_count"] for s in diag["sources"]] == [24, 24]

        xy = next(a for a in vis["numeric_associations"] if {a["x_col"], a["y_col"]} == {"x", "y"})
        assert xy["r"] < -0.5  # pooled trend is negative ...
        trends = {t["dataset_id"]: t for t in xy["source_trends"]}
        assert (
            trends["site_a"]["r"] > 0.9 and trends["site_b"]["r"] > 0.9
        )  # ... within sites positive
        assert trends["site_a"]["slope"] == pytest.approx(0.8, abs=0.1)
        assert xy["simpson_paradox"] is True
        assert {len(p) for p in xy["points"]} == {3}
        assert {p[2] for p in xy["points"]} == {0, 1}

        sources_by_idx = {i: s["dataset_id"] for i, s in enumerate(diag["sources"])}
        for px, py, si in xy["points"]:
            assert (px < 30) == (sources_by_idx[si] == "site_a")
            assert math.isfinite(py)
    finally:
        mw.close()

    # Pooled association is strong while no single source shows a trend.
    flat_c = [[x, y] for x, y in zip(range(20), [0, 1] * 10, strict=True)]
    flat_d = [[x, 50 + y] for x, y in zip(range(20, 40), [0, 1] * 10, strict=True)]
    mw2 = LabBoardMiddleware(":memory:")
    try:
        _upload(
            mw2,
            [("lab_c.csv", _csv(["x", "y"], flat_c)), ("lab_d.csv", _csv(["x", "y"], flat_d))],
        )
        vis2 = _get(mw2, f"/api/targets/{_align(mw2, ['lab_c', 'lab_d'])}/visibility")
        xy2 = next(
            a for a in vis2["numeric_associations"] if {a["x_col"], a["y_col"]} == {"x", "y"}
        )
        assert xy2["r"] > 0.8
        assert all(abs(t["r"]) < 0.12 for t in xy2["source_trends"])
        assert xy2["simpson_paradox"] is True
    finally:
        mw2.close()

    # Consistent sources: same trend inside and across sources -> no paradox.
    cons_e = [[x, 2 * x + (x % 3)] for x in range(1, 25)]
    cons_f = [[x, 2 * x + (x % 3)] for x in range(25, 49)]
    mw3 = LabBoardMiddleware(":memory:")
    try:
        _upload(
            mw3,
            [("cons_e.csv", _csv(["x", "y"], cons_e)), ("cons_f.csv", _csv(["x", "y"], cons_f))],
        )
        vis3 = _get(mw3, f"/api/targets/{_align(mw3, ['cons_e', 'cons_f'])}/visibility")
        xy3 = next(
            a for a in vis3["numeric_associations"] if {a["x_col"], a["y_col"]} == {"x", "y"}
        )
        assert xy3["r"] > 0.95
        assert xy3["simpson_paradox"] is False
    finally:
        mw3.close()


def test_thousand_fold_scale_shift_between_sources_is_warned() -> None:
    rng = np.random.default_rng(3)
    lab_1 = [[round(rng.uniform(1, 20), 3), round(rng.normal(100, 15), 3), i] for i in range(30)]
    lab_2 = [
        [round(rng.uniform(1, 20) * 1000.0, 1), round(rng.normal(100, 15), 3), i] for i in range(30)
    ]
    mw = LabBoardMiddleware(":memory:")
    try:
        _upload(
            mw,
            [
                ("lab_one.csv", _csv(["assay", "control", "n"], lab_1)),
                ("lab_two.csv", _csv(["assay", "control", "n"], lab_2)),
            ],
        )
        vis = _get(mw, f"/api/targets/{_align(mw, ['lab_one', 'lab_two'])}/visibility")
        per = vis["alignment_diagnostics"]["per_measure_sources"]
        assay = per["assay"]
        assert assay["scale_shift_warning"] is True
        assert assay["median_ratio"] is not None and assay["median_ratio"] >= 50.0
        assert assay["max_standardized_shift"] >= 2.0
        by_id = {s["dataset_id"]: s for s in assay["sources"]}
        ref = np.asarray([r[0] for r in lab_2])
        assert by_id["lab_two"]["n"] == 30
        assert by_id["lab_two"]["median"] == pytest.approx(np.median(ref), rel=1e-5)
        assert by_id["lab_two"]["q25"] == pytest.approx(np.percentile(ref, 25), rel=1e-5)
        assert by_id["lab_two"]["sd"] == pytest.approx(ref.std(ddof=1), rel=1e-4)
        assert per["control"]["scale_shift_warning"] is False
        assert per["control"]["median_ratio"] < 2.0

        matrix = vis["alignment_diagnostics"]["schema_matrix"]
        assert [d["dataset_id"] for d in matrix["datasets"]] == ["lab_one", "lab_two"]
        row = next(r for r in matrix["rows"] if r["column_name"] == "assay")
        assert row["cells"]["lab_one"]["coverage_ratio"] == 1.0
        assert row["is_exclusive"] is False
    finally:
        mw.close()


def test_machine_exclusive_columns_show_zero_coverage_in_schema_matrix() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        _upload(
            mw,
            [
                ("rig_a.csv", _csv(["x", "thermal_drift"], [[i, i * 2] for i in range(12)])),
                ("rig_b.csv", _csv(["x", "luminance_gain"], [[i, i * 3] for i in range(12)])),
            ],
        )
        vis = _get(mw, f"/api/targets/{_align(mw, ['rig_a', 'rig_b'])}/visibility")
        rows = {r["column_name"]: r for r in vis["alignment_diagnostics"]["schema_matrix"]["rows"]}
        assert rows["thermal_drift"]["is_exclusive"] is True
        assert rows["thermal_drift"]["cells"]["rig_b"]["coverage_ratio"] == 0.0
        assert rows["thermal_drift"]["cells"]["rig_b"]["present"] is False
        assert rows["thermal_drift"]["cells"]["rig_a"]["coverage_ratio"] == 1.0
    finally:
        mw.close()


# ----------------------------------------------------------------------------------------------
# entity-link diagnostics
# ----------------------------------------------------------------------------------------------


def _link_fixture(mw: LabBoardMiddleware) -> dict[str, Any]:
    rng = np.random.default_rng(9)
    left_rows = []
    for i in range(1, 41):
        unmatched = i > 30
        age = 70 + (i % 6) if unmatched else 30 + (i % 6)
        left_rows.append([f"S{i:03d}", age, 60 + (i * 7) % 20])
    right_rows = [[f"S{i:03d}", round(rng.normal(5, 1), 3)] for i in range(1, 31)]
    _upload(
        mw,
        [
            ("cohort.csv", _csv(["subject_id", "age", "weight"], left_rows)),
            ("labs.csv", _csv(["subject_id", "biomarker"], right_rows)),
        ],
    )
    status, data = _post(
        mw,
        "/api/views/link",
        {
            "view_id": "cohort_labs",
            "title": "Cohort + labs",
            "left_id": "cohort",
            "right_id": "labs",
            "left_keys": ["subject_id"],
            "right_keys": ["subject_id"],
        },
    )
    assert status == 201, data
    return data


def test_cross_link_flags_and_attrition_bias_shift() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        _link_fixture(mw)
        vis = _get(mw, "/api/targets/cohort_labs/visibility")
        link = vis["linkage_diagnostics"]
        diag = link["diagnostics"]
        assert diag["left_rows"] == 40 and diag["left_unmatched_rows"] == 10
        assert diag["row_multiplier"] == pytest.approx(1.0)
        assert diag["left_null_key_rows"] == 0
        assert diag["left_non_null_unmatched_rows"] == 10
        assert "multiplicity_buckets" in diag and "key_match_breakdown" in diag
        assert diag["multiplicity_buckets"]["0"] == 10
        assert diag["multiplicity_buckets"]["1"] == 30

        for item in vis["numeric_associations"]:
            sides = item["origin_sides"]
            assert len(sides) == 2 and set(sides) <= {"left", "right"}
            assert item["is_cross_link"] is (sides[0] != sides[1])
        by_pair = {frozenset((a["x_col"], a["y_col"])): a for a in vis["numeric_associations"]}
        assert by_pair[frozenset(("age", "weight"))]["is_cross_link"] is False
        assert by_pair[frozenset(("age", "weight"))]["origin_sides"] == ["left", "left"]
        cross = by_pair[frozenset(("age", "biomarker"))]
        assert cross["is_cross_link"] is True
        assert sorted(cross["origin_sides"]) == ["left", "right"]
        expected_cross = sum(a["is_cross_link"] for a in vis["numeric_associations"]) + sum(
            g["is_cross_link"] for g in vis["grouped_associations"]
        )
        assert link["cross_link_association_count"] == expected_cross >= 2

        checks = {c["column_name"]: c for c in link["attrition_checks"]}
        assert set(checks) == {"age", "weight"}
        age = checks["age"]
        assert age["matched"]["n"] == 30 and age["unmatched"]["n"] == 10
        assert age["unmatched"]["median"] > age["matched"]["median"] + 30
        assert age["standardized_shift"] >= 0.5 and age["bias_flagged"] is True
        assert checks["weight"]["bias_flagged"] is False
        assert checks["weight"]["standardized_shift"] < 0.5

        # Plain datasets / aligned views never carry linkage diagnostics.
        assert "linkage_diagnostics" not in _get(mw, "/api/targets/cohort/visibility")
    finally:
        mw.close()


def test_one_to_many_link_collapses_fan_out_before_attrition() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        left = [[f"P{i}", 20 + i] for i in range(1, 13)]
        right = [[f"P{i}", v] for i in range(1, 7) for v in (1, 2, 3)]  # 3 right rows each
        _upload(
            mw,
            [
                ("people.csv", _csv(["pid", "age"], left)),
                ("visits.csv", _csv(["pid", "score"], right)),
            ],
        )
        status, _ = _post(
            mw,
            "/api/views/link",
            {
                "view_id": "people_visits",
                "title": "People + visits",
                "left_id": "people",
                "right_id": "visits",
                "left_keys": ["pid"],
                "right_keys": ["pid"],
            },
        )
        assert status == 201
        vis = _get(mw, "/api/targets/people_visits/visibility")
        link = vis["linkage_diagnostics"]
        assert link["diagnostics"]["row_multiplier"] == pytest.approx(24 / 12)
        assert link["diagnostics"]["multiplicity_buckets"]["3_5"] == 6
        age = next(c for c in link["attrition_checks"] if c["column_name"] == "age")
        assert age["matched"]["n"] == 6 and age["unmatched"]["n"] == 6  # one entry per left row
    finally:
        mw.close()


# ----------------------------------------------------------------------------------------------
# UpSet endpoint, suggestion caching, include_suggestions
# ----------------------------------------------------------------------------------------------


def test_upset_endpoint_returns_exclusive_entity_overlap_partition() -> None:
    sets = {
        "ds_alpha": {f"A{i:02d}" for i in range(1, 9)},
        "ds_beta": {f"A{i:02d}" for i in range(5, 13)},
        "ds_gamma": {f"A{i:02d}" for i in (7, 8, 9, 20, 21)},
    }
    mw = LabBoardMiddleware(":memory:")
    try:
        _upload(
            mw,
            [
                (
                    f"{name}.csv",
                    _csv(["entity_id", "value"], [[e, k] for k, e in enumerate(sorted(ids))]),
                )
                for name, ids in sets.items()
            ],
        )
        upset = _get(mw, "/api/views/upset")
        assert {d["dataset_id"] for d in upset["datasets"]} == set(sets)
        for d in upset["datasets"]:
            assert d["key_column"] == "entity_id"
            assert d["distinct_entities"] == len(sets[d["dataset_id"]])
        assert upset["match_mode"] in {"exact", "normalized", "canonical"}
        union = set().union(*sets.values())
        assert upset["total_union_entities"] == len(union)
        assert sum(i["count"] for i in upset["intersections"]) == len(union)
        for inter in upset["intersections"]:
            members = set(inter["dataset_ids"])
            exact = {e for e in union if {n for n, ids in sets.items() if e in ids} == members}
            assert inter["count"] == len(exact)
            assert inter["degree"] == len(members)
            assert set(inter["sample_entities"]) <= exact
    finally:
        mw.close()


def test_suggestions_are_cached_and_include_suggestions_false_skips_them() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        ws = mw.workspace
        calls = {"align": 0, "link": 0}
        orig_align, orig_link = ws.suggest_attribute_alignments, ws.suggest_entity_links

        def counting_align(*args: Any, **kwargs: Any) -> Any:
            calls["align"] += 1
            return orig_align(*args, **kwargs)

        def counting_link(*args: Any, **kwargs: Any) -> Any:
            calls["link"] += 1
            return orig_link(*args, **kwargs)

        ws.suggest_attribute_alignments = counting_align  # type: ignore[method-assign]
        ws.suggest_entity_links = counting_link  # type: ignore[method-assign]

        files = [
            ("run_one.csv", _csv(["sample_id", "signal"], [[f"R{i}", i * 1.5] for i in range(10)])),
            ("run_two.csv", _csv(["sample_id", "signal"], [[f"R{i}", i * 2.5] for i in range(10)])),
        ]
        # Intermediate file of a batch: suggestions skipped (multipart field and query param).
        first = _upload(mw, [files[0]], fields=[("include_suggestions", "false")])
        assert first["workspace"]["alignment_suggestions"] == []
        assert first["workspace"]["link_suggestions"] == []
        assert calls == {"align": 0, "link": 0}
        assert len(first["workspace"]["datasets"]) == 1

        final = _upload(mw, [files[1]], query="?include_suggestions=true")
        assert final["workspace"]["alignment_suggestions"]
        assert final["workspace"]["link_suggestions"]
        assert calls == {"align": 1, "link": 1}

        # Unchanged catalog state: repeated snapshots reuse the cached suggestions.
        snap1 = _get(mw, "/api/workspace")
        snap2 = _get(mw, "/api/workspace")
        assert calls == {"align": 1, "link": 1}
        assert snap1["alignment_suggestions"] == final["workspace"]["alignment_suggestions"]
        assert snap2["link_suggestions"] == snap1["link_suggestions"]

        # Query-param opt-out returns [] even though a cache exists.
        skipped = _upload(
            mw,
            [
                (
                    "run_three.csv",
                    _csv(["sample_id", "signal"], [["R1", 1.0], ["R2", 2.0], ["R3", 4.0]]),
                )
            ],
            query="?include_suggestions=false",
        )
        assert skipped["workspace"]["alignment_suggestions"] == []
        assert calls == {"align": 1, "link": 1}

        # A catalog change invalidates the cache exactly once.
        _get(mw, "/api/workspace")
        _get(mw, "/api/workspace")
        assert calls == {"align": 2, "link": 2}
    finally:
        mw.close()


# ----------------------------------------------------------------------------------------------
# latency on 10,000 x 25 against the oracle
# ----------------------------------------------------------------------------------------------


def test_visibility_latency_on_10k_by_25_dataset_matches_oracle() -> None:
    workload = build_default_workloads()[0]
    assert workload.workload_id == "csv_10k_mixed"
    mw = LabBoardMiddleware(":memory:")
    try:
        mw.workspace.add_dataset_bytes_with_metrics(
            workload.payload, source_name=workload.source_name
        )
        target = mw.workspace.list_datasets()[0]
        assert target.row_count == 10_000 and len(target.attributes) == 25
        path = f"/api/targets/{target.dataset_id}/visibility"
        mw.dispatch("GET", path, {})  # warm caches / imports

        timings: list[float] = []
        resp = None
        for _ in range(5):
            start = time.perf_counter()
            resp = mw.dispatch("GET", path, {})
            timings.append((time.perf_counter() - start) * 1000.0)
        assert resp is not None and resp.status == 200
        assert min(timings) < 120.0, f"/visibility best-of-5 took {min(timings):.1f} ms"

        vis = json.loads(resp.body)
        assert vis["total_rows"] == 10_000 and vis["returned_rows"] == 500
        assert len(vis["numeric_associations"]) == 24

        rows = mw.workspace.query_rows(target.dataset_id, limit=None)

        def column(name: str) -> list[float | None]:
            out: list[float | None] = []
            for r in rows:
                v = r[name]
                if isinstance(v, str):
                    try:
                        v = float(v)
                    except ValueError:
                        v = None
                out.append(None if v is None else float(v))
            return out

        for item in vis["numeric_associations"][:4] + vis["numeric_associations"][-2:]:
            expected = _oracle_pair(column(item["x_col"]), column(item["y_col"]))
            assert item["n_paired"] == expected["n"]
            assert item["r"] == pytest.approx(expected["r"], abs=2e-4)
            assert item["spearman_rho"] == pytest.approx(expected["rho"], abs=2e-4)
    finally:
        mw.close()
