"""Zero-dependency local HTTP middleware and visibility analytics API for LabBoard."""

from __future__ import annotations

import csv
import email.parser
import email.policy
import io
import json
import math
import mimetypes
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np
from pydantic import ValidationError

from labboard_fabric.exceptions import (
    CatalogNotFoundError,
    FabricError,
    IngestionError,
    LinkIntegrityError,
    SchemaAlignmentError,
    UnitConflictError,
)
from labboard_fabric.models import (
    AlignmentSpec,
    AttributeProfile,
    EntityLinkSpec,
    OrganizedViewDescriptor,
    SourceFormat,
)
from labboard_fabric.workspace import FabricWorkspace

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_MAX_UPLOAD_BYTES = 64 * 1024 * 1024  # 64 MiB

SUPPORTED_EXTENSIONS: tuple[str, ...] = (
    ".csv",
    ".tsv",
    ".tab",
    ".xlsx",
    ".xlsm",
    ".json",
    ".jsonl",
    ".ndjson",
    ".csv.gz",
    ".tsv.gz",
    ".tab.gz",
    ".json.gz",
    ".jsonl.gz",
    ".ndjson.gz",
)

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)


@dataclass(frozen=True)
class UploadedFilePart:
    """Single file extracted from a multipart/form-data HTTP upload."""

    field_name: str
    filename: str
    content: bytes


@dataclass(frozen=True)
class MiddlewareResponse:
    """HTTP response envelope returned by LabBoardMiddleware.dispatch."""

    status: int
    headers: dict[str, str]
    body: bytes


def _base_security_headers(content_type: str, *, no_store: bool = False) -> dict[str, str]:
    headers = {
        "Content-Type": content_type,
        "Content-Security-Policy": _CSP_HEADER,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    if no_store:
        headers["Cache-Control"] = "no-store"
    return headers


def _json_response(status: int, payload: Any) -> MiddlewareResponse:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return MiddlewareResponse(
        status=status,
        headers=_base_security_headers("application/json; charset=utf-8", no_store=True),
        body=body,
    )


def _error_response(
    status: int,
    error_type: str,
    message: str,
    *,
    diagnostics: dict[str, Any] | None = None,
) -> MiddlewareResponse:
    err_obj: dict[str, Any] = {"type": error_type, "message": message}
    if diagnostics is not None:
        err_obj["diagnostics"] = diagnostics
    return _json_response(status, {"error": err_obj})


def parse_multipart_form_data(
    content_type: str,
    body: bytes,
) -> tuple[dict[str, list[str]], list[UploadedFilePart]]:
    """Parse a multipart/form-data body using Python stdlib email.parser."""
    if not content_type or "multipart/form-data" not in content_type.lower():
        raise IngestionError("Expected Content-Type: multipart/form-data for file upload.")
    header_prefix = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_prefix + body)
    if not msg.is_multipart():
        raise IngestionError("Malformed multipart/form-data upload payload.")

    fields: dict[str, list[str]] = {}
    files: list[UploadedFilePart] = []
    for part in msg.iter_parts():
        field_name = part.get_param("name", header="content-disposition")
        if not isinstance(field_name, str) or not field_name:
            continue
        raw_filename = part.get_filename()
        payload = part.get_payload(decode=True)
        payload_bytes = payload if isinstance(payload, bytes) else b""
        if raw_filename is not None:
            clean_name = Path(raw_filename.replace("\\", "/")).name.strip()
            if clean_name:
                files.append(
                    UploadedFilePart(
                        field_name=field_name,
                        filename=clean_name,
                        content=payload_bytes,
                    )
                )
        else:
            fields.setdefault(field_name, []).append(
                payload_bytes.decode("utf-8", errors="replace")
            )
    return fields, files


def _strip_all_data_suffixes(filename: str) -> str:
    p = Path(filename)
    if p.suffix.lower() == ".gz":
        p = Path(p.stem)
    return p.stem


def _sidecar_target_stem(filename: str) -> str | None:
    lower = filename.lower()
    if not lower.endswith(".json"):
        return None
    stem = Path(filename).stem
    for suffix in ("_sidecar", ".sidecar", "-sidecar"):
        if stem.lower().endswith(suffix):
            return stem[: -len(suffix)].lower()
    return None


_JSON_RECORD_WRAPPER_KEYS = frozenset({"data", "records", "rows", "items", "results", "entries"})


def _looks_like_bids_sidecar_json(raw_bytes: bytes) -> bool:
    """Return True when JSON bytes hold a BIDS metadata dictionary rather than tabular records."""
    try:
        parsed = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(parsed, dict) or not parsed:
        return False
    for key in _JSON_RECORD_WRAPPER_KEYS:
        val = parsed.get(key)
        if isinstance(val, list) and val and all(isinstance(item, dict) for item in val):
            return False
    list_of_dict_keys = [
        k
        for k, v in parsed.items()
        if isinstance(v, list) and v and all(isinstance(item, dict) for item in v)
    ]
    if len(list_of_dict_keys) == 1:
        return False
    return True


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or val is None:
        return False
    if isinstance(val, (int, float)):
        return math.isfinite(float(val))
    return False


def _try_parse_finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    if isinstance(val, str):
        text = val.strip()
        if not text:
            return None
        try:
            fval = float(text)
        except ValueError:
            return None
        return fval if math.isfinite(fval) else None
    return None


def _average_ranks(arr: np.ndarray) -> np.ndarray:
    """Compute 1-based average ranks with exact tie handling."""
    n = arr.size
    order = np.argsort(arr, kind="mergesort")
    sorted_arr = arr[order]
    ranks = np.empty(n, dtype=np.float64)
    i = 0
    while i < n:
        j = i + 1
        while j < n and sorted_arr[j] == sorted_arr[i]:
            j += 1
        avg_rank = 0.5 * (i + j - 1) + 1.0
        ranks[order[i:j]] = avg_rank
        i = j
    return ranks


