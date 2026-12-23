"""Vectorized NumPy statistics engine behind the ``/api/targets/<id>/visibility`` endpoint.

The engine consumes one unboxed SQLite tuple scan and never builds per-row ``dict`` objects.
Numeric columns live in one column-major ``float64`` matrix plus a finite mask. Pearson,
OLS, and tie-aware Spearman statistics use pairwise-complete observations, exactly like a
per-pair Python loop, but share sorts, ranks, and BLAS matrix products across all pairs.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from typing import Any

import numpy as np

from labboard_fabric.catalog import quote_ident

SCATTER_MAX_POINTS = 320
_VAR_EPS = 1e-12


def scan_relation_columns(
    conn: sqlite3.Connection,
    relation_name: str,
    columns: Sequence[str],
) -> tuple[int, dict[str, tuple[Any, ...]]]:
    """Run ONE unboxed tuple scan and return ``(n_rows, {column: values})``."""
    unique_cols = list(dict.fromkeys(columns))
    if not unique_cols:
        count_cur = conn.cursor()
        count_cur.row_factory = None
        n_only = count_cur.execute(
            f"SELECT COUNT(*) FROM {quote_ident(relation_name)}"  # noqa: S608
        ).fetchone()
        return int(n_only[0]) if n_only else 0, {}
    select_list = ", ".join(quote_ident(c) for c in unique_cols)
    cur = conn.cursor()
    cur.row_factory = None  # plain tuples: skip sqlite3.Row boxing
    rows = cur.execute(
        f"SELECT {select_list} FROM {quote_ident(relation_name)}"  # noqa: S608
    ).fetchall()
    if not rows:
        return 0, {c: () for c in unique_cols}
    transposed = list(zip(*rows, strict=True))
    return len(rows), dict(zip(unique_cols, transposed, strict=True))


def _safe_float(val: Any) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return math.nan


def to_float_array(values: Sequence[Any], *, text: bool = False) -> np.ndarray:
    """Convert a column tuple to ``float64`` (NULL / ``<LOD`` tokens become NaN).

    ``text=True`` skips the all-or-nothing NumPy attempt for TEXT columns that mix numeric
    strings with censored tokens such as ``<LOD``.
    """
    n = len(values)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    if not text:
        try:
            arr = np.array(values, dtype=np.float64)
            if arr.ndim == 1:
                return arr
        except (ValueError, TypeError, OverflowError):
            pass
    return np.fromiter(map(_safe_float, values), dtype=np.float64, count=n)


def factorize(values: Sequence[Any]) -> tuple[np.ndarray, list[str], list[Any]]:
    """Map values to dense ``int32`` codes (``-1`` for NULL) plus ``str`` labels and raw values."""
    raws = [v for v in dict.fromkeys(values) if v is not None]
    labels = [str(v) for v in raws]
    mapping: dict[Any, int] = {v: i for i, v in enumerate(raws)}
    mapping[None] = -1
    if len(set(labels)) != len(labels):  # e.g. 1 vs "1": merge on the displayed label
        label_to_code: dict[str, int] = {}
        merged_raws: list[Any] = []
        for i, lab in enumerate(labels):
            if lab not in label_to_code:
                label_to_code[lab] = len(label_to_code)
                merged_raws.append(raws[i])
            mapping[raws[i]] = label_to_code[lab]
        labels = list(label_to_code)
        raws = merged_raws
    codes = np.fromiter(map(mapping.__getitem__, values), dtype=np.int32, count=len(values))
    return codes, labels, raws


def lerp_quantile(sorted_vals: np.ndarray, starts: np.ndarray, counts: np.ndarray, q: float):
    """Linear-interpolated quantile for many sorted segments at once (matches ``np.percentile``)."""
    pos = (counts - 1) * q
    lo = np.floor(pos).astype(np.int64)
    hi = np.minimum(lo + 1, counts - 1)
    frac = pos - lo
    lo_v = sorted_vals[starts + lo]
    hi_v = sorted_vals[starts + hi]
    return lo_v + (hi_v - lo_v) * frac


def _moments(z0: np.ndarray, mf: np.ndarray) -> tuple[np.ndarray, ...]:
    n = mf.T @ mf
    sx = z0.T @ mf
    sxx = (z0 * z0).T @ mf
    sxy = z0.T @ z0
    return n, sx, sxx, sxy


class NumericPanel:
    """Column-major numeric matrix with finite mask, shared sorts, and pairwise statistics."""

    def __init__(self, arrays: Sequence[np.ndarray], n_rows: int) -> None:
        self.n_rows = n_rows
        self.n_cols = len(arrays)
        x = np.empty((n_rows, self.n_cols), dtype=np.float64, order="F")
        for j, arr in enumerate(arrays):
            x[:, j] = arr
        mask = np.isfinite(x)
        if not mask.all():
            x[~mask] = np.nan
        self.x = x
        self.mask = np.asfortranarray(mask)
        self.n_valid = mask.sum(axis=0)
        self._order: np.ndarray | None = None
        self._sorted: np.ndarray | None = None
        self._std: np.ndarray | None = None
        self._mean: np.ndarray | None = None
        self._z0: np.ndarray | None = None
        self._ties: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray] | None] = {}
        self._own_ranks: dict[int, np.ndarray] = {}

    # ----- shared sort / per-column summaries -------------------------------------------------
    def _ensure_sorted(self) -> None:
        if self._order is None:
            order = np.argsort(self.x, axis=0)  # NaN sorts last
            self._order = np.asfortranarray(order)
            self._sorted = np.asfortranarray(np.take_along_axis(self.x, order, axis=0))

    @property
    def order(self) -> np.ndarray:
        self._ensure_sorted()
        assert self._order is not None
        return self._order

    @property
    def sorted_values(self) -> np.ndarray:
        self._ensure_sorted()
        assert self._sorted is not None
        return self._sorted

    def _ensure_standardized(self) -> None:
        if self._z0 is not None:
            return
        n = np.maximum(self.n_valid, 1)
        x0 = np.where(self.mask, self.x, 0.0)
        mean = x0.sum(axis=0) / n
        centered = np.where(self.mask, x0 - mean, 0.0)
        std = np.sqrt((centered * centered).sum(axis=0) / n)
        constant = self.is_constant()
        safe = np.where(constant | (std <= 0.0), 1.0, std)
        z0 = centered / safe
        z0[:, constant] = 0.0
        self._mean, self._std, self._z0 = mean, std, z0

    def is_constant(self) -> np.ndarray:
        """True for columns with fewer than 2 distinct finite values."""
        s = self.sorted_values
        out = np.ones(self.n_cols, dtype=bool)
        for j in range(self.n_cols):
            nv = int(self.n_valid[j])
            if nv >= 1:
                out[j] = s[0, j] == s[nv - 1, j]
        return out

    @property
    def mean(self) -> np.ndarray:
        self._ensure_standardized()
        assert self._mean is not None
        return self._mean

    @property
    def std(self) -> np.ndarray:
        self._ensure_standardized()
        assert self._std is not None
        return self._std

    @property
    def z0(self) -> np.ndarray:
        self._ensure_standardized()
        assert self._z0 is not None
        return self._z0

    def column_summaries(self) -> dict[str, np.ndarray]:
        """Exact full-column summaries for ALL columns from the shared sort (vectorized)."""
        s = self.sorted_values
        nv = self.n_valid.astype(np.int64)
        cols = np.arange(self.n_cols)
        last = np.maximum(nv - 1, 0)

        def quantile(q: float) -> np.ndarray:
            pos = last * q
            lo = np.floor(pos).astype(np.int64)
            hi = np.minimum(lo + 1, last)
            lo_v, hi_v = s[lo, cols], s[hi, cols]
            return lo_v + (hi_v - lo_v) * (pos - lo)

        n_safe = np.maximum(nv, 1)
        stddev = np.where(nv >= 2, self.std * np.sqrt(n_safe / np.maximum(nv - 1, 1)), 0.0)
        return {
            "n": nv,
            "min": s[0, cols] if self.n_rows else np.zeros(self.n_cols),
            "max": s[last, cols] if self.n_rows else np.zeros(self.n_cols),
            "p25": quantile(0.25),
            "median": quantile(0.5),
            "p75": quantile(0.75),
            "mean": self.mean,
            "stddev": stddev,
        }

    # ----- Pearson / OLS for every pair ---------------------------------------------------------
    def pearson_matrix(self, cols: Sequence[int]) -> dict[str, np.ndarray]:
        """Pairwise-complete ``n``, ``r``, OLS slope/intercept, fit flag for ``cols x cols``."""
        idx = np.asarray(cols, dtype=np.int64)
        z0 = self.z0[:, idx]
        mf = self.mask[:, idx].astype(np.float64)
        n, sx, sxx, sxy = _moments(z0, mf)
        return _pearson_from_moments(
            n, sx, sxx, sxy, self.mean[idx], self.std[idx], self.is_constant()[idx]
        )

    # ----- Spearman (tie-aware average ranks, pairwise-complete) --------------------------------
    def _tie_index(self, j: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """Positions (in sorted order) inside tie groups, with their group start / end."""
        if j in self._ties:
            return self._ties[j]
        n_rows = self.n_rows
        col = self.sorted_values[:, j]
        nv = int(self.n_valid[j])
        info: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
        if nv >= 2 and bool((col[1:nv] == col[: nv - 1]).any()):
            new_group = np.ones(n_rows, dtype=bool)
            new_group[1:] = col[1:] != col[:-1]
            pos = np.arange(n_rows, dtype=np.int64)
            start = np.maximum.accumulate(np.where(new_group, pos, 0))
            is_last = np.ones(n_rows, dtype=bool)
            is_last[:-1] = new_group[1:]
            end1 = np.minimum.accumulate(np.where(is_last, pos + 1, n_rows)[::-1])[::-1]
            tied = np.flatnonzero((end1 - start) > 1)
            info = (tied, start[tied], end1[tied])
        self._ties[j] = info
        return info

    def ranks_under(self, j: int, subset: np.ndarray) -> np.ndarray:
        """Average ranks of column ``j`` computed among ``subset`` rows only (0 elsewhere)."""
        n_rows = self.n_rows
        order = self.order[:, j]
        in_sub = subset[order]
        c0 = np.zeros(n_rows + 1, dtype=np.int32)
        np.cumsum(in_sub, dtype=np.int32, out=c0[1:])
        ranks_sorted = c0[1:].astype(np.float64)
        ties = self._tie_index(j)
        if ties is not None:
            tied, start, end1 = ties
            ranks_sorted[tied] = 0.5 * (c0[start].astype(np.float64) + c0[end1] + 1.0)
        ranks_sorted *= in_sub
        out = np.empty(n_rows, dtype=np.float64)
        out[order] = ranks_sorted
        return out

    def own_ranks(self, j: int) -> np.ndarray:
        cached = self._own_ranks.get(j)
        if cached is None:
            cached = self.ranks_under(j, self.mask[:, j])
            self._own_ranks[j] = cached
        return cached

    def spearman_pairs(self, pairs: Sequence[tuple[int, int]]) -> np.ndarray:
        """Exact pairwise-complete tie-aware Spearman rho (NaN when undefined)."""
        out = np.full(len(pairs), np.nan, dtype=np.float64)
        if not pairs:
            return out
        cols = sorted({c for pair in pairs for c in pair})
        pos = {c: k for k, c in enumerate(cols)}
        mask = self.mask
        sig: dict[bytes, int] = {}
        cls = {c: sig.setdefault(np.packbits(mask[:, c]).tobytes(), len(sig)) for c in cols}
        same_idx = [k for k, (i, j) in enumerate(pairs) if cls[i] == cls[j]]
        if same_idx:
            own = np.column_stack([self.own_ranks(c) for c in cols])
            mf = mask[:, cols].astype(np.float64)
            nv = np.maximum(mf.sum(axis=0), 1.0)
            means = own.sum(axis=0) / nv
            centered = (own - means) * mf
            stds = np.sqrt((centered * centered).sum(axis=0) / nv)
            safe = np.where(stds > 0, stds, 1.0)
            zr = centered / safe
            n, sx, sxx, sxy = _moments(zr, mf)
            n_safe = np.maximum(n, 1.0)
            cov = sxy / n_safe - sx * sx.T / (n_safe * n_safe)
            vx = sxx / n_safe - (sx / n_safe) ** 2
            vy = vx.T
            for k in same_idx:
                a, b = pos[pairs[k][0]], pos[pairs[k][1]]
                if n[a, b] >= 3 and vx[a, b] > _VAR_EPS and vy[a, b] > _VAR_EPS:
                    out[k] = cov[a, b] / math.sqrt(vx[a, b] * vy[a, b])
        for k, (i, j) in enumerate(pairs):
            if cls[i] == cls[j]:
                continue
            mi, mj = mask[:, i], mask[:, j]
            sub = mi & mj
            n = int(np.count_nonzero(sub))
            if n < 3:
                continue
            ri = self.ranks_under(i, sub) if bool((mi > mj).any()) else self.own_ranks(i)
            rj = self.ranks_under(j, sub) if bool((mj > mi).any()) else self.own_ranks(j)
            sx, sy = float(ri.sum()), float(rj.sum())
            vx = float(ri @ ri) / n - (sx / n) ** 2
            vy = float(rj @ rj) / n - (sy / n) ** 2
            if vx > 1e-9 and vy > 1e-9:
                out[k] = (float(ri @ rj) / n - sx * sy / (n * n)) / math.sqrt(vx * vy)
        return out


def _pearson_from_moments(
    n: np.ndarray,
    sx: np.ndarray,
    sxx: np.ndarray,
    sxy: np.ndarray,
    mean: np.ndarray,
    std: np.ndarray,
    constant: np.ndarray,
) -> dict[str, np.ndarray]:
    n_safe = np.maximum(n, 1.0)
    mx = sx / n_safe  # mean of standardized x over the pair subset
    my = mx.T
    vx = sxx / n_safe - mx * mx
    vy = vx.T
    cov = sxy / n_safe - mx * my
    with np.errstate(divide="ignore", invalid="ignore"):
        fit = (n >= 3) & (vx > _VAR_EPS) & (vy > _VAR_EPS)
        fit &= ~(constant[:, None] | constant[None, :])
        r = np.where(fit, cov / np.sqrt(np.where(fit, vx * vy, 1.0)), np.nan)
        slope_z = np.where(fit, cov / np.where(fit, vx, 1.0), np.nan)
        slope = slope_z * (std[None, :] / np.where(std > 0, std, 1.0)[:, None])
        mean_x_sub = mean[:, None] + std[:, None] * mx
        mean_y_sub = mean[None, :] + std[None, :] * my
        intercept = mean_y_sub - slope * mean_x_sub
    return {"n": n, "r": r, "slope": slope, "intercept": intercept, "fit": fit}


def downsample_indices(n: int, limit: int = SCATTER_MAX_POINTS) -> np.ndarray:
    """Deterministic evenly strided indices (all when ``n <= limit``)."""
    if n <= limit:
        return np.arange(n, dtype=np.int64)
    return np.unique(np.round(np.linspace(0, n - 1, limit)).astype(np.int64))


def group_sums(
    panel: NumericPanel, cols: Sequence[int], codes: np.ndarray, n_groups: int
) -> dict[str, np.ndarray]:
    """Per-group count, sum, and sum-of-squares of standardized columns via ``bincount``."""
    safe = np.where(codes >= 0, codes, n_groups).astype(np.int64)
    k = len(cols)
    cnt = np.empty((n_groups, k), dtype=np.float64)
    s1 = np.empty((n_groups, k), dtype=np.float64)
    s2 = np.empty((n_groups, k), dtype=np.float64)
    z0 = panel.z0
    mf = panel.mask
    for out_col, j in enumerate(cols):
        z = z0[:, j]
        w = mf[:, j].astype(np.float64)
        cnt[:, out_col] = np.bincount(safe, weights=w, minlength=n_groups + 1)[:n_groups]
        s1[:, out_col] = np.bincount(safe, weights=z, minlength=n_groups + 1)[:n_groups]
        s2[:, out_col] = np.bincount(safe, weights=z * z, minlength=n_groups + 1)[:n_groups]
    return {"n": cnt, "s1": s1, "s2": s2}


def eta_squared(sums: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(eta_sq, n_total, n_nonempty_groups)`` per measure column."""
    cnt, s1, s2 = sums["n"], sums["s1"], sums["s2"]
    n_tot = cnt.sum(axis=0)
    s1_tot = s1.sum(axis=0)
    n_safe = np.maximum(n_tot, 1.0)
    ss_total = s2.sum(axis=0) - s1_tot * s1_tot / n_safe
    with np.errstate(divide="ignore", invalid="ignore"):
        between_terms = np.where(cnt > 0, s1 * s1 / np.maximum(cnt, 1.0), 0.0)
    ss_between = between_terms.sum(axis=0) - s1_tot * s1_tot / n_safe
    eta = np.where(ss_total > _VAR_EPS * n_safe, ss_between / np.maximum(ss_total, 1e-300), 0.0)
    return np.clip(eta, 0.0, 1.0), n_tot, (cnt > 0).sum(axis=0)


