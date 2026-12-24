"""Vectorized ``/api/targets/<id>/visibility`` analytics plus align/link visual diagnostics."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import numpy as np

from labboard_fabric.catalog import quote_ident
from labboard_fabric.exceptions import CatalogNotFoundError
from labboard_fabric.models import AttributeProfile, DatasetRecord, OrganizedViewDescriptor
from labboard_fabric.stats_models import (
    analyze_univariate_distribution,
    chi2_sf,
    compare_groups_models,
    compute_pca_biplot,
    f_sf,
    fit_bivariate_models,
    t_crit_two_sided,
    t_sf_two_sided,
)
from labboard_fabric.visibility_engine import (
    NumericPanel,
    column_box_stats,
    downsample_indices,
    eta_squared,
    factorize,
    group_sums,
    scan_relation_columns,
    to_float_array,
)
from labboard_fabric.workspace import FabricWorkspace

MAX_PAIR_MEASURES = 24
MAX_SHOWN_GROUPS = 10
MAX_ASSOCIATIONS = 24
HISTOGRAM_BINS = 16
SIMPSON_MIN_SOURCE_N = 5
SCALE_SHIFT_STD_THRESHOLD = 2.5
SCALE_SHIFT_RATIO_THRESHOLD = 50.0
ATTRITION_SHIFT_THRESHOLD = 0.5
_SHIFT_UNDEFINED_CAP = 1000.0

_BOX_KEYS = ("min", "q25", "median", "q75", "max", "mean")


def _natural_group_sort_key(label: str) -> tuple[int, float, str]:
    try:
        num = float(label)
        if math.isfinite(num):
            return (0, num, label)
    except ValueError:
        pass
    return (1, 0.0, label.lower())


def _is_discrete_groupable_attr(attr: AttributeProfile) -> bool:
    return bool(attr.is_discrete_groupable) and attr.n_distinct >= 2


def _is_temporal_axis_attr(attr: AttributeProfile) -> bool:
    return bool(attr.is_temporal_axis or attr.role == "temporal" or attr.logical_type == "temporal")


def _parse_temporal_point(val: Any, logical_type: str) -> tuple[float, str] | None:
    if val is None or isinstance(val, bool):
        return None
    if logical_type in ("integer", "float") or isinstance(val, (int, float)):
        try:
            fval = float(val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(fval):
            return None
        label = str(int(fval)) if fval.is_integer() else str(round(fval, 4))
        return (fval, label)
    text = str(val).strip()
    if not text:
        return None
    iso_candidate = text.replace("Z", "+00:00") if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return (dt.timestamp(), text)
    except ValueError:
        return None


def all_descriptor_attributes(descriptor: OrganizedViewDescriptor) -> list[AttributeProfile]:
    return [
        *descriptor.identifiers,
        *descriptor.dimensions,
        *descriptor.measures,
        *descriptor.temporals,
        *descriptor.metadata_attributes,
    ]


def _rf(value: float, ndigits: int = 4) -> float:
    return round(float(value), ndigits)


def _opt(value: float, ndigits: int = 4) -> float | None:
    return None if not math.isfinite(value) else round(float(value), ndigits)


def _clipped_opt(value: float, ndigits: int = 4) -> float | None:
    return None if not math.isfinite(value) else round(max(-1.0, min(1.0, float(value))), ndigits)


def _relation_columns(conn: Any, relation_name: str) -> set[str]:
    cur = conn.cursor()
    cur.row_factory = None
    rows = cur.execute(f"PRAGMA table_info({quote_ident(relation_name)})").fetchall()
    return {str(r[1]) for r in rows}


def _histogram_payload(
    panel: NumericPanel,
    col_idx: int,
    summary: dict[str, np.ndarray],
    attr: AttributeProfile,
    *,
    is_censored: bool,
) -> dict[str, Any] | None:
    if int(summary["n"][col_idx]) == 0:
        return None
    vals = {k: float(v[col_idx]) for k, v in summary.items()}
    nv = int(vals["n"])
    vmin, vmax = vals["min"], vals["max"]
    if vmin == vmax:
        bins = [{"start": vmin, "end": vmax, "count": nv}]
    else:
        col = panel.sorted_values[:nv, col_idx]
        edges = np.linspace(vmin, vmax, HISTOGRAM_BINS + 1)
        cuts = np.searchsorted(col, edges[:-1], side="left")
        counts = np.diff(np.append(cuts, nv))
        bins = [
            {
                "start": round(float(edges[i]), 6),
                "end": round(float(edges[i + 1]), 6),
                "count": int(counts[i]),
            }
            for i in range(HISTOGRAM_BINS)
        ]
    return {
        "min": round(vmin, 6),
        "max": round(vmax, 6),
        "median": round(vals["median"], 6),
        "mean": round(vals["mean"], 6),
        "stddev": round(vals["stddev"], 6),
        "p25": round(vals["p25"], 6),
        "p75": round(vals["p75"], 6),
        "n_valid": nv,
        "n_censored": attr.n_censored,
        "is_censored": is_censored,
        "bins": bins,
    }


def _group_candidates(
    descriptor: OrganizedViewDescriptor, all_attrs: Sequence[AttributeProfile]
) -> list[AttributeProfile]:
    seen: set[str] = set()
    cands: list[AttributeProfile] = []
    for attr in descriptor.dimensions:
        if attr.n_distinct >= 2 and attr.column_name not in seen:
            seen.add(attr.column_name)
            cands.append(attr)
    for attr in all_attrs:
        if attr.column_name not in seen and _is_discrete_groupable_attr(attr):
            seen.add(attr.column_name)
            cands.append(attr)
    if not cands:
        for attr in (*descriptor.identifiers, *descriptor.metadata_attributes):
            if 2 <= attr.n_distinct <= 15 and attr.column_name not in seen:
                seen.add(attr.column_name)
                cands.append(attr)
    return cands[:12]


def _groups_payload(
    box: dict[str, np.ndarray], labels: Sequence[str], ndigits: int = 4
) -> tuple[list[dict[str, Any]], int, bool]:
    present = np.flatnonzero(box["n"] > 0)
    total = int(present.size)
    entries = [
        {
            "group": labels[g],
            "n": int(box["n"][g]),
            "mean": _rf(box["mean"][g], ndigits),
            "median": _rf(box["median"][g], ndigits),
            "sd": _rf(box["sd"][g], ndigits),
            "min": _rf(box["min"][g], ndigits),
            "q25": _rf(box["q25"][g], ndigits),
            "q75": _rf(box["q75"][g], ndigits),
            "max": _rf(box["max"][g], ndigits),
            "n_zero": int(box["n_zero"][g]),
        }
        for g in present
    ]
    truncated = total > MAX_SHOWN_GROUPS
    if truncated:
        entries.sort(key=lambda e: (-e["n"], _natural_group_sort_key(e["group"])))
        entries = entries[:MAX_SHOWN_GROUPS]
    else:
        entries.sort(key=lambda e: _natural_group_sort_key(e["group"]))
    return entries, total, truncated


def _source_trends(
    x: np.ndarray, y: np.ndarray, src: np.ndarray, n_sources: int
) -> list[dict[str, Any]]:
    """Per-source two-pass centered Pearson r + OLS fit on pair-complete ``x``/``y``."""
    out: list[dict[str, Any]] = []
    for k in range(n_sources):
        sel = src == k
        nk = int(np.count_nonzero(sel))
        if nk < 3:
            out.append({"n_paired": nk, "r": None, "slope": None, "intercept": None})
            continue
        xk = x[sel]
        yk = y[sel]
        if float(xk.max()) == float(xk.min()) or float(yk.max()) == float(yk.min()):
            out.append({"n_paired": nk, "r": None, "slope": None, "intercept": None})
            continue
        mx = float(xk.mean())
        my = float(yk.mean())
        dx = xk - mx
        dy = yk - my
        sxx = float(dx @ dx)
        syy = float(dy @ dy)
        tol_x = (1e-14 * max(1.0, float(np.abs(xk).max()))) ** 2
        tol_y = (1e-14 * max(1.0, float(np.abs(yk).max()))) ** 2
        if sxx <= tol_x or syy <= tol_y:
            out.append({"n_paired": nk, "r": None, "slope": None, "intercept": None})
            continue
        sxy = float(dx @ dy)
        r = sxy / math.sqrt(sxx * syy)
        slope = sxy / sxx
        out.append(
            {
                "n_paired": nk,
                "r": round(max(-1.0, min(1.0, float(r))), 4),
                "slope": round(float(slope), 6),
                "intercept": round(float(my - slope * mx), 6),
            }
        )
    return out


def _source_adjusted_trend(
    x: np.ndarray, y: np.ndarray, src: np.ndarray, n_sources: int
) -> dict[str, Any]:
    """Within-source centered (ANCOVA) partial correlation & common slope across sources."""
    dx_parts: list[np.ndarray] = []
    dy_parts: list[np.ndarray] = []
    for k in range(n_sources):
        sel = src == k
        if int(np.count_nonzero(sel)) < 2:
            continue
        xk = x[sel]
        yk = y[sel]
        dx_parts.append(xk - float(xk.mean()))
        dy_parts.append(yk - float(yk.mean()))
    if not dx_parts:
        return {"partial_r": None, "common_slope": None, "n_effective": 0}
    dx = np.concatenate(dx_parts)
    dy = np.concatenate(dy_parts)
    n_eff = int(dx.size)
    if n_eff < 3:
        return {"partial_r": None, "common_slope": None, "n_effective": n_eff}
    sxx = float(dx @ dx)
    syy = float(dy @ dy)
    if sxx <= 1e-24 or syy <= 1e-24:
        return {"partial_r": None, "common_slope": None, "n_effective": n_eff}
    sxy = float(dx @ dy)
    partial_r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    return {
        "partial_r": round(float(partial_r), 4),
        "common_slope": round(float(sxy / sxx), 6),
        "n_effective": n_eff,
    }


def _simpson_flag(r_pooled: float | None, trends: Sequence[dict[str, Any]]) -> bool:
    if r_pooled is None:
        return False
    eligible = [t["r"] for t in trends if t["n_paired"] >= SIMPSON_MIN_SOURCE_N]
    eligible_r = [r for r in eligible if r is not None]
    if not eligible_r:
        return False
    sign_pooled = 1 if r_pooled > 0 else -1
    if abs(r_pooled) >= 0.15:
        for r_k in eligible_r:
            if abs(r_k) >= 0.25 and (1 if r_k > 0 else -1) != sign_pooled:
                return True
    return bool(
        abs(r_pooled) >= 0.35
        and len(eligible_r) == len(eligible)
        and all(abs(r_k) < 0.12 for r_k in eligible_r)
    )


def _per_measure_sources(
    panel: NumericPanel,
    measures: Sequence[AttributeProfile],
    col_index: dict[str, int],
    src: np.ndarray,
    sources: Sequence[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    k = len(sources)
    for meas in measures:
        j = col_index.get(meas.column_name)
        if j is None:
            continue
        box = column_box_stats(panel, j, src, k)
        present = [i for i in range(k) if box["n"][i] > 0]
        entries = [
            {
                "dataset_id": sources[i]["dataset_id"],
                "name": sources[i]["name"],
                "n": int(box["n"][i]),
                "mean": _rf(box["mean"][i], 6),
                "sd": _rf(box["sd"][i], 6),
                "min": _rf(box["min"][i], 6),
                "q25": _rf(box["q25"][i], 6),
                "median": _rf(box["median"][i], 6),
                "q75": _rf(box["q75"][i], 6),
                "max": _rf(box["max"][i], 6),
            }
            for i in present
        ]
        shift = 0.0
        median_ratio: float | None = None
        if len(present) >= 2:
            means = box["mean"][present]
            dof = np.maximum(box["n"][present] - 1, 0).astype(np.float64)
            pooled_var = (
                float((dof * box["sd"][present] ** 2).sum() / dof.sum()) if dof.sum() else 0
            )
            spread = float(means.max() - means.min())
            if pooled_var > 0.0:
                shift = spread / math.sqrt(pooled_var)
            else:
                shift = 0.0 if spread == 0.0 else _SHIFT_UNDEFINED_CAP
            abs_med = np.abs(box["median"][present])
            if float(abs_med.min()) > 0.0:
                median_ratio = round(float(abs_med.max() / abs_med.min()), 4)
        warn = shift >= SCALE_SHIFT_STD_THRESHOLD or (
            median_ratio is not None and median_ratio >= SCALE_SHIFT_RATIO_THRESHOLD
        )
        result[meas.column_name] = {
            "sources": entries,
            "max_standardized_shift": round(shift, 4),
            "median_ratio": median_ratio,
            "scale_shift_warning": bool(warn),
        }
    return result


def _try_get_dataset(workspace: FabricWorkspace, dataset_id: str) -> DatasetRecord | None:
    try:
        return workspace.get_dataset(dataset_id)
    except CatalogNotFoundError:
        return None


def _schema_matrix(
    workspace: FabricWorkspace,
    descriptor: OrganizedViewDescriptor,
    sources: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    records: dict[str, DatasetRecord] = {}
    for src in sources:
        rec = _try_get_dataset(workspace, src["dataset_id"])
        if rec is not None:
            records[src["dataset_id"]] = rec
    rows: list[dict[str, Any]] = []
    for attr in all_descriptor_attributes(descriptor):
        coverage = descriptor.attribute_coverage.get(attr.column_name, {})
        cells: dict[str, dict[str, Any]] = {}
        units: set[str] = set()
        promoted = False
        for src in sources:
            ds_id = src["dataset_id"]
            ratio = float(coverage.get(ds_id, 0.0))
            rec = records.get(ds_id)
            src_attr = None
            if rec is not None:
                src_attr = next(
                    (a for a in rec.attributes if a.column_name == attr.column_name), None
                )
            if src_attr is not None:
                if src_attr.unit_hint.normalized_unit:
                    units.add(src_attr.unit_hint.normalized_unit)
                if src_attr.sqlite_type != attr.sqlite_type and ratio > 0.0:
                    promoted = True
            cells[ds_id] = {
                "source_column": src_attr.column_name if src_attr is not None else None,
                "present": ratio > 0.0,
                "coverage_ratio": _rf(ratio),
                "sqlite_type": src_attr.sqlite_type if src_attr is not None else None,
                "unit": src_attr.unit_hint.normalized_unit if src_attr is not None else None,
                "n_censored": src_attr.n_censored if src_attr is not None else 0,
            }
        present_n = sum(1 for c in cells.values() if c["present"])
        rows.append(
            {
                "concept_name": attr.original_name or attr.column_name,
                "column_name": attr.column_name,
                "original_name": attr.original_name,
                "role": attr.role,
                "resolved_type": attr.sqlite_type,
                "resolved_unit": attr.unit_hint.normalized_unit,
                "is_aligned": present_n >= 2,
                "is_exclusive": 0 < present_n < len(sources),
                "unit_conflict": len(units) > 1,
                "type_promoted": promoted,
                "has_censored": attr.n_censored > 0
                or any(c["n_censored"] > 0 for c in cells.values()),
                "cells": cells,
            }
        )
    rows.sort(key=lambda r: 1 if r["is_exclusive"] else 0)
    return {
        "datasets": [
            {
                "dataset_id": s["dataset_id"],
                "name": s["name"],
                "row_count": s["row_count"],
            }
            for s in sources
        ],
        "rows": rows,
    }


_LEFT_REF_RE = re.compile(r'\bl\.("(?:[^"]|"")+")')
_RIGHT_REF_RE = re.compile(r'\br\.("(?:[^"]|"")+")')


def _unquote_ident(token: str) -> str:
    return token[1:-1].replace('""', '"')


def _on_clause_columns(sql_definition: str) -> tuple[list[str], list[str]]:
    idx = sql_definition.find("\n  ON ")
    on_part = sql_definition[idx:] if idx >= 0 else ""
    left = list(dict.fromkeys(_unquote_ident(t) for t in _LEFT_REF_RE.findall(on_part)))
    right = list(dict.fromkeys(_unquote_ident(t) for t in _RIGHT_REF_RE.findall(on_part)))
    return left, right


def _count_null_key_rows(conn: Any, relation_name: str, key_cols: Sequence[str]) -> int:
    if not key_cols:
        return 0
    cond = " OR ".join(f"{quote_ident(c)} IS NULL" for c in key_cols)
    cur = conn.cursor()
    cur.row_factory = None
    try:
        row = cur.execute(
            f"SELECT COUNT(*) FROM {quote_ident(relation_name)} WHERE {cond}"  # noqa: S608
        ).fetchone()
    except Exception:  # noqa: BLE001 - stale/renamed key column: report no null-key rows
        return 0
    return int(row[0]) if row else 0


def _stat_block(values: np.ndarray) -> dict[str, Any]:
    n = int(values.size)
    if n == 0:
        return {
            "n": 0,
            "min": None,
            "q25": None,
            "median": None,
            "q75": None,
            "max": None,
            "mean": None,
        }
    q25, med, q75 = (float(v) for v in np.percentile(values, (25.0, 50.0, 75.0)))
    return {
        "n": n,
        "min": float(values.min()),
        "q25": q25,
        "median": med,
        "q75": q75,
        "max": float(values.max()),
        "mean": float(values.mean()),
    }


def _standardized_difference(a: np.ndarray, b: np.ndarray) -> float:
    if a.size < 2 or b.size < 2:
        return 0.0
    va, vb = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    pooled = ((a.size - 1) * va + (b.size - 1) * vb) / (a.size + b.size - 2)
    gap = abs(float(a.mean()) - float(b.mean()))
    if pooled <= 0.0:
        return 0.0 if gap == 0.0 else _SHIFT_UNDEFINED_CAP
    return gap / math.sqrt(pooled)


def compute_visibility_payload(
    workspace: FabricWorkspace,
    target_id: str,
    *,
    row_limit: int,
    offset: int = 0,
) -> dict[str, Any]:
    """Build the full ``/visibility`` JSON payload from one unboxed SQLite scan."""
    descriptor = workspace.describe_for_dashboard(target_id)
    preview_rows = workspace.query_rows(target_id, limit=row_limit, offset=offset)
    catalog = workspace.catalog
    conn = catalog.connection
    relation_name = catalog.get_relation_name(target_id)
    available = _relation_columns(conn, relation_name)

    all_attrs = [a for a in all_descriptor_attributes(descriptor) if a.column_name in available]
    measures = [m for m in descriptor.measures if m.column_name in available]
    # Censored assay columns (mixed numbers + "<LOD" tokens) join the analysis through their
    # numeric subset only; raw TEXT storage is never altered.
    measure_names = {m.column_name for m in measures}
    censored_extra = [
        a
        for a in all_attrs
        if a.censored_numeric_summary is not None
        and a.column_name not in measure_names
        and a.role != "identifier"
    ]
    measures = [*measures, *censored_extra]
    pair_measures = measures[:MAX_PAIR_MEASURES]

    # ---- columns to scan ------------------------------------------------------------------
    numeric_attrs: list[AttributeProfile] = []
    seen_numeric: set[str] = set()
    measure_cols = {m.column_name for m in measures}
    for attr in (*measures, *all_attrs):
        if attr.column_name in seen_numeric:
            continue
        if (
            attr.column_name in measure_cols
            or attr.numeric_summary is not None
            or attr.censored_numeric_summary is not None
        ):
            seen_numeric.add(attr.column_name)
            numeric_attrs.append(attr)

    group_cands = _group_candidates(descriptor, all_attrs)
    group_cands = [g for g in group_cands if g.column_name in available]
    temporal_cands: list[AttributeProfile] = []
    seen_temp: set[str] = set()
    for attr in (*descriptor.temporals, *all_attrs):
        if attr.column_name in seen_temp or attr.column_name not in available:
            continue
        if _is_temporal_axis_attr(attr) and attr.n_distinct >= 2:
            seen_temp.add(attr.column_name)
            temporal_cands.append(attr)
    temporal_cands = temporal_cands[:4]

    is_aligned = descriptor.kind == "aligned_union"
    is_link = descriptor.kind == "entity_link"
    left_cols: set[str] = set()
    right_cols: list[str] = []
    link_ident_cols: list[str] = []
    if is_link and descriptor.link_diagnostics is not None:
        try:
            left_desc = workspace.describe_for_dashboard(descriptor.link_diagnostics.left_id)
            left_cols = {a.column_name for a in all_descriptor_attributes(left_desc)}
        except Exception:  # noqa: BLE001
            left_cols = set()
        # Prioritize right join-key and identifier columns before capping at 64 scanned columns
        # so matched rows on wide (>64-column) right tables are always detected.
        sql_row = conn.execute(
            'SELECT "sql_definition" FROM "_lb_views" WHERE "view_id" = ?',
            (descriptor.target_id,),
        ).fetchone()
        _, right_on_cols = _on_clause_columns(str(sql_row[0]) if sql_row else "")
        right_on_lower = {c.lower() for c in right_on_cols}
        all_right_attrs = [a for a in all_attrs if a.column_name not in left_cols]
        all_right_attrs.sort(
            key=lambda a: (
                0
                if (
                    a.column_name.lower() in right_on_lower
                    or a.original_name.lower() in right_on_lower
                    or any(a.column_name.lower().endswith(f"__{rk}") for rk in right_on_lower)
                )
                else (1 if (a.is_candidate_key or a.role == "identifier") else 2),
                a.column_name,
            )
        )
        right_cols = [a.column_name for a in all_right_attrs][:64]
        link_ident_cols = [c for c in ("_lb_dataset_id", "_lb_source_row") if c in available]

    scan_cols: list[str] = [a.column_name for a in numeric_attrs]
    scan_cols += [g.column_name for g in group_cands]
    scan_cols += [t.column_name for t in temporal_cands]
    if is_aligned and "_lb_dataset_id" in available:
        scan_cols.append("_lb_dataset_id")
    scan_cols += right_cols + link_ident_cols
    n_rows, data = scan_relation_columns(conn, relation_name, scan_cols)

    # ---- numeric panel ----------------------------------------------------------------------
    arrays = [
        to_float_array(data[a.column_name], text=a.sqlite_type == "TEXT") for a in numeric_attrs
    ]
    col_index = {a.column_name: i for i, a in enumerate(numeric_attrs)}

    # Temporal axes become extra panel columns (NaN where unparseable).
    temporal_info: list[dict[str, Any]] = []
    for t_attr in temporal_cands:
        codes_raw, _labels, raws = factorize(data[t_attr.column_name])
        parsed = [_parse_temporal_point(v, t_attr.logical_type) for v in raws]
        xs_unique = sorted({p[0] for p in parsed if p is not None})
        if len(xs_unique) < 2:
            continue
        x_rank = {x: i for i, x in enumerate(xs_unique)}
        labels_by_rank: dict[int, str] = {}
        remap = np.full(len(raws), -1, dtype=np.int32)
        for code, p in enumerate(parsed):
            if p is None:
                continue
            rank = x_rank[p[0]]
            labels_by_rank.setdefault(rank, p[1])
            remap[code] = rank
        tcodes = np.where(codes_raw >= 0, remap[np.maximum(codes_raw, 0)], -1).astype(np.int32)
        xs_arr = np.asarray(xs_unique, dtype=np.float64)
        tvec = np.where(tcodes >= 0, xs_arr[np.maximum(tcodes, 0)], np.nan)
        temporal_info.append(
            {
                "attr": t_attr,
                "codes": tcodes,
                "xs": xs_unique,
                "labels": [labels_by_rank[i] for i in range(len(xs_unique))],
                "col": len(arrays),
            }
        )
        arrays.append(tvec)

    panel = NumericPanel(arrays, n_rows)

    # ---- histograms --------------------------------------------------------------------------
    histograms: dict[str, dict[str, Any]] = {}
    summaries = panel.column_summaries()
    for attr in numeric_attrs:
        if attr.numeric_summary is None and attr.censored_numeric_summary is None:
            continue
        is_cens = attr.numeric_summary is None and attr.censored_numeric_summary is not None
        payload = _histogram_payload(
            panel, col_index[attr.column_name], summaries, attr, is_censored=is_cens
        )
        if payload is not None:
            histograms[attr.column_name] = payload

    # ---- aligned-union sources ---------------------------------------------------------------
    sources: list[dict[str, Any]] = []
    src_idx = np.full(n_rows, -1, dtype=np.int32)
    if is_aligned and "_lb_dataset_id" in data:
        s_codes, s_labels, _ = factorize(data["_lb_dataset_id"])
        ordered_ids = list(dict.fromkeys([*descriptor.source_dataset_ids, *s_labels]))
        remap_src = np.array([ordered_ids.index(lab) for lab in s_labels], dtype=np.int32)
        if remap_src.size:
            src_idx = np.where(s_codes >= 0, remap_src[np.maximum(s_codes, 0)], -1).astype(np.int32)
        row_counts = np.bincount(src_idx[src_idx >= 0], minlength=len(ordered_ids))
        for i, ds_id in enumerate(ordered_ids):
            record = _try_get_dataset(workspace, ds_id)
            name = record.name if record is not None else ds_id
            sources.append({"dataset_id": ds_id, "name": name, "row_count": int(row_counts[i])})

    # ---- numeric associations ----------------------------------------------------------------
    m_cols = [col_index[m.column_name] for m in pair_measures]
    numeric_associations: list[dict[str, Any]] = []
    if len(m_cols) >= 2:
        pear = panel.pearson_matrix(m_cols)
        pairs_all = [(a, b) for a in range(len(m_cols)) for b in range(a + 1, len(m_cols))]
        fit_pairs = [(a, b) for (a, b) in pairs_all if bool(pear["fit"][a, b])]
        rho_vals = panel.spearman_pairs([(m_cols[a], m_cols[b]) for a, b in fit_pairs])
        rho_map = {pair: rho_vals[k] for k, pair in enumerate(fit_pairs)}
        candidates: list[dict[str, Any]] = []
        for a, b in pairs_all:
            n_pair = int(pear["n"][a, b])
            if n_pair == 0:
                continue
            fit = bool(pear["fit"][a, b])
            r_val = _clipped_opt(float(pear["r"][a, b])) if fit else None
            r_sq = round(r_val * r_val, 4) if r_val is not None else None
            p_num: float | None = None
            if r_val is not None and n_pair >= 3:
                if abs(r_val) >= 1.0:
                    p_num = 0.0
                else:
                    t_r = abs(r_val) * math.sqrt(float(n_pair - 2) / max(1e-300, 1.0 - r_val**2))
                    p_num = _opt(t_sf_two_sided(t_r, float(n_pair - 2)), 6)
            rho_val = _clipped_opt(float(rho_map.get((a, b), math.nan))) if fit else None
            mx, my = pair_measures[a], pair_measures[b]
            n_cens_pair = int(mx.n_censored + my.n_censored)
            cand_entry: dict[str, Any] = {
                "x_col": mx.column_name,
                "x_label": mx.original_name,
                "x_unit": mx.unit_hint.normalized_unit,
                "y_col": my.column_name,
                "y_label": my.original_name,
                "y_unit": my.unit_hint.normalized_unit,
                "n_paired": n_pair,
                "n_excluded_null": n_rows - n_pair,
                "fit_available": fit,
                "r": r_val,
                "r_squared": r_sq,
                "p_value": p_num,
                "spearman_rho": rho_val,
                "slope": _opt(float(pear["slope"][a, b]), 6) if fit else None,
                "intercept": _opt(float(pear["intercept"][a, b]), 6) if fit else None,
                "_ij": (m_cols[a], m_cols[b]),
            }
            if n_cens_pair > 0:
                cand_entry["n_censored_excluded"] = n_cens_pair
                cand_entry["censored_warning"] = True
            candidates.append(cand_entry)

        def _strength(item: dict[str, Any]) -> float:
            r_abs = abs(item["r"]) if item["r"] is not None else -1.0
            rho_abs = abs(item["spearman_rho"]) if item["spearman_rho"] is not None else -1.0
            return max(r_abs, rho_abs)

        candidates.sort(
            key=lambda it: (
                0 if it["fit_available"] else 1,
                -_strength(it),
                it["x_col"],
                it["y_col"],
            )
        )
        for item in candidates[:MAX_ASSOCIATIONS]:
            ci, cj = item.pop("_ij")
            sub = panel.mask[:, ci] & panel.mask[:, cj]
            sub_idx = np.flatnonzero(sub)
            xs = panel.x[sub_idx, ci]
            ys = panel.x[sub_idx, cj]
            pos_x, pos_y = xs[xs > 0.0], ys[ys > 0.0]
            item["x_min"], item["x_max"] = float(xs.min()), float(xs.max())
            item["y_min"], item["y_max"] = float(ys.min()), float(ys.max())
            item["x_log_recommended"] = bool(
                pos_x.size >= 3 and float(pos_x.max()) / float(pos_x.min()) > 50.0
            )
            item["y_log_recommended"] = bool(
                pos_y.size >= 3 and float(pos_y.max()) / float(pos_y.min()) > 50.0
            )
            pick = downsample_indices(xs.size)
            if sources:
                src_sub = src_idx[sub_idx]
                item["points"] = [
                    [float(x), float(y), int(s)]
                    for x, y, s in zip(xs[pick], ys[pick], src_sub[pick], strict=True)
                ]
                trends = _source_trends(xs, ys, src_sub, len(sources))
                item["source_trends"] = [
                    {"dataset_id": s["dataset_id"], "name": s["name"], **t}
                    for s, t in zip(sources, trends, strict=True)
                ]
                item["source_adjusted"] = _source_adjusted_trend(xs, ys, src_sub, len(sources))
                item["simpson_paradox"] = _simpson_flag(item["r"], trends)
            else:
                item["points"] = [
                    [float(x), float(y)] for x, y in zip(xs[pick], ys[pick], strict=True)
                ]
            numeric_associations.append(item)

    # ---- grouped associations (eta^2 + box stats) -----------------------------------------
    group_data: dict[str, tuple[np.ndarray, list[str]]] = {}
    grouped_candidates: list[dict[str, Any]] = []
    meas_cols_idx = [col_index[m.column_name] for m in pair_measures]
    for dim in group_cands:
        codes, labels, _ = factorize(data[dim.column_name])
        group_data[dim.column_name] = (codes, labels)
        n_groups = len(labels)
        if n_groups < 2 or not meas_cols_idx:
            continue
        sums = group_sums(panel, meas_cols_idx, codes, n_groups)
        eta, n_tot, n_nonempty = eta_squared(
            sums, panel=panel, cols=meas_cols_idx, codes=codes, n_groups=n_groups
        )
        for k, meas in enumerate(pair_measures):
            if meas.column_name == dim.column_name or n_nonempty[k] < 2 or n_tot[k] <= 0:
                continue
            grouped_candidates.append(
                {
                    "dim": dim,
                    "meas": meas,
                    "eta": round(float(eta[k]), 4),
                    "n_valid": int(n_tot[k]),
                }
            )
    grouped_candidates.sort(key=lambda c: (-c["eta"], c["dim"].column_name, c["meas"].column_name))
    grouped_associations: list[dict[str, Any]] = []
    for cand in grouped_candidates[:MAX_ASSOCIATIONS]:
        dim, meas = cand["dim"], cand["meas"]
        codes, labels = group_data[dim.column_name]
        box = column_box_stats(panel, col_index[meas.column_name], codes, len(labels))
        groups, total, truncated = _groups_payload(box, labels)
        df_b = total - 1
        df_w = cand["n_valid"] - total
        p_grp: float | None = None
        if df_b >= 1 and df_w >= 1:
            eta_v = float(cand["eta"])
            if eta_v >= 1.0:
                p_grp = 0.0
            else:
                f_val = (eta_v / float(df_b)) / (max(1e-300, 1.0 - eta_v) / float(df_w))
                p_grp = _opt(f_sf(f_val, float(df_b), float(df_w)), 6)
        grp_entry: dict[str, Any] = {
            "group_col": dim.column_name,
            "group_label": dim.original_name,
            "measure_col": meas.column_name,
            "measure_label": meas.original_name,
            "measure_unit": meas.unit_hint.normalized_unit,
            "n_valid": cand["n_valid"],
            "n_excluded_null": n_rows - cand["n_valid"],
            "n_groups": len(groups),
            "total_groups": total,
            "groups_truncated": truncated,
            "eta_squared": cand["eta"],
            "p_value": p_grp,
            "groups": groups,
        }
        if meas.n_censored > 0:
            grp_entry["n_censored_excluded"] = int(meas.n_censored)
            grp_entry["censored_warning"] = True
        grouped_associations.append(grp_entry)

    # ---- temporal / trend associations ---------------------------------------------------------
    temporal_associations: list[dict[str, Any]] = []
    t_candidates: list[dict[str, Any]] = []
    for info in temporal_info:
        t_col = info["col"]
        usable = [m for m in pair_measures if m.column_name != info["attr"].column_name]
        pairs = [(t_col, col_index[m.column_name]) for m in usable]
        rhos = panel.spearman_pairs(pairs)
        sums = group_sums(
            panel, [col_index[m.column_name] for m in usable], info["codes"], len(info["xs"])
        )
        for k, meas in enumerate(usable):
            n_pair = int(sums["n"][:, k].sum())
            if int((sums["n"][:, k] > 0).sum()) < 2 or n_pair < 2:
                continue
            t_candidates.append(
                {
                    "info": info,
                    "meas": meas,
                    "n_pair": n_pair,
                    "rho": _clipped_opt(float(rhos[k])),
                }
            )
    t_candidates.sort(
        key=lambda c: (
            -(abs(c["rho"]) if c["rho"] is not None else -1.0),
            c["info"]["attr"].column_name,
            c["meas"].column_name,
        )
    )
    for cand in t_candidates[:16]:
        info, meas = cand["info"], cand["meas"]
        box = column_box_stats(panel, col_index[meas.column_name], info["codes"], len(info["xs"]))
        points = [
            {
                "x": info["xs"][g],
                "x_label": info["labels"][g],
                "n": int(box["n"][g]),
                "mean": _rf(box["mean"][g]),
                "median": _rf(box["median"][g]),
                "sd": _rf(box["sd"][g]),
            }
            for g in np.flatnonzero(box["n"] > 0)
        ]
        t_attr = info["attr"]
        temporal_associations.append(
            {
                "time_col": t_attr.column_name,
                "time_label": t_attr.original_name,
                "time_logical_type": t_attr.logical_type,
                "measure_col": meas.column_name,
                "measure_label": meas.original_name,
                "measure_unit": meas.unit_hint.normalized_unit,
                "n_valid": cand["n_pair"],
                "n_excluded_null": n_rows - cand["n_pair"],
                "n_timepoints": len(points),
                "trend_rho": cand["rho"],
                "points": points,
            }
        )

    # ---- categorical x categorical (Cramer's V) ------------------------------------------------
    categorical_associations: list[dict[str, Any]] = []
    cat_cands = [g for g in group_cands if g.n_distinct >= 2][:10]
    for i, a_attr in enumerate(cat_cands):
        for b_attr in cat_cands[i + 1 :]:
            ca, la = group_data[a_attr.column_name]
            cb, lb = group_data[b_attr.column_name]
            valid = (ca >= 0) & (cb >= 0)
            n_valid = int(valid.sum())
            if n_valid == 0:
                continue
            ga, gb = len(la), len(lb)
            joint = ca[valid].astype(np.int64) * gb + cb[valid]
            if ga * gb <= 2_000_000:
                table = np.bincount(joint, minlength=ga * gb).reshape(ga, gb)
                row_tot, col_tot = table.sum(axis=1), table.sum(axis=0)
                obs_idx = np.flatnonzero(table.ravel())
                obs = table.ravel()[obs_idx]
                lookup = None
            else:
                obs_idx, obs = np.unique(joint, return_counts=True)
                row_tot = np.bincount(ca[valid], minlength=ga)
                col_tot = np.bincount(cb[valid], minlength=gb)
                table = None
                lookup = dict(zip(obs_idx.tolist(), obs.tolist(), strict=True))
            n_row_groups, n_col_groups = int((row_tot > 0).sum()), int((col_tot > 0).sum())
            if n_row_groups < 2 or n_col_groups < 2:
                continue
            dof = int((n_row_groups - 1) * (n_col_groups - 1))
            if table is not None:
                r_act = row_tot > 0
                c_act = col_tot > 0
                obs_mat = table[np.ix_(r_act, c_act)].astype(np.float64)
                exp_mat = np.outer(
                    row_tot[r_act].astype(np.float64),
                    col_tot[c_act].astype(np.float64),
                ) / float(n_valid)
                chi2 = float(((obs_mat - exp_mat) ** 2 / exp_mat).sum())
                low_expected_warning = bool((exp_mat < 5.0).mean() > 0.2 or (exp_mat < 1.0).any())
            else:
                expected = (
                    row_tot[obs_idx // gb].astype(np.float64)
                    * col_tot[obs_idx % gb].astype(np.float64)
                    / float(n_valid)
                )
                obs_f = obs.astype(np.float64)
                chi2 = max(
                    0.0,
                    float((((obs_f - expected) ** 2) / expected - expected).sum() + float(n_valid)),
                )
                low_expected_warning = bool((expected < 5.0).mean() > 0.2 or (expected < 1.0).any())
            min_dim = min(n_row_groups - 1, n_col_groups - 1)
            cramers_v = (
                round(min(1.0, math.sqrt(max(chi2, 0.0) / (n_valid * min_dim))), 4)
                if min_dim > 0
                else 0.0
            )
            top_rows = sorted(
                (g for g in range(ga) if row_tot[g] > 0),
                key=lambda g: (-int(row_tot[g]), _natural_group_sort_key(la[g])),
            )[:8]
            top_cols = sorted(
                (g for g in range(gb) if col_tot[g] > 0),
                key=lambda g: (-int(col_tot[g]), _natural_group_sort_key(lb[g])),
            )[:6]

            if table is not None:
                sub_counts = table[np.ix_(top_rows, top_cols)]
            else:
                sub_counts = np.array(
                    [[(lookup or {}).get(rg * gb + cg, 0) for cg in top_cols] for rg in top_rows]
                )
            categorical_associations.append(
                {
                    "row_col": a_attr.column_name,
                    "row_label": a_attr.original_name,
                    "col_col": b_attr.column_name,
                    "col_label": b_attr.original_name,
                    "n_valid": n_valid,
                    "n_excluded_null": n_rows - n_valid,
                    "chi2": round(chi2, 4),
                    "dof": dof,
                    "p_value": _opt(chi2_sf(chi2, float(dof)), 6) if dof >= 1 else None,
                    "cramers_v": cramers_v,
                    "low_expected_warning": low_expected_warning,
                    "total_row_groups": n_row_groups,
                    "total_col_groups": n_col_groups,
                    "rows_truncated": n_row_groups > len(top_rows),
                    "cols_truncated": n_col_groups > len(top_cols),
                    "col_keys": [lb[g] for g in top_cols],
                    "matrix": [
                        {
                            "row": la[rg],
                            "total": int(row_tot[rg]),
                            "counts": {
                                lb[cg]: int(sub_counts[ri, ci]) for ci, cg in enumerate(top_cols)
                            },
                        }
                        for ri, rg in enumerate(top_rows)
                    ],
                }
            )
    categorical_associations.sort(key=lambda it: (-it["cramers_v"], it["row_col"], it["col_col"]))
    categorical_associations = categorical_associations[:16]

    payload: dict[str, Any] = {
        "descriptor": descriptor.model_dump(),
        "rows": preview_rows,
        "total_rows": descriptor.row_count,
        "returned_rows": len(preview_rows),
        "rows_sampled": len(preview_rows) < descriptor.row_count,
        "numeric_associations": numeric_associations,
        "grouped_associations": grouped_associations,
        "temporal_associations": temporal_associations,
        "categorical_associations": categorical_associations,
        "histograms": histograms,
    }

    if is_aligned and sources:
        payload["alignment_diagnostics"] = {
            "sources": sources,
            "schema_matrix": _schema_matrix(workspace, descriptor, sources),
            "per_measure_sources": _per_measure_sources(
                panel, measures, col_index, src_idx, sources
            ),
        }

    if is_link and descriptor.link_diagnostics is not None:
        payload["linkage_diagnostics"] = _linkage_diagnostics(
            workspace,
            descriptor,
            panel=panel,
            col_index=col_index,
            data=data,
            n_rows=n_rows,
            left_cols=left_cols,
            right_cols=right_cols,
            numeric_associations=numeric_associations,
            grouped_associations=grouped_associations,
        )
    return payload


def _linkage_diagnostics(
    workspace: FabricWorkspace,
    descriptor: OrganizedViewDescriptor,
    *,
    panel: NumericPanel,
    col_index: dict[str, int],
    data: dict[str, tuple[Any, ...]],
    n_rows: int,
    left_cols: set[str],
    right_cols: Sequence[str],
    numeric_associations: list[dict[str, Any]],
    grouped_associations: list[dict[str, Any]],
) -> dict[str, Any]:
    diag_model = descriptor.link_diagnostics
    assert diag_model is not None
    catalog = workspace.catalog
    conn = catalog.connection

    def side(col: str) -> str:
        return "left" if col in left_cols else "right"

    cross = 0
    for item in numeric_associations:
        sides = [side(item["x_col"]), side(item["y_col"])]
        item["origin_sides"] = sides
        item["is_cross_link"] = sides[0] != sides[1]
        cross += int(item["is_cross_link"])
    for item in grouped_associations:
        sides = [side(item["group_col"]), side(item["measure_col"])]
        item["origin_sides"] = sides
        item["is_cross_link"] = sides[0] != sides[1]
        cross += int(item["is_cross_link"])

    # Matched flag per view row: a right-origin column is non-null only when the join matched.
    matched = np.zeros(n_rows, dtype=bool)
    for col in right_cols:
        if col in data:
            matched |= np.fromiter((v is not None for v in data[col]), dtype=bool, count=n_rows)

    # One entry per distinct left row (fan-out duplicates collapsed) when provenance uniquely
    # identifies left rows (avoid over-collapsing chained 1:N -> link views or all-NULL rows).
    first_idx = np.arange(n_rows)
    row_counts_per_left: np.ndarray | None = None
    if "_lb_dataset_id" in data and "_lb_source_row" in data and n_rows:
        ds_codes, _, _ = factorize(data["_lb_dataset_id"])
        src_row = to_float_array(data["_lb_source_row"])
        if bool(np.isfinite(src_row).all()) and bool((ds_codes >= 0).all()):
            key = ds_codes.astype(np.float64) * (float(np.max(src_row)) + 2.0) + src_row
            _, cand_first, _inverse, cand_counts = np.unique(
                key, return_index=True, return_inverse=True, return_counts=True
            )
            expected_left = (
                diag_model.left_rows
                if diag_model.left_unmatched_rows > 0
                or diag_model.result_rows >= diag_model.left_rows
                else diag_model.left_matched_rows
            )
            if cand_first.size in (
                diag_model.left_rows,
                diag_model.left_matched_rows,
                expected_left,
            ):
                first_idx = cand_first
                row_counts_per_left = cand_counts
    left_matched = matched[first_idx]

    pseudorep = bool(diag_model.fan_out_detected and diag_model.result_rows > diag_model.left_rows)
    if pseudorep:
        for item in numeric_associations:
            if item.get("origin_sides") == ["left", "left"]:
                item["pseudoreplication_warning"] = True
                xi = col_index.get(item["x_col"])
                yi = col_index.get(item["y_col"])
                if xi is not None and yi is not None:
                    sub_l = panel.mask[first_idx, xi] & panel.mask[first_idx, yi]
                    if int(np.count_nonzero(sub_l)) >= 3:
                        lx = panel.x[first_idx[sub_l], xi]
                        ly = panel.x[first_idx[sub_l], yi]
                        dx = lx - float(lx.mean())
                        dy = ly - float(ly.mean())
                        sxx = float(dx @ dx)
                        syy = float(dy @ dy)
                        if sxx > 1e-24 and syy > 1e-24:
                            item["entity_level_r"] = round(
                                max(-1.0, min(1.0, float(dx @ dy) / math.sqrt(sxx * syy))), 4
                            )
        for item in grouped_associations:
            if item.get("origin_sides") == ["left", "left"]:
                item["pseudoreplication_warning"] = True

    diagnostics = diag_model.model_dump()
    fields = type(diag_model).model_fields
    if "row_multiplier" not in fields:
        diagnostics["row_multiplier"] = (
            round(diag_model.result_rows / diag_model.left_rows, 4) if diag_model.left_rows else 1.0
        )
    if "left_null_key_rows" not in fields or "right_null_key_rows" not in fields:
        sql_row = conn.execute(
            'SELECT "sql_definition" FROM "_lb_views" WHERE "view_id" = ?',
            (descriptor.target_id,),
        ).fetchone()
        left_keys, right_keys = _on_clause_columns(str(sql_row[0]) if sql_row else "")
        if "left_null_key_rows" not in fields:
            diagnostics["left_null_key_rows"] = _count_null_key_rows(
                conn, catalog.get_relation_name(diag_model.left_id), left_keys
            )
        if "right_null_key_rows" not in fields:
            diagnostics["right_null_key_rows"] = _count_null_key_rows(
                conn, catalog.get_relation_name(diag_model.right_id), right_keys
            )
    if "left_non_null_unmatched_rows" not in fields:
        diagnostics["left_non_null_unmatched_rows"] = max(
            0, diag_model.left_unmatched_rows - int(diagnostics.get("left_null_key_rows", 0))
        )
    if "key_match_breakdown" not in fields:
        diagnostics["key_match_breakdown"] = {
            "exact": diag_model.left_matched_rows,
            "normalized": 0,
            "canonical": 0,
        }
    if "multiplicity_buckets" not in fields:
        buckets = {"0": diag_model.left_unmatched_rows, "1": 0, "2": 0, "3_5": 0, "6_plus": 0}
        if row_counts_per_left is not None:
            mult = row_counts_per_left[left_matched]
            buckets["1"] = int((mult == 1).sum())
            buckets["2"] = int((mult == 2).sum())
            buckets["3_5"] = int(((mult >= 3) & (mult <= 5)).sum())
            buckets["6_plus"] = int((mult >= 6).sum())
        diagnostics["multiplicity_buckets"] = buckets

    attrition: list[dict[str, Any]] = []
    if diag_model.left_unmatched_rows > 0:
        for meas in descriptor.measures:
            col = meas.column_name
            if col not in left_cols or col not in col_index:
                continue
            vals = panel.x[first_idx, col_index[col]]
            finite = np.isfinite(vals)
            m_vals = vals[finite & left_matched]
            u_vals = vals[finite & ~left_matched]
            if m_vals.size == 0 or u_vals.size == 0:
                continue
            shift = _standardized_difference(m_vals, u_vals)
            attrition.append(
                {
                    "column_name": col,
                    "original_name": meas.original_name,
                    "matched": _stat_block(m_vals),
                    "unmatched": _stat_block(u_vals),
                    "standardized_shift": round(shift, 4),
                    "bias_flagged": bool(
                        shift >= ATTRITION_SHIFT_THRESHOLD and m_vals.size >= 3 and u_vals.size >= 3
                    ),
                }
            )

    return {
        "diagnostics": diagnostics,
        "cross_link_association_count": cross,
        "pseudoreplication_warning": pseudorep,
        "attrition_checks": attrition,
    }


def compute_entity_overlap_upset_fallback(
    workspace: FabricWorkspace,
    dataset_ids: Sequence[str] | None = None,
    max_datasets: int = 6,
) -> dict[str, Any]:
    """Exclusive entity-ID overlap partition across up to ``max_datasets`` registered datasets."""
    catalog = workspace.catalog
    conn = catalog.connection
    selected: list[tuple[DatasetRecord, AttributeProfile]] = []
    if dataset_ids is None:
        records = workspace.list_datasets()
    else:
        records = [workspace.get_dataset(i) for i in dict.fromkeys(dataset_ids)]
    for ds in records:
        keys = [
            a
            for a in ds.attributes
            if a.is_candidate_key or a.role == "identifier" or a.logical_type == "identifier"
        ]
        if not keys:
            continue
        keys.sort(key=lambda a: (-int(a.is_candidate_key), -a.n_distinct, a.column_name))
        selected.append((ds, keys[0]))
        if len(selected) >= max_datasets:
            break

    members: dict[str, int] = {}
    distinct_counts: list[int] = []
    cur = conn.cursor()
    cur.row_factory = None
    for bit, (ds, key) in enumerate(selected):
        rows = cur.execute(
            f"SELECT DISTINCT {quote_ident(key.column_name)} "  # noqa: S608
            f"FROM {quote_ident(ds.table_name)} "
            f"WHERE {quote_ident(key.column_name)} IS NOT NULL"
        ).fetchall()
        distinct_counts.append(len(rows))
        for (value,) in rows:
            token = str(value)
            members[token] = members.get(token, 0) | (1 << bit)

    by_mask: dict[int, list[str]] = {}
    for token, mask in members.items():
        by_mask.setdefault(mask, []).append(token)
    intersections = []
    for mask, tokens in by_mask.items():
        ids = [selected[b][0].dataset_id for b in range(len(selected)) if mask & (1 << b)]
        intersections.append(
            {
                "dataset_ids": ids,
                "count": len(tokens),
                "degree": len(ids),
                "sample_entities": sorted(tokens)[:5],
            }
        )
    intersections.sort(key=lambda it: (-it["count"], -it["degree"], it["dataset_ids"]))
    return {
        "datasets": [
            {
                "dataset_id": ds.dataset_id,
                "name": ds.name,
                "key_column": key.column_name,
                "distinct_entities": distinct_counts[i],
            }
            for i, (ds, key) in enumerate(selected)
        ],
        "match_mode": "exact",
        "total_union_entities": len(members),
        "intersections": intersections,
    }


# --------------------------------------------------------------------------- on-demand /model


def _stratified_sample_indices(
    n: int,
    strata: np.ndarray | None,
    *,
    limit: int = 600,
) -> np.ndarray:
    """Proportional deterministic sampling across strata so no cohort/dataset is dropped."""
    if n <= limit:
        return np.arange(n, dtype=np.int64)
    if strata is None:
        return downsample_indices(n, limit=limit)
    unique_s = np.unique(strata)
    if unique_s.size <= 1:
        return downsample_indices(n, limit=limit)
    picks: list[np.ndarray] = []
    for sv in unique_s:
        s_idx = np.flatnonzero(strata == sv)
        quota = max(1, int(round(limit * (s_idx.size / float(n)))))
        picks.append(s_idx[downsample_indices(s_idx.size, limit=quota)])
    merged = np.sort(np.concatenate(picks))
    if merged.size > limit:
        merged = merged[downsample_indices(merged.size, limit=limit)]
    return merged


def _density_grid_2d(
    xs: np.ndarray,
    ys: np.ndarray,
    *,
    nx: int = 18,
    ny: int = 14,
) -> dict[str, Any] | None:
    if xs.size < 800:
        return None
    x_min, x_max = float(xs.min()), float(xs.max())
    y_min, y_max = float(ys.min()), float(ys.max())
    if x_max <= x_min or y_max <= y_min:
        return None
    hist, x_edges, y_edges = np.histogram2d(xs, ys, bins=(nx, ny))
    max_count = int(hist.max())
    if max_count <= 0:
        return None
    cells: list[list[int]] = []
    for ix in range(nx):
        for iy in range(ny):
            cnt = int(hist[ix, iy])
            if cnt > 0:
                cells.append([ix, iy, cnt])
    return {
        "nx": nx,
        "ny": ny,
        "x_edges": [round(float(v), 6) for v in x_edges],
        "y_edges": [round(float(v), 6) for v in y_edges],
        "max_count": max_count,
        "cells": cells,
    }


def _resolve_attr_map(
    descriptor: OrganizedViewDescriptor, available: set[str]
) -> dict[str, AttributeProfile]:
    return {
        a.column_name: a
        for a in all_descriptor_attributes(descriptor)
        if a.column_name in available
    }


def _left_origin_columns(
    workspace: FabricWorkspace, descriptor: OrganizedViewDescriptor
) -> set[str]:
    if descriptor.kind != "entity_link" or descriptor.link_diagnostics is None:
        return set()
    try:
        left_desc = workspace.describe_for_dashboard(descriptor.link_diagnostics.left_id)
        return {a.column_name for a in all_descriptor_attributes(left_desc)}
    except Exception:  # noqa: BLE001
        return set()


def compute_target_model_payload(
    workspace: FabricWorkspace,
    target_id: str,
    *,
    mode: str,
    x_col: str | None = None,
    y_col: str | None = None,
    group_col: str | None = None,
    log_x: bool = False,
    log_y: bool = False,
) -> dict[str, Any]:
    """Full-dataset on-demand statistical modeling payload for ``GET /api/targets/<id>/model``."""
    valid_modes = {"scatter", "grouped", "temporal", "categorical", "pca", "distribution"}
    if mode not in valid_modes:
        raise ValueError(f"Unsupported model mode: {mode!r}")

    descriptor = workspace.describe_for_dashboard(target_id)
    catalog = workspace.catalog
    conn = catalog.connection
    relation_name = catalog.get_relation_name(target_id)
    available = _relation_columns(conn, relation_name)
    attr_map = _resolve_attr_map(descriptor, available)
    left_cols = _left_origin_columns(workspace, descriptor)
    is_fan_out_link = bool(
        descriptor.kind == "entity_link"
        and descriptor.link_diagnostics is not None
        and descriptor.link_diagnostics.fan_out_detected
        and descriptor.link_diagnostics.result_rows > descriptor.link_diagnostics.left_rows
    )

    if mode == "scatter":
        if not x_col or not y_col or x_col not in attr_map or y_col not in attr_map:
            raise ValueError("scatter mode requires valid x and y column names.")
        x_attr, y_attr = attr_map[x_col], attr_map[y_col]
        scan_cols = [x_col, y_col]
        use_group = bool(group_col and group_col in attr_map)
        if use_group and group_col is not None:
            scan_cols.append(group_col)
        if descriptor.kind == "aligned_union" and "_lb_dataset_id" in available:
            scan_cols.append("_lb_dataset_id")
        if "_lb_source_row" in available:
            scan_cols.append("_lb_source_row")
        n_rows, data = scan_relation_columns(conn, relation_name, scan_cols)
        raw_x = to_float_array(data[x_col], text=x_attr.sqlite_type == "TEXT")
        raw_y = to_float_array(data[y_col], text=y_attr.sqlite_type == "TEXT")
        paired = np.isfinite(raw_x) & np.isfinite(raw_y)
        n_excluded_null = int(n_rows - np.count_nonzero(paired))
        n_excluded_nonpos = 0
        if log_x or log_y:
            pos_mask = paired.copy()
            if log_x:
                pos_mask &= raw_x > 0.0
            if log_y:
                pos_mask &= raw_y > 0.0
            n_excluded_nonpos = int(np.count_nonzero(paired) - np.count_nonzero(pos_mask))
            paired = pos_mask

        idx_valid = np.flatnonzero(paired)
        vx = raw_x[idx_valid]
        vy = raw_y[idx_valid]
        tx = np.log10(vx) if log_x else vx
        ty = np.log10(vy) if log_y else vy

        # Stratification vector: explicit `group`, or source dataset on aligned_union views.
        strata_codes: np.ndarray | None = None
        strata_labels: list[str] = []
        if use_group and group_col is not None:
            g_all, g_labels, _ = factorize(data[group_col])
            strata_codes = g_all[idx_valid]
            strata_labels = g_labels
        elif descriptor.kind == "aligned_union" and "_lb_dataset_id" in data:
            s_all, s_labels, _ = factorize(data["_lb_dataset_id"])
            ordered_ids = list(dict.fromkeys([*descriptor.source_dataset_ids, *s_labels]))
            remap = np.array([ordered_ids.index(lab) for lab in s_labels], dtype=np.int32)
            s_mapped = (
                np.where(s_all >= 0, remap[np.maximum(s_all, 0)], -1).astype(np.int32)
                if remap.size
                else np.full(n_rows, -1, dtype=np.int32)
            )
            strata_codes = s_mapped[idx_valid]
            for ds_id in ordered_ids:
                rec = _try_get_dataset(workspace, ds_id)
                strata_labels.append(rec.name if rec is not None else ds_id)

        fit_res = fit_bivariate_models(tx, ty)
        # Spearman rho on full paired finite set.
        spearman_rho: float | None = None
        if tx.size >= 3:
            sub_panel = NumericPanel([tx, ty], int(tx.size))
            rho_arr = sub_panel.spearman_pairs([(0, 1)])
            spearman_rho = _clipped_opt(float(rho_arr[0]))

        pick = _stratified_sample_indices(int(tx.size), strata_codes, limit=600)
        src_rows = data.get("_lb_source_row")
        points = [
            [
                round(float(tx[int(i)]), 6),
                round(float(ty[int(i)]), 6),
                int(strata_codes[int(i)]) if strata_codes is not None else -1,
                src_rows[int(idx_valid[int(i)])]
                if src_rows is not None
                else int(idx_valid[int(i)]) + 1,
                round(float(vx[int(i)]), 6),
                round(float(vy[int(i)]), 6),
            ]
            for i in pick
        ]
        source_trends = None
        source_adjusted = None
        if strata_codes is not None and len(strata_labels) >= 2:
            raw_trends = _source_trends(tx, ty, strata_codes, len(strata_labels))
            source_trends = [
                {"label": strata_labels[k], **raw_trends[k]} for k in range(len(strata_labels))
            ]
            source_adjusted = _source_adjusted_trend(tx, ty, strata_codes, len(strata_labels))

        is_left_only = bool(left_cols and x_col in left_cols and y_col in left_cols)
        return {
            "mode": "scatter",
            "target_id": target_id,
            "x_col": x_col,
            "y_col": y_col,
            "x_label": x_attr.original_name,
            "y_label": y_attr.original_name,
            "log_x": log_x,
            "log_y": log_y,
            "total_rows": n_rows,
            "n_paired": int(tx.size),
            "n_excluded_null": n_excluded_null,
            "n_excluded_nonpositive": n_excluded_nonpos,
            "spearman_rho": spearman_rho,
            "strata_labels": strata_labels,
            "points": points,
            "points_sampled": len(points) < int(tx.size),
            "density_grid": _density_grid_2d(tx, ty),
            "source_trends": source_trends,
            "source_adjusted": source_adjusted,
            "pseudoreplication_warning": bool(is_fan_out_link and is_left_only),
            "censored_warning": bool(x_attr.n_censored > 0 or y_attr.n_censored > 0),
            "n_censored_excluded": int(x_attr.n_censored + y_attr.n_censored),
            **fit_res,
        }

    if mode == "grouped":
        if not x_col or not y_col or x_col not in attr_map or y_col not in attr_map:
            raise ValueError("grouped mode requires valid x (group) and y (measure) columns.")
        g_attr, m_attr = attr_map[x_col], attr_map[y_col]
        scan_cols = [x_col, y_col]
        if "_lb_source_row" in available:
            scan_cols.append("_lb_source_row")
        n_rows, data = scan_relation_columns(conn, relation_name, scan_cols)
        codes, labels, _ = factorize(data[x_col])
        vals = to_float_array(data[y_col], text=m_attr.sqlite_type == "TEXT")
        # Order labels naturally when not truncated so charts read cleanly.
        order_idx = sorted(range(len(labels)), key=lambda i: _natural_group_sort_key(labels[i]))
        remap_l = np.empty(len(labels), dtype=np.int32)
        for new_i, old_i in enumerate(order_idx):
            remap_l[old_i] = new_i
        ordered_labels = [labels[i] for i in order_idx]
        ordered_codes = (
            np.where(codes >= 0, remap_l[np.maximum(codes, 0)], -1).astype(np.int32)
            if remap_l.size
            else codes
        )
        res = compare_groups_models(
            vals, ordered_codes, ordered_labels, max_shown_groups=MAX_SHOWN_GROUPS
        )
        # Per-group strided strip points (<= 60 per displayed group).
        src_rows = data.get("_lb_source_row")
        strip_points: dict[str, list[list[Any]]] = {}
        label_to_code = {lab: idx for idx, lab in enumerate(ordered_labels)}
        finite_m = np.isfinite(vals)
        for grp in res["groups"]:
            g_name = grp["group"]
            gc = label_to_code[g_name]
            idx_g = np.flatnonzero((ordered_codes == gc) & finite_m)
            pick = downsample_indices(int(idx_g.size), limit=60)
            strip_points[g_name] = [
                [
                    round(float(vals[int(idx_g[int(k)])]), 6),
                    src_rows[int(idx_g[int(k)])]
                    if src_rows is not None
                    else int(idx_g[int(k)]) + 1,
                ]
                for k in pick
            ]
        is_left_only = bool(left_cols and x_col in left_cols and y_col in left_cols)
        return {
            "mode": "grouped",
            "target_id": target_id,
            "group_col": x_col,
            "group_label": g_attr.original_name,
            "measure_col": y_col,
            "measure_label": m_attr.original_name,
            "total_rows": n_rows,
            "n_excluded_null": n_rows - int(res["n_valid"]),
            "strip_points": strip_points,
            "pseudoreplication_warning": bool(is_fan_out_link and is_left_only),
            "censored_warning": bool(m_attr.n_censored > 0),
            "n_censored_excluded": int(m_attr.n_censored),
            **res,
        }

    if mode == "temporal":
        if not x_col or not y_col or x_col not in attr_map or y_col not in attr_map:
            raise ValueError("temporal mode requires valid x (time) and y (measure) columns.")
        t_attr, m_attr = attr_map[x_col], attr_map[y_col]
        scan_cols = [x_col, y_col]
        use_group = bool(group_col and group_col in attr_map)
        if use_group and group_col is not None:
            scan_cols.append(group_col)
        n_rows, data = scan_relation_columns(conn, relation_name, scan_cols)
        vals = to_float_array(data[y_col], text=m_attr.sqlite_type == "TEXT")
        parsed_pts = [_parse_temporal_point(v, t_attr.logical_type) for v in data[x_col]]
        g_codes, g_labels = (
            (factorize(data[group_col])[:2])
            if (use_group and group_col is not None)
            else (np.zeros(n_rows, dtype=np.int32), ["Overall Mean"])
        )
        # Keep top 6 groups by count when stratified.
        if use_group and len(g_labels) > 6:
            cnts = np.bincount(g_codes[g_codes >= 0], minlength=len(g_labels))
            top_g = sorted(
                range(len(g_labels)), key=lambda i: (-int(cnts[i]), g_labels[i].lower())
            )[:6]
        else:
            top_g = list(range(len(g_labels)))

        series_out: list[dict[str, Any]] = []
        n_valid_total = 0
        for g_idx in top_g:
            by_t: dict[float, tuple[str, list[float]]] = {}
            flat_t: list[float] = []
            flat_y: list[float] = []
            for row_i in range(n_rows):
                if int(g_codes[row_i]) != g_idx:
                    continue
                tp = parsed_pts[row_i]
                yv = float(vals[row_i])
                if tp is None or not math.isfinite(yv):
                    continue
                tx_num, t_lbl = tp
                if tx_num not in by_t:
                    by_t[tx_num] = (t_lbl, [])
                by_t[tx_num][1].append(yv)
                flat_t.append(tx_num)
                flat_y.append(yv)
            if len(by_t) < 2:
                continue
            n_valid_total += len(flat_y)
            ordered_t = sorted(by_t.items(), key=lambda kv: kv[0])
            pts: list[dict[str, Any]] = []
            prev_x: float | None = None
            prev_mean: float | None = None
            for tx_num, (t_lbl, ys_list) in ordered_t:
                arr = np.asarray(ys_list, dtype=np.float64)
                nt = int(arr.size)
                mean = float(arr.mean())
                sd = float(np.std(arr, ddof=1)) if nt >= 2 else 0.0
                sem = sd / math.sqrt(float(nt)) if nt >= 2 else 0.0
                if nt >= 2 and sem > 0.0:
                    tc = t_crit_two_sided(float(nt - 1), 0.05)
                    ci_lo, ci_hi = mean - tc * sem, mean + tc * sem
                else:
                    ci_lo = ci_hi = mean
                q25, med, q75 = (float(q) for q in np.percentile(arr, (25.0, 50.0, 75.0)))
                rate: float | None = None
                if prev_x is not None and prev_mean is not None and tx_num > prev_x:
                    rate = (mean - prev_mean) / (tx_num - prev_x)
                pts.append(
                    {
                        "x": tx_num,
                        "x_label": t_lbl,
                        "n": nt,
                        "mean": _rf(mean, 6),
                        "sd": _rf(sd, 6),
                        "sem": _rf(sem, 6),
                        "ci95_low": _rf(ci_lo, 6),
                        "ci95_high": _rf(ci_hi, 6),
                        "median": _rf(med, 6),
                        "q25": _rf(q25, 6),
                        "q75": _rf(q75, 6),
                        "rate_of_change": _opt(rate, 6) if rate is not None else None,
                    }
                )
                prev_x, prev_mean = tx_num, mean

            rho_val: float | None = None
            rho_p: float | None = None
            if len(flat_t) >= 3:
                sp = NumericPanel(
                    [np.asarray(flat_t, dtype=np.float64), np.asarray(flat_y, dtype=np.float64)],
                    len(flat_t),
                )
                rho_val = _clipped_opt(float(sp.spearman_pairs([(0, 1)])[0]))
                if rho_val is not None:
                    if abs(rho_val) >= 1.0:
                        rho_p = 0.0
                    else:
                        tr = abs(rho_val) * math.sqrt(
                            float(len(flat_t) - 2) / max(1e-300, 1.0 - rho_val**2)
                        )
                        rho_p = _opt(t_sf_two_sided(tr, float(len(flat_t) - 2)), 6)
            series_out.append(
                {
                    "name": g_labels[g_idx],
                    "n_obs": len(flat_y),
                    "trend_rho": rho_val,
                    "trend_p_value": rho_p,
                    "points": pts,
                }
            )
        return {
            "mode": "temporal",
            "target_id": target_id,
            "time_col": x_col,
            "time_label": t_attr.original_name,
            "measure_col": y_col,
            "measure_label": m_attr.original_name,
            "total_rows": n_rows,
            "n_valid": n_valid_total,
            "n_excluded_null": max(0, n_rows - n_valid_total),
            "series": series_out,
        }

    if mode == "categorical":
        if not x_col or not y_col or x_col not in attr_map or y_col not in attr_map:
            raise ValueError("categorical mode requires valid x and y columns.")
        r_attr, c_attr = attr_map[x_col], attr_map[y_col]
        n_rows, data = scan_relation_columns(conn, relation_name, [x_col, y_col])
        ca, la, _ = factorize(data[x_col])
        cb, lb, _ = factorize(data[y_col])
        valid = (ca >= 0) & (cb >= 0)
        n_valid = int(np.count_nonzero(valid))
        if n_valid == 0:
            return {
                "mode": "categorical",
                "target_id": target_id,
                "row_col": x_col,
                "col_col": y_col,
                "n_valid": 0,
                "col_keys": [],
                "matrix": [],
            }
        ga, gb = len(la), len(lb)
        joint = ca[valid].astype(np.int64) * gb + cb[valid]
        if ga * gb <= 2_000_000:
            table = np.bincount(joint, minlength=ga * gb).reshape(ga, gb)
            row_tot, col_tot = table.sum(axis=1), table.sum(axis=0)
            r_act, c_act = row_tot > 0, col_tot > 0
            obs_mat = table[np.ix_(r_act, c_act)].astype(np.float64)
            exp_mat = np.outer(
                row_tot[r_act].astype(np.float64), col_tot[c_act].astype(np.float64)
            ) / float(n_valid)
            chi2 = float(((obs_mat - exp_mat) ** 2 / exp_mat).sum())
            low_exp = bool((exp_mat < 5.0).mean() > 0.2 or (exp_mat < 1.0).any())
        else:
            obs_idx, obs = np.unique(joint, return_counts=True)
            row_tot = np.bincount(ca[valid], minlength=ga)
            col_tot = np.bincount(cb[valid], minlength=gb)
            exp_nz = (
                row_tot[obs_idx // gb].astype(np.float64)
                * col_tot[obs_idx % gb].astype(np.float64)
                / float(n_valid)
            )
            obs_f = obs.astype(np.float64)
            chi2 = max(
                0.0,
                float((((obs_f - exp_nz) ** 2) / exp_nz - exp_nz).sum() + float(n_valid)),
            )
            low_exp = bool((exp_nz < 5.0).mean() > 0.2 or (exp_nz < 1.0).any())
            table = None

        n_rg, n_cg = int((row_tot > 0).sum()), int((col_tot > 0).sum())
        dof = max(0, (n_rg - 1) * (n_cg - 1))
        min_dim = min(n_rg - 1, n_cg - 1)
        cramers_v = (
            round(min(1.0, math.sqrt(max(chi2, 0.0) / (n_valid * min_dim))), 4)
            if min_dim > 0
            else 0.0
        )
        top_rows = sorted(
            (g for g in range(ga) if row_tot[g] > 0),
            key=lambda g: (-int(row_tot[g]), _natural_group_sort_key(la[g])),
        )[:12]
        top_cols = sorted(
            (g for g in range(gb) if col_tot[g] > 0),
            key=lambda g: (-int(col_tot[g]), _natural_group_sort_key(lb[g])),
        )[:10]
        lookup = (
            None if table is not None else dict(zip(obs_idx.tolist(), obs.tolist(), strict=True))
        )
        matrix_out: list[dict[str, Any]] = []
        for rg in top_rows:
            counts_d: dict[str, int] = {}
            std_res_d: dict[str, float] = {}
            rt = float(row_tot[rg])
            for cg in top_cols:
                cnt = (
                    int(table[rg, cg])
                    if table is not None
                    else int((lookup or {}).get(rg * gb + cg, 0))
                )
                ct = float(col_tot[cg])
                exp_v = (rt * ct) / float(n_valid)
                denom_z = math.sqrt(
                    max(
                        1e-12,
                        exp_v * max(1e-12, 1.0 - rt / n_valid) * max(1e-12, 1.0 - ct / n_valid),
                    )
                )
                std_z = (cnt - exp_v) / denom_z
                counts_d[lb[cg]] = cnt
                std_res_d[lb[cg]] = round(std_z, 3)
            matrix_out.append(
                {
                    "row": la[rg],
                    "total": int(row_tot[rg]),
                    "counts": counts_d,
                    "std_residuals": std_res_d,
                }
            )
        return {
            "mode": "categorical",
            "target_id": target_id,
            "row_col": x_col,
            "row_label": r_attr.original_name,
            "col_col": y_col,
            "col_label": c_attr.original_name,
            "n_valid": n_valid,
            "n_excluded_null": n_rows - n_valid,
            "chi2": round(chi2, 4),
            "dof": dof,
            "p_value": _opt(chi2_sf(chi2, float(dof)), 6) if dof >= 1 else None,
            "cramers_v": cramers_v,
            "low_expected_warning": low_exp,
            "total_row_groups": n_rg,
            "total_col_groups": n_cg,
            "rows_truncated": n_rg > len(top_rows),
            "cols_truncated": n_cg > len(top_cols),
            "col_keys": [lb[g] for g in top_cols],
            "matrix": matrix_out,
        }

    if mode == "pca":
        measures = [
            a
            for a in all_descriptor_attributes(descriptor)
            if a.column_name in available
            and a.role != "identifier"
            and (
                a.role == "measure"
                or a.numeric_summary is not None
                or a.censored_numeric_summary is not None
            )
        ]
        scan_cols = [m.column_name for m in measures[:24]]
        use_group = bool(group_col and group_col in attr_map)
        if use_group and group_col is not None:
            scan_cols.append(group_col)
        elif descriptor.kind == "aligned_union" and "_lb_dataset_id" in available:
            scan_cols.append("_lb_dataset_id")
        if "_lb_source_row" in available:
            scan_cols.append("_lb_source_row")
        n_rows, data = scan_relation_columns(conn, relation_name, scan_cols)
        use_measures = measures[:24]
        arrs = [
            to_float_array(data[m.column_name], text=m.sqlite_type == "TEXT") for m in use_measures
        ]
        mat = np.column_stack(arrs) if arrs and n_rows > 0 else np.empty((0, 0), dtype=np.float64)
        mask = np.isfinite(mat)
        g_codes: np.ndarray | None = None
        g_labels: list[str] = []
        if use_group and group_col is not None:
            g_codes, g_labels, _ = factorize(data[group_col])
        elif descriptor.kind == "aligned_union" and "_lb_dataset_id" in data:
            g_codes, s_labs, _ = factorize(data["_lb_dataset_id"])
            g_labels = [
                (_try_get_dataset(workspace, d).name if _try_get_dataset(workspace, d) else d)
                for d in s_labs
            ]
        pca = compute_pca_biplot(
            mat,
            mask,
            [m.column_name for m in use_measures],
            [m.original_name for m in use_measures],
            group_codes=g_codes,
            group_labels=g_labels,
            source_rows=data.get("_lb_source_row"),
        )
        return {"mode": "pca", "target_id": target_id, "total_rows": n_rows, **pca}

    # mode == "distribution"
    if not x_col or x_col not in attr_map:
        raise ValueError("distribution mode requires a valid x column name.")
    d_attr = attr_map[x_col]
    n_rows, data = scan_relation_columns(conn, relation_name, [x_col])
    dist = analyze_univariate_distribution(
        data[x_col],
        is_text_censored=d_attr.sqlite_type == "TEXT",
    )
    return {
        "mode": "distribution",
        "target_id": target_id,
        "column_name": x_col,
        "original_name": d_attr.original_name,
        "total_rows": n_rows,
        **dist,
    }