def _spearman_rho(arr_x: np.ndarray, arr_y: np.ndarray) -> float | None:
    """Compute tie-adjusted Spearman rank correlation without scipy."""
    if arr_x.size < 3:
        return None
    rx = _average_ranks(arr_x)
    ry = _average_ranks(arr_y)
    std_rx = float(np.std(rx, ddof=0))
    std_ry = float(np.std(ry, ddof=0))
    if std_rx <= 0.0 or std_ry <= 0.0:
        return None
    dx = rx - float(np.mean(rx))
    dy = ry - float(np.mean(ry))
    cov = float(np.mean(dx * dy))
    rho = cov / (std_rx * std_ry)
    return round(max(-1.0, min(1.0, rho)), 4)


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
        fval = _try_parse_finite_float(val)
        if fval is None:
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


def _all_descriptor_attributes(descriptor: OrganizedViewDescriptor) -> list[AttributeProfile]:
    return [
        *descriptor.identifiers,
        *descriptor.dimensions,
        *descriptor.measures,
        *descriptor.temporals,
        *descriptor.metadata_attributes,
    ]


def _stride_sample_rows(
    rows: Sequence[dict[str, Any]],
    limit: int,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], bool]:
    """Return all rows when <= limit, or a deterministic evenly strided sample."""
    n = len(rows)
    if offset > 0:
        sliced = list(rows[offset : offset + limit])
        return sliced, len(sliced) < n
    if n <= limit:
        return list(rows), False
    if limit <= 1:
        return [rows[0]], True
    seen: set[int] = set()
    sampled: list[dict[str, Any]] = []
    for i in range(limit):
        idx = round(i * (n - 1) / (limit - 1))
        if idx not in seen:
            seen.add(idx)
            sampled.append(rows[idx])
    return sampled, True