def segment_box_stats(
    values_sorted: np.ndarray, codes_sorted: np.ndarray, n_groups: int
) -> dict[str, np.ndarray]:
    """Per-group ``n/min/q25/median/q75/max/mean/sd/n_zero``.

    ``values_sorted`` must be finite and ascending (``codes_sorted`` aligned with it). A stable
    sort on the small-integer group code then yields per-group sorted segments without a
    second comparison sort. Rows with ``codes < 0`` are ignored.
    """
    keep = codes_sorted >= 0
    v = values_sorted[keep]
    c = codes_sorted[keep]
    if n_groups < 65_535:
        c = c.astype(np.uint16, copy=False)
    order = np.argsort(c, kind="stable") if v.size else np.empty(0, dtype=np.int64)
    v_sorted = v[order]
    c_sorted = c[order].astype(np.int64)
    counts = np.bincount(c_sorted, minlength=n_groups).astype(np.int64)
    starts = np.concatenate(([0], np.cumsum(counts)[:-1])).astype(np.int64)
    present = counts > 0
    res: dict[str, np.ndarray] = {"n": counts}
    zeros = np.zeros(n_groups, dtype=np.float64)
    for key in ("min", "q25", "median", "q75", "max", "mean", "sd"):
        res[key] = zeros.copy()
    res["n_zero"] = np.zeros(n_groups, dtype=np.int64)
    if not v_sorted.size:
        return res
    p_starts, p_counts = starts[present], counts[present]
    res["min"][present] = v_sorted[p_starts]
    res["max"][present] = v_sorted[p_starts + p_counts - 1]
    res["q25"][present] = lerp_quantile(v_sorted, p_starts, p_counts, 0.25)
    res["median"][present] = lerp_quantile(v_sorted, p_starts, p_counts, 0.5)
    res["q75"][present] = lerp_quantile(v_sorted, p_starts, p_counts, 0.75)
    sums = np.bincount(c_sorted, weights=v_sorted, minlength=n_groups)
    means = np.divide(sums, counts, out=np.zeros(n_groups), where=present)
    res["mean"] = means
    dev = v_sorted - means[c_sorted]
    ss = np.bincount(c_sorted, weights=dev * dev, minlength=n_groups)
    denom = np.maximum(counts - 1, 1)
    res["sd"] = np.where(counts >= 2, np.sqrt(ss / denom), 0.0)
    res["n_zero"] = np.bincount(c_sorted[v_sorted == 0.0], minlength=n_groups).astype(np.int64)
    return res


def column_box_stats(
    panel: NumericPanel, col: int, codes: np.ndarray, n_groups: int
) -> dict[str, np.ndarray]:
    """Group box stats for panel column ``col`` reusing the panel's shared sort."""
    nv = int(panel.n_valid[col])
    order = panel.order[:nv, col]
    return segment_box_stats(panel.sorted_values[:nv, col], codes[order], n_groups)