def compute_attribute_histograms(
    descriptor: OrganizedViewDescriptor,
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Compute exact full-dataset histogram bins for numeric and censored-numeric attributes."""
    histograms: dict[str, dict[str, Any]] = {}
    for attr in _all_descriptor_attributes(descriptor):
        censored_summary = attr.censored_numeric_summary
        summary = attr.numeric_summary or censored_summary
        if summary is None:
            continue
        is_censored = attr.numeric_summary is None and censored_summary is not None
        vals: list[float] = []
        n_censored = attr.n_censored
        for row in rows:
            raw = row.get(attr.column_name)
            if is_censored:
                fv = _try_parse_finite_float(raw)
                if fv is not None:
                    vals.append(fv)
            elif _is_finite_number(raw):
                vals.append(float(raw))

        if not vals:
            continue

        arr = np.asarray(vals, dtype=np.float64)
        min_v = float(np.min(arr))
        max_v = float(np.max(arr))
        median_v = float(np.median(arr))
        mean_v = float(np.mean(arr))
        stddev_v = float(np.std(arr, ddof=1)) if arr.size >= 2 else 0.0
        p25_v = float(np.percentile(arr, 25))
        p75_v = float(np.percentile(arr, 75))

        if min_v == max_v:
            bins = [{"start": min_v, "end": max_v, "count": int(arr.size)}]
        else:
            n_bins = min(12, max(4, math.ceil(math.sqrt(arr.size))))
            counts, edges = np.histogram(arr, bins=n_bins, range=(min_v, max_v))
            bins = [
                {
                    "start": round(float(edges[i]), 6),
                    "end": round(float(edges[i + 1]), 6),
                    "count": int(counts[i]),
                }
                for i in range(len(counts))
            ]

        histograms[attr.column_name] = {
            "min": round(min_v, 6),
            "max": round(max_v, 6),
            "median": round(median_v, 6),
            "mean": round(mean_v, 6),
            "stddev": round(stddev_v, 6),
            "p25": round(p25_v, 6),
            "p75": round(p75_v, 6),
            "n_valid": int(arr.size),
            "n_censored": n_censored,
            "is_censored": is_censored,
            "bins": bins,
        }

    return histograms


def compute_visibility_associations(
    descriptor: OrganizedViewDescriptor,
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Compute full-dataset ranked numeric, grouped, temporal, and categorical associations."""
    all_attrs = _all_descriptor_attributes(descriptor)
    measures = list(descriptor.measures)[:24]
    numeric_associations: list[dict[str, Any]] = []

    for i in range(len(measures)):
        mx = measures[i]
        for j in range(i + 1, len(measures)):
            my = measures[j]
            xs: list[float] = []
            ys: list[float] = []
            for row in rows:
                vx = row.get(mx.column_name)
                vy = row.get(my.column_name)
                if _is_finite_number(vx) and _is_finite_number(vy):
                    xs.append(float(vx))
                    ys.append(float(vy))

            n_paired = len(xs)
            n_excluded_null = len(rows) - n_paired
            if n_paired == 0:
                continue

            arr_x = np.asarray(xs, dtype=np.float64)
            arr_y = np.asarray(ys, dtype=np.float64)
            std_x = float(np.std(arr_x, ddof=0))
            std_y = float(np.std(arr_y, ddof=0))

            r_val: float | None = None
            rho_val: float | None = None
            slope: float | None = None
            intercept: float | None = None
            fit_available = False
            if n_paired >= 3 and std_x > 0.0 and std_y > 0.0:
                mean_x = float(np.mean(arr_x))
                mean_y = float(np.mean(arr_y))
                dx = arr_x - mean_x
                dy = arr_y - mean_y
                var_x = float(np.mean(dx * dx))
                cov_xy = float(np.mean(dx * dy))
                r_raw = cov_xy / (std_x * std_y)
                r_val = round(max(-1.0, min(1.0, r_raw)), 4)
                rho_val = _spearman_rho(arr_x, arr_y)
                slope = round(cov_xy / var_x, 6)
                intercept = round(mean_y - (cov_xy / var_x) * mean_x, 6)
                fit_available = True

            x_min = float(np.min(arr_x))
            x_max = float(np.max(arr_x))
            y_min = float(np.min(arr_y))
            y_max = float(np.max(arr_y))
            pos_x = arr_x[arr_x > 0.0]
            pos_y = arr_y[arr_y > 0.0]
            x_log_rec = bool(
                pos_x.size >= 3 and (float(np.max(pos_x)) / float(np.min(pos_x))) > 50.0
            )
            y_log_rec = bool(
                pos_y.size >= 3 and (float(np.max(pos_y)) / float(np.min(pos_y))) > 50.0
            )

            numeric_associations.append(
                {
                    "x_col": mx.column_name,
                    "x_label": mx.original_name,
                    "x_unit": mx.unit_hint.normalized_unit,
                    "y_col": my.column_name,
                    "y_label": my.original_name,
                    "y_unit": my.unit_hint.normalized_unit,
                    "n_paired": n_paired,
                    "n_excluded_null": n_excluded_null,
                    "fit_available": fit_available,
                    "r": r_val,
                    "spearman_rho": rho_val,
                    "slope": slope,
                    "intercept": intercept,
                    "x_min": x_min,
                    "x_max": x_max,
                    "y_min": y_min,
                    "y_max": y_max,
                    "x_log_recommended": x_log_rec,
                    "y_log_recommended": y_log_rec,
                }
            )

    def _assoc_strength(item: dict[str, Any]) -> float:
        r_abs = abs(item["r"]) if item["r"] is not None else -1.0
        rho_abs = abs(item["spearman_rho"]) if item["spearman_rho"] is not None else -1.0
        return max(r_abs, rho_abs)

    numeric_associations.sort(
        key=lambda item: (
            0 if item["fit_available"] else 1,
            -_assoc_strength(item),
            item["x_col"],
            item["y_col"],
        )
    )
    numeric_associations = numeric_associations[:24]

    # Candidate grouping attributes: dimensions + discrete-groupable integers (e.g. quality 3..8),
    # without truncating high-cardinality dimensions (e.g. country).
    group_candidates: list[AttributeProfile] = []
    seen_group_cols: set[str] = set()
    for attr in descriptor.dimensions:
        if attr.n_distinct >= 2 and attr.column_name not in seen_group_cols:
            seen_group_cols.add(attr.column_name)
            group_candidates.append(attr)
    for attr in all_attrs:
        if attr.column_name in seen_group_cols:
            continue
        if _is_discrete_groupable_attr(attr) and attr.n_distinct >= 2:
            seen_group_cols.add(attr.column_name)
            group_candidates.append(attr)
    if not group_candidates:
        for attr in (*descriptor.identifiers, *descriptor.metadata_attributes):
            if 2 <= attr.n_distinct <= 15 and attr.column_name not in seen_group_cols:
                seen_group_cols.add(attr.column_name)
                group_candidates.append(attr)
    group_candidates = group_candidates[:12]

    max_shown_groups = 10
    grouped_associations: list[dict[str, Any]] = []
    for dim in group_candidates:
        for meas in measures:
            if dim.column_name == meas.column_name:
                continue
            buckets: dict[str, list[float]] = {}
            all_valid: list[float] = []
            for row in rows:
                g_raw = row.get(dim.column_name)
                m_raw = row.get(meas.column_name)
                if g_raw is None or not _is_finite_number(m_raw):
                    continue
                g_key = str(g_raw)
                val = float(m_raw)
                buckets.setdefault(g_key, []).append(val)
                all_valid.append(val)

            if len(buckets) < 2 or not all_valid:
                continue

            overall_arr = np.asarray(all_valid, dtype=np.float64)
            grand_mean = float(np.mean(overall_arr))
            ss_total = float(np.sum((overall_arr - grand_mean) ** 2))
            ss_between = 0.0

            # Compute exact eta_squared over ALL groups, then keep top 10 by count when K > 10.
            all_group_stats: list[dict[str, Any]] = []
            for g_name, g_vals in buckets.items():
                arr = np.asarray(g_vals, dtype=np.float64)
                g_mean = float(np.mean(arr))
                ss_between += arr.size * ((g_mean - grand_mean) ** 2)
                sd_val = float(np.std(arr, ddof=1)) if arr.size >= 2 else 0.0
                all_group_stats.append(
                    {
                        "group": g_name,
                        "n": int(arr.size),
                        "mean": round(g_mean, 4),
                        "median": round(float(np.median(arr)), 4),
                        "sd": round(sd_val, 4),
                        "min": round(float(np.min(arr)), 4),
                        "max": round(float(np.max(arr)), 4),
                        "n_zero": int(np.sum(arr == 0.0)),
                    }
                )

            total_groups = len(all_group_stats)
            groups_truncated = total_groups > max_shown_groups
            if groups_truncated:
                all_group_stats.sort(
                    key=lambda item: (-item["n"], _natural_group_sort_key(item["group"]))
                )
                groups_summary = all_group_stats[:max_shown_groups]
            else:
                all_group_stats.sort(key=lambda item: _natural_group_sort_key(item["group"]))
                groups_summary = all_group_stats

            eta_sq = round(ss_between / ss_total, 4) if ss_total > 0.0 else 0.0
            grouped_associations.append(
                {
                    "group_col": dim.column_name,
                    "group_label": dim.original_name,
                    "measure_col": meas.column_name,
                    "measure_label": meas.original_name,
                    "measure_unit": meas.unit_hint.normalized_unit,
                    "n_valid": len(all_valid),
                    "n_excluded_null": len(rows) - len(all_valid),
                    "n_groups": len(groups_summary),
                    "total_groups": total_groups,
                    "groups_truncated": groups_truncated,
                    "eta_squared": eta_sq,
                    "groups": groups_summary,
                }
            )

    grouped_associations.sort(
        key=lambda item: (-item["eta_squared"], item["group_col"], item["measure_col"])
    )
    grouped_associations = grouped_associations[:24]

    # Temporal / Trend associations over ordered temporal/year axes.
    temporal_candidates: list[AttributeProfile] = []
    seen_temp_cols: set[str] = set()
    for attr in (*descriptor.temporals, *all_attrs):
        if attr.column_name in seen_temp_cols:
            continue
        if _is_temporal_axis_attr(attr) and attr.n_distinct >= 2:
            seen_temp_cols.add(attr.column_name)
            temporal_candidates.append(attr)
    temporal_candidates = temporal_candidates[:4]

    temporal_associations: list[dict[str, Any]] = []
    for t_attr in temporal_candidates:
        for meas in measures:
            if t_attr.column_name == meas.column_name:
                continue
            time_buckets: dict[float, tuple[str, list[float]]] = {}
            t_xs: list[float] = []
            t_ys: list[float] = []
            for row in rows:
                parsed_t = _parse_temporal_point(row.get(t_attr.column_name), t_attr.logical_type)
                m_raw = row.get(meas.column_name)
                if parsed_t is None or not _is_finite_number(m_raw):
                    continue
                x_num, x_label = parsed_t
                y_val = float(m_raw)
                t_xs.append(x_num)
                t_ys.append(y_val)
                if x_num not in time_buckets:
                    time_buckets[x_num] = (x_label, [])
                time_buckets[x_num][1].append(y_val)

            if len(time_buckets) < 2 or len(t_xs) < 2:
                continue

            arr_tx = np.asarray(t_xs, dtype=np.float64)
            arr_ty = np.asarray(t_ys, dtype=np.float64)
            trend_rho = _spearman_rho(arr_tx, arr_ty)
            points_summary: list[dict[str, Any]] = []
            for x_num in sorted(time_buckets):
                x_label, bucket_vals = time_buckets[x_num]
                b_arr = np.asarray(bucket_vals, dtype=np.float64)
                sd_val = float(np.std(b_arr, ddof=1)) if b_arr.size >= 2 else 0.0
                points_summary.append(
                    {
                        "x": x_num,
                        "x_label": x_label,
                        "n": int(b_arr.size),
                        "mean": round(float(np.mean(b_arr)), 4),
                        "median": round(float(np.median(b_arr)), 4),
                        "sd": round(sd_val, 4),
                    }
                )

            temporal_associations.append(
                {
                    "time_col": t_attr.column_name,
                    "time_label": t_attr.original_name,
                    "time_logical_type": t_attr.logical_type,
                    "measure_col": meas.column_name,
                    "measure_label": meas.original_name,
                    "measure_unit": meas.unit_hint.normalized_unit,
                    "n_valid": len(t_xs),
                    "n_excluded_null": len(rows) - len(t_xs),
                    "n_timepoints": len(points_summary),
                    "trend_rho": trend_rho,
                    "points": points_summary,
                }
            )

    temporal_associations.sort(
        key=lambda item: (
            -(abs(item["trend_rho"]) if item["trend_rho"] is not None else -1.0),
            item["time_col"],
            item["measure_col"],
        )
    )
    temporal_associations = temporal_associations[:16]

    # Categorical x Categorical contingency associations (with Cramer's V).
    cat_candidates = [a for a in group_candidates if a.n_distinct >= 2][:10]
    categorical_associations: list[dict[str, Any]] = []
    for i in range(len(cat_candidates)):
        a_attr = cat_candidates[i]
        for j in range(i + 1, len(cat_candidates)):
            b_attr = cat_candidates[j]
            pair_counts: dict[tuple[str, str], int] = {}
            row_totals_all: dict[str, int] = {}
            col_totals_all: dict[str, int] = {}
            n_valid = 0
            for row in rows:
                va = row.get(a_attr.column_name)
                vb = row.get(b_attr.column_name)
                if va is None or vb is None:
                    continue
                sa = str(va)
                sb = str(vb)
                n_valid += 1
                pair_counts[(sa, sb)] = pair_counts.get((sa, sb), 0) + 1
                row_totals_all[sa] = row_totals_all.get(sa, 0) + 1
                col_totals_all[sb] = col_totals_all.get(sb, 0) + 1

            if n_valid == 0 or len(row_totals_all) < 2 or len(col_totals_all) < 2:
                continue

            # Compute exact chi-squared & Cramer's V across full contingency table.
            chi2 = 0.0
            for rk, r_tot in row_totals_all.items():
                for ck, c_tot in col_totals_all.items():
                    expected = (r_tot * c_tot) / n_valid
                    if expected > 0.0:
                        obs = pair_counts.get((rk, ck), 0)
                        chi2 += ((obs - expected) ** 2) / expected
            min_dim = min(len(row_totals_all) - 1, len(col_totals_all) - 1)
            cramers_v = (
                round(min(1.0, math.sqrt(chi2 / (n_valid * min_dim))), 4) if min_dim > 0 else 0.0
            )

            top_rows = [
                k
                for k, _ in sorted(
                    row_totals_all.items(),
                    key=lambda kv: (-kv[1], _natural_group_sort_key(kv[0])),
                )[:8]
            ]
            top_cols = [
                k
                for k, _ in sorted(
                    col_totals_all.items(),
                    key=lambda kv: (-kv[1], _natural_group_sort_key(kv[0])),
                )[:6]
            ]
            matrix = [
                {
                    "row": rk,
                    "total": row_totals_all[rk],
                    "counts": {ck: pair_counts.get((rk, ck), 0) for ck in top_cols},
                }
                for rk in top_rows
            ]

            categorical_associations.append(
                {
                    "row_col": a_attr.column_name,
                    "row_label": a_attr.original_name,
                    "col_col": b_attr.column_name,
                    "col_label": b_attr.original_name,
                    "n_valid": n_valid,
                    "n_excluded_null": len(rows) - n_valid,
                    "cramers_v": cramers_v,
                    "total_row_groups": len(row_totals_all),
                    "total_col_groups": len(col_totals_all),
                    "rows_truncated": len(row_totals_all) > len(top_rows),
                    "cols_truncated": len(col_totals_all) > len(top_cols),
                    "col_keys": top_cols,
                    "matrix": matrix,
                }
            )

    categorical_associations.sort(
        key=lambda item: (-item["cramers_v"], item["row_col"], item["col_col"])
    )
    categorical_associations = categorical_associations[:16]

    return {
        "numeric_associations": numeric_associations,
        "grouped_associations": grouped_associations,
        "temporal_associations": temporal_associations,
        "categorical_associations": categorical_associations,
    }


def _generate_synthetic_demo_files() -> list[tuple[str, bytes, dict[str, Any] | None]]:
    """Generate deterministic multi-site synthetic lab exports for instant GUI exploration."""
    # 1. Site Alpha MRI CSV (18 subjects, leading-zero IDs, strong age vs hippocampus association).
    alpha_buf = io.StringIO(newline="")
    alpha_buf.write("# Scanner: Siemens 3T Prisma\n# Protocol: MultiSite-Neuro-v2\n")
    writer = csv.writer(alpha_buf)
    writer.writerow(
        [
            "subject_id",
            "site",
            "age (years)",
            "hippocampus_vol [mm3]",
            "cortical_thickness [mm]",
            "TR (ms)",
            "qc_passed",
            "scan_date",
        ]
    )
    for idx in range(1, 19):
        site = "Alpha-North" if idx % 2 == 1 else "Alpha-South"
        age = 24 + idx * 3
        site_shift = 120.0 if site == "Alpha-North" else -80.0
        hipp = round(4150.0 - age * 14.5 + site_shift + ((idx * 37) % 90 - 45), 1)
        if idx == 15:
            hipp_str = "NA"
        else:
            hipp_str = str(hipp)
        cth = round(2.95 - age * 0.0065 + (0.08 if site == "Alpha-North" else -0.04), 3)
        tr_ms = 2000 + (idx % 3) * 100
        qc = "true" if idx != 12 else "false"
        writer.writerow(
            [
                f"{idx:04d}",
                site,
                age,
                hipp_str,
                cth,
                tr_ms,
                qc,
                f"2026-03-{(idx % 20) + 1:02d}",
            ]
        )
    alpha_bytes = alpha_buf.getvalue().encode("utf-8")

    # 2. Site Beta MRI JSON + BIDS sidecar (16 subjects, acq.tr in seconds -> unit conflict guard).
    beta_records = []
    for idx in range(19, 35):
        site = "Beta-East" if idx % 2 == 1 else "Beta-West"
        age = 26 + (idx - 18) * 3
        site_shift = 95.0 if site == "Beta-East" else -110.0
        hipp_val = None if idx == 31 else round(4120.0 - age * 13.8 + site_shift, 1)
        cth_val = round(2.91 - age * 0.006 + (0.05 if site == "Beta-East" else -0.06), 3)
        beta_records.append(
            {
                "subject_code": f"{idx:04d}",
                "site": site,
                "age": age,
                "hippocampal_volume": hipp_val,
                "cortical_thickness": cth_val,
                "acq": {"tr": round(2.0 + (idx % 3) * 0.1, 2), "te": 0.032},
                "scan_date": f"2026-03-{(idx % 20) + 5:02d}",
            }
        )
    beta_bytes = json.dumps({"study": "MultiSiteMRI", "records": beta_records}).encode("utf-8")
    beta_sidecar = {
        "Manufacturer": "GE Medical Systems",
        "MagneticFieldStrength": 3.0,
        "age": {"Units": "years", "Description": "Participant age at scan"},
        "hippocampal_volume": {"Units": "mm³", "Description": "Bilateral hippocampal volume"},
        "cortical_thickness": {"Units": "mm", "Description": "Mean cortical thickness"},
        "acq.tr": {"Units": "s", "Description": "Repetition time in seconds"},
    }

    # 3. Clinical Assay TSV (30 participants: 0001..0030, explicit 0.0 values + <LOD warning).
    clin_lines = [
        "participant_id\tcohort\tbiomarker_crp [mg/L]\tanalyte_lod [ug/mL]\tbaseline_score"
    ]
    cohorts = ("Control", "Treatment_Low", "Treatment_High")
    cohort_crp_base = {"Control": 4.8, "Treatment_Low": 2.9, "Treatment_High": 1.3}
    cohort_score_base = {"Control": 52.0, "Treatment_Low": 66.0, "Treatment_High": 81.0}
    for idx in range(1, 31):
        cohort = cohorts[(idx - 1) % 3]
        if idx in (6, 21):
            crp = "0.0"
        elif idx == 17:
            crp = "NA"
        else:
            crp = f"{max(0.2, cohort_crp_base[cohort] + ((idx * 19) % 10 - 5) * 0.18):.2f}"
        analyte = "<LOD" if idx in (9, 24) else f"{(1.1 + (idx % 7) * 0.45):.2f}"
        score = f"{cohort_score_base[cohort] + ((idx * 13) % 9 - 4) * 1.4:.1f}"
        clin_lines.append(f"{idx:04d}\t{cohort}\t{crp}\t{analyte}\t{score}")
    clin_bytes = ("\n".join(clin_lines) + "\n").encode("utf-8")

    return [
        ("site_alpha_mri.csv", alpha_bytes, None),
        ("site_beta_mri.json", beta_bytes, beta_sidecar),
        ("clinical_assay.tsv", clin_bytes, None),
    ]


class LabBoardMiddleware:
    """Thread-safe local HTTP controller exposing LabBoard ingestion, views, and graphs."""

    def __init__(
        self,
        db_path: Path | str = ":memory:",
        *,
        max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
    ) -> None:
        self._db_path = str(db_path)
        self._max_upload_bytes = max_upload_bytes
        self._lock = threading.RLock()
        self._workspace = FabricWorkspace(self._db_path)

    @property
    def max_upload_bytes(self) -> int:
        return self._max_upload_bytes

    @property
    def workspace(self) -> FabricWorkspace:
        return self._workspace

    def close(self) -> None:
        with self._lock:
            self._workspace.close()

    def _workspace_snapshot(self) -> dict[str, Any]:
        datasets = self._workspace.list_datasets()
        views = self._workspace.list_views()
        ds_ids = [d.dataset_id for d in datasets]
        target_ids = [*ds_ids, *(v.target_id for v in views)]

        align_suggestions = (
            [s.model_dump() for s in self._workspace.suggest_attribute_alignments(ds_ids)[:20]]
            if len(ds_ids) >= 2
            else []
        )
        link_suggestions = (
            [s.model_dump() for s in self._workspace.suggest_entity_links(target_ids)[:20]]
            if len(target_ids) >= 2
            else []
        )

        return {
            "datasets": [d.model_dump() for d in datasets],
            "views": [v.model_dump() for v in views],
            "alignment_suggestions": align_suggestions,
            "link_suggestions": link_suggestions,
            "ingestion_metrics": [
                m.model_dump() for m in self._workspace.ingestion_metrics_history[-20:]
            ],
            "supported_extensions": list(SUPPORTED_EXTENSIONS),
        }

    def load_demo_study(self) -> dict[str, Any]:
        """Load the deterministic synthetic multi-site study into the workspace."""
        with self._lock:
            ingested: list[dict[str, Any]] = []
            metrics_list: list[dict[str, Any]] = []
            for filename, payload, sidecar in _generate_synthetic_demo_files():
                records, metrics = self._workspace.add_dataset_bytes_with_metrics(
                    payload,
                    source_name=filename,
                    sidecar_data=sidecar,
                )
                ingested.extend(r.model_dump() for r in records)
                metrics_list.append(metrics.model_dump())
            return {
                "ingested": ingested,
                "metrics": metrics_list,
                "workspace": self._workspace_snapshot(),
            }

    def _serve_static(self, asset_name: str) -> MiddlewareResponse:
        if not asset_name or "/" in asset_name or "\\" in asset_name or ".." in asset_name:
            return _error_response(404, "NotFound", "Static asset not found.")
        target = (STATIC_DIR / asset_name).resolve()
        if target.parent != STATIC_DIR.resolve() or not target.is_file():
            return _error_response(404, "NotFound", "Static asset not found.")

        mime, _ = mimetypes.guess_type(target.name)
        if target.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        else:
            content_type = mime or "application/octet-stream"

        return MiddlewareResponse(
            status=200,
            headers=_base_security_headers(content_type, no_store=True),
            body=target.read_bytes(),
        )

    def _handle_upload(self, headers: Mapping[str, str], body: bytes) -> MiddlewareResponse:
        if len(body) > self._max_upload_bytes:
            return _error_response(
                413,
                "PayloadTooLarge",
                f"Upload size ({len(body)} bytes) exceeds limit of {self._max_upload_bytes} bytes.",
            )
        content_type = ""
        for k, v in headers.items():
            if k.lower() == "content-type":
                content_type = v
                break

        fields, parts = parse_multipart_form_data(content_type, body)
        all_sheets_vals = fields.get("all_sheets", [])
        if all_sheets_vals:
            all_sheets = any(
                v.strip().lower() in ("1", "true", "yes", "on") for v in all_sheets_vals
            )
        else:
            all_sheets = True
        fmt_vals = fields.get("format_override", [])
        raw_fmt = fmt_vals[0].strip().lower() if fmt_vals else ""
        format_override: SourceFormat | None = None
        if raw_fmt:
            if raw_fmt not in ("csv", "tsv", "xlsx", "json"):
                raise IngestionError(f"Unsupported format_override: {raw_fmt!r}")
            format_override = raw_fmt  # type: ignore[assignment]

        explicit_sidecars = [p for p in parts if p.field_name == "sidecar"]
        candidate_files = [p for p in parts if p.field_name != "sidecar"]
        if not candidate_files:
            raise IngestionError("No data files provided in upload request.")

        # Auto-pair *_sidecar.json AND standard BIDS <stem>.json sidecars uploaded with a table.
        data_parts: list[UploadedFilePart] = []
        auto_sidecars: dict[str, UploadedFilePart] = {}
        unmatched_sidecars: list[UploadedFilePart] = []

        non_json_stems = {
            _strip_all_data_suffixes(p.filename).lower()
            for p in candidate_files
            if not p.filename.lower().endswith(".json")
        }
        data_stems = {
            _strip_all_data_suffixes(p.filename).lower()
            for p in candidate_files
            if _sidecar_target_stem(p.filename) is None
        }
        for part in candidate_files:
            sc_stem = _sidecar_target_stem(part.filename)
            part_stem = _strip_all_data_suffixes(part.filename).lower()
            if sc_stem is not None and sc_stem in data_stems:
                auto_sidecars[sc_stem] = part
            elif sc_stem is not None and not data_stems:
                unmatched_sidecars.append(part)
            elif (
                part.filename.lower().endswith(".json")
                and part_stem in non_json_stems
                and _looks_like_bids_sidecar_json(part.content)
            ):
                auto_sidecars[part_stem] = part
            elif (
                part.filename.lower().endswith(".json")
                and len(candidate_files) == 1
                and _looks_like_bids_sidecar_json(part.content)
            ):
                unmatched_sidecars.append(part)
            else:
                data_parts.append(part)

        if not data_parts:
            if unmatched_sidecars:
                raise IngestionError(
                    f"'{unmatched_sidecars[0].filename}' looks like a BIDS metadata sidecar "
                    "dictionary rather than a table of records. Select the data file "
                    "(CSV/TSV/JSON) together with its sidecar."
                )
            raise IngestionError("No data files provided in upload request.")

        explicit_sidecar_bytes = explicit_sidecars[0].content if explicit_sidecars else None

        with self._lock:
            ingested_records: list[dict[str, Any]] = []
            metrics_list: list[dict[str, Any]] = []
            paired_sidecars: list[dict[str, str]] = []

            for part in data_parts:
                stem_lower = _strip_all_data_suffixes(part.filename).lower()
                sidecar_bytes: bytes | None = None
                if stem_lower in auto_sidecars:
                    sidecar_bytes = auto_sidecars[stem_lower].content
                    paired_sidecars.append(
                        {
                            "data_file": part.filename,
                            "sidecar_file": auto_sidecars[stem_lower].filename,
                        }
                    )
                elif explicit_sidecar_bytes is not None and len(data_parts) == 1:
                    sidecar_bytes = explicit_sidecar_bytes
                    paired_sidecars.append(
                        {
                            "data_file": part.filename,
                            "sidecar_file": explicit_sidecars[0].filename,
                        }
                    )

                records, metrics = self._workspace.add_dataset_bytes_with_metrics(
                    part.content,
                    source_name=part.filename,
                    all_sheets=all_sheets,
                    format_override=format_override,
                    sidecar_data=sidecar_bytes,
                )
                ingested_records.extend(r.model_dump() for r in records)
                metrics_list.append(metrics.model_dump())

            return _json_response(
                201,
                {
                    "ingested": ingested_records,
                    "metrics": metrics_list,
                    "paired_sidecars": paired_sidecars,
                    "workspace": self._workspace_snapshot(),
                },
            )

    def _parse_json_body(self, body: bytes) -> dict[str, Any]:
        if not body:
            return {}
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IngestionError(f"Invalid JSON request body: {exc}") from exc
        if not isinstance(parsed, dict):
            raise IngestionError("JSON request body must be a JSON object.")
        return parsed

    def dispatch(
        self,
        method: str,
        raw_path: str,
        headers: Mapping[str, str],
        body: bytes = b"",
    ) -> MiddlewareResponse:
        """Route an HTTP request to static assets or JSON API handlers."""
        parsed_url = urlparse(raw_path)
        path = parsed_url.path
        query = parse_qs(parsed_url.query)

        try:
            if method == "GET":
                if path in ("/", "/index.html"):
                    return self._serve_static("index.html")
                if path.startswith("/static/"):
                    return self._serve_static(unquote(path[len("/static/") :]))
                if path == "/api/health":
                    with self._lock:
                        return _json_response(
                            200,
                            {
                                "status": "ok",
                                "supported_extensions": list(SUPPORTED_EXTENSIONS),
                                "dataset_count": len(self._workspace.list_datasets()),
                                "view_count": len(self._workspace.list_views()),
                            },
                        )
                if path == "/api/workspace":
                    with self._lock:
                        return _json_response(200, self._workspace_snapshot())

                parts = [unquote(seg) for seg in path.strip("/").split("/") if seg]
                if len(parts) == 4 and parts[0] == "api" and parts[1] == "targets":
                    target_id = parts[2]
                    action = parts[3]
                    if action == "visibility":
                        limit = min(max(int(query.get("limit", ["1500"])[0]), 1), 10_000)
                        offset = max(int(query.get("offset", ["0"])[0]), 0)
                        with self._lock:
                            descriptor = self._workspace.describe_for_dashboard(target_id)
                            all_rows = self._workspace.query_rows(target_id, limit=None, offset=0)
                        assoc = compute_visibility_associations(descriptor, all_rows)
                        histograms = compute_attribute_histograms(descriptor, all_rows)
                        sampled_rows, rows_sampled = _stride_sample_rows(
                            all_rows, limit, offset=offset
                        )
                        return _json_response(
                            200,
                            {
                                "descriptor": descriptor.model_dump(),
                                "rows": sampled_rows,
                                "total_rows": descriptor.row_count,
                                "returned_rows": len(sampled_rows),
                                "rows_sampled": rows_sampled,
                                "numeric_associations": assoc["numeric_associations"],
                                "grouped_associations": assoc["grouped_associations"],
                                "temporal_associations": assoc["temporal_associations"],
                                "categorical_associations": assoc["categorical_associations"],
                                "histograms": histograms,
                            },
                        )
                    if action == "rows":
                        limit = min(max(int(query.get("limit", ["50"])[0]), 1), 500)
                        offset = max(int(query.get("offset", ["0"])[0]), 0)
                        with self._lock:
                            descriptor = self._workspace.describe_for_dashboard(target_id)
                            rows = self._workspace.query_rows(target_id, limit=limit, offset=offset)
                        return _json_response(
                            200,
                            {
                                "target_id": target_id,
                                "total_rows": descriptor.row_count,
                                "limit": limit,
                                "offset": offset,
                                "rows": rows,
                            },
                        )

                return _error_response(404, "NotFound", f"Route not found: {path}")

            if method == "POST":
                if path == "/api/datasets/upload":
                    return self._handle_upload(headers, body)
                if path == "/api/datasets/demo":
                    return _json_response(201, self.load_demo_study())
                if path == "/api/views/align/plan":
                    payload = self._parse_json_body(body)
                    ds_ids = payload.get("dataset_ids")
                    with self._lock:
                        plan = self._workspace.plan_alignment(
                            ds_ids,
                            view_id=payload.get("view_id"),
                            title=payload.get("title"),
                            allow_unit_mismatch=bool(payload.get("allow_unit_mismatch", False)),
                            include_unmapped_attributes=bool(
                                payload.get("include_unmapped_attributes", True)
                            ),
                            min_score=float(payload.get("min_score", 0.45)),
                            replace_existing=bool(payload.get("replace_existing", False)),
                        )
                        return _json_response(200, plan)
                if path == "/api/views/align":
                    payload = self._parse_json_body(body)
                    with self._lock:
                        if "aligned_attributes" in payload and "view_id" in payload:
                            spec = AlignmentSpec.model_validate(payload)
                            desc = self._workspace.create_aligned_view(spec)
                        else:
                            desc = self._workspace.auto_align_datasets(
                                payload.get("dataset_ids"),
                                view_id=payload.get("view_id"),
                                title=payload.get("title"),
                                allow_unit_mismatch=bool(payload.get("allow_unit_mismatch", False)),
                                include_unmapped_attributes=bool(
                                    payload.get("include_unmapped_attributes", True)
                                ),
                                min_score=float(payload.get("min_score", 0.45)),
                                replace_existing=bool(payload.get("replace_existing", False)),
                            )
                        return _json_response(
                            201,
                            {
                                "descriptor": desc.model_dump(),
                                "workspace": self._workspace_snapshot(),
                            },
                        )
                if path == "/api/views/link/plan":
                    payload = self._parse_json_body(body)
                    left_id = str(payload.get("left_id", "")).strip()
                    right_id = str(payload.get("right_id", "")).strip()
                    if not left_id or not right_id:
                        raise SchemaAlignmentError("Both left_id and right_id are required.")
                    join_type_raw = str(payload.get("join_type", "left")).strip().lower()
                    if join_type_raw not in ("left", "inner"):
                        raise SchemaAlignmentError(f"Unsupported join_type: {join_type_raw!r}")
                    with self._lock:
                        plan = self._workspace.plan_entity_link(
                            left_id,
                            right_id,
                            view_id=payload.get("view_id"),
                            title=payload.get("title"),
                            left_keys=payload.get("left_keys"),
                            right_keys=payload.get("right_keys"),
                            join_type=join_type_raw,  # type: ignore[arg-type]
                            allow_many_to_many=bool(payload.get("allow_many_to_many", False)),
                            replace_existing=bool(payload.get("replace_existing", False)),
                        )
                        return _json_response(200, plan)
                if path == "/api/views/link/preview":
                    payload = self._parse_json_body(body)
                    spec = EntityLinkSpec.model_validate(payload)
                    with self._lock:
                        diag = self._workspace.preview_entity_link(spec)
                        return _json_response(200, {"diagnostics": diag.model_dump()})
                if path == "/api/views/link":
                    payload = self._parse_json_body(body)
                    with self._lock:
                        if (
                            "view_id" in payload
                            and "left_keys" in payload
                            and "right_keys" in payload
                            and not payload.get("canonicalize_keys")
                        ):
                            spec = EntityLinkSpec.model_validate(payload)
                            desc = self._workspace.create_linked_view(spec)
                        else:
                            left_id = str(payload.get("left_id", "")).strip()
                            right_id = str(payload.get("right_id", "")).strip()
                            if not left_id or not right_id:
                                raise SchemaAlignmentError(
                                    "Both left_id and right_id are required."
                                )
                            join_type_raw = str(payload.get("join_type", "left")).strip().lower()
                            if join_type_raw not in ("left", "inner"):
                                raise SchemaAlignmentError(
                                    f"Unsupported join_type: {join_type_raw!r}"
                                )
                            desc = self._workspace.create_auto_linked_view(
                                left_id,
                                right_id,
                                view_id=payload.get("view_id"),
                                title=payload.get("title"),
                                left_keys=payload.get("left_keys"),
                                right_keys=payload.get("right_keys"),
                                join_type=join_type_raw,  # type: ignore[arg-type]
                                allow_many_to_many=bool(payload.get("allow_many_to_many", False)),
                                replace_existing=bool(payload.get("replace_existing", False)),
                                canonicalize_keys=payload.get("canonicalize_keys"),
                                right_prefix=payload.get("right_prefix"),
                            )
                        return _json_response(
                            201,
                            {
                                "descriptor": desc.model_dump(),
                                "workspace": self._workspace_snapshot(),
                            },
                        )
                if path == "/api/workspace/reset":
                    payload = self._parse_json_body(body)
                    if self._db_path != ":memory:" and not payload.get("confirm", False):
                        return _error_response(
                            400,
                            "ResetConfirmationRequired",
                            "Resetting a file-backed SQLite workspace requires confirm=true.",
                        )
                    with self._lock:
                        self._workspace.close()
                        if self._db_path != ":memory:":
                            db_file = Path(self._db_path)
                            if db_file.exists():
                                db_file.unlink()
                        self._workspace = FabricWorkspace(self._db_path)
                        return _json_response(200, {"workspace": self._workspace_snapshot()})

                return _error_response(404, "NotFound", f"Route not found: {path}")

            return _error_response(405, "MethodNotAllowed", f"Unsupported method: {method}")

        except UnitConflictError as exc:
            return _error_response(409, "UnitConflictError", str(exc))
        except LinkIntegrityError as exc:
            return _error_response(
                409,
                "LinkIntegrityError",
                str(exc),
                diagnostics=exc.diagnostics.model_dump(),
            )
        except CatalogNotFoundError as exc:
            return _error_response(404, "CatalogNotFoundError", str(exc))
        except (IngestionError, SchemaAlignmentError, ValidationError, ValueError) as exc:
            return _error_response(400, type(exc).__name__, str(exc))
        except FabricError as exc:
            return _error_response(400, type(exc).__name__, str(exc))


def create_server(
    middleware: LabBoardMiddleware,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    """Bind a local-only ThreadingHTTPServer backed by LabBoardMiddleware."""

    class _LabBoardRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence default noisy stderr access logs during tests and clean CLI usage.
            return

        def _read_chunked_body(self) -> bytes | None:
            chunks = bytearray()
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    break
                size_token = line.split(b";", 1)[0].strip()
                try:
                    chunk_size = int(size_token, 16)
                except ValueError:
                    resp = _error_response(400, "InvalidChunkedBody", "Malformed chunk header.")
                    self._send_response(resp)
                    return None
                if chunk_size == 0:
                    # Consume trailing CRLF / headers after final 0-length chunk.
                    while True:
                        trailer = self.rfile.readline(65536)
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                if len(chunks) + chunk_size > middleware.max_upload_bytes:
                    resp = _error_response(
                        413,
                        "PayloadTooLarge",
                        f"Upload size exceeds limit of {middleware.max_upload_bytes} bytes.",
                    )
                    self._send_response(resp)
                    return None
                chunks.extend(self.rfile.read(chunk_size))
                self.rfile.readline(16)
            return bytes(chunks)

        def _handle(self, method: str) -> None:
            raw_len = self.headers.get("Content-Length")
            transfer_enc = (self.headers.get("Transfer-Encoding") or "").lower()
            body = b""
            if raw_len is not None:
                try:
                    content_length = int(raw_len)
                except ValueError:
                    resp = _error_response(400, "InvalidContentLength", "Invalid Content-Length.")
                    self._send_response(resp)
                    return
                if content_length < 0:
                    resp = _error_response(400, "InvalidContentLength", "Negative Content-Length.")
                    self._send_response(resp)
                    return
                if content_length > middleware.max_upload_bytes:
                    resp = _error_response(
                        413,
                        "PayloadTooLarge",
                        f"Upload size ({content_length} bytes) exceeds limit of "
                        f"{middleware.max_upload_bytes} bytes.",
                    )
                    self._send_response(resp)
                    return
                body = self.rfile.read(content_length)
            elif "chunked" in transfer_enc:
                maybe_body = self._read_chunked_body()
                if maybe_body is None:
                    return
                body = maybe_body

            hdrs = {k: v for k, v in self.headers.items()}
            resp = middleware.dispatch(method, self.path, hdrs, body)
            self._send_response(resp)

        def _send_response(self, resp: MiddlewareResponse) -> None:
            try:
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(resp.body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(resp.body)
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

    return ThreadingHTTPServer((host, port), _LabBoardRequestHandler)
